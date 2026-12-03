"""What a scanned supplier label says about the package, and nothing more."""

from dataclasses import dataclass, field
from enum import StrEnum


class Supplier(StrEnum):
    DIGIKEY = 'DigiKey'
    MOUSER = 'Mouser'
    LCSC = 'LCSC'


class BarcodeFormat(StrEnum):
    ISO15434_WITH_SEPARATORS = 'iso15434'
    ISO15434_SEPARATORS_LOST = 'iso15434_separators_lost'
    SUPPLIER_SKU_ONLY = 'supplier_sku_only'
    LCSC_QR_CODE = 'lcsc_qr_code'
    MANUAL_ENTRY = 'manual_entry'
    MPN_SEARCH = 'mpn_search'
    TI_2D_LABEL = 'ti_2d_label'


class UnrecognizedBarcodeError(ValueError):
    """The scan matches no supported supplier label; the message tells the operator what to do.

    not_a_supplier_label marks a short one-dimensional code (a reel or warehouse code, say) that no supplier label
    has the shape of, and suggested_manual_supplier the supplier whose part number the user most likely has to type
    instead (the page preselects it for manual entry), or None. Neither is ever used to identify anything."""

    def __init__(
        self, message: str, not_a_supplier_label: bool = False, suggested_manual_supplier: 'Supplier | None' = None
    ):
        super().__init__(message)
        self.not_a_supplier_label = not_a_supplier_label
        self.suggested_manual_supplier = suggested_manual_supplier

    def response_body(self, raw_barcode: str) -> dict:
        body = {'error': str(self), 'raw_barcode': raw_barcode}
        if self.not_a_supplier_label:
            body['not_a_supplier_label'] = True
            body['suggested_manual_supplier'] = (
                self.suggested_manual_supplier.value if self.suggested_manual_supplier else None
            )
        return body


@dataclass(frozen=True)
class DataIdentifierField:
    """One ANSI MH10.8.2 field: identifier is up to three digits plus one letter (P, 1P, 30P are distinct)."""

    identifier: str
    value: str


@dataclass(frozen=True)
class ScannedLabel:
    """Fields read off one label; None means the label does not carry it, never a guess."""

    raw_barcode: str
    supplier: Supplier
    barcode_format: BarcodeFormat
    supplier_sku: str | None = None
    manufacturer_part_number: str | None = None
    manufacturer_name: str | None = None
    quantity: int | None = None
    lot_code: str | None = None
    date_code: str | None = None
    country_of_origin: str | None = None
    customer_part_number: str | None = None
    customer_purchase_order: str | None = None
    supplier_sales_order: str | None = None
    supplier_invoice: str | None = None
    data_identifier_fields: tuple[DataIdentifierField, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)
    scan_is_garbled: bool = False

    def as_json_dict(self) -> dict:
        return {
            'raw_barcode': self.raw_barcode,
            'supplier': self.supplier.value,
            'barcode_format': self.barcode_format.value,
            'supplier_sku': self.supplier_sku,
            'manufacturer_part_number': self.manufacturer_part_number,
            'manufacturer_name': self.manufacturer_name,
            'quantity': self.quantity,
            'lot_code': self.lot_code,
            'date_code': self.date_code,
            'country_of_origin': self.country_of_origin,
            'customer_part_number': self.customer_part_number,
            'customer_purchase_order': self.customer_purchase_order,
            'supplier_sales_order': self.supplier_sales_order,
            'supplier_invoice': self.supplier_invoice,
            'data_identifier_fields': [
                {'identifier': each.identifier, 'value': each.value}
                for each in self.data_identifier_fields
            ],
            'warnings': list(self.warnings),
            'scan_is_garbled': self.scan_is_garbled,
        }
