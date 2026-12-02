"""DigiKey v4 Product JSON reduced to the identity fields and each variation's StandardPricing; values are kept exactly as
DigiKey sends them.

These dataclasses are also the plugin's model of any supplier's product: the LCSC lookup
(suppliers/lcsc_api/products.py) fills them from LCSC's JSON, with its own ids and its part number as the one
variation, and says so in DigiKeyProduct.supplier.
"""

from dataclasses import dataclass

from ...scanner.scanned_label import Supplier
from ..price_breaks import SupplierPrices, digikey_standard_pricing
from .errors import DigiKeyMalformedResponseError


@dataclass(frozen=True)
class DigiKeyManufacturer:
    manufacturer_id: int
    name: str


@dataclass(frozen=True)
class DigiKeyProductVariation:
    """One orderable packaging of a product (cut tape, tape and reel, Digi-Reel...), each with its own SKU and its own
    quantity price breaks (None when the answer gave none that could be read, see suppliers/price_breaks.py)."""

    digikey_product_number: str
    package_type_id: int | None
    package_type_name: str | None
    prices: SupplierPrices | None = None


@dataclass(frozen=True)
class DigiKeyProductParameter:
    """parameter_id is DigiKey's ParameterId (stable across products, unlike the text); None when it is missing."""

    parameter_text: str
    value_text: str
    parameter_id: int | None = None


@dataclass(frozen=True)
class DigiKeyCategory:
    category_id: int
    name: str


@dataclass(frozen=True)
class DigiKeyProduct:
    """ProductStatus.Status text and the Discontinued / EndOfLife flags are kept verbatim for lifecycle reporting.

    supplier is whose answer this is; every id (manufacturer, category, parameter) is in that supplier's numbering.
    """

    manufacturer: DigiKeyManufacturer
    manufacturer_product_number: str
    product_description: str | None
    detailed_description: str | None
    datasheet_url: str | None
    product_url: str | None
    product_status_id: int | None
    product_status_text: str | None
    is_discontinued: bool
    is_end_of_life: bool
    date_last_buy_chance: str | None
    variations: tuple[DigiKeyProductVariation, ...]
    other_names: tuple[str, ...]
    parameters: tuple[DigiKeyProductParameter, ...]
    category_path: tuple[DigiKeyCategory, ...] = ()
    photo_url: str | None = None
    supplier: Supplier = Supplier.DIGIKEY

    @property
    def deepest_category(self) -> DigiKeyCategory | None:
        return self.category_path[-1] if self.category_path else None

    @property
    def digikey_product_numbers(self) -> tuple[str, ...]:
        return tuple(each.digikey_product_number for each in self.variations)

    def prices_of_sku(self, sku: str | None) -> SupplierPrices | None:
        """The price breaks of the variation whose SKU is exactly sku (both trimmed); None for any other SKU."""
        wanted = (sku or '').strip()
        variation = next((each for each in self.variations if each.digikey_product_number.strip() == wanted), None)
        return variation.prices if variation is not None and wanted else None


def _malformed(reason: str) -> DigiKeyMalformedResponseError:
    return DigiKeyMalformedResponseError(f'DigiKey product data is malformed: {reason}.')


def _optional_string(container: dict, key: str) -> str | None:
    value = container.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _malformed(f'{key} is {type(value).__name__}, not text')
    return value or None


def _whole_number_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _optional_integer(container: dict, key: str) -> int | None:
    value = container.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _malformed(f'{key} is {type(value).__name__}, not a whole number')
    return value


def _optional_object(container: dict, key: str) -> dict:
    value = container.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _malformed(f'{key} is {type(value).__name__}, not an object')
    return value


def _optional_list(container: dict, key: str) -> list:
    value = container.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise _malformed(f'{key} is {type(value).__name__}, not a list')
    return value


def _variation_from_json(variation_json: object, price_currency: str | None) -> DigiKeyProductVariation:
    if not isinstance(variation_json, dict):
        raise _malformed('a ProductVariations entry is not an object')
    digikey_product_number = _optional_string(variation_json, 'DigiKeyProductNumber')
    if digikey_product_number is None:
        raise _malformed('a ProductVariations entry has no DigiKeyProductNumber')
    package_type = _optional_object(variation_json, 'PackageType')
    return DigiKeyProductVariation(
        digikey_product_number=digikey_product_number,
        package_type_id=_optional_integer(package_type, 'Id'),
        package_type_name=_optional_string(package_type, 'Name'),
        prices=digikey_standard_pricing(variation_json.get('StandardPricing'), price_currency),
    )


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def category_path_from_json(category_json: object) -> tuple[DigiKeyCategory, ...]:
    """DigiKey's Category from the top down, following ChildCategories while there is exactly one child.

    Category is display and remembering data, not identity, so an entry that is not well formed ends the path instead
    of failing the lookup; several children at one level are ambiguous and end it too.
    """
    path = []
    while isinstance(category_json, dict):
        category_id, name = category_json.get('CategoryId'), category_json.get('Name')
        if isinstance(category_id, bool) or not isinstance(category_id, int) or not isinstance(name, str) or not name:
            break
        path.append(DigiKeyCategory(category_id=category_id, name=name))
        children = category_json.get('ChildCategories')
        category_json = children[0] if isinstance(children, list) and len(children) == 1 else None
    return tuple(path)


def search_locale_currency(response_json: object) -> str | None:
    """The currency DigiKey priced an answer in: its SearchLocaleUsed.Currency, None when it does not say."""
    locale = response_json.get('SearchLocaleUsed') if isinstance(response_json, dict) else None
    return locale.get('Currency') if isinstance(locale, dict) and isinstance(locale.get('Currency'), str) else None


def digikey_product_from_json(product_json: object, price_currency: str | None = None) -> DigiKeyProduct:
    """Raises DigiKeyMalformedResponseError when Manufacturer Id/Name or ManufacturerProductNumber is missing.
    price_currency is the answer's SearchLocaleUsed.Currency; without it no variation gets prices."""
    if not isinstance(product_json, dict):
        raise _malformed('Product is not an object')
    manufacturer_json = _optional_object(product_json, 'Manufacturer')
    manufacturer_id = _optional_integer(manufacturer_json, 'Id')
    manufacturer_name = _optional_string(manufacturer_json, 'Name')
    manufacturer_product_number = _optional_string(product_json, 'ManufacturerProductNumber')
    if manufacturer_id is None or manufacturer_name is None:
        raise _malformed('Manufacturer Id or Name is missing')
    if manufacturer_product_number is None:
        raise _malformed('ManufacturerProductNumber is missing')
    description = _optional_object(product_json, 'Description')
    status = _optional_object(product_json, 'ProductStatus')
    return DigiKeyProduct(
        manufacturer=DigiKeyManufacturer(manufacturer_id=manufacturer_id, name=manufacturer_name),
        manufacturer_product_number=manufacturer_product_number,
        product_description=_optional_string(description, 'ProductDescription'),
        detailed_description=_optional_string(description, 'DetailedDescription'),
        datasheet_url=_optional_string(product_json, 'DatasheetUrl'),
        product_url=_optional_string(product_json, 'ProductUrl'),
        product_status_id=_optional_integer(status, 'Id'),
        product_status_text=_optional_string(status, 'Status'),
        is_discontinued=product_json.get('Discontinued') is True,
        is_end_of_life=product_json.get('EndOfLife') is True,
        date_last_buy_chance=_optional_string(product_json, 'DateLastBuyChance'),
        variations=tuple(
            _variation_from_json(each, price_currency) for each in _optional_list(product_json, 'ProductVariations')
        ),
        other_names=tuple(each for each in _optional_list(product_json, 'OtherNames') if isinstance(each, str)),
        parameters=tuple(
            DigiKeyProductParameter(
                each['ParameterText'], each['ValueText'], _whole_number_or_none(each.get('ParameterId'))
            )
            for each in _optional_list(product_json, 'Parameters')
            if isinstance(each, dict)
            and isinstance(each.get('ParameterText'), str)
            and isinstance(each.get('ValueText'), str)
        ),
        category_path=category_path_from_json(product_json.get('Category')),
        photo_url=_text_or_none(product_json.get('PhotoUrl')),
    )


@dataclass(frozen=True)
class KeywordSearchResult:
    """products_count is DigiKey's total; when it exceeds len(products) the page did not hold every match."""

    products: tuple[DigiKeyProduct, ...]
    exact_matches: tuple[DigiKeyProduct, ...]
    products_count: int | None

    @property
    def is_truncated(self) -> bool:
        return self.products_count is not None and self.products_count > len(self.products)


def keyword_search_result_from_json(response_json: object) -> KeywordSearchResult:
    if not isinstance(response_json, dict):
        raise _malformed('keyword search response is not an object')
    currency = search_locale_currency(response_json)
    return KeywordSearchResult(
        products=tuple(
            digikey_product_from_json(each, currency) for each in _optional_list(response_json, 'Products')
        ),
        exact_matches=tuple(
            digikey_product_from_json(each, currency) for each in _optional_list(response_json, 'ExactMatches')
        ),
        products_count=_optional_integer(response_json, 'ProductsCount'),
    )
