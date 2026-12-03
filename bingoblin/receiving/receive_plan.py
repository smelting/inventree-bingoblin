"""The receive plan of docs/api/receive.md section 1: what POST /receive/ would create or reuse for an identified bag.

Built from an IdentifyResult whose outcome is new_part or add_stock_to_existing_part, and the current database. Reading
it never writes, except that a remembered category whose InvenTree category was deleted or became structural is
dropped (RememberedCategoryChoices.usable_category_for).

Supplier part (decision 9), first rule that applies:
0. When the user resolved a label-versus-DigiKey part number conflict, the chosen number is used: the label's (what
   was bought; its packaging named only when it is a known packaging variant) or DigiKey's listed one (with DigiKey's
   packaging), reused when a supplier part has it, otherwise created.
1. A DigiKey supplier part whose SKU is exactly the label's DigiKey part number is reused (also an old number DigiKey
   no longer knows).
2. When DigiKey confirmed the label's number as one of the product's variants, that SKU is used: reused when a
   supplier part has it, otherwise created with the variant's packaging name.
3. Otherwise (the label's number was unknown to DigiKey, or the label had none) the user names the variant with
   digikey_variant_product_number, which must be one of DigiKey's variants of this very product.
A reusable supplier part must belong to the part the stock goes to; one that belongs to another part with the same
manufacturer and MPN blocks the receive (blocked_reason) rather than silently changing the part.

Duplicate bag (decision 7): previous_receipts are the stock items this plugin received from the same bag, found by the
receipt metadata on each stock item: the same J license plate for a prepack label; for a picked one the same DigiKey
part number, lot and label quantity, and the same sales order unless one scan lacks it (separator-less scans lose it).
receipt_key names the bag ("digikey:prepack:<J>" or "digikey:picked:<DigiKey part number>|<sales order>|<lot>|
<quantity>") and is null when the label lacks part number, lot or quantity; then no duplicate can be detected.
An LCSC bag has no lot but a bag id (pdi) of its own: its key is "lcsc:bag:<pdi>" and a previous receipt is one whose
recorded bag id is the same, whatever else the labels say (one order and pick batch hold many bags, so on and pbn
alone cannot tell two bags of the same part apart). A label without pdi falls back to "lcsc:picked:<LCSC part number>|
<sales order on>|<pick batch pbn>|<quantity>", null unless the label has part number, quantity and at least one of on
and pbn; a previous receipt then has the same LCSC part number and label quantity, differs in neither on nor pbn where
both scans have it, and shares at least one of them, so two such bags of one order may be flagged as one: a warning
the user overrides, never a missed duplicate.
A Mouser bag has neither a bag id nor (usually) a lot, but its label names Mouser's sales order (11K), the line of the
customer's purchase order (14K) and the MPN (1P): its key is "mouser:line:<11K>|<14K>|<1P>", null unless the label has
all three, and a previous receipt is one whose recorded receipt_key is the same. One order line normally ships as one
bag; when Mouser splits a line into several bags, the second bag is flagged too and the user receives it anyway.

A TI 2D label (scanner/ti.py) is received as a DigiKey part without a DigiKey part number, so its supplier part is
always rule 3: the user names the DigiKey packaging variant. Its key is "ti:trace:<1P>|<1T>|<31T>": the TI part number,
the ship trace code (unique per shipping container) and the lot (empty when the label has none), null unless the label
has 1P and 1T; a previous receipt is one whose recorded receipt_key is the same. The key is PROVISIONAL until real
TI-store scans confirm it (_ti_receipt_key_for_label is its only definition).

Every message names the label's supplier (supplier_profiles.py), whose supplier company and supplier parts the match
already holds; DigiKey's wording is unchanged.

Manufacturer part number search (receiving/mpn_search.py): the bag has no supplier origin, so the plan has no supplier
part, no receipt_key and no previous_receipts (nothing names the bag). mpn_supplier_parts are the "Also add <supplier>
<sku> as a supplier part" options of the chosen manufacturer, each will_create, exists (already on this part) or
blocked; a ticked blocked option blocks the receive, and only ticked will_create options are written.

Receive idempotency: every receive may carry the client's receive_id (one per card submission, kept across retries of
it). It is stored in the stock item's receipt metadata, and stock_item_written_by_receive_id finds the stock item an
earlier attempt of the same submission wrote, so a retry after a lost answer is answered with that item instead of
writing a second one.

Part photo: when the plan creates a part and the DOWNLOAD_PART_PHOTOS setting is on, part_photo_source says where the
supplier's product photo is; photo_will_be_added is true only when that URL would pass the download rules (https, a
host on the supplier's allowlist). The receive downloads it after its transaction committed (receiving/part_photo.py).

Part parameters: when the plan creates a part, part_parameters says, per DigiKey parameter, which InvenTree template
it fills and with what value, or why it is skipped (receiving/part_parameters.py). An add_stock plan has none: an
existing part's parameters are never touched.

Existing stock: an add_stock plan carries existing_stock, the part's in-stock stock grouped by location
(receiving/existing_stock.py), when the user may view stock; a new part, or a user without stock.view, gets null.

Starter category suggestion: a new part whose supplier category has no remembered InvenTree category gets
starter_category_suggestion when exactly one existing starter-categories leaf lists that supplier category
(receiving/starter_supplier_names.py). The category resolution stays unresolved: the receive never files the part there
unless the user sends that category as their pick.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from part.models import PartCategory
from stock.models import StockItem

from ..scanner.lcsc import lcsc_bag_id_of, lcsc_pick_batch_of
from ..scanner.mouser import mouser_order_line_of
from ..scanner.scanned_label import BarcodeFormat, ScannedLabel, Supplier
from ..scanner.ti import ti_ship_trace_code_of
from ..suppliers.digikey_api.conflict_resolution import AppliedConflictResolution
from ..suppliers.digikey_api.products import DigiKeyCategory, DigiKeyProduct, DigiKeyProductVariation
from ..suppliers.product_photos import ProductPhotoSource, photo_url_is_downloadable, product_photo_source_for
from ..suppliers.supplier_profiles import profile_of
from .existing_stock import ExistingStock, existing_stock_json, existing_stock_of_part
from .identify_label import (
    IdentifyOutcome,
    IdentifyResult,
    ParameterTemplateChoice,
    verified_component_from_lookup,
)
from .identify_response_json import (
    company_json,
    identify_result_json,
    manufacturer_part_json,
    part_json,
    rejected_choice_json,
    supplier_part_json,
)
from .inventree_catalog import CompanyRecord, ManufacturerPartRecord, SupplierPartRecord
from .inventree_matching import InventreeMatch, MatchRejectedChoice, VerifiedComponent
from .mpn_search_report import MpnSearchReport, PlannedSupplierPartOption, PlannedSupplierPartStatus
from .part_parameters import (
    PartParameterPlan,
    part_parameter_plan_for,
    planned_part_parameter_json,
)
from .category_parameters import CategoryParameterPlan, category_parameter_plan_json, category_template_ids_of
from .remembered_categories import RememberedCategoryChoices, category_json
from .starter_supplier_names import StarterCategorySuggestion, starter_category_suggestion_for
from .remembered_parameter_mappings import RememberedParameterMappings

RECEIPT_METADATA_KEY = 'bingoblin'
PART_DESCRIPTION_MAXIMUM_LENGTH = 250
SUPPLIER_PART_PACKAGING_MAXIMUM_LENGTH = 50
PREPACK_LICENSE_PLATE_IDENTIFIER = 'J'
VARIANT_CHOICE_ANSWER = 'digikey_variant_product_number'
RECEIVE_ID_MAXIMUM_LENGTH = 100
RECEIVABLE_IDENTIFY_OUTCOMES = (IdentifyOutcome.NEW_PART, IdentifyOutcome.ADD_STOCK_TO_EXISTING_PART)


class ReceivePlanKind(StrEnum):
    NEW_PART = 'new_part'
    ADD_STOCK = 'add_stock'


class CategoryResolution(StrEnum):
    REMEMBERED = 'remembered'
    UNRESOLVED = 'unresolved'
    NOT_NEEDED = 'not_needed'


@dataclass(frozen=True)
class ReceivePlan:
    """existing_manufacturer_part is the part's manufacturer part for ADD_STOCK; manufacturer is None when a new
    manufacturer company is created; digikey_supplier is None when the "DigiKey" supplier company is created.
    supplier_part_sku is None only while variant_choice_needed."""

    kind: ReceivePlanKind
    component: VerifiedComponent
    product: DigiKeyProduct
    label: ScannedLabel
    manufacturer: CompanyRecord | None
    existing_manufacturer_part: ManufacturerPartRecord | None
    digikey_supplier: CompanyRecord | None
    existing_supplier_part: SupplierPartRecord | None
    supplier_part_sku: str | None
    supplier_part_packaging: str | None
    variant_choice_needed: bool
    variant_options: tuple[DigiKeyProductVariation, ...]
    digikey_category: DigiKeyCategory | None
    remembered_category: PartCategory | None
    remembered_category_entry: dict | None
    receipt_key: str | None
    previous_receipts: tuple[StockItem, ...]
    blocked_reason: str | None = None
    rejected_choices: tuple[MatchRejectedChoice, ...] = field(default_factory=tuple)
    part_photo_source: ProductPhotoSource | None = None
    part_parameters: PartParameterPlan = field(default_factory=PartParameterPlan)
    identity_conflict_resolutions: tuple[AppliedConflictResolution, ...] = ()
    starter_category_suggestion: StarterCategorySuggestion | None = None
    category_parameters: CategoryParameterPlan | None = None
    existing_stock: ExistingStock | None = None
    mpn_search: MpnSearchReport | None = None
    mpn_supplier_parts: tuple[PlannedSupplierPartOption, ...] = ()

    @property
    def is_mpn_search(self) -> bool:
        return self.mpn_search is not None

    @property
    def mpn_supplier_parts_to_create(self) -> tuple[PlannedSupplierPartOption, ...]:
        return tuple(each for each in self.mpn_supplier_parts if each.will_be_created)

    @property
    def proposed_part_name(self) -> str:
        return self.component.manufacturer_part_number

    @property
    def proposed_part_description(self) -> str:
        return (self.product.product_description or '')[:PART_DESCRIPTION_MAXIMUM_LENGTH]

    @property
    def manufacturer_name(self) -> str:
        return self.manufacturer.name if self.manufacturer else self.component.digikey_manufacturer_name

    @property
    def creates_part(self) -> bool:
        return self.kind is ReceivePlanKind.NEW_PART

    @property
    def photo_will_be_added(self) -> bool:
        return self.part_photo_source is not None and photo_url_is_downloadable(self.part_photo_source)

    @property
    def creates_supplier_part(self) -> bool:
        if self.is_mpn_search:
            return bool(self.mpn_supplier_parts_to_create)
        return self.existing_supplier_part is None

    @property
    def creates_any_company(self) -> bool:
        if self.is_mpn_search:
            return self.manufacturer is None or any(
                each.supplier_company is None for each in self.mpn_supplier_parts_to_create
            )
        return self.manufacturer is None or self.digikey_supplier is None


def _trimmed(value: str | None) -> str:
    return (value or '').strip()


def prepack_license_plate_of(label: ScannedLabel) -> str | None:
    return next(
        (
            _trimmed(each.value)
            for each in label.data_identifier_fields
            if each.identifier == PREPACK_LICENSE_PLATE_IDENTIFIER and _trimmed(each.value)
        ),
        None,
    )


def _lcsc_receipt_key_for_label(label: ScannedLabel) -> str | None:
    bag_id = _trimmed(lcsc_bag_id_of(label))
    if bag_id:
        return f'lcsc:bag:{bag_id}'
    sales_order, pick_batch = _trimmed(label.supplier_sales_order), _trimmed(lcsc_pick_batch_of(label))
    if not (_trimmed(label.supplier_sku) and label.quantity and (sales_order or pick_batch)):
        return None
    return 'lcsc:picked:' + '|'.join((_trimmed(label.supplier_sku), sales_order, pick_batch, str(label.quantity)))


def _mouser_receipt_key_for_label(label: ScannedLabel) -> str | None:
    parts = (
        _trimmed(label.supplier_sales_order),
        _trimmed(mouser_order_line_of(label)),
        _trimmed(label.manufacturer_part_number),
    )
    return 'mouser:line:' + '|'.join(parts) if all(parts) else None


def _ti_receipt_key_for_label(label: ScannedLabel) -> str | None:
    """PROVISIONAL until real TI-store scans confirm which fields tell two containers apart: the only place the TI
    receipt key is built."""
    trace_code, ti_part_number = _trimmed(ti_ship_trace_code_of(label)), _trimmed(label.manufacturer_part_number)
    if not (trace_code and ti_part_number):
        return None
    return 'ti:trace:' + '|'.join((ti_part_number, trace_code, _trimmed(label.lot_code)))


def receipt_key_for_label(label: ScannedLabel) -> str | None:
    if label.barcode_format is BarcodeFormat.MPN_SEARCH:
        return None
    if label.barcode_format is BarcodeFormat.TI_2D_LABEL:
        return _ti_receipt_key_for_label(label)
    if label.supplier is Supplier.LCSC:
        return _lcsc_receipt_key_for_label(label)
    if label.supplier is Supplier.MOUSER:
        return _mouser_receipt_key_for_label(label)
    license_plate = prepack_license_plate_of(label)
    if license_plate:
        return f'digikey:prepack:{license_plate}'
    if not (_trimmed(label.supplier_sku) and _trimmed(label.lot_code) and label.quantity):
        return None
    return 'digikey:picked:' + '|'.join(
        (_trimmed(label.supplier_sku), _trimmed(label.supplier_sales_order), _trimmed(label.lot_code), str(label.quantity))
    )


def _receipt_metadata_lookup(field_name: str) -> str:
    return f'metadata__{RECEIPT_METADATA_KEY}__{field_name}'


def _recorded_receipt_field(stock_item: StockItem, field_name: str) -> str:
    return _trimmed(str(((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get(field_name) or ''))


def _previous_lcsc_receipts_for(label: ScannedLabel) -> tuple[StockItem, ...]:
    if _lcsc_receipt_key_for_label(label) is None:
        return ()
    bag_id = _trimmed(lcsc_bag_id_of(label))
    if bag_id:
        return tuple(
            StockItem.objects.filter(**{_receipt_metadata_lookup('lcsc_bag_id'): bag_id})
            .select_related('location')
            .order_by('pk')
        )
    rows = StockItem.objects.filter(
        **{
            _receipt_metadata_lookup('lcsc_product_number'): _trimmed(label.supplier_sku),
            _receipt_metadata_lookup('label_quantity'): label.quantity,
        }
    )
    scanned = {'sales_order': _trimmed(label.supplier_sales_order), 'pick_batch': _trimmed(lcsc_pick_batch_of(label))}

    def same_bag(stock_item: StockItem) -> bool:
        compared = [
            (value, _recorded_receipt_field(stock_item, field_name))
            for field_name, value in scanned.items()
            if value and _recorded_receipt_field(stock_item, field_name)
        ]
        return bool(compared) and all(value == recorded for value, recorded in compared)

    return tuple(each for each in rows.select_related('location').order_by('pk') if same_bag(each))


def previous_receipts_for(label: ScannedLabel) -> tuple[StockItem, ...]:
    """LCSC, Mouser and TI: see the module docstring. Prepack: the same J license plate. Picked: the same DigiKey part number, lot and label quantity, and the same
    sales order unless one of the two scans lacks it (a scan whose separators were lost has no sales order). A
    manufacturer part number search names no bag, so it has none."""
    if label.barcode_format is BarcodeFormat.MPN_SEARCH:
        return ()
    if label.supplier is Supplier.LCSC:
        return _previous_lcsc_receipts_for(label)
    if label.barcode_format is BarcodeFormat.TI_2D_LABEL or label.supplier is Supplier.MOUSER:
        receipt_key = receipt_key_for_label(label)
        if receipt_key is None:
            return ()
        return tuple(
            StockItem.objects.filter(**{_receipt_metadata_lookup('receipt_key'): receipt_key})
            .select_related('location')
            .order_by('pk')
        )
    license_plate = prepack_license_plate_of(label)
    if license_plate:
        rows = StockItem.objects.filter(**{_receipt_metadata_lookup('prepack_license_plate'): license_plate})
    elif receipt_key_for_label(label) is None:
        return ()
    else:
        rows = StockItem.objects.filter(
            **{
                _receipt_metadata_lookup('digikey_product_number'): _trimmed(label.supplier_sku),
                _receipt_metadata_lookup('lot_code'): _trimmed(label.lot_code),
                _receipt_metadata_lookup('label_quantity'): label.quantity,
            }
        )
    sales_order = _trimmed(label.supplier_sales_order)

    def sales_orders_agree(stock_item: StockItem) -> bool:
        recorded = _trimmed(((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('sales_order'))
        return license_plate is not None or not sales_order or not recorded or recorded == sales_order

    return tuple(each for each in rows.select_related('location').order_by('pk') if sales_orders_agree(each))


def stock_item_written_by_receive_id(receive_id: str | None, username: str) -> StockItem | None:
    """The stock item this user's earlier attempt of the same receive submission wrote, or None (also for no id)."""
    receive_id = _trimmed(receive_id)
    if not receive_id:
        return None
    return (
        StockItem.objects.filter(
            **{
                _receipt_metadata_lookup('receive_id'): receive_id,
                _receipt_metadata_lookup('received_by_username'): username,
            }
        )
        .select_related('location', 'part')
        .order_by('pk')
        .first()
    )


@dataclass(frozen=True)
class _SupplierPartDecision:
    existing: SupplierPartRecord | None = None
    sku: str | None = None
    packaging: str | None = None
    variant_choice_needed: bool = False
    blocked_reason: str | None = None
    rejected_choices: tuple[MatchRejectedChoice, ...] = ()


def _supplier_part_for_sku(
    sku: str,
    match: InventreeMatch,
    packaging: str | None,
    rejected: tuple[MatchRejectedChoice, ...] = (),
    supplier_name: str = 'DigiKey',
) -> _SupplierPartDecision:
    with_sku = [each for each in match.digikey_supplier_parts if _trimmed(each.sku) == sku]
    chosen = match.chosen_part
    reusable = next(
        (
            each
            for each in with_sku
            if chosen is not None
            and each.manufacturer_part is not None
            and each.manufacturer_part.manufacturer_part_id == chosen.manufacturer_part_id
        ),
        None,
    )
    if reusable is not None:
        return _SupplierPartDecision(existing=reusable, sku=sku, packaging=packaging, rejected_choices=rejected)
    if with_sku:
        other = with_sku[0]
        return _SupplierPartDecision(
            sku=sku,
            packaging=packaging,
            rejected_choices=rejected,
            blocked_reason=(
                f'{supplier_name} supplier part "{other.sku}" belongs to InvenTree part "{other.part.full_name}", not to the '
                'part this bag would be received into. Pick that part, or correct the supplier part, then scan again.'
            ),
        )
    return _SupplierPartDecision(sku=sku, packaging=packaging, rejected_choices=rejected)


def _supplier_part_decision(
    result: IdentifyResult, product: DigiKeyProduct, variant_answer: str | None
) -> _SupplierPartDecision:
    label_sku = _trimmed(result.label.supplier_sku)
    supplier_name = result.label.supplier.value
    match = result.match
    verified_identity = result.lookup.identity_check.verified_identity
    matched_variation = verified_identity.matched_variation if verified_identity else None
    answer = _trimmed(variant_answer)
    sku_resolution = result.lookup.digikey_part_number_resolution

    decided_sku = None
    if sku_resolution is not None:
        decided_sku = sku_resolution.chosen_value
    elif label_sku and any(_trimmed(each.sku) == label_sku for each in match.digikey_supplier_parts):
        decided_sku = label_sku
    elif matched_variation is not None:
        decided_sku = _trimmed(matched_variation.digikey_product_number)
    if decided_sku is not None:
        rejected = ()
        if answer and answer != decided_sku:
            rejected = (
                MatchRejectedChoice(
                    VARIANT_CHOICE_ANSWER,
                    answer,
                    f'The label\'s {supplier_name} part number "{decided_sku}" already names the variant.'
                    if sku_resolution is None
                    else f'You already chose {supplier_name} part number "{decided_sku}" for the difference with '
                    f'{supplier_name}.',
                ),
            )
        packaging = matched_variation.package_type_name if matched_variation is not None else None
        packaging_variant = sku_resolution.conflict.packaging_variant if sku_resolution is not None else None
        if packaging is None and packaging_variant is not None and decided_sku == sku_resolution.conflict.label_value:
            packaging = packaging_variant.label_packaging.package_type_name
        return _supplier_part_for_sku(decided_sku, match, packaging, rejected, supplier_name)

    chosen_variation = next(
        (each for each in product.variations if answer and _trimmed(each.digikey_product_number) == answer), None
    )
    if chosen_variation is None:
        rejected = ()
        if answer:
            rejected = (
                MatchRejectedChoice(
                    VARIANT_CHOICE_ANSWER,
                    answer,
                    f'"{answer}" is not one of {supplier_name}\'s part numbers for {product.manufacturer_product_number}; '
                    'pick again.',
                ),
            )
        return _SupplierPartDecision(variant_choice_needed=True, rejected_choices=rejected)
    return _supplier_part_for_sku(answer, match, chosen_variation.package_type_name, (), supplier_name)


def _remembered_category(
    remembered_categories: RememberedCategoryChoices, digikey_category: DigiKeyCategory | None
) -> tuple[PartCategory | None, dict | None]:
    if digikey_category is None:
        return None, None
    category = remembered_categories.usable_category_for(digikey_category.category_id)
    if category is None:
        return None, None
    entry = next(
        (
            each
            for each in remembered_categories.listing()
            if each['digikey_category_id'] == digikey_category.category_id
        ),
        None,
    )
    return category, entry


def receive_plan_for(
    result: IdentifyResult,
    remembered_categories: RememberedCategoryChoices,
    variant_answer: str | None,
    *,
    download_part_photos: bool,
    remembered_parameter_mappings: RememberedParameterMappings,
    parameter_template_choices: tuple[ParameterTemplateChoice, ...] = (),
    may_write_part_parameters: bool,
    may_view_stock: bool = False,
    picked_part_category: PartCategory | None = None,
    mpn_supplier_parts: tuple[PlannedSupplierPartOption, ...] = (),
) -> ReceivePlan | None:
    """picked_part_category is the category picked on the card (else the remembered one) whose templates the part
    parameters are matched against first; without either they are provisional. None unless the identify outcome is new_part or add_stock_to_existing_part; download_part_photos is the
    plugin's DOWNLOAD_PART_PHOTOS setting; may_write_part_parameters is whether the user has part.change;
    may_view_stock is whether the user has stock.view, which an add_stock plan needs to carry existing_stock."""
    if result.outcome not in RECEIVABLE_IDENTIFY_OUTCOMES or result.match is None or result.lookup is None:
        return None
    product = result.lookup.verified_product
    match = result.match
    kind = ReceivePlanKind.NEW_PART if result.outcome is IdentifyOutcome.NEW_PART else ReceivePlanKind.ADD_STOCK
    mpn_search = result.mpn_search
    supplier_part = (
        _mpn_supplier_part_decision(mpn_supplier_parts, variant_answer)
        if mpn_search is not None
        else _supplier_part_decision(result, product, variant_answer)
    )
    digikey_category = product.deepest_category
    if kind is ReceivePlanKind.NEW_PART:
        remembered_category, remembered_entry = _remembered_category(remembered_categories, digikey_category)
    else:
        remembered_category, remembered_entry = None, None
    starter_category_suggestion = (
        starter_category_suggestion_for(profile_of(result.label.supplier).starter_supplier_key, digikey_category.name)
        if kind is ReceivePlanKind.NEW_PART and remembered_category is None and digikey_category is not None
        else None
    )
    receipt_key = receipt_key_for_label(result.label)
    part_parameters = (
        part_parameter_plan_for(
            product.parameters,
            parameter_template_choices,
            remembered_parameter_mappings,
            may_write_part_parameters=may_write_part_parameters,
            supplier_category_name=digikey_category.name if digikey_category is not None else None,
            category_template_ids=category_template_ids_of(picked_part_category or remembered_category),
        )
        if kind is ReceivePlanKind.NEW_PART
        else PartParameterPlan()
    )
    return ReceivePlan(
        kind=kind,
        component=verified_component_from_lookup(result.lookup, result.label),
        product=product,
        label=result.label,
        manufacturer=match.manufacturer,
        existing_manufacturer_part=match.chosen_part if kind is ReceivePlanKind.ADD_STOCK else None,
        digikey_supplier=match.digikey_supplier,
        existing_supplier_part=supplier_part.existing,
        supplier_part_sku=supplier_part.sku,
        supplier_part_packaging=(supplier_part.packaging or '')[:SUPPLIER_PART_PACKAGING_MAXIMUM_LENGTH] or None,
        variant_choice_needed=supplier_part.variant_choice_needed,
        variant_options=product.variations,
        digikey_category=digikey_category,
        remembered_category=remembered_category,
        remembered_category_entry=remembered_entry,
        receipt_key=receipt_key,
        previous_receipts=previous_receipts_for(result.label),
        blocked_reason=supplier_part.blocked_reason,
        rejected_choices=supplier_part.rejected_choices + part_parameters.rejected_choices,
        part_parameters=part_parameters,
        identity_conflict_resolutions=result.lookup.applied_conflict_resolutions,
        starter_category_suggestion=starter_category_suggestion,
        existing_stock=existing_stock_of_part(match.chosen_part.part.part_id)
        if kind is ReceivePlanKind.ADD_STOCK and may_view_stock and match.chosen_part is not None
        else None,
        part_photo_source=product_photo_source_for(result.label.supplier, product.photo_url)
        if kind is ReceivePlanKind.NEW_PART and download_part_photos
        else None,
        mpn_search=mpn_search,
        mpn_supplier_parts=mpn_supplier_parts if mpn_search is not None else (),
    )


def _mpn_supplier_part_decision(
    mpn_supplier_parts: tuple[PlannedSupplierPartOption, ...], variant_answer: str | None
) -> _SupplierPartDecision:
    """No supplier part of its own; a ticked option that cannot be added blocks the receive."""
    rejected = ()
    if _trimmed(variant_answer):
        rejected = (
            MatchRejectedChoice(
                VARIANT_CHOICE_ANSWER,
                _trimmed(variant_answer),
                'A manufacturer part number search adds no supplier part unless you tick one.',
            ),
        )
    blocked = next(
        (
            each
            for each in mpn_supplier_parts
            if each.option.ticked and each.status is PlannedSupplierPartStatus.BLOCKED
        ),
        None,
    )
    return _SupplierPartDecision(rejected_choices=rejected, blocked_reason=blocked.message if blocked else None)


def stock_item_json(stock_item: StockItem) -> dict:
    location = stock_item.location
    try:
        web_url = stock_item.get_absolute_url()
    except Exception:
        web_url = None
    quantity = stock_item.quantity
    return {
        'stock_item_id': stock_item.pk,
        'quantity': int(quantity) if quantity == int(quantity) else float(quantity),
        'location': {'location_id': location.pk, 'pathstring': location.pathstring} if location else None,
        'batch': stock_item.batch,
        'part_id': stock_item.part_id,
        'web_url': web_url,
    }


def previous_receipt_json(stock_item: StockItem) -> dict:
    recorded = (stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}
    return {
        'stock_item': stock_item_json(stock_item),
        'received_at': recorded.get('received_at'),
        'received_by_username': recorded.get('received_by_username'),
    }


def _category_section_json(plan: ReceivePlan) -> dict:
    digikey_category = (
        {'digikey_category_id': plan.digikey_category.category_id, 'name': plan.digikey_category.name}
        if plan.digikey_category
        else None
    )
    if plan.kind is ReceivePlanKind.ADD_STOCK:
        resolution = CategoryResolution.NOT_NEEDED
    elif plan.remembered_category is not None:
        resolution = CategoryResolution.REMEMBERED
    else:
        resolution = CategoryResolution.UNRESOLVED
    return {
        'needed': plan.kind is ReceivePlanKind.NEW_PART,
        'resolution': resolution.value,
        'category': category_json(plan.remembered_category) if plan.remembered_category else None,
        'remembered_choice': plan.remembered_category_entry,
        'digikey_category': digikey_category,
        'starter_suggestion': {
            'category': category_json(suggestion.category),
            'starter_leaf_path': suggestion.starter_leaf_path,
        }
        if (suggestion := plan.starter_category_suggestion) is not None
        else None,
    }


def receive_plan_json(plan: ReceivePlan | None) -> dict | None:
    if plan is None:
        return None
    existing_manufacturer_part = plan.existing_manufacturer_part
    existing_supplier_part = plan.existing_supplier_part
    return {
        'kind': plan.kind.value,
        'part': part_json(existing_manufacturer_part.part) if existing_manufacturer_part else None,
        'proposed_part': {'name': plan.proposed_part_name, 'description': plan.proposed_part_description}
        if plan.creates_part
        else None,
        'manufacturer': {
            'company': company_json(plan.manufacturer),
            'will_create': plan.manufacturer is None,
            'name': plan.manufacturer_name,
        },
        'manufacturer_part': {
            'existing': manufacturer_part_json(existing_manufacturer_part),
            'will_create': existing_manufacturer_part is None,
            'manufacturer_part_number': plan.component.manufacturer_part_number,
        },
        'supplier_part': {
            'existing': supplier_part_json(existing_supplier_part) if existing_supplier_part else None,
            'will_create': existing_supplier_part is None and not plan.is_mpn_search,
            'sku': existing_supplier_part.sku if existing_supplier_part else plan.supplier_part_sku,
            'packaging': plan.supplier_part_packaging,
        },
        'digikey_supplier': {
            'company': company_json(plan.digikey_supplier),
            'will_create': plan.digikey_supplier is None and not plan.is_mpn_search,
            'name': plan.digikey_supplier.name if plan.digikey_supplier else profile_of(plan.label.supplier).company_name,
        },
        'variant_choice_needed': plan.variant_choice_needed,
        'variant_options': [
            {'digikey_product_number': each.digikey_product_number, 'package_type_name': each.package_type_name}
            for each in plan.variant_options
        ],
        'category': _category_section_json(plan),
        'quantity_from_label': plan.label.quantity,
        'batch': plan.label.lot_code,
        'receipt_key': plan.receipt_key,
        'previous_receipts': [previous_receipt_json(each) for each in plan.previous_receipts],
        'blocked_reason': plan.blocked_reason,
        'photo_will_be_added': plan.photo_will_be_added,
        'parameters': [planned_part_parameter_json(each) for each in plan.part_parameters.entries],
        'parameters_provisional': plan.part_parameters.provisional,
        'category_parameters': category_parameter_plan_json(plan.category_parameters),
        'existing_stock': existing_stock_json(plan.existing_stock),
        'mpn_search': _mpn_search_plan_json(plan),
    }


def _mpn_search_plan_json(plan: ReceivePlan) -> dict | None:
    report = plan.mpn_search
    if report is None:
        return None
    source = report.data_source_product
    return {
        'data_source': {
            'supplier': source.supplier.value,
            'skus': [each.digikey_product_number for each in source.variations],
        }
        if source is not None
        else None,
        'identified_by_hand': report.identified_by_hand,
        'supplier_part_options': [
            {
                'key': each.option.key,
                'supplier': each.option.supplier.value,
                'sku': each.option.sku,
                'packaging': each.option.packaging,
                'ticked': each.option.ticked,
                'status': each.status.value,
                'will_be_created': each.will_be_created,
                'supplier_company': company_json(each.supplier_company),
                'existing': supplier_part_json(each.existing) if each.existing else None,
                'message': each.message,
            }
            for each in plan.mpn_supplier_parts
        ],
    }


def identify_response_json_with_receive_plan(result: IdentifyResult, plan: ReceivePlan | None) -> dict:
    """The milestone 2 identify response plus receive_plan; the plan's rejected answers join rejected_choices."""
    response = identify_result_json(result)
    response['receive_plan'] = receive_plan_json(plan)
    if plan is not None:
        response['rejected_choices'].extend(rejected_choice_json(each) for each in plan.rejected_choices)
    return response
