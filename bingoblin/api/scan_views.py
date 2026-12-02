"""POST /plugin/bingoblin/scan/: decode a scanner line, or a hand-typed supplier SKU, into label fields."""

from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..scanner.identify import (
    decode_scanned_barcode,
    label_for_manufacturer_part_number_search,
    label_from_manually_entered_sku,
)
from ..scanner.scanned_label import ScannedLabel, Supplier, UnrecognizedBarcodeError


class ScanRequestSerializer(serializers.Serializer):
    """Exactly one of: barcode (scanner input), supplier + supplier_sku (manual fallback), or manufacturer_part_number
    (a typed MPN searched at every configured supplier)."""

    barcode = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    supplier = serializers.ChoiceField(choices=[each.value for each in Supplier], required=False)
    supplier_sku = serializers.CharField(required=False, allow_blank=True)
    manufacturer_part_number = serializers.CharField(required=False, allow_blank=True, max_length=100)

    def validate(self, attributes):
        has_barcode = 'barcode' in attributes
        has_manual_entry = 'supplier' in attributes or 'supplier_sku' in attributes
        has_manufacturer_part_number = 'manufacturer_part_number' in attributes
        if has_barcode + has_manual_entry + has_manufacturer_part_number != 1:
            raise serializers.ValidationError(
                'Send either "barcode", or "supplier" with "supplier_sku", or "manufacturer_part_number".'
            )
        if has_manual_entry and not ('supplier' in attributes and 'supplier_sku' in attributes):
            raise serializers.ValidationError('Manual entry needs both "supplier" and "supplier_sku".')
        return attributes


class ScanBarcodeView(APIView):
    """200 with the decoded label, or 400 with an operator-facing error that echoes what was scanned."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        scan_request = ScanRequestSerializer(data=request.data)
        scan_request.is_valid(raise_exception=True)
        attributes = scan_request.validated_data

        try:
            label = label_from_scan_request_attributes(attributes)
        except UnrecognizedBarcodeError as error:
            return Response(error.response_body(scanned_text_of(attributes)), status=400)

        return Response({'label': label.as_json_dict()})


def label_from_scan_request_attributes(attributes: dict) -> ScannedLabel:
    """Raises UnrecognizedBarcodeError for a scan, part number or MPN that cannot be looked up."""
    if 'barcode' in attributes:
        return decode_scanned_barcode(attributes['barcode'])
    if 'manufacturer_part_number' in attributes:
        return label_for_manufacturer_part_number_search(attributes['manufacturer_part_number'])
    return label_from_manually_entered_sku(Supplier(attributes['supplier']), attributes['supplier_sku'])


def scanned_text_of(attributes: dict) -> str:
    return attributes.get('barcode', attributes.get('supplier_sku', attributes.get('manufacturer_part_number', '')))
