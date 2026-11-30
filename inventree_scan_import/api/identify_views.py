"""POST /plugin/scan-import/identify/ and the remembered manufacturer choices endpoints (docs/milestone_2_api.md).

/identify/ takes the same scan input as /scan/ and decodes it again itself, so a client can never declare a garbled
scan good. Every follow-up answer is checked against a fresh DigiKey lookup and the current InvenTree data. The answer
is 200 with an outcome for every DigiKey failure; 400 only for a request that is malformed or not a supported label.
"""

from django.utils import timezone

from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..receiving.django_catalog import DjangoInventreeCatalog, RememberedManufacturerChoices
from ..receiving.identify_label import IdentifyRequest, identify_label
from ..receiving.identify_response_json import company_json, identify_result_json, remembered_choice_json
from ..receiving.inventree_matching import ManufacturerChoice
from ..scanner.garbled_scan_detection import MANUFACTURER_PART_NUMBER_RULE, ScanAudit
from ..scanner.identify import decode_scanned_barcode, label_from_manually_entered_sku
from ..scanner.scanned_label import Supplier, UnrecognizedBarcodeError
from .scan_views import ScanRequestSerializer


class ManufacturerChoiceSerializer(serializers.Serializer):
    company_id = serializers.IntegerField(required=False, min_value=1)
    new_manufacturer = serializers.BooleanField(required=False, default=False)

    def validate(self, attributes):
        has_company = attributes.get('company_id') is not None
        if has_company == bool(attributes.get('new_manufacturer')):
            raise serializers.ValidationError('Send either "company_id", or "new_manufacturer": true.')
        return attributes


class IdentifyRequestSerializer(ScanRequestSerializer):
    typed_manufacturer_part_number = serializers.CharField(required=False, allow_blank=True, max_length=100)
    digikey_candidate_key = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    narrow_by_manufacturer_name = serializers.CharField(required=False, allow_blank=True, max_length=100)
    manufacturer_choice = ManufacturerChoiceSerializer(required=False, allow_null=True)
    manufacturer_part_choice = serializers.IntegerField(required=False, allow_null=True, min_value=1)

    def validate_typed_manufacturer_part_number(self, value):
        typed = value.strip()
        if typed and ScanAudit().checked_value(MANUFACTURER_PART_NUMBER_RULE, typed) is None:
            raise serializers.ValidationError(
                f'"{typed}" contains characters a manufacturer part number cannot have; type it again.'
            )
        return typed


def _blank_to_none(value: str | None) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


class IdentifyLabelView(APIView):
    """plugin is the ScanImportPlugin instance, passed by setup_urls through as_view(plugin=...)."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        identify_request = IdentifyRequestSerializer(data=request.data)
        identify_request.is_valid(raise_exception=True)
        attributes = identify_request.validated_data
        try:
            if 'barcode' in attributes:
                label = decode_scanned_barcode(attributes['barcode'])
            else:
                label = label_from_manually_entered_sku(Supplier(attributes['supplier']), attributes['supplier_sku'])
        except UnrecognizedBarcodeError as error:
            return Response(
                {'error': str(error), 'raw_barcode': attributes.get('barcode', attributes.get('supplier_sku', ''))},
                status=400,
            )

        manufacturer_choice_attributes = attributes.get('manufacturer_choice')
        result = identify_label(
            IdentifyRequest(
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
                username=request.user.get_username(),
            ),
            credentials=self.plugin.digikey_credentials(),
            client_provider=self.plugin.digikey_client_provider(),
            catalog=DjangoInventreeCatalog(
                RememberedManufacturerChoices(self.plugin.SLUG), self.plugin.digikey_supplier_company_setting()
            ),
            now_iso8601=timezone.now().isoformat(),
        )
        return Response(identify_result_json(result))


def remembered_choice_listing_json(choice, catalog: DjangoInventreeCatalog) -> dict:
    company = catalog.company(choice.company_id)
    return {
        **remembered_choice_json(choice),
        'company': company_json(company),
        'company_is_usable_manufacturer': bool(company and company.is_manufacturer),
    }


class RememberedManufacturerChoiceListView(APIView):
    """GET: every remembered choice with its company (null when deleted) and whether it would still be applied."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        remembered_choices = RememberedManufacturerChoices(self.plugin.SLUG)
        catalog = DjangoInventreeCatalog(remembered_choices, None)
        return Response(
            {
                'remembered_manufacturer_choices': [
                    remembered_choice_listing_json(each, catalog) for each in remembered_choices.all_choices()
                ]
            }
        )


class RememberedManufacturerChoiceDetailView(APIView):
    """DELETE: forget the choice for one DigiKey manufacturer id; 204, or 404 when none was remembered."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def delete(self, request, digikey_manufacturer_id: int, *args, **kwargs):
        if RememberedManufacturerChoices(self.plugin.SLUG).forget(digikey_manufacturer_id):
            return Response(status=204)
        return Response(
            {'error': f'No manufacturer choice is remembered for DigiKey manufacturer id {digikey_manufacturer_id}.'},
            status=404,
        )

