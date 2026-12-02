"""Mouser's Search API answer mapped onto the plugin's product model (suppliers/digikey_api/products.py), values verbatim.

POST https://api.mouser.com/api/v1/search/partnumber answers {"Errors": [...], "SearchResults": {"NumberOfResult": n,
"Parts": [...]}}. From each part:

- MouserPartNumber: the Mouser part number, the product's one variation. A part Mouser lists but does not sell has
  "N/A" there; it is left out, since no bag can have come from it.
- ManufacturerPartNumber: the manufacturer part number. Manufacturer: Mouser's name for the manufacturer.
- Description, DataSheetUrl, ProductDetailUrl, ImagePath (the photo, www.mouser.com, checked by product_photos.py).
- Category: Mouser's category, the product's only category level.
- LifecycleStatus and IsDiscontinued: reported verbatim when they say anything but a part sold as usual.
- PriceBreaks ({Quantity, Price, Currency}): the quantity price breaks of the one variation, read by
  suppliers/price_breaks.py; a list it cannot read wholly gives none, and never makes the answer malformed.
- ProductAttributes, AttributeName and AttributeValue: the parameters. Mouser repeats an attribute once per value
  (Packaging: Reel, Cut Tape, MouseReel); the values of one name are joined into one parameter, and the Packaging
  values also name the supplier part's packaging.

Mouser sends no ids for manufacturers, categories or attributes, while every remembered choice is keyed by an integer
id in the supplier's numbering. mouser_name_id derives one from the exact name: the first 48 bits of its SHA-256, so
the same name always gives the same id and different names collide with negligible chance. Only exactly the same
name (after trimming) shares a remembered choice: "TI" and "Texas Instruments" are two ids.

A field the identity check depends on (MouserPartNumber, ManufacturerPartNumber, Manufacturer) that is missing or of
another type, or any field of an unexpected type, makes the whole answer malformed: nothing is read from a partial
answer.
"""

import hashlib
from dataclasses import dataclass

from ...scanner.scanned_label import Supplier
from ..digikey_api.products import (
    DigiKeyCategory,
    DigiKeyManufacturer,
    DigiKeyProduct,
    DigiKeyProductParameter,
    DigiKeyProductVariation,
)
from ..price_breaks import mouser_price_breaks
from .errors import MouserMalformedResponseError

MOUSER_PART_NUMBER_OF_A_PART_MOUSER_DOES_NOT_SELL = 'N/A'
MOUSER_PACKAGING_ATTRIBUTE_NAME = 'Packaging'
MOUSER_NAME_ID_BYTES = 6
JOINED_VALUE_SEPARATOR = ', '


def mouser_name_id(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.strip().encode('utf-8')).digest()[:MOUSER_NAME_ID_BYTES], 'big')


@dataclass(frozen=True)
class MouserSearchAnswer:
    """products are the parts Mouser sells, in Mouser's order; number_of_result is Mouser's total less the parts left
    out, so it exceeds len(products) only when Mouser returned fewer parts than it found."""

    products: tuple[DigiKeyProduct, ...]
    number_of_result: int


def _malformed(reason: str) -> MouserMalformedResponseError:
    return MouserMalformedResponseError(f'Mouser product data is malformed: {reason}.', 200)


def _required_text(container: dict, key: str) -> str:
    value = container.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _malformed(f'{key} is missing or not text')
    return value.strip()


def _optional_text(container: dict, key: str) -> str | None:
    value = container.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _malformed(f'{key} is {type(value).__name__}, not text')
    return value.strip() or None


def _optional_list_of_objects(container: dict, key: str) -> list[dict]:
    value = container.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(each, dict) for each in value):
        raise _malformed(f'{key} is not a list of objects')
    return value


def _attribute_values_by_name(part: dict) -> dict[str, list[str]]:
    values_by_name: dict[str, list[str]] = {}
    for each in _optional_list_of_objects(part, 'ProductAttributes'):
        name, value = _optional_text(each, 'AttributeName'), _optional_text(each, 'AttributeValue')
        if name and value and value not in values_by_name.setdefault(name, []):
            values_by_name[name].append(value)
    return {name: values for name, values in values_by_name.items() if values}


def mouser_product_from_part(part: dict) -> DigiKeyProduct:
    mouser_part_number = _required_text(part, 'MouserPartNumber')
    manufacturer_name = _required_text(part, 'Manufacturer')
    category_name = _optional_text(part, 'Category')
    attribute_values = _attribute_values_by_name(part)
    packaging = JOINED_VALUE_SEPARATOR.join(attribute_values.get(MOUSER_PACKAGING_ATTRIBUTE_NAME, ())) or None
    is_discontinued_text = _optional_text(part, 'IsDiscontinued')
    return DigiKeyProduct(
        manufacturer=DigiKeyManufacturer(mouser_name_id(manufacturer_name), manufacturer_name),
        manufacturer_product_number=_required_text(part, 'ManufacturerPartNumber'),
        product_description=_optional_text(part, 'Description'),
        detailed_description=None,
        datasheet_url=_optional_text(part, 'DataSheetUrl'),
        product_url=_optional_text(part, 'ProductDetailUrl'),
        product_status_id=None,
        product_status_text=_optional_text(part, 'LifecycleStatus'),
        is_discontinued=(is_discontinued_text or '').casefold() == 'true',
        is_end_of_life=False,
        date_last_buy_chance=None,
        variations=(
            DigiKeyProductVariation(mouser_part_number, None, packaging, mouser_price_breaks(part.get('PriceBreaks'))),
        ),
        other_names=(),
        parameters=tuple(
            DigiKeyProductParameter(name, JOINED_VALUE_SEPARATOR.join(values), mouser_name_id(name))
            for name, values in attribute_values.items()
        ),
        category_path=(DigiKeyCategory(mouser_name_id(category_name), category_name),) if category_name else (),
        photo_url=_optional_text(part, 'ImagePath'),
        supplier=Supplier.MOUSER,
    )


def mouser_search_answer_from_json(answer: object) -> MouserSearchAnswer:
    """The answer's parts; call only once the Errors list was found empty (client.py)."""
    if not isinstance(answer, dict):
        raise _malformed('the answer is not an object')
    results = answer.get('SearchResults')
    if results is None:
        return MouserSearchAnswer((), 0)
    if not isinstance(results, dict):
        raise _malformed('SearchResults is not an object')
    parts = _optional_list_of_objects(results, 'Parts')
    number_of_result = results.get('NumberOfResult', len(parts))
    if isinstance(number_of_result, bool) or not isinstance(number_of_result, int):
        raise _malformed('NumberOfResult is not a whole number')
    sold_parts = [
        each
        for each in parts
        if not (isinstance(each.get('MouserPartNumber'), str)
                and each['MouserPartNumber'].strip() == MOUSER_PART_NUMBER_OF_A_PART_MOUSER_DOES_NOT_SELL)
    ]
    return MouserSearchAnswer(
        tuple(mouser_product_from_part(each) for each in sold_parts),
        max(number_of_result - (len(parts) - len(sold_parts)), len(sold_parts)),
    )
