"""POST /plugin/bingoblin/receive/ (docs/api/receive.md section 2): write one identified bag to InvenTree.

The client's product data is never used: the scan is decoded again, DigiKey is asked again, and matching runs again
against the database. DigiKey is asked before the lock is taken; matching, the plan, every check and every write then
run in one transaction that first locks this plugin's PluginConfig row (select_for_update), so two receives of the
same bag or of the same new MPN run one after the other and the second sees what the first created. A check that fails
rolls the transaction back (nothing written) and answers 200 with its outcome; so does any exception while writing
(outcome receive_failed). 400 only for a malformed body or an unsupported label.

Idempotency: the client sends a receive_id per card submission and keeps it across retries of that submission. A
receive whose id already wrote a stock item for this user answers received with that stock item and the records it
created, writes nothing and leaves identify null. It is checked before DigiKey is asked (so a retry works while DigiKey
is down) and again under the lock (so a retry that overtakes its own first attempt waits for it and then finds it). An
id that wrote a stock item for another scan is refused (receive_failed): ids are never reused across bags.

Permissions (InvenTree roles, checked with users.permissions): stock.add always; part.add when a part, manufacturer
part or supplier part is created; adding a company (new manufacturer, or the "DigiKey" supplier) needs any role whose
ruleset covers company_company (purchase_order, sales_order or return_order add) and is reported as
purchase_order.add.

Part photo (setting DOWNLOAD_PART_PHOTOS): when the receive created a part and the plan has a photo source, the
supplier's photo is downloaded after the transaction committed, outside the lock, and set as the part's image. A
photo problem never undoes the receive: the part stays without an image, part_photo_attached is false and notices say
why. A rolled-back receive downloads nothing, and a replayed receive_id returns before any download.

Part parameters (receiving/part_parameters.py): a created part gets DigiKey's parameters for the existing templates the
plan names, inside the same transaction; parameters_filled and parameters_skipped say which and why. They need
part.change (as in InvenTree's API); a user without it still receives, with every parameter skipped for that reason.
parameters_left_out_empty names the empty category parameters deleted again (setting KEEP_EMPTY_CATEGORY_PARAMETERS
off, the default).

Category parameters (receiving/category_parameters.py): every parameter template of the new part's category must be
filled by the supplier, a category default, DigiKey (for a non-DigiKey bag, receiving/digikey_parameter_fallback.py) or
the user, or be left empty on purpose (leave_missing_parameters_empty). Otherwise the receive answers
category_parameters_missing, or category_parameter_values_invalid for a typed value the template cannot take, each with
category_parameter_errors rows. The DigiKey search the plan needs is made before the lock (ask_digikey_fallback_before_lock)
and answered from the client's cache under it.
"""

import logging

from django.db import transaction
from django.utils import timezone

from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part, PartCategory
from plugin.models import PluginConfig
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from stock.models import StockLocation
from users.permissions import check_user_permission, check_user_role

from ..scanner.scanned_label import Supplier

from ..receiving.identify_label import IdentifyResult, match_verified_lookup_to_inventree
from ..receiving.category_parameters import (
    CategoryParameterRefused,
    category_parameter_errors_json,
    positive_whole_number_or_none,
    refusal_message_for,
)
from ..receiving.identify_response_json import company_json, manufacturer_part_json, part_json, supplier_part_json
from ..receiving.django_catalog import company_record, manufacturer_part_record, part_record, supplier_part_record
from ..receiving.receive_plan import (
    RECEIPT_METADATA_KEY,
    RECEIVE_ID_MAXIMUM_LENGTH,
    ReceivePlan,
    ReceivePlanKind,
    identify_response_json_with_receive_plan,
    previous_receipt_json,
    stock_item_json,
    stock_item_written_by_receive_id,
)
from ..receiving.part_photo import attach_product_photo_to_part
from ..receiving.receive_writer import (
    ReceivedRecords,
    created_record_ids_of,
    recorded_category_parameters_of,
    recorded_identity_conflict_resolutions_of,
    recorded_mpn_search_of,
    recorded_part_parameters_of,
    write_received_bag,
)
from ..receiving.remembered_categories import RememberedCategoryChoices
from ..receiving.remembered_parameter_mappings import RememberedParameterMappings
from .identify_views import (
    IdentifyRequestSerializer,
    catalog_for_identify_request,
    decoded_label_or_error_response,
    identify_request_from_attributes,
    look_up_identify_request,
    receive_plan_for_request,
)

logger = logging.getLogger('bingoblin')

COMPANY_ADD_PERMISSION_NAME = 'purchase_order.add'


class ReceiveRequestSerializer(IdentifyRequestSerializer):
    """The ids and quantity are taken as sent and checked by the view, so a bad value becomes its outcome, not a 400."""

    stock_location_id = serializers.JSONField(required=False, allow_null=True)
    quantity = serializers.JSONField(required=False, allow_null=True)
    receive_duplicate_anyway = serializers.BooleanField(required=False, default=False)
    expected_receive_plan_kind = serializers.ChoiceField(
        choices=[each.value for each in ReceivePlanKind], required=False, allow_null=True
    )
    receive_id = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=RECEIVE_ID_MAXIMUM_LENGTH
    )


def missing_permissions_for(user, plan: ReceivePlan) -> list[str]:
    missing = []
    creates_part_records = plan.creates_part or plan.creates_supplier_part
    if creates_part_records and not check_user_role(user, 'part', 'add'):
        missing.append('part.add')
    if plan.creates_any_company and not check_user_permission(user, Company, 'add'):
        missing.append(COMPANY_ADD_PERMISSION_NAME)
    if not check_user_role(user, 'stock', 'add'):
        missing.append('stock.add')
    return missing


class _ReceiveRefused(Exception):
    """Raised inside the transaction to roll it back and answer with this outcome."""

    def __init__(self, outcome: str, message: str, **extra):
        super().__init__(message)
        self.outcome = outcome
        self.message = message
        self.extra = extra


def created_records_json(records: ReceivedRecords) -> dict:
    return {
        'manufacturer': company_json(company_record(records.created_manufacturer))
        if records.created_manufacturer
        else None,
        'part': part_json(part_record(records.created_part)) if records.created_part else None,
        'manufacturer_part': manufacturer_part_json(manufacturer_part_record(records.created_manufacturer_part))
        if records.created_manufacturer_part
        else None,
        'supplier_part': supplier_part_json(supplier_part_record(records.created_supplier_part))
        if records.created_supplier_part
        else None,
        'digikey_supplier': company_json(company_record(records.created_digikey_supplier))
        if records.created_digikey_supplier
        else None,
        'supplier_parts': [supplier_part_json(supplier_part_record(each)) for each in records.created_supplier_parts],
        'supplier_companies': [company_json(company_record(each)) for each in records.created_supplier_companies],
    }


def received_message(records: ReceivedRecords) -> str:
    stock_item = records.stock_item
    quantity = stock_item_json(stock_item)['quantity']
    created_names = [
        name
        for name, created in (
            ('manufacturer', records.created_manufacturer),
            ('part', records.created_part),
            ('manufacturer part', records.created_manufacturer_part),
            *(
                (f'{each.supplier.name} supplier part', each)
                for each in (
                    records.created_supplier_parts
                    or ([records.created_supplier_part] if records.created_supplier_part else [])
                )
            ),
            *(
                (f'{each.name} supplier company', each)
                for each in (
                    records.created_supplier_companies
                    or ([records.created_digikey_supplier] if records.created_digikey_supplier else [])
                )
            ),
        )
        if created is not None
    ]
    created_text = f' Created: {", ".join(created_names)}.' if created_names else ''
    location_text = stock_item.location.pathstring if stock_item.location else 'no location'
    return (
        f'Received {quantity} × {records.part.full_name} into {location_text} '
        f'(stock item {stock_item.pk}).{created_text}'
    )


REPLAYED_RECEIVE_NOTICE = (
    'This Receive had already been written by an earlier attempt whose answer was lost; this is that result, and '
    'nothing was written again.'
)


def records_written_by(stock_item) -> ReceivedRecords:
    """What the receive that wrote stock_item created, from the ids in its receipt metadata (deleted ones are None)."""
    created_ids = created_record_ids_of(stock_item)

    def still_existing(model, record_name: str):
        record_id = created_ids[record_name]
        return model.objects.filter(pk=record_id).first() if record_id is not None else None

    supplier_part = stock_item.supplier_part
    created_part = still_existing(Part, 'part')
    recorded_parameters = recorded_part_parameters_of(stock_item)
    mpn_search = recorded_mpn_search_of(stock_item)

    def still_existing_ids(model, key: str) -> list:
        recorded_ids = [each for each in (mpn_search or {}).get(key) or () if isinstance(each, int)]
        return list(model.objects.filter(pk__in=recorded_ids).order_by('pk')) if recorded_ids else []

    if supplier_part is not None:
        manufacturer_part = supplier_part.manufacturer_part
    elif isinstance((mpn_search or {}).get('manufacturer_part_id'), int):
        manufacturer_part = ManufacturerPart.objects.filter(pk=mpn_search['manufacturer_part_id']).first()
    else:
        manufacturer_part = None
    created_supplier_part = still_existing(SupplierPart, 'supplier_part')
    return ReceivedRecords(
        stock_item=stock_item,
        part=stock_item.part,
        manufacturer_part=manufacturer_part,
        created_supplier_parts=still_existing_ids(SupplierPart, 'created_supplier_part_ids')
        if mpn_search is not None
        else ([created_supplier_part] if created_supplier_part else []),
        created_supplier_companies=still_existing_ids(Company, 'created_supplier_company_ids'),
        supplier_part=supplier_part,
        created_manufacturer=still_existing(Company, 'manufacturer'),
        created_part=created_part,
        created_manufacturer_part=still_existing(ManufacturerPart, 'manufacturer_part'),
        created_supplier_part=created_supplier_part,
        created_digikey_supplier=still_existing(Company, 'digikey_supplier'),
        part_photo_attached=bool(created_part is not None and created_part.image),
        parameters_filled=recorded_parameters.filled,
        parameters_skipped=recorded_parameters.skipped,
        parameters_left_out_empty=recorded_parameters.left_out_empty,
        identity_conflict_resolutions=recorded_identity_conflict_resolutions_of(stock_item),
        category_parameters=recorded_category_parameters_of(stock_item),
    )


def received_response(records: ReceivedRecords, identify_json: dict | None, notices: list[str]) -> Response:
    return Response(
        {
            'outcome': 'received',
            'message': received_message(records),
            'identify': identify_json,
            'created': created_records_json(records),
            'stock_item': stock_item_json(records.stock_item),
            'notices': notices,
            'part_photo_attached': records.part_photo_attached,
            'parameters_filled': records.parameters_filled,
            'parameters_skipped': records.parameters_skipped,
            'parameters_left_out_empty': records.parameters_left_out_empty,
            'identity_conflict_resolutions': records.identity_conflict_resolutions,
            'category_parameters': records.category_parameters,
            'supplier_prices': records.supplier_prices,
        }
    )


class ReceiveView(APIView):
    """plugin is the BinGoblinPlugin instance, passed by setup_urls through as_view(plugin=...)."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        receive_request = ReceiveRequestSerializer(data=request.data)
        receive_request.is_valid(raise_exception=True)
        attributes = receive_request.validated_data
        label = decoded_label_or_error_response(attributes)
        if isinstance(label, Response):
            return label
        identify_request = identify_request_from_attributes(attributes, label, request.user.get_username())
        receive_id = (attributes.get('receive_id') or '').strip() or None

        replayed = self.replayed_receive_or_none(receive_id, request.user, label)
        if replayed is not None:
            return replayed

        identify_request, looked_up = look_up_identify_request(identify_request, self.plugin)
        if isinstance(looked_up, IdentifyResult):
            identify_json = identify_response_json_with_receive_plan(looked_up, None)
            return self.refused(identify_json, 'not_receivable', self.not_receivable_message(looked_up))

        self.ask_digikey_fallback_before_lock(identify_request, looked_up, request.user)
        identify_json = None
        plan = None
        try:
            with transaction.atomic():
                PluginConfig.objects.select_for_update().filter(key=self.plugin.SLUG).first()
                replayed = self.replayed_receive_or_none(receive_id, request.user, label)
                if replayed is not None:
                    return replayed
                now_iso8601 = timezone.now().isoformat()
                catalog = catalog_for_identify_request(self.plugin, identify_request)
                result = match_verified_lookup_to_inventree(identify_request, looked_up, catalog, now_iso8601)
                plan = receive_plan_for_request(result, identify_request, self.plugin, request.user)
                identify_json = identify_response_json_with_receive_plan(result, plan)
                part_category, stock_location, quantity = self.checked_receive(request, attributes, result, plan)
                records = write_received_bag(
                    plan,
                    part_category=part_category,
                    stock_location=stock_location,
                    quantity=quantity,
                    user=request.user,
                    plugin=self.plugin,
                    catalog=catalog,
                    remembered_categories=RememberedCategoryChoices(self.plugin.SLUG, result.label.supplier),
                    remembered_parameter_mappings=RememberedParameterMappings(self.plugin.SLUG, result.label.supplier),
                    now_iso8601=now_iso8601,
                    receive_id=receive_id,
                )
        except _ReceiveRefused as refusal:
            return self.refused(identify_json, refusal.outcome, refusal.message, **refusal.extra)
        except CategoryParameterRefused as refusal:
            return self.refused(
                identify_json,
                'category_parameter_values_invalid',
                str(refusal),
                category_parameter_errors=refusal.errors,
            )
        except Exception as error:
            logger.exception(
                'bingoblin: receiving %s failed; nothing was written', label.supplier_sku or label.manufacturer_part_number or ''
            )
            return self.refused(
                identify_json,
                'receive_failed',
                f'InvenTree refused to save the received bag, so nothing was written: {self.error_text(error)}',
            )

        self.attach_part_photo_after_commit(records, plan)
        logger.info(
            'bingoblin: %s received %s into stock item %s',
            request.user.get_username(),
            label.supplier_sku or '',
            records.stock_item.pk,
        )
        return received_response(records, identify_json, records.notices)

    def ask_digikey_fallback_before_lock(self, identify_request, looked_up, user) -> None:
        """Plans once without the lock, only so that a DigiKey search the category parameters need is in the
        client's cache before the lock is taken; nothing it finds is used, and any error is left to the real plan."""
        if identify_request.label.supplier is Supplier.DIGIKEY or self.plugin.digikey_credentials() is None:
            return
        try:
            catalog = catalog_for_identify_request(self.plugin, identify_request)
            result = match_verified_lookup_to_inventree(identify_request, looked_up, catalog, timezone.now().isoformat())
            receive_plan_for_request(result, identify_request, self.plugin, user)
        except Exception:
            logger.debug('bingoblin: planning before the lock failed; the locked plan decides', exc_info=True)

    def attach_part_photo_after_commit(self, records: ReceivedRecords, plan: ReceivePlan) -> None:
        """Only for a part this receive created, and only when the plan has a photo source (setting on)."""
        if records.created_part is None or plan.part_photo_source is None:
            return
        outcome = attach_product_photo_to_part(
            records.created_part.pk,
            plan.component.manufacturer_part_number,
            plan.part_photo_source,
            self.plugin.product_photo_downloader(),
        )
        records.part_photo_attached = outcome.attached
        if outcome.notice:
            records.notices.append(outcome.notice)

    def replayed_receive_or_none(self, receive_id: str | None, user, label) -> Response | None:
        """received for the stock item an earlier attempt of this submission wrote; receive_failed when the id wrote
        another scan's stock item; None when the id wrote nothing yet."""
        stock_item = stock_item_written_by_receive_id(receive_id, user.get_username())
        if stock_item is None:
            return None
        recorded_scan = ((stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}).get('raw_barcode')
        if recorded_scan != label.raw_barcode:
            return self.refused(
                None,
                'receive_failed',
                f'This receive id already received another scan (stock item {stock_item.pk}), so nothing was '
                'written. Scan the bag again.',
            )
        logger.info(
            'bingoblin: %s retried receive %s; answered with stock item %s', user.get_username(), receive_id, stock_item.pk
        )
        return received_response(records_written_by(stock_item), None, [REPLAYED_RECEIVE_NOTICE])

    @staticmethod
    def error_text(error: Exception) -> str:
        messages = getattr(error, 'messages', None)
        return '; '.join(str(each) for each in messages) if messages else (str(error) or type(error).__name__)

    @staticmethod
    def not_receivable_message(result: IdentifyResult, blocked_reason: str | None = None) -> str:
        return f'This bag cannot be received yet: {blocked_reason or result.message}'

    @staticmethod
    def refused(identify_json: dict | None, outcome: str, message: str, **extra) -> Response:
        return Response({'outcome': outcome, 'message': message, 'identify': identify_json, **extra})

    def checked_receive(self, request, attributes: dict, result: IdentifyResult, plan: ReceivePlan | None):
        """(part_category or None, stock_location, quantity), or raises _ReceiveRefused in the contract's order."""
        if plan is None or plan.blocked_reason:
            raise _ReceiveRefused('not_receivable', self.not_receivable_message(result, plan and plan.blocked_reason))
        expected_kind = attributes.get('expected_receive_plan_kind')
        if expected_kind and expected_kind != plan.kind.value:
            raise _ReceiveRefused(
                'not_receivable',
                f'This bag changed since it was shown: it is now "{plan.kind.value}" instead of "{expected_kind}". '
                'Check the card again.',
            )
        missing_permissions = missing_permissions_for(request.user, plan)
        if missing_permissions:
            raise _ReceiveRefused(
                'permission_denied',
                f'You need the InvenTree permission {", ".join(missing_permissions)} to receive this bag.',
                missing_permissions=missing_permissions,
            )
        if plan.variant_choice_needed:
            raise _ReceiveRefused(
                'variant_choice_needed',
                f'Pick which {result.label.supplier.value} part number (packaging) this bag is: the label\'s own '
                f'number is unknown to {result.label.supplier.value}.',
            )

        part_category = None
        if plan.creates_part:
            category_id = positive_whole_number_or_none(attributes.get('part_category_id'))
            part_category = PartCategory.objects.filter(pk=category_id).first() if category_id else None
            if part_category is None or part_category.structural:
                raise _ReceiveRefused(
                    'category_needed',
                    'Pick the InvenTree category for the new part.'
                    if part_category is None
                    else f'Category "{part_category.pathstring}" is structural and cannot hold parts; pick another.',
                )

        if plan.creates_part and plan.category_parameters is not None:
            refusal = refusal_message_for(plan.category_parameters)
            if refusal is not None:
                outcome, message = refusal
                raise _ReceiveRefused(
                    outcome,
                    message,
                    category_parameter_errors=category_parameter_errors_json(plan.category_parameters),
                )

        location_id = positive_whole_number_or_none(attributes.get('stock_location_id'))
        stock_location = StockLocation.objects.filter(pk=location_id).first() if location_id else None
        if stock_location is None or stock_location.structural:
            raise _ReceiveRefused(
                'location_invalid',
                'Pick the stock location to receive into.'
                if stock_location is None
                else f'Location "{stock_location.pathstring}" is structural and cannot hold stock; pick another.',
            )

        quantity = positive_whole_number_or_none(attributes.get('quantity'))
        if quantity is None:
            raise _ReceiveRefused('quantity_invalid', 'The quantity must be a whole number greater than 0.')

        if plan.previous_receipts and not attributes.get('receive_duplicate_anyway'):
            raise _ReceiveRefused(
                'duplicate_receipt',
                f'This bag was already received ({len(plan.previous_receipts)}×). Receive it again only if it '
                'really is another bag.',
                previous_receipts=[previous_receipt_json(each) for each in plan.previous_receipts],
            )
        return part_category, stock_location, quantity
