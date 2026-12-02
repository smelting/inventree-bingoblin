"""The part page panel "Fill from supplier" (docs/api/part-fill.md): GET /plugin/bingoblin/part-fill/<part_id>/,
POST .../preview/ and POST .../apply/.

The panel is Part check without a scan: the source (checking/part_fill_sources.py) is decided on the server from the
part's own supplier and manufacturer parts and turned into the scan fields a scan card would send; the browser only
names which of the part's sources it wants (source_key, the default when absent) and its ticks. Preview is /identify/
with check_mode part_check, Apply is /part-check/ with expected_part_id set to the page's part: the same lookup,
matching, part check plan, writes and metadata record (with fill_source and filled_on_part_page added). Anything that
does not name this very part for certain is refused and shows nothing.

Permissions: part.view for the sources and Preview (403 without), part.change for Apply (permission_denied, as for a
part check). DigiKey's daily quota: Preview does not ask DigiKey while fewer than DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE
requests are left today (the reserve kept for identifying bags), so opening previews never eats the scanning budget;
Apply, which completes a preview the user already started, is not held back.
"""

from part.models import Part
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from users.permissions import check_user_role

from ..checking.check_plan import CheckPlan
from ..checking.part_fill_sources import (
    FillSource,
    FillSourceKind,
    PartFillSources,
    fill_source_json,
    part_fill_sources_json,
    part_fill_sources_of_part,
    scan_attributes_of,
)
from ..receiving.digikey_parameter_fallback import DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE
from ..receiving.django_catalog import part_record
from ..receiving.identify_response_json import part_json
from .check_views import CheckRefused, PartCheckView, refused_response
from .identify_views import IdentifyRequestSerializer, identified_for_attributes, inventree_catalog_for

PREVIEW_FIELDS_TAKEN_FROM_BROWSER = (
    'parameter_template_choices',
    'category_parameter_values',
    'leave_missing_parameters_empty',
    'mpn_data_source_key',
)
APPLY_FIELDS_TAKEN_FROM_BROWSER = (*PREVIEW_FIELDS_TAKEN_FROM_BROWSER, 'check_id', 'parameter_selections', 'photo_action')
PART_VIEW_NEEDED_MESSAGE = 'You need the InvenTree permission part.view to fill a part from its supplier.'


def part_fill_sources_for(plugin, part: Part) -> PartFillSources:
    return part_fill_sources_of_part(part, lambda supplier: inventree_catalog_for(plugin, supplier).digikey_supplier())


def part_or_refusal_response(request, part_id: int) -> Part | Response:
    if not check_user_role(request.user, 'part', 'view'):
        return Response({'error': PART_VIEW_NEEDED_MESSAGE, 'missing_permissions': ['part.view']}, status=403)
    part = Part.objects.filter(pk=part_id).first()
    if part is None:
        return Response({'error': f'InvenTree has no part {part_id}.'}, status=404)
    return part


def chosen_source_or_refusal(sources: PartFillSources, source_key: str | None) -> FillSource | CheckRefused:
    """The source the browser named, else the default; refused when the key is not one of the part's sources now or
    when there is no default to fall back on."""
    if (source_key or '').strip():
        source = sources.source_with_key(source_key)
        if source is None:
            return CheckRefused(
                'source_invalid',
                'That supplier or manufacturer part is no longer one of this part\'s, so nothing was looked up. Reload '
                'the panel and pick again.',
            )
        return source
    if sources.default is None:
        return CheckRefused('source_needed', sources.default_reason)
    return sources.default


def digikey_reserve_refusal(plugin, source: FillSource) -> CheckRefused | None:
    if not source.asks_digikey:
        return None
    credentials = plugin.digikey_credentials()
    if credentials is None:
        return None
    rate_limit = plugin.digikey_client_provider().client_for(credentials).last_rate_limit
    daily_remaining = rate_limit.daily_remaining if rate_limit is not None else None
    if daily_remaining is None or daily_remaining >= DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE:
        return None
    return CheckRefused(
        'quota_reserve',
        f'DigiKey was not asked: only {daily_remaining} DigiKey requests are left today, kept for identifying bags. '
        'Try again tomorrow, or pick a Mouser or LCSC supplier part.',
    )


def no_supplier_data_refusal(identify_request, source: FillSource) -> CheckRefused | None:
    """A manufacturer part number that no supplier lists under this part's manufacturer has no data to fill from."""
    report = identify_request.mpn_search
    if report is None or report.data_source_product is not None:
        return None
    manufacturer_part = source.manufacturer_part
    searched = ' '.join(each.message for each in report.sources if each.supplier.value != 'LCSC')
    return CheckRefused(
        'no_supplier_data',
        f'No supplier lists {manufacturer_part.manufacturer_part_number} by {manufacturer_part.manufacturer.name}, so '
        f'there is nothing to fill from. {searched} If a supplier names the manufacturer differently, add that '
        'supplier\'s part to this part in InvenTree and fill from it.',
    )


def other_part_refusal(check_plan: CheckPlan | None, result_message: str, part: Part, source: FillSource) -> CheckRefused | None:
    """None when the check plan names this very part and can be applied as far as identity goes."""
    if check_plan is None:
        return CheckRefused(
            'not_identified',
            f'BinGoblin could not identify the product of {source.title} for certain, so nothing is offered: '
            f'{result_message}',
        )
    if check_plan.identification.offer_receive:
        return CheckRefused(
            'other_part',
            f'The product of {source.title} is not this part\'s manufacturer part in InvenTree, so nothing is '
            'offered. Check the part\'s manufacturer part and its supplier parts in InvenTree.',
        )
    if check_plan.part is not None and check_plan.part.pk != part.pk:
        return CheckRefused(
            'other_part',
            f'{source.title} identifies InvenTree part "{check_plan.part.full_name}" (part {check_plan.part.pk}), not '
            'this part, so nothing is offered. Correct the supplier or manufacturer parts in InvenTree.',
        )
    if check_plan.blocked_reason:
        return CheckRefused('not_checkable', check_plan.blocked_reason)
    return None


def request_data_for_source(request_data, source: FillSource, part: Part, taken_fields: tuple[str, ...]) -> dict:
    """Only the browser's ticks and picks, plus the scan fields of the server's own source and this part's id."""
    taken = {name: request_data[name] for name in taken_fields if name in request_data}
    return {**taken, **scan_attributes_of(source), 'expected_part_id': part.pk}


def matched_product_message(identify_json: dict, source: FillSource, fallback: str) -> str:
    """Which supplier product the source named, in the panel's words (the identity check's own words speak of a
    label)."""
    product = (identify_json.get('digikey') or {}).get('product')
    if not product:
        return fallback
    named = f'{product["manufacturer_name"]} {product["manufacturer_part_number"]}'
    if source.kind is FillSourceKind.SUPPLIER_PART:
        return f'{source.supplier.value} part number {source.sku} is {named}.'
    data_source_supplier = (identify_json.get('mpn_search') or {}).get('data_source_supplier') or 'A supplier'
    manufacturer_part = source.manufacturer_part
    return (
        f'{data_source_supplier} lists {named}, the manufacturer part number {manufacturer_part.manufacturer_part_number} '
        f'of this part\'s manufacturer {manufacturer_part.manufacturer.name}.'
    )


def source_key_of(request_data) -> str | None:
    value = request_data.get('source_key')
    return value if isinstance(value, str) else None


class PartFillSourcesView(APIView):
    """GET: the part's sources and the default. Asks no supplier and writes nothing."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, part_id: int, *args, **kwargs):
        part = part_or_refusal_response(request, part_id)
        if isinstance(part, Response):
            return part
        may_change = check_user_role(request.user, 'part', 'change')
        return Response(
            {
                'part': part_json(part_record(part)),
                **part_fill_sources_json(part_fill_sources_for(self.plugin, part)),
                'missing_permissions': [] if may_change else ['part.change'],
            }
        )


class PartFillPreviewView(APIView):
    """POST: what Apply would write, exactly as a part check card shows it; outcome previewed, or a refusal."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, part_id: int, *args, **kwargs):
        part = part_or_refusal_response(request, part_id)
        if isinstance(part, Response):
            return part
        source = chosen_source_or_refusal(part_fill_sources_for(self.plugin, part), source_key_of(request.data))
        if isinstance(source, CheckRefused):
            return refused_response(None, source.outcome, source.message, source=None)
        refusal = digikey_reserve_refusal(self.plugin, source)
        if refusal is not None:
            return refused_response(None, refusal.outcome, refusal.message, source=fill_source_json(source))
        data = request_data_for_source(request.data, source, part, PREVIEW_FIELDS_TAKEN_FROM_BROWSER)
        identify_request = IdentifyRequestSerializer(data={**data, 'check_mode': 'part_check'})
        identify_request.is_valid(raise_exception=True)
        identified = identified_for_attributes(self.plugin, identify_request.validated_data, request.user)
        if isinstance(identified, Response):
            return refused_response(None, 'source_invalid', str(identified.data.get('error', identified.data)), source=fill_source_json(source))
        identify_json = identified.identify_json
        refusal = no_supplier_data_refusal(identified.identify_request, source) or other_part_refusal(
            identified.check_plan, identified.result.message, part, source
        )
        if refusal is not None:
            identify_json['check_plan'] = None
            return refused_response(identify_json, refusal.outcome, refusal.message, source=fill_source_json(source))
        return Response(
            {
                'outcome': 'previewed',
                'message': matched_product_message(
                    identify_json, source, identified.result.lookup.identity_check.explanation
                ),
                'identify': identify_json,
                'source': fill_source_json(source),
            }
        )


class PartFillApplyView(PartCheckView):
    """POST: Part check's Apply for the page's part, from the same source the preview used (source_key)."""

    fill_source: FillSource | None = None
    page_part: Part | None = None

    def request_data(self, request, **kwargs) -> dict | Response:
        part = part_or_refusal_response(request, kwargs['part_id'])
        if isinstance(part, Response):
            return part
        source = chosen_source_or_refusal(part_fill_sources_for(self.plugin, part), source_key_of(request.data))
        if isinstance(source, CheckRefused):
            return refused_response(None, source.outcome, source.message)
        self.fill_source = source
        self.page_part = part
        return request_data_for_source(request.data, source, part, APPLY_FIELDS_TAKEN_FROM_BROWSER)

    def refusal_after_lookup(self, identify_request) -> CheckRefused | None:
        return no_supplier_data_refusal(identify_request, self.fill_source)

    def check_identified_part(self, attributes: dict, result, check_plan: CheckPlan | None) -> None:
        refusal = other_part_refusal(check_plan, result.message, self.page_part, self.fill_source)
        if refusal is not None:
            raise refusal
        super().check_identified_part(attributes, result, check_plan)

    def extra_record_fields(self, attributes: dict) -> dict:
        source = self.fill_source
        return {
            'filled_on_part_page': True,
            'fill_source': {
                'key': source.key,
                'kind': source.kind.value,
                'supplier': source.supplier.value if source.supplier is not None else None,
                'sku': source.sku or None,
                'manufacturer_part_number': source.manufacturer_part.manufacturer_part_number
                if source.kind is FillSourceKind.MANUFACTURER_PART_NUMBER
                else None,
            },
        }
