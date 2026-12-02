"""POST /plugin/bingoblin/identify/ and the remembered manufacturer choices endpoints (docs/api/identify.md, with
the receive_plan of docs/api/receive.md and, when check_mode is sent, the check_plan of docs/api/check.md; check_plan
is null without check_mode).

/identify/ takes the same scan input as /scan/ and decodes it again itself, so a client can never declare a garbled
scan good. Every follow-up answer is checked against a fresh DigiKey lookup and the current InvenTree data. The answer
is 200 with an outcome for every DigiKey failure; 400 only for a request that is malformed or not a supported label.
"""

from dataclasses import dataclass, replace

from django.utils import timezone

from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from users.permissions import check_user_role

from ..checking.check_identification import CheckMode
from ..checking.check_plan import add_check_plan_to_identify_json, check_plan_for
from ..receiving.category_parameters import (
    MAXIMUM_CATEGORY_PARAMETER_VALUES,
    SupplierFilledValue,
    category_parameter_plan_for,
    usable_part_category_or_none,
)
from ..receiving.digikey_parameter_fallback import digikey_fallback_asker
from ..receiving.part_parameters import parameter_quantities_for
from ..receiving.django_catalog import DjangoInventreeCatalog, RememberedManufacturerChoices
from ..receiving.identify_label import (
    IdentifyRequest,
    IdentifyResult,
    ParameterTemplateChoice,
    look_up_label_for_identify,
    match_verified_lookup_to_inventree,
)
from ..receiving.identify_response_json import company_json, remembered_choice_json
from ..receiving.inventree_matching import ManufacturerChoice
from ..receiving.mpn_search import (
    CatalogWithoutRememberedChoices,
    MpnSearchSuppliers,
    look_up_manufacturer_part_number,
    plan_supplier_part_options,
)
from ..receiving.receive_plan import ReceivePlan, ReceivePlanKind, identify_response_json_with_receive_plan, receive_plan_for
from ..receiving.remembered_categories import RememberedCategoryChoices
from ..receiving.remembered_parameter_mappings import RememberedParameterMappings
from ..scanner.garbled_scan_detection import MANUFACTURER_PART_NUMBER_RULE, ScanAudit
from ..scanner.scanned_label import BarcodeFormat, ScannedLabel, Supplier, UnrecognizedBarcodeError
from ..suppliers.digikey_api.label_lookup import LabelLookupResult
from ..suppliers.digikey_api.conflict_resolution import ConflictResolutionChoice, RequestedConflictResolution
from .scan_views import ScanRequestSerializer, label_from_scan_request_attributes, scanned_text_of
from .supplier_query import listing_of_every_supplier, supplier_of_request_or_error_response


MAXIMUM_PARAMETER_TEMPLATE_CHOICES = 200
MAXIMUM_CONFLICT_RESOLUTIONS = 10
MAXIMUM_MPN_SUPPLIER_PART_KEYS = 50


class ManufacturerChoiceSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(required=False, min_value=1)
    new_manufacturer = serializers.BooleanField(required=False, default=False)

    def validate(self, attributes):
        has_company = attributes.get('company_id') is not None
        if has_company == bool(attributes.get('new_manufacturer')):
            raise serializers.ValidationError('Send either "company_id", or "new_manufacturer": true.')
        return attributes


class ParameterTemplateChoiceSerializer(serializers.Serializer):
    """parameter_template_id null means: skip this DigiKey parameter, now and on every later receive."""

    digikey_parameter_id = serializers.IntegerField(min_value=0)
    parameter_template_id = serializers.IntegerField(min_value=1, allow_null=True)


class ConflictResolutionSerializer(serializers.Serializer):
    """One row of the blocked card: the conflict kind it resolves, the choice, the chosen value and, for an MPN, the
    "I checked the bag" confirmation. Only the shape is checked here; the rules run against the server's own lookup
    (suppliers/digikey_api/conflict_resolution.py). A typed value must pass the typed MPN character rule."""

    conflict_kind = serializers.CharField(max_length=100)
    choice = serializers.ChoiceField(choices=[each.value for each in ConflictResolutionChoice])
    value = serializers.CharField(max_length=100, allow_blank=True)
    bag_checked = serializers.BooleanField(required=False, default=False)

    def validate(self, attributes):
        value = attributes['value'].strip()
        if (
            attributes['choice'] == ConflictResolutionChoice.TYPED.value
            and value
            and ScanAudit().checked_value(MANUFACTURER_PART_NUMBER_RULE, value) is None
        ):
            raise serializers.ValidationError(
                {'value': f'"{value}" contains characters a manufacturer part number cannot have; type it again.'}
            )
        return {**attributes, 'value': value}


class CategoryParameterValueSerializer(serializers.Serializer):
    """A value typed for one of the category's parameter templates; '' clears the value proposed for it. Only the
    shape is checked here, so a value the template cannot take comes back as that row's error."""

    parameter_template_id = serializers.IntegerField(min_value=1)
    value = serializers.CharField(allow_blank=True, max_length=2000, trim_whitespace=False)


class IdentifyRequestSerializer(ScanRequestSerializer):
    typed_manufacturer_part_number = serializers.CharField(required=False, allow_blank=True, max_length=100)
    digikey_candidate_key = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    narrow_by_manufacturer_name = serializers.CharField(required=False, allow_blank=True, max_length=100)
    manufacturer_choice = ManufacturerChoiceSerializer(required=False, allow_null=True)
    manufacturer_part_choice = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    digikey_variant_product_number = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=100
    )
    parameter_template_choices = ParameterTemplateChoiceSerializer(
        many=True, required=False, allow_null=True, max_length=MAXIMUM_PARAMETER_TEMPLATE_CHOICES
    )
    check_mode = serializers.ChoiceField(choices=[each.value for each in CheckMode], required=False, allow_null=True)
    identity_conflict_resolutions = ConflictResolutionSerializer(
        many=True, required=False, allow_null=True, max_length=MAXIMUM_CONFLICT_RESOLUTIONS
    )
    part_category_id = serializers.JSONField(required=False, allow_null=True)
    category_parameter_values = CategoryParameterValueSerializer(
        many=True, required=False, allow_null=True, max_length=MAXIMUM_CATEGORY_PARAMETER_VALUES
    )
    leave_missing_parameters_empty = serializers.BooleanField(required=False, default=False)
    mpn_manufacturer_key = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=200)
    mpn_data_source_key = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=2000)
    mpn_typed_manufacturer_name = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=100
    )
    mpn_supplier_part_keys = serializers.ListField(
        child=serializers.CharField(max_length=200),
        required=False,
        allow_null=True,
        max_length=MAXIMUM_MPN_SUPPLIER_PART_KEYS,
    )

    def validate_mpn_typed_manufacturer_name(self, value):
        typed = (value or '').strip()
        if any(not character.isprintable() for character in typed):
            raise serializers.ValidationError('The manufacturer name contains characters a name cannot have.')
        return typed

    def validate_typed_manufacturer_part_number(self, value):
        typed = value.strip()
        if typed and ScanAudit().checked_value(MANUFACTURER_PART_NUMBER_RULE, typed) is None:
            raise serializers.ValidationError(
                f'"{typed}" contains characters a manufacturer part number cannot have; type it again.'
            )
        return typed


def _blank_to_none(value: str | None) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def decoded_label_or_error_response(attributes: dict) -> ScannedLabel | Response:
    """The server's own decode of the scan, manual entry or typed MPN, or the 400 response for an unsupported one."""
    try:
        return label_from_scan_request_attributes(attributes)
    except UnrecognizedBarcodeError as error:
        return Response(error.response_body(scanned_text_of(attributes)), status=400)


def identify_request_from_attributes(attributes: dict, label: ScannedLabel, username: str) -> IdentifyRequest:
    manufacturer_choice_attributes = attributes.get('manufacturer_choice')
    return IdentifyRequest(
        label=label,
        typed_manufacturer_part_number=_blank_to_none(attributes.get('typed_manufacturer_part_number')),
        digikey_candidate_key=_blank_to_none(attributes.get('digikey_candidate_key')),
        narrow_by_manufacturer_name=_blank_to_none(attributes.get('narrow_by_manufacturer_name')),
        manufacturer_choice=ManufacturerChoice(
            company_id=manufacturer_choice_attributes.get('company_id'),
            new_manufacturer=bool(manufacturer_choice_attributes.get('new_manufacturer')),
        )
        if manufacturer_choice_attributes
        else None,
        manufacturer_part_choice=attributes.get('manufacturer_part_choice'),
        username=username,
        digikey_variant_product_number=_blank_to_none(attributes.get('digikey_variant_product_number')),
        parameter_template_choices=tuple(
            ParameterTemplateChoice(each['digikey_parameter_id'], each.get('parameter_template_id'))
            for each in attributes.get('parameter_template_choices') or ()
        ),
        conflict_resolutions=tuple(
            RequestedConflictResolution(
                conflict_kind=each['conflict_kind'],
                choice=each['choice'],
                value=each['value'],
                bag_checked=bool(each.get('bag_checked')),
            )
            for each in attributes.get('identity_conflict_resolutions') or ()
        ),
        part_category_id=attributes.get('part_category_id'),
        category_parameter_values=tuple(
            (each['parameter_template_id'], each['value']) for each in attributes.get('category_parameter_values') or ()
        ),
        leave_missing_parameters_empty=bool(attributes.get('leave_missing_parameters_empty')),
        mpn_manufacturer_key=_blank_to_none(attributes.get('mpn_manufacturer_key')),
        mpn_data_source_key=_blank_to_none(attributes.get('mpn_data_source_key')),
        mpn_typed_manufacturer_name=_blank_to_none(attributes.get('mpn_typed_manufacturer_name')),
        mpn_supplier_part_keys=tuple(attributes.get('mpn_supplier_part_keys') or ()),
    )


def look_up_identify_request(
    identify_request: IdentifyRequest, plugin
) -> tuple[IdentifyRequest, IdentifyResult | LabelLookupResult]:
    """Every check before matching: the supplier lookup of a scanned or typed supplier part number, or the search of
    every configured supplier for a typed manufacturer part number. The request returned is the one to match with: an
    MPN search's names the chosen data source's supplier and carries the search report."""
    if identify_request.label.barcode_format is BarcodeFormat.MPN_SEARCH:
        credentials = plugin.digikey_credentials()
        suppliers = MpnSearchSuppliers(
            digikey_client=plugin.digikey_client_provider().client_for(credentials) if credentials else None,
            mouser_client=plugin.mouser_client(),
        )
        return look_up_manufacturer_part_number(
            identify_request, suppliers, lambda supplier: inventree_catalog_for(plugin, supplier)
        )
    return identify_request, look_up_label_for_identify(
        identify_request,
        plugin.digikey_credentials(),
        plugin.digikey_client_provider(),
        plugin.lcsc_client(),
        plugin.mouser_client(),
    )


def catalog_for_identify_request(plugin, identify_request: IdentifyRequest):
    """The catalog of the label's supplier; for a manufacturer part number with no supplier data (typed by hand or
    known only from InvenTree) one that remembers no manufacturer pick, having no supplier manufacturer id."""
    catalog = inventree_catalog_for(plugin, identify_request.label.supplier)
    report = identify_request.mpn_search
    if report is not None and report.data_source_product is None:
        return CatalogWithoutRememberedChoices(catalog)
    return catalog


def with_category_parameters(plan: ReceivePlan | None, identify_request: IdentifyRequest, plugin, may_write: bool):
    """The plan with its category_parameters: for a new part whose category is picked (part_category_id) or
    remembered, while the user may write parameters; the DigiKey fallback is asked only for a non-DigiKey label."""
    if plan is None or plan.kind is not ReceivePlanKind.NEW_PART or not may_write:
        return plan
    category = usable_part_category_or_none(identify_request.part_category_id) or plan.remembered_category
    if category is None:
        return plan
    supplier_filled = {
        each.template.pk: SupplierFilledValue(each.value, each.digikey_parameter.parameter_text)
        for each in plan.part_parameters.entries
        if each.will_fill
    }
    category_parameters = category_parameter_plan_for(
        category,
        supplier_filled,
        set(),
        dict(identify_request.category_parameter_values),
        leave_missing_empty=identify_request.leave_missing_parameters_empty,
        digikey_fallback_for=digikey_fallback_asker(
            plugin,
            supplier=plan.label.supplier,
            manufacturer_part_number=plan.component.manufacturer_part_number,
            supplier_manufacturer_name=plan.component.digikey_manufacturer_name,
            inventree_manufacturer_company_id=plan.manufacturer.company_id if plan.manufacturer else None,
        ),
        quantities=parameter_quantities_for(plugin.SLUG),
    )
    return replace(plan, category_parameters=category_parameters)


def receive_plan_for_request(result: IdentifyResult, identify_request: IdentifyRequest, plugin, user):
    """The receive plan with the plugin's settings, its remembered choices, the user's part parameter rights and the
    category's parameter templates (receiving/category_parameters.py); for an MPN search, what each "also add as a
    supplier part" option would do."""
    may_write_part_parameters = check_user_role(user, 'part', 'change')
    mpn_supplier_parts = ()
    if result.mpn_search is not None and result.match is not None:
        chosen_part = result.match.chosen_part
        mpn_supplier_parts = plan_supplier_part_options(
            result.mpn_search,
            chosen_part.manufacturer_part_id if chosen_part is not None else None,
            lambda supplier: inventree_catalog_for(plugin, supplier),
        )
    plan = receive_plan_for(
        result,
        RememberedCategoryChoices(plugin.SLUG, result.label.supplier),
        identify_request.digikey_variant_product_number,
        download_part_photos=plugin.download_part_photos_setting(),
        remembered_parameter_mappings=RememberedParameterMappings(plugin.SLUG, result.label.supplier),
        parameter_template_choices=identify_request.parameter_template_choices,
        may_write_part_parameters=may_write_part_parameters,
        may_view_stock=check_user_role(user, 'stock', 'view'),
        picked_part_category=usable_part_category_or_none(identify_request.part_category_id),
        mpn_supplier_parts=mpn_supplier_parts,
    )
    return with_category_parameters(plan, identify_request, plugin, may_write_part_parameters)


def inventree_catalog_for(plugin, supplier: Supplier) -> DjangoInventreeCatalog:
    """The catalog of the label's supplier: its supplier company and its remembered manufacturer choices."""
    return DjangoInventreeCatalog(
        RememberedManufacturerChoices(plugin.SLUG, supplier), plugin.supplier_company_setting(supplier)
    )


class IdentifyLabelView(APIView):
    """plugin is the BinGoblinPlugin instance, passed by setup_urls through as_view(plugin=...)."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        identify_request = IdentifyRequestSerializer(data=request.data)
        identify_request.is_valid(raise_exception=True)
        identified = identified_for_attributes(self.plugin, identify_request.validated_data, request.user)
        return identified if isinstance(identified, Response) else Response(identified.identify_json)


@dataclass(frozen=True)
class Identified:
    """What /identify/ answers (identify_json) and what it was built from; check_plan is None without check_mode."""

    identify_request: IdentifyRequest
    result: IdentifyResult
    check_plan: object
    identify_json: dict


def identified_for_attributes(plugin, attributes: dict, user) -> Identified | Response:
    """The whole of /identify/ for validated request attributes: decode, look up, match, plan; the 400 response for a
    scan that is not a supported label. Writes nothing."""
    label = decoded_label_or_error_response(attributes)
    if isinstance(label, Response):
        return label
    identify_request = identify_request_from_attributes(attributes, label, user.get_username())
    identify_request, looked_up = look_up_identify_request(identify_request, plugin)
    if isinstance(looked_up, IdentifyResult):
        result = looked_up
    else:
        result = match_verified_lookup_to_inventree(
            identify_request,
            looked_up,
            catalog_for_identify_request(plugin, identify_request),
            timezone.now().isoformat(),
        )
    plan = receive_plan_for_request(result, identify_request, plugin, user)
    identify_json = identify_response_json_with_receive_plan(result, plan)
    check_mode = attributes.get('check_mode')
    check_plan = check_plan_for(result, identify_request, CheckMode(check_mode), plugin, user) if check_mode else None
    return Identified(identify_request, result, check_plan, add_check_plan_to_identify_json(identify_json, check_plan))


def remembered_choice_listing_json(choice, catalog: DjangoInventreeCatalog) -> dict:
    company = catalog.company(choice.company_id)
    return {
        **remembered_choice_json(choice),
        'company': company_json(company),
        'company_is_usable_manufacturer': bool(company and company.is_manufacturer),
    }


class RememberedManufacturerChoiceListView(APIView):
    """GET: every remembered choice of every supplier, with its supplier, its company (null when deleted) and whether
    it would still be applied."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        def listing_of(supplier: Supplier) -> list[dict]:
            remembered_choices = RememberedManufacturerChoices(self.plugin.SLUG, supplier)
            catalog = DjangoInventreeCatalog(remembered_choices, None)
            return [remembered_choice_listing_json(each, catalog) for each in remembered_choices.all_choices()]

        return Response({'remembered_manufacturer_choices': listing_of_every_supplier(listing_of)})


class RememberedManufacturerChoiceDetailView(APIView):
    """DELETE: forget the choice for one manufacturer id of the ?supplier= (DigiKey without it); 204, or 404 when
    none was remembered."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def delete(self, request, digikey_manufacturer_id: int, *args, **kwargs):
        supplier = supplier_of_request_or_error_response(request)
        if isinstance(supplier, Response):
            return supplier
        if RememberedManufacturerChoices(self.plugin.SLUG, supplier).forget(digikey_manufacturer_id):
            return Response(status=204)
        return Response(
            {
                'error': f'No manufacturer choice is remembered for {supplier.value} manufacturer id '
                f'{digikey_manufacturer_id}.'
            },
            status=404,
        )

