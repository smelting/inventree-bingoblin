"""Identify a part by its typed manufacturer part number: search every configured supplier, group what they found by
manufacturer, and let the user pick the manufacturer and the product whose data fills the card.

Sources, searched in parallel, each only when configured and each failing on its own (a failure is reported on the
card and never stops the others):
- DigiKey: Product Information v4 keyword search, through the client's one-hour cache and its rate limit handling.
- Mouser: Search API part number search with the "Exact" option, through the client's cache and its 30 a minute and
  1,000 a day limits.
- LCSC: not searched. LCSC offers search by MPN only through its partner Open API, which needs an approved key and a
  signed request; BinGoblin uses only LCSC's public product data by C-number (suppliers/lcsc_api/), so the card says to
  type the LCSC C-number instead.

Identity: only a product whose MPN equals the typed one letter for letter counts, ignoring case and surrounding
whitespace only ("LTC2865IDE#PBF" is not "LTC2865IDE", "TCAN332DR-TR" is not "TCAN332DR"). Each such product's
manufacturer is resolved as matching does, in its own supplier's catalog: the only InvenTree manufacturer named exactly
so, else the company remembered for that supplier's manufacturer id. A product left unresolved whose trimmed name is
exactly the name of a product resolved to one company joins that company. InvenTree manufacturer parts with the MPN
(case aside) add their manufacturer, so a part no supplier knows can still be checked or restocked.

Decision: one manufacturer group is used without asking only when it is the only one and every configured source
answered completely (no failure, no list cut short); otherwise the user picks, with nothing preselected. With no group
at all the outcome is mpn_search_no_match, and the user types the manufacturer (receive by hand: the matching then
asks for the InvenTree manufacturer as usual) or retries with a supplier part number.

The data source is the user's pick among the chosen group's products, by default DigiKey's, else Mouser's, else
LCSC's. Its supplier becomes the label's supplier, so its category, parameters, photo, remembered categories and the
DigiKey parameter fallback work as for a scanned bag of that supplier. No supplier part is created unless the user
ticks one of the group's supplier part numbers (plan_supplier_part_options).
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from ..scanner.scanned_label import Supplier
from ..suppliers.digikey_api.client import DigiKeyApiClient
from ..suppliers.digikey_api.errors import DigiKeyApiError
from ..suppliers.digikey_api.identity_check import (
    IdentityCheckOutcome,
    IdentityCheckResult,
    LookupKind,
    distinct_products,
    lifecycle_notices_for_product,
    returned_distinct_products,
    verified_identity_for_product,
)
from ..suppliers.digikey_api.label_lookup import LabelLookupOutcome, LabelLookupResult
from ..suppliers.digikey_api.products import DigiKeyManufacturer, DigiKeyProduct
from ..suppliers.mouser_api.client import MouserLookupClient
from ..suppliers.mouser_api.errors import MouserApiError, MouserApiKeyNotSetError
from .identify_label import (
    CREDENTIALS_NOT_SET_MESSAGE,
    DIGIKEY_ERROR_OUTCOMES,
    MOUSER_API_KEY_NOT_SET_MESSAGE,
    MOUSER_ERROR_OUTCOMES,
    IdentifyOutcome,
    IdentifyRequest,
    IdentifyResult,
)
from .inventree_catalog import CompanyRecord, InventreeCatalog, ManufacturerPartRecord
from .inventree_matching import ManufacturerChoice, MatchRejectedChoice
from .mpn_search_report import (
    MpnManufacturerGroup,
    MpnSearchReport,
    MpnSourceSearch,
    MpnSourceStatus,
    MpnSupplierPartOption,
    PlannedSupplierPartOption,
    PlannedSupplierPartStatus,
    data_source_key_for,
    same_manufacturer_part_number,
    supplier_part_option_key,
)

logger = logging.getLogger('bingoblin')

LCSC_NOT_SEARCHABLE_MESSAGE = (
    'LCSC is not searched: LCSC offers search by manufacturer part number only through its partner API, which needs '
    'an approved key. Type the LCSC C-number instead.'
)
MOUSER_LOOKUPS_OFF_SEARCH_MESSAGE = 'Mouser lookups are switched off in Admin Center > Plugins > BinGoblin.'
HAND_TYPED_MANUFACTURER_ID = 0
MANUFACTURER_KEY_ANSWER = 'mpn_manufacturer_key'
DATA_SOURCE_KEY_ANSWER = 'mpn_data_source_key'
TYPED_MANUFACTURER_NAME_ANSWER = 'mpn_typed_manufacturer_name'
SUPPLIER_PART_KEYS_ANSWER = 'mpn_supplier_part_keys'


@dataclass(frozen=True)
class MpnSearchSuppliers:
    """The configured clients: digikey_client is None without DigiKey credentials, mouser_client None while Mouser
    lookups are switched off (a Mouser client without a key reports itself not configured when searched)."""

    digikey_client: DigiKeyApiClient | None
    mouser_client: MouserLookupClient | None


def counted(count: int, noun: str) -> str:
    """"1 product", "2 products": the noun's regular English plural."""
    return f'{count} {noun}' if count == 1 else f'{count} {noun}s'


def _trimmed(value: str | None) -> str:
    return (value or '').strip()


def _error_text(error: Exception, error_outcomes) -> str:
    return next((text for error_class, _, text in error_outcomes if isinstance(error, error_class)), str(error))


def _source_with_products(
    supplier: Supplier, typed: str, returned: tuple[DigiKeyProduct, ...], returned_every_match: bool
) -> MpnSourceSearch:
    products = tuple(each for each in returned if same_manufacturer_part_number(each.manufacturer_product_number, typed))
    cut_short = '' if returned_every_match else f' {supplier.value} returned only part of its matches.'
    if not products:
        return MpnSourceSearch(
            supplier,
            MpnSourceStatus.NO_MATCH,
            f'{supplier.value} has no product whose manufacturer part number is exactly "{typed}".{cut_short}',
            returned_every_match=returned_every_match,
        )
    return MpnSourceSearch(
        supplier,
        MpnSourceStatus.MATCHED,
        f'{supplier.value} lists {counted(len(products), "product")} with manufacturer part number "{typed}".{cut_short}',
        products,
        returned_every_match,
    )


def search_digikey(typed: str, client: DigiKeyApiClient | None) -> MpnSourceSearch:
    if client is None:
        return MpnSourceSearch(Supplier.DIGIKEY, MpnSourceStatus.NOT_CONFIGURED, CREDENTIALS_NOT_SET_MESSAGE)
    try:
        result = client.cached_keyword_search(typed).result
    except DigiKeyApiError as error:
        logger.warning('bingoblin: DigiKey MPN search failed (%s): %s', type(error).__name__, error)
        return MpnSourceSearch(
            Supplier.DIGIKEY, MpnSourceStatus.FAILED, _error_text(error, DIGIKEY_ERROR_OUTCOMES), returned_every_match=False
        )
    return _source_with_products(Supplier.DIGIKEY, typed, returned_distinct_products(result), not result.is_truncated)


def search_mouser(typed: str, client: MouserLookupClient | None) -> MpnSourceSearch:
    if client is None:
        return MpnSourceSearch(Supplier.MOUSER, MpnSourceStatus.NOT_CONFIGURED, MOUSER_LOOKUPS_OFF_SEARCH_MESSAGE)
    try:
        result = client.keyword_search(typed).result
    except MouserApiKeyNotSetError:
        return MpnSourceSearch(Supplier.MOUSER, MpnSourceStatus.NOT_CONFIGURED, MOUSER_API_KEY_NOT_SET_MESSAGE)
    except MouserApiError as error:
        logger.warning('bingoblin: Mouser MPN search failed (%s): %s', type(error).__name__, error)
        return MpnSourceSearch(
            Supplier.MOUSER, MpnSourceStatus.FAILED, _error_text(error, MOUSER_ERROR_OUTCOMES), returned_every_match=False
        )
    return _source_with_products(Supplier.MOUSER, typed, distinct_products(result.products), not result.is_truncated)


def _fail_safe(supplier: Supplier, search: Callable[[], MpnSourceSearch]) -> MpnSourceSearch:
    try:
        return search()
    except Exception:
        logger.exception('bingoblin: %s MPN search failed unexpectedly', supplier.value)
        return MpnSourceSearch(
            supplier,
            MpnSourceStatus.FAILED,
            f'The {supplier.value} search failed unexpectedly; the server log has the details.',
            returned_every_match=False,
        )


def search_every_supplier(typed: str, suppliers: MpnSearchSuppliers) -> tuple[MpnSourceSearch, ...]:
    """DigiKey and Mouser at the same time; always one entry per supplier, in DigiKey, Mouser, LCSC order."""
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix='bingoblin-mpn-search') as pool:
        digikey = pool.submit(_fail_safe, Supplier.DIGIKEY, lambda: search_digikey(typed, suppliers.digikey_client))
        mouser = pool.submit(_fail_safe, Supplier.MOUSER, lambda: search_mouser(typed, suppliers.mouser_client))
        found = (digikey.result(), mouser.result())
    return (*found, MpnSourceSearch(Supplier.LCSC, MpnSourceStatus.NOT_SEARCHABLE, LCSC_NOT_SEARCHABLE_MESSAGE))


def _resolved_company(product: DigiKeyProduct, catalog: InventreeCatalog) -> CompanyRecord | None:
    """The manufacturer matching would resolve without asking: the only one named exactly so, else (no exact name)
    the remembered pick for this supplier's manufacturer id while it is still a manufacturer."""
    name = _trimmed(product.manufacturer.name)
    exact = [each for each in catalog.manufacturers() if _trimmed(each.name) == name]
    if exact:
        return exact[0] if len(exact) == 1 else None
    remembered = catalog.remembered_manufacturer_choice(product.manufacturer.manufacturer_id)
    company = catalog.company(remembered.company_id) if remembered is not None else None
    return company if company is not None and company.is_manufacturer else None


def manufacturer_groups(
    typed: str,
    sources: tuple[MpnSourceSearch, ...],
    catalog_for_supplier: Callable[[Supplier], InventreeCatalog],
) -> tuple[MpnManufacturerGroup, ...]:
    resolved = [
        (product, _resolved_company(product, catalog_for_supplier(product.supplier)))
        for source in sources
        for product in source.products
    ]
    companies_by_name: dict[str, set[int]] = {}
    companies_by_id: dict[int, CompanyRecord] = {}
    for product, company in resolved:
        if company is not None:
            companies_by_name.setdefault(_trimmed(product.manufacturer.name), set()).add(company.company_id)
            companies_by_id[company.company_id] = company

    grouped: dict[str, tuple[str, CompanyRecord | None, list[DigiKeyProduct]]] = {}
    for product, company in resolved:
        name = _trimmed(product.manufacturer.name)
        if company is None and len(companies_by_name.get(name, ())) == 1:
            company = companies_by_id[next(iter(companies_by_name[name]))]
        key = f'company:{company.company_id}' if company is not None else f'name:{name}'
        grouped.setdefault(key, (company.name if company is not None else name, company, []))[2].append(product)

    any_catalog = catalog_for_supplier(Supplier.DIGIKEY)
    inventree_parts: dict[int, list[ManufacturerPartRecord]] = {}
    for each in any_catalog.manufacturer_parts_with_manufacturer_part_number_ignoring_case(typed):
        inventree_parts.setdefault(each.manufacturer.company_id, []).append(each)
        if f'company:{each.manufacturer.company_id}' not in grouped:
            grouped[f'company:{each.manufacturer.company_id}'] = (each.manufacturer.name, each.manufacturer, [])

    return tuple(
        MpnManufacturerGroup(
            key=key,
            manufacturer_name=name,
            company=company,
            products=tuple(products),
            inventree_parts=tuple(inventree_parts.get(company.company_id, ())) if company is not None else (),
        )
        for key, (name, company, products) in grouped.items()
    )


class _ReportBuilder:
    def __init__(self, request: IdentifyRequest, sources: tuple[MpnSourceSearch, ...], groups):
        self.request = request
        self.sources = sources
        self.groups = groups
        self.rejected: list[MatchRejectedChoice] = []

    def reject(self, answer: str, sent_value: str, message: str) -> None:
        self.rejected.append(MatchRejectedChoice(answer, sent_value, message))

    def chosen_group(self) -> tuple[MpnManufacturerGroup | None, bool]:
        key = _trimmed(self.request.mpn_manufacturer_key)
        if key:
            group = next((each for each in self.groups if each.key == key), None)
            if group is not None:
                return group, True
            self.reject(MANUFACTURER_KEY_ANSWER, key, 'That manufacturer is not among the search results; pick again.')
        no_doubt = not any(each.leaves_doubt for each in self.sources)
        if len(self.groups) == 1 and no_doubt:
            return self.groups[0], False
        return None, False

    def data_source(self, group: MpnManufacturerGroup | None) -> DigiKeyProduct | None:
        key = _trimmed(self.request.mpn_data_source_key)
        if group is None or not group.products:
            if key:
                self.reject(DATA_SOURCE_KEY_ANSWER, key, 'There is no supplier product to take the data from.')
            return None
        ordered = group.products_in_data_source_order
        if key:
            chosen = next((each for each in ordered if data_source_key_for(each) == key), None)
            if chosen is not None:
                return chosen
            self.reject(DATA_SOURCE_KEY_ANSWER, key, 'That product is not one of this manufacturer\'s; pick again.')
        return ordered[0]

    def typed_manufacturer_name(self, group: MpnManufacturerGroup | None) -> str | None:
        typed = _trimmed(self.request.mpn_typed_manufacturer_name)
        if not typed:
            return None
        if group is not None or any(each.products for each in self.sources):
            self.reject(
                TYPED_MANUFACTURER_NAME_ANSWER,
                typed,
                'A supplier knows this manufacturer part number, so its manufacturer is picked from the results.'
                if group is None
                else 'A manufacturer is already picked.',
            )
            return None
        return typed

    def supplier_part_options(self, group: MpnManufacturerGroup | None) -> tuple[MpnSupplierPartOption, ...]:
        ticked = {_trimmed(each) for each in self.request.mpn_supplier_part_keys if _trimmed(each)}
        options: dict[str, MpnSupplierPartOption] = {}
        for product in group.products_in_data_source_order if group is not None else ():
            for variation in product.variations:
                sku = _trimmed(variation.digikey_product_number)
                key = supplier_part_option_key(product.supplier, sku)
                if sku and key not in options:
                    options[key] = MpnSupplierPartOption(
                        key, product.supplier, sku, variation.package_type_name, product, key in ticked
                    )
        for unknown in sorted(ticked - options.keys()):
            self.reject(SUPPLIER_PART_KEYS_ANSWER, unknown, 'That supplier part number is not one of this manufacturer\'s.')
        return tuple(options.values())

    def report(self) -> MpnSearchReport:
        group, chosen_by_user = self.chosen_group()
        typed_name = self.typed_manufacturer_name(group)
        return MpnSearchReport(
            typed_manufacturer_part_number=self.request.label.manufacturer_part_number,
            sources=self.sources,
            groups=self.groups,
            chosen_group=group,
            group_chosen_by_user=chosen_by_user,
            data_source_product=self.data_source(group),
            typed_manufacturer_name=typed_name,
            supplier_part_options=self.supplier_part_options(group),
            rejected_choices=tuple(self.rejected),
        )


def mpn_search_report_for(
    request: IdentifyRequest,
    sources: tuple[MpnSourceSearch, ...],
    catalog_for_supplier: Callable[[Supplier], InventreeCatalog],
) -> MpnSearchReport:
    typed = request.label.manufacturer_part_number
    return _ReportBuilder(request, sources, manufacturer_groups(typed, sources, catalog_for_supplier)).report()


def hand_typed_product(manufacturer_name: str, manufacturer_part_number: str) -> DigiKeyProduct:
    """Stands in for a supplier product when no supplier knows the MPN: the manufacturer and MPN as typed, no data."""
    return DigiKeyProduct(
        manufacturer=DigiKeyManufacturer(HAND_TYPED_MANUFACTURER_ID, manufacturer_name),
        manufacturer_product_number=manufacturer_part_number,
        product_description=None,
        detailed_description=None,
        datasheet_url=None,
        product_url=None,
        product_status_id=None,
        product_status_text=None,
        is_discontinued=False,
        is_end_of_life=False,
        date_last_buy_chance=None,
        variations=(),
        other_names=(),
        parameters=(),
    )


def _sources_text(report: MpnSearchReport) -> str:
    return ' '.join(each.message for each in report.sources if each.status is not MpnSourceStatus.NOT_SEARCHABLE)


def _stopping_result(request: IdentifyRequest, report: MpnSearchReport) -> IdentifyResult:
    typed = report.typed_manufacturer_part_number
    if not report.groups:
        return IdentifyResult(
            IdentifyOutcome.MPN_SEARCH_NO_MATCH,
            f'No supplier lists manufacturer part number "{typed}" and InvenTree has no part with it. Type the '
            f'manufacturer to receive the part by hand, or retry with a supplier part number. {_sources_text(report)}',
            request.label,
            mpn_search=report,
        )
    doubt = (
        ''
        if report.every_source_answered_without_doubt
        else ' Not every supplier answered completely, so the manufacturer is not chosen for you.'
    )
    return IdentifyResult(
        IdentifyOutcome.MPN_SEARCH_CHOOSE_MANUFACTURER,
        f'{counted(len(report.groups), "manufacturer")} make a part numbered "{typed}". Pick the one on the bag.{doubt}',
        request.label,
        mpn_search=report,
    )


def _verified_lookup(product: DigiKeyProduct, report: MpnSearchReport) -> LabelLookupResult:
    typed = report.typed_manufacturer_part_number
    if report.data_source_product is None:
        explanation = (
            f'No supplier data: "{typed}" by {product.manufacturer.name} is received as typed, without a supplier '
            'product to check it against.'
        )
    else:
        sku_text = ', '.join(product.digikey_product_numbers) or 'no part number'
        explanation = (
            f'Found by manufacturer part number search: {product.supplier.value} lists {product.manufacturer.name} '
            f'{product.manufacturer_product_number} ({sku_text}); its data fills the card.'
        )
    return LabelLookupResult(
        outcome=LabelLookupOutcome.VERIFIED,
        identity_check=IdentityCheckResult(
            outcome=IdentityCheckOutcome.VERIFIED,
            looked_up_by=LookupKind.MANUFACTURER_PART_NUMBER,
            looked_up_value=typed,
            verified_identity=verified_identity_for_product(product, None),
            digikey_product=product,
            lifecycle_notices=lifecycle_notices_for_product(product) if report.data_source_product is not None else (),
            explanation=explanation,
        ),
        searched_manufacturer_part_number=typed,
    )


def look_up_manufacturer_part_number(
    request: IdentifyRequest,
    suppliers: MpnSearchSuppliers,
    catalog_for_supplier: Callable[[Supplier], InventreeCatalog],
) -> tuple[IdentifyRequest, IdentifyResult | LabelLookupResult]:
    """The request to match with (its label now names the data source's supplier, its mpn_search set, and the chosen
    group's company as its manufacturer_choice unless the user answered one) and the VERIFIED lookup; or the
    unchanged request and the IdentifyResult that stops the scan (choose manufacturer, no match)."""
    typed = request.label.manufacturer_part_number
    sources = search_every_supplier(typed, suppliers)
    report = mpn_search_report_for(request, sources, catalog_for_supplier)
    group = report.chosen_group
    if group is None and report.typed_manufacturer_name is None:
        return request, _stopping_result(request, report)

    if report.data_source_product is not None:
        product = report.data_source_product
    else:
        manufacturer_name = group.manufacturer_name if group is not None else report.typed_manufacturer_name
        product = hand_typed_product(manufacturer_name, typed)
    manufacturer_choice = request.manufacturer_choice
    if manufacturer_choice is None and group is not None and group.company is not None:
        manufacturer_choice = ManufacturerChoice(company_id=group.company.company_id)
    sourced_request = replace(
        request,
        label=replace(request.label, supplier=product.supplier),
        manufacturer_choice=manufacturer_choice,
        mpn_search=report,
    )
    return sourced_request, _verified_lookup(product, report)


class CatalogWithoutRememberedChoices:
    """The catalog for a manufacturer typed by hand: nothing is remembered for it, since it has no supplier
    manufacturer id to remember it by."""

    def __init__(self, catalog: InventreeCatalog):
        self._catalog = catalog

    def __getattr__(self, name):
        return getattr(self._catalog, name)

    def remembered_manufacturer_choice(self, digikey_manufacturer_id: int):
        return None

    def remember_manufacturer_choice(self, choice) -> None:
        return None

    def forget_manufacturer_choice(self, digikey_manufacturer_id: int) -> bool:
        return False


def plan_supplier_part_options(
    report: MpnSearchReport,
    chosen_manufacturer_part_id: int | None,
    catalog_for_supplier: Callable[[Supplier], InventreeCatalog],
) -> tuple[PlannedSupplierPartOption, ...]:
    """Per option: create it (with its supplier company when InvenTree has none), leave the one the part already has,
    or block it because that supplier part number belongs to another part or the supplier company is unclear."""
    planned = []
    resolutions = {}
    for option in report.supplier_part_options:
        catalog = catalog_for_supplier(option.supplier)
        if option.supplier not in resolutions:
            resolutions[option.supplier] = catalog.digikey_supplier()
        resolution = resolutions[option.supplier]
        if resolution.problem:
            planned.append(
                PlannedSupplierPartOption(option, PlannedSupplierPartStatus.BLOCKED, None, None, resolution.problem)
            )
            continue
        company = resolution.company
        with_sku = catalog.supplier_parts_with_skus(company.company_id, (option.sku,)) if company is not None else ()
        on_this_part = next(
            (
                each
                for each in with_sku
                if chosen_manufacturer_part_id is not None
                and each.manufacturer_part is not None
                and each.manufacturer_part.manufacturer_part_id == chosen_manufacturer_part_id
            ),
            None,
        )
        if on_this_part is not None:
            planned.append(
                PlannedSupplierPartOption(
                    option,
                    PlannedSupplierPartStatus.EXISTS,
                    company,
                    on_this_part,
                    f'The part already has {option.supplier.value} supplier part "{option.sku}".',
                )
            )
        elif with_sku:
            planned.append(
                PlannedSupplierPartOption(
                    option,
                    PlannedSupplierPartStatus.BLOCKED,
                    company,
                    with_sku[0],
                    f'{option.supplier.value} supplier part "{option.sku}" belongs to InvenTree part '
                    f'"{with_sku[0].part.full_name}", not to this part.',
                )
            )
        else:
            company_text = '' if company is not None else f' (and the {option.supplier.value} supplier company)'
            planned.append(
                PlannedSupplierPartOption(
                    option,
                    PlannedSupplierPartStatus.WILL_CREATE,
                    company,
                    None,
                    f'Ticked, {option.supplier.value} supplier part "{option.sku}"{company_text} is created.',
                )
            )
    return tuple(planned)
