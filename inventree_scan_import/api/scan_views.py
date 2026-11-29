"""POST /plugin/scan-import/scan/: decode a scanner line, or a hand-typed supplier SKU, into label fields."""

from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..scanner.identify import decode_scanned_barcode, label_from_manually_entered_sku
from ..scanner.scanned_label import Supplier, UnrecognizedBarcodeError


class ScanRequestSerializer(serializers.Serializer):
    """Exactly one of: barcode (scanner input), or supplier + supplier_sku (manual fallback)."""

    barcode = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    supplier = serializers.ChoiceField(choices=[each.value for each in Supplier], required=False)
    supplier_sku = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attributes):
        has_barcode = 'barcode' in attributes
        has_manual_entry = 'supplier' in attributes or 'supplier_sku' in attributes
        if has_barcode == has_manual_entry:
            raise serializers.ValidationError('Send either "barcode", or "supplier" with "supplier_sku".')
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
            if 'barcode' in attributes:
                label = decode_scanned_barcode(attributes['barcode'])
            else:
                label = label_from_manually_entered_sku(
                    Supplier(attributes['supplier']), attributes['supplier_sku']
                )
        except UnrecognizedBarcodeError as error:
            return Response(
                {
                    'error': str(error),
                    'raw_barcode': attributes.get('barcode', attributes.get('supplier_sku', '')),
                },
                status=400,
            )

        return Response({'label': label.as_json_dict()})
