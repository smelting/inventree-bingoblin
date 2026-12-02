"""POST /plugin/bingoblin/stock-check/ and /plugin/bingoblin/part-check/ (docs/api/check.md sections 2 and 3).

Both take the scan as /identify/ does, plus the user's decisions, and trust nothing else the client sends: the scan is
decoded again, DigiKey is asked again (before the lock, as for Receive), and identification, the plan and every check
run again inside one transaction that first locks this plugin's PluginConfig row. A check that fails rolls back
(nothing written) and answers 200 with its outcome; so does any exception while writing (outcome check_failed). 400
only for a malformed body or an unsupported label.

Idempotency: the client sends a check_id per card submission and keeps it across retries. A check whose id already
wrote for this user and this scan answers with what it wrote and writes nothing (identify null); it is looked for
before DigiKey is asked and again under the lock. An id that wrote for another user or another scan is refused.

Permissions: stock.change for a stock check, part.change for a part check (InvenTree's own API asks the same).
"""

import logging

from django.db import transaction
from django.utils import timezone

from company.models import SupplierPart
from part.models import Part
from plugin.models import PluginConfig
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..checking.check_identification import CheckMode
from ..checking.check_plan import CheckPlan, add_check_plan_to_identify_json, check_plan_for, missing_check_permissions
from ..checking.part_check import (
    PhotoCheckStatus,
    ParameterSelection,
    apply_part_check,
    part_checked_by_check_id,
    part_checks_recorded_on,
    record_part_check,
)
from ..checking.stock_check import (
    CHECK_ID_MAXIMUM_LENGTH,
    StockCount,
    apply_stock_count,
    count_would_delete_stock_item,
    recorded_stock_checks_of,
    recorded_stock_count,
    stock_count_json,
    stock_item_counted_by_check_id,
    whole_count_or_none,
)
from ..pricing.supplier_part_prices import store_prices_from_product
from ..receiving.identify_label import IdentifyResult, match_verified_lookup_to_inventree
from ..receiving.identify_response_json import part_json
from ..receiving.django_catalog import part_record
from ..receiving.part_photo import attach_product_photo_to_part
from ..receiving.receive_plan import identify_response_json_with_receive_plan
from ..receiving.remembered_parameter_mappings import RememberedParameterMappings
from ..suppliers.digikey_api.conflict_resolution import recorded_conflict_resolution_json
from .identify_views import (
    IdentifyRequestSerializer,
    catalog_for_identify_request,
    decoded_label_or_error_response,
    identify_request_from_attributes,
    look_up_identify_request,
    receive_plan_for_request,
)
from ..receiving.category_parameters import (
    CategoryParameterRefused,
    category_parameter_errors_json,
    positive_whole_number_or_none,
    refusal_message_for,
)

logger = logging.getLogger('bingoblin')

REPLAYED_CHECK_NOTICE = (
    'This check had already been written by an earlier attempt whose answer was lost; this is that result, and '
    'nothing was written again.'
)
MAXIMUM_PARAMETER_SELECTIONS = 200


class CheckRefused(Exception):
    """Raised inside the transaction to roll it back and answer with this outcome."""

    def __init__(self, outcome: str, message: str, **extra):
        super().__init__(message)
        self.outcome = outcome
        self.message = message
        self.extra = extra


def stored_supplier_prices_on_check(receive_plan, user, now_iso8601: str) -> list[dict]:
    """A check of a bag whose supplier part InvenTree already has also refreshes that supplier part's price breaks from
    the supplier's answer the check looked up anyway (pricing/supplier_part_prices.py)."""
    existing = receive_plan.existing_supplier_part if receive_plan is not None else None
    supplier_part = SupplierPart.objects.filter(pk=existing.supplier_part_id).first() if existing is not None else None
    if supplier_part is None:
        return []
    stored = store_prices_from_product(supplier_part, receive_plan.product, user=user, now_iso8601=now_iso8601, source='check')
    return [stored.as_json(supplier_part)]


def _error_text(error: Exception) -> str:
    messages = getattr(error, 'messages', None)
    return '; '.join(str(each) for each in messages) if messages else (str(error) or type(error).__name__)


def refused_response(identify_json: dict | None, outcome: str, message: str, **extra) -> Response:
    return Response({'outcome': outcome, 'message': message, 'identify': identify_json, **extra})


class CheckRequestSerializer(IdentifyRequestSerializer):
    check_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=CHECK_ID_MAXIMUM_LENGTH)
    expected_part_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)


class StockCheckRequestSerializer(CheckRequestSerializer):
    """The stock item and count are taken as sent and checked by the view, so a bad value becomes its outcome."""

    stock_item_id = serializers.JSONField(required=False, allow_null=True)
    counted_quantity = serializers.JSONField(required=False, allow_null=True)


class ParameterSelectionSerializer(serializers.Serializer):
    parameter_template_id = serializers.IntegerField(min_value=1)
    expected_current_value = serializers.CharField(required=False, allow_null=True, allow_blank=True, trim_whitespace=False)


class PartCheckRequestSerializer(CheckRequestSerializer):
    parameter_selections = ParameterSelectionSerializer(
        many=True, required=False, allow_null=True, max_length=MAXIMUM_PARAMETER_SELECTIONS
    )
    photo_action = serializers.ChoiceField(
        choices=[PhotoCheckStatus.ADD.value, PhotoCheckStatus.REPLACE.value], required=False, allow_null=True
    )


class _CheckView(APIView):
    """The shared flow; a subclass names its mode and its serializer and does the mode's checks and writes.

    plugin is the BinGoblinPlugin instance, passed by setup_urls through as_view(plugin=...)."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None
    mode: CheckMode = None
    request_serializer_class = CheckRequestSerializer

    def post(self, request, *args, **kwargs):
        request_data = self.request_data(request, **kwargs)
        if isinstance(request_data, Response):
            return request_data
        check_request = self.request_serializer_class(data=request_data)
        check_request.is_valid(raise_exception=True)
        attributes = check_request.validated_data
        label = decoded_label_or_error_response(attributes)
        if isinstance(label, Response):
            return label
        identify_request = identify_request_from_attributes(attributes, label, request.user.get_username())
        check_id = (attributes.get('check_id') or '').strip() or None

        replayed = self.replayed_check_or_none(check_id, request.user, label)
        if replayed is not None:
            return replayed
        missing_permissions = missing_check_permissions(self.mode, request.user)
        if missing_permissions:
            return refused_response(
                None,
                'permission_denied',
                f'You need the InvenTree permission {", ".join(missing_permissions)} for this check.',
                missing_permissions=list(missing_permissions),
            )
        early_refusal = self.refusal_before_lookup(attributes)
        if early_refusal is not None:
            return refused_response(None, early_refusal.outcome, early_refusal.message, **early_refusal.extra)

        identify_request, looked_up = look_up_identify_request(identify_request, self.plugin)
        if isinstance(looked_up, IdentifyResult):
            identify_json = add_check_plan_to_identify_json(identify_response_json_with_receive_plan(looked_up, None), None)
            return refused_response(identify_json, 'not_checkable', f'This bag cannot be checked yet: {looked_up.message}')
        late_refusal = self.refusal_after_lookup(identify_request)
        if late_refusal is not None:
            return refused_response(None, late_refusal.outcome, late_refusal.message, **late_refusal.extra)

        identify_json = None
        try:
            with transaction.atomic():
                PluginConfig.objects.select_for_update().filter(key=self.plugin.SLUG).first()
                replayed = self.replayed_check_or_none(check_id, request.user, label)
                if replayed is not None:
                    return replayed
                now_iso8601 = timezone.now().isoformat()
                result = match_verified_lookup_to_inventree(
                    identify_request, looked_up, catalog_for_identify_request(self.plugin, identify_request), now_iso8601
                )
                receive_plan = receive_plan_for_request(result, identify_request, self.plugin, request.user)
                check_plan = check_plan_for(
                    result,
                    identify_request,
                    self.mode,
                    self.plugin,
                    request.user,
                    self.accepted_category_proposal_ids(attributes),
                )
                identify_json = add_check_plan_to_identify_json(
                    identify_response_json_with_receive_plan(result, receive_plan), check_plan
                )
                self.check_identified_part(attributes, result, check_plan)
                written = self.written_check(attributes, check_plan, result.label, request.user, check_id, now_iso8601)
                supplier_prices = stored_supplier_prices_on_check(receive_plan, request.user, now_iso8601)
        except CheckRefused as refusal:
            return refused_response(identify_json, refusal.outcome, refusal.message, **refusal.extra)
        except CategoryParameterRefused as refusal:
            return refused_response(
                identify_json, 'category_parameter_values_invalid', str(refusal), category_parameter_errors=refusal.errors
            )
        except Exception as error:
            logger.exception('bingoblin: %s of %s failed; nothing was written', self.mode.value, label.supplier_sku or '')
            return refused_response(
                identify_json,
                'check_failed',
                f'InvenTree refused to save the check, so nothing was written: {_error_text(error)}',
            )
        response = self.written_response(written, identify_json, check_id)
        response.data['supplier_prices'] = supplier_prices
        return response

    @staticmethod
    def check_identified_part(attributes: dict, result: IdentifyResult, check_plan: CheckPlan | None) -> None:
        if check_plan is None:
            raise CheckRefused('not_checkable', f'This bag cannot be checked yet: {result.message}')
        if check_plan.blocked_reason:
            raise CheckRefused('not_checkable', f'This bag cannot be checked: {check_plan.blocked_reason}')
        expected_part_id = attributes.get('expected_part_id')
        if expected_part_id is not None and expected_part_id != check_plan.part.pk:
            raise CheckRefused(
                'not_checkable',
                f'This bag changed since it was shown: it is now part "{check_plan.part.full_name}". Check the card '
                'again.',
            )

    def request_data(self, request, **kwargs) -> dict | Response:
        """The request body to validate; a subclass may build it, or answer instead (a Response)."""
        return request.data

    def refusal_before_lookup(self, attributes: dict) -> CheckRefused | None:
        return None

    def refusal_after_lookup(self, identify_request) -> CheckRefused | None:
        return None

    def accepted_category_proposal_ids(self, attributes: dict) -> set[int] | None:
        return None

    def replayed_check_or_none(self, check_id: str | None, user, label) -> Response | None:
        raise NotImplementedError

    def written_check(self, attributes: dict, check_plan: CheckPlan, label, user, check_id, now_iso8601):
        raise NotImplementedError

    def written_response(self, written, identify_json: dict | None, check_id: str | None) -> Response:
        raise NotImplementedError

    @staticmethod
    def refused_replay_or_none(recorded: dict, user, label, record_name: str) -> Response | None:
        if recorded.get('checked_by_username') != user.get_username() or recorded.get('raw_barcode') != label.raw_barcode:
            return refused_response(
                None,
                'check_failed',
                f'This check id already checked another scan ({record_name}), so nothing was written. Scan the bag '
                'again.',
            )
        return None


def counted_message(count: StockCount) -> str:
    stock_item = count.stock_item
    location_text = stock_item.location.pathstring if stock_item.location else 'no location'
    return (
        f'Counted {count.quantity_after} × {stock_item.part.full_name} in {location_text} (stock item {stock_item.pk}): '
        f'was {count.quantity_before}, now {count.quantity_after}.'
    )


class StockCheckView(_CheckView):
    mode = CheckMode.STOCK_CHECK
    request_serializer_class = StockCheckRequestSerializer

    def refusal_before_lookup(self, attributes: dict) -> CheckRefused | None:
        if whole_count_or_none(attributes.get('counted_quantity')) is None:
            return CheckRefused('quantity_invalid', 'Type the counted quantity: a whole number, 0 or more.')
        return None

    def replayed_check_or_none(self, check_id: str | None, user, label) -> Response | None:
        stock_item = stock_item_counted_by_check_id(check_id)
        if stock_item is None:
            return None
        recorded = recorded_stock_checks_of(stock_item).get(check_id) or {}
        refusal = self.refused_replay_or_none(recorded, user, label, f'stock item {stock_item.pk}')
        if refusal is not None:
            return refusal
        logger.info('bingoblin: %s retried stock check %s of stock item %s', user.get_username(), check_id, stock_item.pk)
        return self.written_response(recorded_stock_count(stock_item, check_id), None, check_id, replayed=True)

    def written_check(self, attributes: dict, check_plan: CheckPlan, label, user, check_id, now_iso8601) -> StockCount:
        stock_check = check_plan.stock_check
        stock_item_id = positive_whole_number_or_none(attributes.get('stock_item_id'))
        candidate = stock_check.candidate(stock_item_id)
        if candidate is None:
            raise CheckRefused(
                'stock_item_invalid',
                'Pick which stock item this bag is.'
                if stock_item_id is None
                else f'Stock item {stock_item_id} is not countable stock of part "{check_plan.part.full_name}"; pick '
                'again.',
            )
        count = whole_count_or_none(attributes.get('counted_quantity'))
        if count_would_delete_stock_item(candidate.stock_item, count):
            raise CheckRefused(
                'quantity_invalid',
                f'Counting stock item {candidate.stock_item.pk} to 0 would delete it in InvenTree, which BinGoblin '
                'leaves to InvenTree itself. Remove the stock item there.',
            )
        stock_count = apply_stock_count(
            candidate.stock_item,
            count,
            label,
            user,
            check_id,
            now_iso8601,
            check_plan.identity_conflict_resolutions,
        )
        logger.info(
            'bingoblin: %s counted stock item %s from %s to %s',
            user.get_username(),
            candidate.stock_item.pk,
            stock_count.quantity_before,
            stock_count.quantity_after,
        )
        return stock_count

    def written_response(self, written: StockCount, identify_json, check_id, replayed: bool = False) -> Response:
        return Response(
            {
                'outcome': 'counted',
                'message': counted_message(written),
                'identify': identify_json,
                'count': stock_count_json(written),
                'notices': [REPLAYED_CHECK_NOTICE] if replayed else [],
            }
        )


def _photo_text(record: dict) -> str | None:
    if not record.get('photo_action'):
        return None
    verb = 'added' if record['photo_action'] == PhotoCheckStatus.ADD.value else 'replaced'
    return f'photo {verb}' if record.get('photo_attached') else None


def checked_message(part: Part, record: dict) -> str:
    changed = record.get('parameters_changed') or []
    pieces = [f'{len(changed)} parameter{"" if len(changed) == 1 else "s"} changed']
    if photo_text := _photo_text(record):
        pieces.append(photo_text)
    return f'Checked {part.full_name} (part {part.pk}): {", ".join(pieces)}.'


class PartCheckView(_CheckView):
    mode = CheckMode.PART_CHECK
    request_serializer_class = PartCheckRequestSerializer

    def accepted_category_proposal_ids(self, attributes: dict) -> set[int] | None:
        return {each['parameter_template_id'] for each in attributes.get('parameter_selections') or ()}

    def extra_record_fields(self, attributes: dict) -> dict:
        return {}

    def replayed_check_or_none(self, check_id: str | None, user, label) -> Response | None:
        part = part_checked_by_check_id(check_id)
        if part is None:
            return None
        recorded = part_checks_recorded_on(part).get(check_id) or {}
        refusal = self.refused_replay_or_none(recorded, user, label, f'part {part.pk}')
        if refusal is not None:
            return refusal
        logger.info('bingoblin: %s retried part check %s of part %s', user.get_username(), check_id, part.pk)
        return self.response_for(part, recorded, None, [REPLAYED_CHECK_NOTICE])

    def written_check(self, attributes: dict, check_plan: CheckPlan, label, user, check_id, now_iso8601):
        category_parameters = check_plan.part_check.category_parameters
        refusal = refusal_message_for(category_parameters) if category_parameters is not None else None
        if refusal is not None:
            outcome, message = refusal
            raise CheckRefused(
                outcome, message, category_parameter_errors=category_parameter_errors_json(category_parameters)
            )
        selections = tuple(
            ParameterSelection(each['parameter_template_id'], each.get('expected_current_value'))
            for each in attributes.get('parameter_selections') or ()
        )
        applied = apply_part_check(
            check_plan.part_check,
            selections,
            attributes.get('photo_action'),
            RememberedParameterMappings(self.plugin.SLUG, label.supplier),
            user,
        )
        record = {
            'checked_at': now_iso8601,
            'checked_by_username': user.get_username(),
            'raw_barcode': label.raw_barcode,
            'parameters_changed': applied.parameters_changed,
            'parameters_not_changed': applied.parameters_not_changed,
            'photo_action': applied.photo_action if applied.photo_to_attach is not None else None,
            'photo_attached': False,
            'notices': applied.notices,
            'category_parameters': applied.category_parameters,
            'identity_conflict_resolutions': [
                recorded_conflict_resolution_json(each, user.get_username(), now_iso8601)
                for each in check_plan.identity_conflict_resolutions
            ],
            **self.extra_record_fields(attributes),
        }
        if check_id:
            record_part_check(check_plan.part.pk, check_id, record)
        logger.info(
            'bingoblin: %s checked part %s: %s parameters changed',
            user.get_username(),
            check_plan.part.pk,
            len(applied.parameters_changed),
        )
        return check_plan, applied, record

    def written_response(self, written, identify_json, check_id) -> Response:
        check_plan, applied, record = written
        if applied.photo_to_attach is not None:
            outcome = attach_product_photo_to_part(
                check_plan.part.pk,
                check_plan.part_check.manufacturer_part_number,
                applied.photo_to_attach,
                self.plugin.product_photo_downloader(),
                which_part='the part',
            )
            record['photo_attached'] = outcome.attached
            if outcome.notice:
                record['notices'] = [*record['notices'], outcome.notice]
            if check_id:
                record_part_check(check_plan.part.pk, check_id, record)
        part = Part.objects.get(pk=check_plan.part.pk)
        return self.response_for(part, record, identify_json, [])

    @staticmethod
    def response_for(part: Part, record: dict, identify_json: dict | None, extra_notices: list[str]) -> Response:
        return Response(
            {
                'outcome': 'checked',
                'message': checked_message(part, record),
                'identify': identify_json,
                'part': part_json(part_record(part)),
                'parameters_changed': record.get('parameters_changed') or [],
                'parameters_not_changed': record.get('parameters_not_changed') or [],
                'photo_action': record.get('photo_action'),
                'photo_attached': bool(record.get('photo_attached')),
                'notices': [*extra_notices, *(record.get('notices') or [])],
                'identity_conflict_resolutions': record.get('identity_conflict_resolutions') or [],
                'category_parameters': record.get('category_parameters'),
            }
        )
