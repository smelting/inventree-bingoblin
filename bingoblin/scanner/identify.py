"""Entry point: turn one scanner line (or a hand-typed supplier SKU) into a ScannedLabel.

An ISO/IEC 15434 label is tried as DigiKey, then Mouser, then as TI's own 2D label (scanner/ti.py), which is received
as a DigiKey part.

A short code of letters, digits and hyphens that no supplier label has the shape of (the one-dimensional barcodes on
a reel, such as LCSC reels' X plus 8 digits and AL plus 6 digits) is refused as not a supplier label, never read as a
part number: the user types the supplier part number instead. For those two LCSC reel shapes the page preselects
LCSC for that.
"""

import re

from . import digikey, lcsc, mouser, ti
from .iso15434 import looks_like_iso15434_envelope, parse_iso15434_envelope
from .garbled_scan_detection import MANUFACTURER_PART_NUMBER_RULE, ScanAudit
from .keyboard_wedge_normalization import normalize_keyboard_wedge_scan
from .scanned_label import BarcodeFormat, ScannedLabel, Supplier, UnrecognizedBarcodeError

SHORT_ONE_DIMENSIONAL_CODE = re.compile(r'[A-Za-z0-9\-]{1,40}')
LCSC_REEL_CODE = re.compile(r'X\d{8}|AL\d{6}')
NOT_A_SUPPLIER_LABEL_MESSAGE = (
    'This barcode is not a supplier label; type the part number (e.g. LCSC C-number) instead. '
    'A short one-dimensional code such as "{code}" (a reel or warehouse code, say) is never read as a part number.'
)


def decode_scanned_barcode(typed_text: str) -> ScannedLabel:
    """Raises UnrecognizedBarcodeError with an operator-facing message for anything unsupported."""
    normalized_scan = normalize_keyboard_wedge_scan(typed_text)
    if not normalized_scan:
        raise UnrecognizedBarcodeError('The scan was empty.')

    if looks_like_iso15434_envelope(normalized_scan):
        envelope = parse_iso15434_envelope(normalized_scan)
        if digikey.envelope_is_digikey(envelope):
            return digikey.parse_digikey_envelope(normalized_scan, envelope)
        if mouser.envelope_is_mouser(envelope):
            return mouser.parse_mouser_envelope(normalized_scan, envelope)
        if ti.envelope_is_ti(envelope):
            return ti.parse_ti_envelope(normalized_scan, envelope)
        raise UnrecognizedBarcodeError(
            'This ISO/IEC 15434 label is neither a DigiKey nor a Mouser label, nor a TI 2D label; enter the supplier '
            'part number by hand.'
        )

    if digikey.is_digikey_part_number(normalized_scan):
        return digikey.parse_digikey_part_number_barcode(normalized_scan)

    if lcsc.looks_like_lcsc_qr_code(normalized_scan):
        return lcsc.parse_lcsc_qr_code(normalized_scan)

    if SHORT_ONE_DIMENSIONAL_CODE.fullmatch(normalized_scan):
        raise UnrecognizedBarcodeError(
            NOT_A_SUPPLIER_LABEL_MESSAGE.format(code=normalized_scan),
            not_a_supplier_label=True,
            suggested_manual_supplier=Supplier.LCSC if LCSC_REEL_CODE.fullmatch(normalized_scan) else None,
        )

    raise UnrecognizedBarcodeError(
        f'"{normalized_scan[:60]}" is not a recognized supplier label. Scan the 2D code on the bag, '
        'or enter the supplier part number by hand.'
    )


def label_from_manually_entered_sku(supplier: Supplier, supplier_sku: str) -> ScannedLabel:
    """An LCSC part number must be C followed by digits (a typed lower-case c is read as C); anything else is refused,
    since only a valid one is looked up."""
    cleaned_sku = supplier_sku.strip()
    if not cleaned_sku:
        raise UnrecognizedBarcodeError('Enter a supplier part number.')
    if supplier is Supplier.LCSC:
        cleaned_sku = cleaned_sku[0].upper() + cleaned_sku[1:]
        if not lcsc.LCSC_PART_NUMBER_PATTERN.fullmatch(cleaned_sku):
            raise UnrecognizedBarcodeError(
                f'"{supplier_sku.strip()}" is not an LCSC part number: those are C followed by digits, like C17168.'
            )
    warnings = ()
    if supplier is Supplier.DIGIKEY and not digikey.is_digikey_part_number(cleaned_sku):
        warnings = (f'"{cleaned_sku}" does not end in -ND, the form every DigiKey part number has.',)
    return ScannedLabel(
        raw_barcode=cleaned_sku,
        supplier=supplier,
        barcode_format=BarcodeFormat.MANUAL_ENTRY,
        supplier_sku=cleaned_sku,
        warnings=warnings,
    )


def label_for_manufacturer_part_number_search(typed_manufacturer_part_number: str) -> ScannedLabel:
    """A typed manufacturer part number to search every configured supplier for (receiving/mpn_search.py). Its
    supplier is nominal (DigiKey) until a data source is chosen; it never carries a supplier part number, lot or
    quantity, so no receipt key and no duplicate-bag check apply to it."""
    cleaned = typed_manufacturer_part_number.strip()
    if not cleaned:
        raise UnrecognizedBarcodeError('Enter a manufacturer part number.')
    if ScanAudit().checked_value(MANUFACTURER_PART_NUMBER_RULE, cleaned) is None:
        raise UnrecognizedBarcodeError(
            f'"{cleaned}" contains characters a manufacturer part number cannot have; type it again.'
        )
    return ScannedLabel(
        raw_barcode=cleaned,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.MPN_SEARCH,
        manufacturer_part_number=cleaned,
    )
