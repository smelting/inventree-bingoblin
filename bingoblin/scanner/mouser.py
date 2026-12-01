"""Mouser bag labels: the 2D code is ISO/IEC 15434 format 06 with ANSI MH10.8.2 data identifiers.

Mouser field meanings: K the customer's purchase order and 14K its line; 1P the manufacturer part number; Q the
quantity; 11K Mouser's sales order; 4L the country of origin; 1V the manufacturer's name (often short, "TI" for Texas
Instruments); optionally 10D (or 9D) a date code and 1T a lot. P, when present, is kept apart from 1P: it is the Mouser
part number only when it has Mouser's form (a 2 to 4 digit manufacturer prefix, a hyphen, then the rest, like
595-TCAN332DR), and the customer's own part number otherwise. A Mouser label does not need P: the part is then found
by its manufacturer part number.

A format-06 label is read as Mouser when it carries 1P and 11K and none of DigiKey's markers (11Z, 30P, 1K, 10K, or
a -ND part number, which envelope_is_digikey checks first). Another distributor printing the same ECIA shape would be
read as Mouser too; its lookup then finds nothing or the label-versus-Mouser check stops it. An identifier outside
KNOWN_MOUSER_IDENTIFIERS, a repeated identifier with two values or a missing Q marks the scan garbled. A Mouser scan
whose separators were lost is refused: without them Mouser's fields have no fixed boundaries to recover them by.
"""

import re

from .garbled_scan_detection import (
    COUNTRY_RULE,
    DATE_CODE_10D_FIELD_LABEL,
    DATE_CODE_9D_FIELD_LABEL,
    LOT_CODE_RULE,
    MANUFACTURER_PART_NUMBER_RULE,
    ScanAudit,
)
from .digikey import parse_label_quantity, single_value_per_identifier
from .iso15434 import Iso15434Envelope
from .scanned_label import BarcodeFormat, DataIdentifierField, ScannedLabel, Supplier, UnrecognizedBarcodeError

MOUSER_PART_NUMBER_PATTERN = re.compile(r'\d{2,4}-\S+')
MOUSER_ORDER_LINE_IDENTIFIER = '14K'
KNOWN_MOUSER_IDENTIFIERS = frozenset({'P', '1P', 'Q', 'K', '14K', '11K', '4L', '1V', '1T', '9D', '10D'})
IDENTIFIERS_ONLY_DIGIKEY_PRINTS = frozenset({'11Z', '30P', '1K', '10K'})
SEPARATORLESS_MOUSER_MARKERS = ('14K', '1P', '11K')
SEPARATORS_LOST_MESSAGE = (
    'This Mouser label arrived without its field separators, so its fields cannot be told apart. Configure the '
    'scanner to transmit GS (ASCII 29), or enter the Mouser part number by hand.'
)


def is_mouser_part_number(text: str) -> bool:
    return MOUSER_PART_NUMBER_PATTERN.fullmatch(text) is not None


def envelope_is_mouser(envelope: Iso15434Envelope) -> bool:
    """Call only after envelope_is_digikey said no."""
    if envelope.fields is None:
        body = envelope.body_with_separators_lost or ''
        return all(marker in body for marker in SEPARATORLESS_MOUSER_MARKERS)
    identifiers = {each.identifier for each in envelope.fields if each.value}
    return {'1P', '11K'} <= identifiers and not identifiers & IDENTIFIERS_ONLY_DIGIKEY_PRINTS


def mouser_order_line_of(label: ScannedLabel) -> str | None:
    """The 14K line of the customer's purchase order, None when the label has none."""
    return next(
        (
            each.value.strip()
            for each in label.data_identifier_fields
            if each.identifier == MOUSER_ORDER_LINE_IDENTIFIER and each.value.strip()
        ),
        None,
    )


def parse_mouser_envelope(normalized_scan: str, envelope: Iso15434Envelope) -> ScannedLabel:
    if envelope.fields is None:
        raise UnrecognizedBarcodeError(SEPARATORS_LOST_MESSAGE)
    audit = ScanAudit(f'Ignored unreadable field "{text}".' for text in envelope.unparseable_field_texts)
    if envelope.unparseable_field_texts:
        audit.garbled_reasons.append('some fields could not be read')
    _audit_structure(envelope.fields, audit)
    values_by_identifier = single_value_per_identifier(envelope.fields, audit)
    p_value = values_by_identifier.get('P')
    mouser_part_number = p_value if p_value and is_mouser_part_number(p_value) else None
    date_code = audit.checked_date_code(
        DATE_CODE_10D_FIELD_LABEL, values_by_identifier.get('10D')
    ) or audit.checked_date_code(DATE_CODE_9D_FIELD_LABEL, values_by_identifier.get('9D'))
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.MOUSER,
        barcode_format=BarcodeFormat.ISO15434_WITH_SEPARATORS,
        supplier_sku=mouser_part_number,
        customer_part_number=p_value if p_value and mouser_part_number is None else None,
        manufacturer_part_number=audit.checked_value(MANUFACTURER_PART_NUMBER_RULE, values_by_identifier.get('1P')),
        manufacturer_name=(values_by_identifier.get('1V') or '').strip() or None,
        quantity=parse_label_quantity(values_by_identifier.get('Q'), audit),
        lot_code=audit.checked_value(LOT_CODE_RULE, values_by_identifier.get('1T')),
        date_code=date_code,
        country_of_origin=audit.checked_value(COUNTRY_RULE, values_by_identifier.get('4L')),
        customer_purchase_order=values_by_identifier.get('K'),
        supplier_sales_order=values_by_identifier.get('11K'),
        data_identifier_fields=envelope.fields,
        warnings=audit.final_warnings(),
        scan_is_garbled=audit.scan_is_garbled,
    )


def _audit_structure(fields: tuple[DataIdentifierField, ...], audit: ScanAudit) -> None:
    unknown_identifiers = sorted({each.identifier for each in fields} - KNOWN_MOUSER_IDENTIFIERS)
    if unknown_identifiers:
        audit.mark_garbled(f'unknown data identifiers {", ".join(unknown_identifiers)}')
    if not any(each.identifier == 'Q' and each.value for each in fields):
        audit.mark_garbled('truncated: field Q (quantity) is missing')
