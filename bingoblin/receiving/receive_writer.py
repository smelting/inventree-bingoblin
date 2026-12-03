"""Write one received bag to InvenTree from a checked ReceivePlan (decisions 1, 5, 6, 8, 9 and 10 of milestone 3).

The caller holds the transaction and the lock; any exception here must roll everything back. Created, as the plan
says: the "DigiKey" supplier company (and the DIGIKEY_SUPPLIER_COMPANY setting pointing at it), the manufacturer
company (remembered for DigiKey's manufacturer id), the Part (name = MPN exactly, description = DigiKey's, purchaseable,
component, in the picked category, with DigiKey's datasheet as a link attachment), its ManufacturerPart, the DigiKey
SupplierPart; always a new StockItem. Records are validated with full_clean before they are saved.

The stock item carries quantity, location, supplier part, packaging (the supplier part's) and batch = the label's lot;
date code, country of origin, sales order, invoice, prepack license plate and the raw scan go to its metadata under
RECEIPT_METADATA_KEY, where previous_receipts_for finds the same bag again. The client's receive_id and the ids of the
records this receive created go there too, so a retried submission is answered with what it wrote
(stock_item_written_by_receive_id, created_record_ids_of). Its creation tracking entry (InvenTree's
audit log) names the user as actor and the plugin and the user in its note. The label quantity counts pieces, so the
stock quantity is the received quantity as is, whatever the supplier part's pack quantity.

Part parameters, only on a part this receive creates: first the category's parameter templates are copied onto it, as
InvenTree's own part form does (only while the PART_CATEGORY_PARAMETERS setting is on; Part.copy_category_parameters
takes the templates of the category and of its parents, each once). Then the plan's DigiKey values are written
(receiving/part_parameters.py), updating such a copied parameter rather than adding a second one. A copied parameter
that is still empty (no category default, no DigiKey value) is then deleted, unless the plugin's
KEEP_EMPTY_CATEGORY_PARAMETERS setting is on. Before that, the plan's category parameters
(receiving/category_parameters.py) are written: category defaults, values from DigiKey for a non-DigiKey bag and the
user's typed values; InvenTree refusing any of them refuses the whole receive (CategoryParameterRefused), and their
source per template goes to the receipt metadata as category_parameters. Values from DigiKey are named in the stock
item's tracking note. A template left empty on purpose is treated as any empty one. What was filled, skipped and left out empty goes to the receipt metadata
too, so a replayed receive can answer with it. The user's template picks are
remembered only here, so only a receive that commits remembers them.

An LCSC bag is written the same way with everything named after LCSC instead (supplier_profiles.py): the "LCSC"
supplier company and its LCSC_SUPPLIER_COMPANY setting, the LCSC supplier part, and receipt metadata with
lcsc_product_number in place of digikey_product_number, plus the label's pick batch (pbn) next to its sales order (on),
and its bag id (pdi) as lcsc_bag_id, by which the same bag is found again. A Mouser bag records mouser_product_number
(the Mouser part number of its supplier part) and order_line (the label's 14K, the line of the customer's purchase
order); its receipt_key finds the same bag again. A TI label (scanner/ti.py) is written as a DigiKey bag whose
digikey_product_number is the DigiKey packaging variant the user picked, plus ti_ship_trace_code (its 1T); its
receipt_key finds the same container again, and the tracking note says it was a TI label.

A manufacturer part number search (receiving/mpn_search.py) has no supplier origin: the stock item gets no supplier
part, only the options the user ticked become supplier parts of the part (each with its supplier company, created and
pointed at by its setting when InvenTree has none), and the receipt metadata carries mpn_search: the typed MPN, the
data source, every source's status, the supplier parts added and the manufacturer part, by which a replayed receive
finds it again. The tracking note says the part was identified by MPN search and from which source.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction

from common.models import Attachment
from common.settings import get_global_setting
from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part, PartCategory
from stock.models import StockItem, StockLocation

from .. import PLUGIN_VERSION
from ..pricing.supplier_part_prices import store_prices_from_product
from ..scanner.lcsc import lcsc_bag_id_of, lcsc_pick_batch_of
from ..scanner.mouser import mouser_order_line_of
from ..scanner.scanned_label import BarcodeFormat, Supplier
from ..scanner.ti import ti_ship_trace_code_of
from ..suppliers.supplier_profiles import profile_of
from ..suppliers.digikey_api.conflict_resolution import conflict_resolutions_note_text, recorded_conflict_resolution_json
from .django_catalog import DjangoInventreeCatalog
from .inventree_matching import remember_choice_for_created_manufacturer
from .mpn_search_report import PlannedSupplierPartOption
from .receive_plan import (
    PART_DESCRIPTION_MAXIMUM_LENGTH,
    RECEIPT_METADATA_KEY,
    SUPPLIER_PART_PACKAGING_MAXIMUM_LENGTH,
    ReceivePlan,
    prepack_license_plate_of,
)
from .category_parameters import (
    digikey_fallback_note_text,
    recorded_category_parameters_json,
    write_category_parameters,
)
from .part_parameters import (
    PartParametersWritten,
    empty_parameter_ids_of,
    left_out_empty_category_parameters,
    remember_parameter_picks,
    write_part_parameters,
)
from .remembered_categories import RememberedCategoryChoices
from .remembered_parameter_mappings import RememberedParameterMappings

TRACKING_NOTE_MAXIMUM_LENGTH = 512
DATASHEET_ATTACHMENT_COMMENT_TEMPLATE = 'Datasheet (link from {supplier_name}, added by BinGoblin)'


@dataclass
class ReceivedRecords:
    """Each created_* is the record this receive created, None when an existing one was reused. part_photo_attached
    is set after commit, when the supplier's photo became the created part's image (receiving/part_photo.py)."""

    stock_item: StockItem
    part: Part
    manufacturer_part: ManufacturerPart | None
    supplier_part: SupplierPart | None
    created_manufacturer: Company | None = None
    created_part: Part | None = None
    created_manufacturer_part: ManufacturerPart | None = None
    created_supplier_part: SupplierPart | None = None
    created_digikey_supplier: Company | None = None
    datasheet_attachment: Attachment | None = None
    notices: list[str] = field(default_factory=list)
    part_photo_attached: bool = False
    parameters_filled: list[dict] = field(default_factory=list)
    parameters_skipped: list[dict] = field(default_factory=list)
    parameters_left_out_empty: list[dict] = field(default_factory=list)
    identity_conflict_resolutions: list[dict] = field(default_factory=list)
    category_parameters: list[dict] = field(default_factory=list)
    created_supplier_parts: list[SupplierPart] = field(default_factory=list)
    created_supplier_companies: list[Company] = field(default_factory=list)
    supplier_prices: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class RecordedPartParameters:
    filled: list[dict]
    skipped: list[dict]
    left_out_empty: list[dict]


def absolute_url_or_none(url: str | None) -> str | None:
    """DigiKey sometimes sends protocol-relative links ("//www.example.com/x.pdf")."""
    url = (url or '').strip()
    if url.startswith('//'):
        url = 'https:' + url
    return url or None


def _validated_and_saved(instance, **save_arguments):
    instance.full_clean()
    instance.save(**save_arguments)
    return instance


def mpn_search_note_text(plan: ReceivePlan) -> str | None:
    report = plan.mpn_search
    if report is None:
        return None
    source = report.data_source_product
    if source is None:
        origin = 'manufacturer typed by hand, no supplier data'
    else:
        skus = ' / '.join(each.digikey_product_number for each in source.variations if each.digikey_product_number)
        origin = f'data from {source.supplier.value}' + (f' {skus}' if skus else '')
    return f'identified by manufacturer part number search for "{report.typed_manufacturer_part_number}" ({origin})'


def stock_tracking_note(plan: ReceivePlan, username: str) -> str:
    label = plan.label
    if plan.is_mpn_search:
        details = [
            mpn_search_note_text(plan),
            *(
                f'added {each.option.supplier.value} supplier part {each.option.sku}'
                for each in plan.mpn_supplier_parts_to_create
            ),
            digikey_fallback_note_text(plan.category_parameters),
        ]
        note = f'Received by the BinGoblin plugin (bingoblin) for {username}: ' + ', '.join(each for each in details if each)
        return note[:TRACKING_NOTE_MAXIMUM_LENGTH]
    is_ti_label = label.barcode_format is BarcodeFormat.TI_2D_LABEL
    supplier_sku = plan.supplier_part_sku if label.supplier is Supplier.MOUSER or is_ti_label else label.supplier_sku
    details = [
        f'{label.supplier.value} {supplier_sku}' if supplier_sku else None,
        f'TI label, ship trace code {ti_ship_trace_code_of(label)}' if is_ti_label else None,
        f'lot {label.lot_code}' if label.lot_code else None,
        f'date code {label.date_code}' if label.date_code else None,
        f'country of origin {label.country_of_origin}' if label.country_of_origin else None,
        f'sales order {label.supplier_sales_order}' if label.supplier_sales_order else None,
        f'order line {mouser_order_line_of(label)}' if mouser_order_line_of(label) else None,
        f'invoice {label.supplier_invoice}' if label.supplier_invoice else None,
        f'pick batch {lcsc_pick_batch_of(label)}' if lcsc_pick_batch_of(label) else None,
        f'bag id {lcsc_bag_id_of(label)}' if lcsc_bag_id_of(label) else None,
        digikey_fallback_note_text(plan.category_parameters),
    ]
    note = f'Received by the BinGoblin plugin (bingoblin) for {username}: ' + ', '.join(
        each for each in (*details, conflict_resolutions_note_text(plan.identity_conflict_resolutions)) if each
    )
    return note[:TRACKING_NOTE_MAXIMUM_LENGTH]


CREATED_RECORD_NAMES = ('manufacturer', 'part', 'manufacturer_part', 'supplier_part', 'digikey_supplier')


def created_record_ids_of(stock_item: StockItem) -> dict[str, int | None]:
    """The ids of the records the receive that wrote stock_item created, by CREATED_RECORD_NAMES; None when reused."""
    recorded = ((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('created_record_ids') or {}
    recorded_ids = {name: recorded.get(name) for name in CREATED_RECORD_NAMES}
    return {
        name: record_id if isinstance(record_id, int) and not isinstance(record_id, bool) else None
        for name, record_id in recorded_ids.items()
    }


def recorded_part_parameters_of(stock_item: StockItem) -> RecordedPartParameters:
    """The parameter rows the receive that wrote stock_item recorded; empty lists when none (or an older receipt)."""
    recorded = ((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('part_parameters') or {}

    def recorded_rows(key: str) -> list[dict]:
        rows = recorded.get(key)
        return rows if isinstance(rows, list) else []

    return RecordedPartParameters(
        filled=recorded_rows('filled'), skipped=recorded_rows('skipped'), left_out_empty=recorded_rows('left_out_empty')
    )


def recorded_identity_conflict_resolutions_of(stock_item: StockItem) -> list[dict]:
    """The label-versus-DigiKey overrides the receive that wrote stock_item recorded; empty when there were none."""
    recorded = ((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('identity_conflict_resolutions')
    return [each for each in recorded if isinstance(each, dict)] if isinstance(recorded, list) else []


def recorded_category_parameters_of(stock_item: StockItem) -> list[dict]:
    """How the receive that wrote stock_item filled each template of the new part's category (source and value); empty
    when it recorded none (add_stock, a user without part.change, a receipt older than 0.13.0)."""
    recorded = ((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('category_parameters')
    return [each for each in recorded if isinstance(each, dict)] if isinstance(recorded, list) else []


def recorded_mpn_search_of(stock_item: StockItem) -> dict | None:
    """The mpn_search block of the receive that wrote stock_item; None for a scanned or typed supplier label."""
    recorded = ((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('mpn_search')
    return recorded if isinstance(recorded, dict) else None


def _mpn_search_metadata(plan: ReceivePlan, manufacturer_part: ManufacturerPart | None, records_created: dict) -> dict:
    report = plan.mpn_search
    source = report.data_source_product

    def ids_of(key: str) -> list[int]:
        return [each.pk for each in records_created.get(key) or ()]

    return {
        'typed_manufacturer_part_number': report.typed_manufacturer_part_number,
        'data_source': {
            'supplier': source.supplier.value,
            'skus': [each.digikey_product_number for each in source.variations],
        }
        if source is not None
        else None,
        'typed_manufacturer_name': report.typed_manufacturer_name,
        'sources': [{'supplier': each.supplier.value, 'status': each.status.value} for each in report.sources],
        'supplier_parts_added': [
            {'supplier': each.option.supplier.value, 'sku': each.option.sku} for each in plan.mpn_supplier_parts_to_create
        ],
        'created_supplier_part_ids': ids_of('mpn_supplier_parts'),
        'created_supplier_company_ids': ids_of('mpn_supplier_companies'),
        'manufacturer_part_id': manufacturer_part.pk if manufacturer_part is not None else None,
    }


def receipt_metadata(
    plan: ReceivePlan,
    username: str,
    received_at_iso8601: str,
    receive_id: str | None,
    records_created: dict,
    parameters_written: PartParametersWritten | None = None,
    manufacturer_part: ManufacturerPart | None = None,
) -> dict:
    label = plan.label
    license_plate = prepack_license_plate_of(label)
    profile = profile_of(label.supplier)
    if plan.is_mpn_search:
        supplier_specific = {
            'supplier': plan.mpn_search.data_source_supplier.value if plan.mpn_search.data_source_supplier else None,
            'mpn_search': _mpn_search_metadata(plan, manufacturer_part, records_created),
        }
    elif label.supplier is Supplier.LCSC:
        supplier_specific = {
            'lcsc_product_number': (label.supplier_sku or '').strip() or None,
            'pick_batch': lcsc_pick_batch_of(label),
            'lcsc_bag_id': lcsc_bag_id_of(label),
        }
    elif label.supplier is Supplier.MOUSER:
        supplier_specific = {
            'mouser_product_number': plan.supplier_part_sku,
            'order_line': mouser_order_line_of(label),
        }
    elif label.barcode_format is BarcodeFormat.TI_2D_LABEL:
        supplier_specific = {
            'digikey_product_number': plan.supplier_part_sku,
            'ti_ship_trace_code': ti_ship_trace_code_of(label),
        }
    else:
        supplier_specific = {'digikey_product_number': (label.supplier_sku or '').strip() or None}
    return {
        'part_parameters': {
            'filled': parameters_written.filled,
            'skipped': parameters_written.skipped,
            'left_out_empty': parameters_written.left_out_empty,
        }
        if parameters_written is not None
        else None,
        'category_parameters': recorded_category_parameters_json(plan.category_parameters)
        if parameters_written is not None
        else None,
        'receive_id': receive_id,
        'created_record_ids': {
            name: records_created[name].pk if records_created.get(name) is not None else None
            for name in CREATED_RECORD_NAMES
        },
        'receipt_key': plan.receipt_key,
        'received_at': received_at_iso8601,
        'received_by_username': username,
        'plugin_version': PLUGIN_VERSION,
        'supplier': profile.name,
        **supplier_specific,
        'manufacturer_part_number': plan.component.manufacturer_part_number,
        'label_quantity': label.quantity,
        'lot_code': (label.lot_code or '').strip() or None,
        'date_code': label.date_code,
        'country_of_origin': label.country_of_origin,
        'sales_order': label.supplier_sales_order,
        'invoice': label.supplier_invoice,
        'customer_purchase_order': label.customer_purchase_order,
        'prepack_license_plate': license_plate,
        'raw_barcode': label.raw_barcode,
        'identity_conflict_resolutions': [
            recorded_conflict_resolution_json(each, username, received_at_iso8601)
            for each in plan.identity_conflict_resolutions
        ],
    }


def _supplier_company(plan: ReceivePlan, plugin, user, records_created: dict) -> Company:
    """The label's supplier company: the one the match found, else a new one named as its profile says, which its
    supplier company setting then points at (recorded as created under 'digikey_supplier' for every supplier)."""
    if plan.digikey_supplier is not None:
        return Company.objects.get(pk=plan.digikey_supplier.company_id)
    profile = profile_of(plan.label.supplier)
    company = _validated_and_saved(
        Company(name=profile.company_name, website=profile.company_website, is_supplier=True, is_manufacturer=False)
    )
    plugin.set_supplier_company_setting(profile.supplier, company, user)
    records_created['digikey_supplier'] = company
    return company


def _mpn_supplier_company(option: PlannedSupplierPartOption, plugin, user, records_created: dict) -> Company:
    if option.supplier_company is not None:
        return Company.objects.get(pk=option.supplier_company.company_id)
    already_created = next(
        (
            each
            for each in records_created.setdefault('mpn_supplier_companies', [])
            if each.name == profile_of(option.option.supplier).company_name
        ),
        None,
    )
    if already_created is not None:
        return already_created
    profile = profile_of(option.option.supplier)
    company = _validated_and_saved(
        Company(name=profile.company_name, website=profile.company_website, is_supplier=True, is_manufacturer=False)
    )
    plugin.set_supplier_company_setting(profile.supplier, company, user)
    records_created['mpn_supplier_companies'].append(company)
    records_created.setdefault('digikey_supplier', company)
    return company


def _write_mpn_supplier_parts(
    plan: ReceivePlan, part: Part, manufacturer_part: ManufacturerPart, plugin, user, records_created: dict
) -> None:
    """The ticked "Also add" options; the first created is also recorded as 'supplier_part' for the created ids."""
    for each in plan.mpn_supplier_parts_to_create:
        product = each.option.product
        supplier_part = _validated_and_saved(
            SupplierPart(
                part=part,
                supplier=_mpn_supplier_company(each, plugin, user, records_created),
                SKU=each.option.sku,
                manufacturer_part=manufacturer_part,
                packaging=(each.option.packaging or '')[:SUPPLIER_PART_PACKAGING_MAXIMUM_LENGTH] or None,
                link=absolute_url_or_none(product.product_url),
                description=(product.product_description or '')[:PART_DESCRIPTION_MAXIMUM_LENGTH] or None,
            )
        )
        records_created.setdefault('mpn_supplier_parts', []).append(supplier_part)
        records_created.setdefault('supplier_part', supplier_part)


def _manufacturer_company(
    plan: ReceivePlan, catalog: DjangoInventreeCatalog, username: str, now_iso8601: str, records_created: dict
) -> Company:
    if plan.manufacturer is not None:
        return Company.objects.get(pk=plan.manufacturer.company_id)
    company = _validated_and_saved(
        Company(name=plan.component.digikey_manufacturer_name, is_manufacturer=True, is_supplier=False)
    )
    remember_choice_for_created_manufacturer(catalog, plan.component, company.pk, username, now_iso8601)
    records_created['manufacturer'] = company
    return company


def _datasheet_attachment(part: Part, plan: ReceivePlan, user, notices: list[str]) -> Attachment | None:
    datasheet_url = absolute_url_or_none(plan.product.datasheet_url)
    if datasheet_url is None:
        return None
    attachment = Attachment(
        model_type='part',
        model_id=part.pk,
        link=datasheet_url,
        comment=DATASHEET_ATTACHMENT_COMMENT_TEMPLATE.format(supplier_name=plan.label.supplier.value),
        upload_user=user,
    )
    try:
        attachment.full_clean()
    except ValidationError:
        notices.append(f'{plan.label.supplier.value}\'s datasheet link "{datasheet_url}" is not a valid link, so it was not attached.')
        return None
    attachment.save()
    return attachment


def _stored_supplier_prices(
    plan: ReceivePlan, supplier_part: SupplierPart | None, records_created: dict, user, now_iso8601: str
) -> list[dict]:
    """The supplier's price breaks on the bag's supplier part (found or created), or on each supplier part a manufacturer
    part number search added, each from the product that supplier answered with (pricing/supplier_part_prices.py)."""
    if plan.is_mpn_search:
        pairs = [
            (created_part, each.option.product)
            for created_part, each in zip(records_created.get('mpn_supplier_parts') or (), plan.mpn_supplier_parts_to_create)
        ]
    else:
        pairs = [(supplier_part, plan.product)] if supplier_part is not None and plan.product is not None else []
    return [
        store_prices_from_product(each, product, user=user, now_iso8601=now_iso8601, source='receive').as_json(each)
        for each, product in pairs
    ]


def copy_category_parameters_like_inventree(part: Part, part_category: PartCategory | None) -> None:
    if part_category is not None and get_global_setting('PART_CATEGORY_PARAMETERS', True, cache=False):
        part.copy_category_parameters(part_category)


def write_received_bag(
    plan: ReceivePlan,
    *,
    part_category: PartCategory | None,
    stock_location: StockLocation,
    quantity: int,
    user,
    plugin,
    catalog: DjangoInventreeCatalog,
    remembered_categories: RememberedCategoryChoices,
    remembered_parameter_mappings: RememberedParameterMappings,
    now_iso8601: str,
    receive_id: str | None = None,
) -> ReceivedRecords:
    """Must run inside transaction.atomic(); raises on any failure so the caller's transaction rolls back."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('write_received_bag must run inside a transaction')
    username = user.get_username()
    created: dict = {}
    notices: list[str] = []
    parameters_written = None

    digikey_supplier = None if plan.is_mpn_search else _supplier_company(plan, plugin, user, created)
    manufacturer = _manufacturer_company(plan, catalog, username, now_iso8601, created)

    if plan.creates_part:
        part = _validated_and_saved(
            Part(
                name=plan.proposed_part_name,
                description=plan.proposed_part_description,
                category=part_category,
                purchaseable=True,
                component=True,
                active=True,
                creation_user=user,
            )
        )
        manufacturer_part = _validated_and_saved(
            ManufacturerPart(
                part=part,
                manufacturer=manufacturer,
                MPN=plan.component.manufacturer_part_number,
                description=plan.proposed_part_description,
            )
        )
        created['part'], created['manufacturer_part'] = part, manufacturer_part
        copy_category_parameters_like_inventree(part, part_category)
        empty_copied_parameter_ids = empty_parameter_ids_of(part)
        parameters_written = write_part_parameters(part, plan.part_parameters.entries, user, plan.label.supplier.value)
        if plan.category_parameters is not None:
            write_category_parameters(part, plan.category_parameters, user)
        if not plugin.keep_empty_category_parameters_setting():
            parameters_written.left_out_empty = left_out_empty_category_parameters(empty_copied_parameter_ids)
        notices.extend(parameters_written.notices)
    else:
        manufacturer_part = ManufacturerPart.objects.select_related('part').get(
            pk=plan.existing_manufacturer_part.manufacturer_part_id
        )
        part = manufacturer_part.part

    if plan.is_mpn_search:
        supplier_part = None
        _write_mpn_supplier_parts(plan, part, manufacturer_part, plugin, user, created)
    elif plan.existing_supplier_part is not None:
        supplier_part = SupplierPart.objects.get(pk=plan.existing_supplier_part.supplier_part_id)
    else:
        supplier_part = _validated_and_saved(
            SupplierPart(
                part=part,
                supplier=digikey_supplier,
                SKU=plan.supplier_part_sku,
                manufacturer_part=manufacturer_part,
                packaging=plan.supplier_part_packaging,
                link=absolute_url_or_none(plan.product.product_url),
                description=(plan.product.product_description or '')[:PART_DESCRIPTION_MAXIMUM_LENGTH] or None,
            )
        )
        created['supplier_part'] = supplier_part

    datasheet_attachment = _datasheet_attachment(part, plan, user, notices) if plan.creates_part else None
    supplier_prices = _stored_supplier_prices(plan, supplier_part, created, user, now_iso8601)

    stock_item = StockItem(
        part=part,
        supplier_part=supplier_part,
        location=stock_location,
        quantity=quantity,
        batch=plan.label.lot_code or '',
        packaging=(supplier_part.packaging if supplier_part is not None else None) or '',
    )
    stock_item.set_metadata(
        RECEIPT_METADATA_KEY,
        receipt_metadata(plan, username, now_iso8601, receive_id, created, parameters_written, manufacturer_part),
        commit=False,
    )
    stock_item.full_clean()
    stock_item.save(user=user, notes=stock_tracking_note(plan, username))

    if (
        plan.creates_part
        and plan.digikey_category is not None
        and (plan.remembered_category is None or plan.remembered_category.pk != part_category.pk)
    ):
        remembered_categories.remember(plan.digikey_category.category_id, plan.digikey_category.name, part_category, user)
    if plan.creates_part:
        remember_parameter_picks(plan.part_parameters.entries, remembered_parameter_mappings, user)

    return ReceivedRecords(
        stock_item=stock_item,
        part=part,
        manufacturer_part=manufacturer_part,
        supplier_part=supplier_part,
        created_manufacturer=created.get('manufacturer'),
        created_part=created.get('part'),
        created_manufacturer_part=created.get('manufacturer_part'),
        created_supplier_part=created.get('supplier_part'),
        created_digikey_supplier=created.get('digikey_supplier'),
        datasheet_attachment=datasheet_attachment,
        notices=notices,
        parameters_filled=parameters_written.filled if parameters_written is not None else [],
        parameters_skipped=parameters_written.skipped if parameters_written is not None else [],
        parameters_left_out_empty=parameters_written.left_out_empty if parameters_written is not None else [],
        identity_conflict_resolutions=recorded_identity_conflict_resolutions_of(stock_item),
        category_parameters=recorded_category_parameters_of(stock_item),
        created_supplier_parts=list(created.get('mpn_supplier_parts') or ([supplier_part] if 'supplier_part' in created else [])),
        created_supplier_companies=list(created.get('mpn_supplier_companies') or ()),
        supplier_prices=supplier_prices,
    )
