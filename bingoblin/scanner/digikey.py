"""DigiKey bag labels: the 2D DataMatrix (ISO/IEC 15434 format 06) and the 1D DigiKey part number barcode.

DigiKey field meanings: P customer part number, or the DigiKey part number when the order has none;
30P DigiKey part number; 1P manufacturer part number; Q quantity; 1T lot; 9D/10D date code; 4L country;
K customer PO; 1K sales order; 10K invoice; 11Z..20Z DigiKey internal (11Z is 'PICK' on a picked bag and
'PREPACK' on a prepacked one). Prepack labels also carry J (a unique license plate), 14Z and 15Z (label version),
and no 30P, K, 1K or 10K.
"""

import re

from .iso15434 import Iso15434Envelope
from .garbled_scan_detection import (
    COUNTRY_RULE,
    DATE_CODE_10D_FIELD_LABEL,
    DATE_CODE_9D_FIELD_LABEL,
    DIGIKEY_SKU_RULE,
    LOT_CODE_RULE,
    MANUFACTURER_PART_NUMBER_RULE,
    ScanAudit,
    warn_when_digikey_part_number_underscore_is_not_in_the_manufacturer_part_number,
    warn_when_manufacturer_part_number_is_absent_from_embedding_sku,
)
from .scanned_label import (
    BarcodeFormat,
    DataIdentifierField,
    ScannedLabel,
    Supplier,
    UnrecognizedBarcodeError,
)

DIGIKEY_PART_NUMBER_PATTERN = re.compile(r'\S+-ND')
DIGIKEY_PICK_MARKER_IDENTIFIER = '11Z'
DIGIKEY_PICK_MARKER_VALUE = 'PICK'
DIGIKEY_PREPACK_MARKER_VALUE = 'PREPACK'
DIGIKEY_PICK_MARKER_VALUES = frozenset({DIGIKEY_PICK_MARKER_VALUE, DIGIKEY_PREPACK_MARKER_VALUE})
KNOWN_DIGIKEY_IDENTIFIERS = frozenset(
    {
        'P', '1P', '30P', 'K', '1K', '10K', '9D', '10D', '1T', '11K', '4L', 'Q',
        '11Z', '12Z', '13Z', '14Z', '15Z', '20Z', '1V', 'J',
    }
)

SEPARATORS_LOST_WARNING = (
    'The scanner delivered this DataMatrix without its field separators, so fields were recovered by '
    'DigiKey label structure. Configure the scanner to transmit GS (ASCII 29) to remove this uncertainty.'
)

SEPARATORLESS_PART_NUMBERS_WITH_REPEATED_SKU = re.compile(
    r'P(?P<p_value>\S+?-ND)1P(?P<manufacturer_part_number>.+?)30P(?P=p_value)(?=K)', re.DOTALL
)
SEPARATORLESS_SKU_BEFORE_MANUFACTURER_PART_NUMBER = re.compile(r'P(?P<p_value>\S+?-ND)1P')
SEPARATORLESS_SKU_WITHOUT_CUSTOMER_FIELD = re.compile(r'30P(?P<digikey_part_number>\S+?-ND)(?=K)')
SEPARATORLESS_QUANTITY = re.compile(r'4L[A-Z]{2}Q(?P<quantity>\d+?)11ZPICK')
SEPARATORLESS_DATE_CODE = re.compile(r'9D(?P<date_code>\S{1,16}?)1T')
SEPARATORLESS_LOT_CODE_AFTER_DATE_CODE = re.compile(r'(?P<lot_code>.+?)11K\d+4L[A-Z]{2}Q')
SEPARATORLESS_INVOICE_FOLLOWED_BY_LINE_ITEM = re.compile(r'10K\d+11K\d+4L[A-Z]{2}Q\d')
SEPARATORLESS_COUNTRY = re.compile(r'4L(?P<country>[A-Z]{2})Q\d+?11ZPICK')


def is_digikey_part_number(text: str) -> bool:
    return DIGIKEY_PART_NUMBER_PATTERN.fullmatch(text) is not None


def envelope_is_digikey(envelope: Iso15434Envelope) -> bool:
    if envelope.fields is None:
        body = envelope.body_with_separators_lost
        return 'ND1P' in body or '11ZPICK' in body or body.startswith('30P')
    values_by_identifier = {each.identifier: each.value for each in envelope.fields}
    return (
        values_by_identifier.get(DIGIKEY_PICK_MARKER_IDENTIFIER) in DIGIKEY_PICK_MARKER_VALUES
        or is_digikey_part_number(values_by_identifier.get('30P', ''))
        or is_digikey_part_number(values_by_identifier.get('P', ''))
    )


def parse_digikey_part_number_barcode(normalized_scan: str) -> ScannedLabel:
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.SUPPLIER_SKU_ONLY,
        supplier_sku=normalized_scan,
    )


def parse_digikey_envelope(normalized_scan: str, envelope: Iso15434Envelope) -> ScannedLabel:
    if envelope.fields is None:
        return _parse_separatorless_digikey_body(normalized_scan, envelope.body_with_separators_lost)
    return _parse_separated_digikey_fields(normalized_scan, envelope)


def _parse_separated_digikey_fields(normalized_scan: str, envelope: Iso15434Envelope) -> ScannedLabel:
    audit = ScanAudit(f'Ignored unreadable field "{text}".' for text in envelope.unparseable_field_texts)
    if envelope.unparseable_field_texts:
        audit.garbled_reasons.append('some fields could not be read')
    _audit_structure(envelope.fields, audit)
    values_by_identifier = single_value_per_identifier(envelope.fields, audit)

    supplier_sku, customer_part_number = _resolve_sku_and_customer_part_number(
        values_by_identifier.get('P'), values_by_identifier.get('30P'), audit
    )
    supplier_sku = audit.checked_value(DIGIKEY_SKU_RULE, supplier_sku)
    manufacturer_part_number = audit.checked_value(
        MANUFACTURER_PART_NUMBER_RULE, values_by_identifier.get('1P')
    )
    date_code = audit.checked_date_code(
        DATE_CODE_9D_FIELD_LABEL, values_by_identifier.get('9D')
    ) or audit.checked_date_code(DATE_CODE_10D_FIELD_LABEL, values_by_identifier.get('10D'))
    warn_when_manufacturer_part_number_is_absent_from_embedding_sku(
        supplier_sku, manufacturer_part_number, audit
    )
    warn_when_digikey_part_number_underscore_is_not_in_the_manufacturer_part_number(
        supplier_sku, manufacturer_part_number, audit
    )
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.ISO15434_WITH_SEPARATORS,
        supplier_sku=supplier_sku,
        customer_part_number=customer_part_number,
        manufacturer_part_number=manufacturer_part_number,
        manufacturer_name=values_by_identifier.get('1V'),
        quantity=parse_label_quantity(values_by_identifier.get('Q'), audit),
        lot_code=audit.checked_value(LOT_CODE_RULE, values_by_identifier.get('1T')),
        date_code=date_code,
        country_of_origin=audit.checked_value(COUNTRY_RULE, values_by_identifier.get('4L')),
        customer_purchase_order=values_by_identifier.get('K'),
        supplier_sales_order=values_by_identifier.get('1K'),
        supplier_invoice=values_by_identifier.get('10K'),
        data_identifier_fields=envelope.fields,
        warnings=audit.final_warnings(),
        scan_is_garbled=audit.scan_is_garbled,
    )


def _audit_structure(fields: tuple[DataIdentifierField, ...], audit: ScanAudit) -> None:
    """Unknown identifiers and a missing Q or 11Z (a truncated scan) mean the scan is garbled.

    A missing trailer is deliberately not checked: Chrome on Windows drops the Alt-code RS/EOT, so intact scans lack it.
    A missing 1P is not garbled by itself: the manufacturer part number is then simply None.
    """
    unknown_identifiers = sorted({each.identifier for each in fields} - KNOWN_DIGIKEY_IDENTIFIERS)
    if unknown_identifiers:
        audit.mark_garbled(f'unknown data identifiers {", ".join(unknown_identifiers)}')
    present_identifiers = {each.identifier for each in fields if each.value}
    for identifier, meaning in (('Q', 'quantity'), ('11Z', 'pick marker')):
        if identifier not in present_identifiers:
            audit.mark_garbled(f'truncated: field {identifier} ({meaning}) is missing')
    pick_marker_values = {each.value for each in fields if each.identifier == DIGIKEY_PICK_MARKER_IDENTIFIER}
    if pick_marker_values - DIGIKEY_PICK_MARKER_VALUES - {''}:
        audit.mark_garbled(f'pick marker 11Z is {sorted(pick_marker_values)} instead of PICK or PREPACK')


def single_value_per_identifier(
    fields: tuple[DataIdentifierField, ...], audit: ScanAudit
) -> dict[str, str]:
    """Empty values count as absent; an identifier repeated with different values is garbled and dropped."""
    values_by_identifier: dict[str, str] = {}
    conflicting_identifiers: set[str] = set()
    for each in fields:
        if not each.value:
            continue
        previous_value = values_by_identifier.setdefault(each.identifier, each.value)
        if previous_value != each.value and each.identifier not in conflicting_identifiers:
            conflicting_identifiers.add(each.identifier)
            audit.mark_garbled(
                f'field {each.identifier} appears twice with different values',
                f'Field {each.identifier} appears twice ("{previous_value}" and "{each.value}"); both were discarded.',
            )
    return {
        identifier: value
        for identifier, value in values_by_identifier.items()
        if identifier not in conflicting_identifiers
    }


def _resolve_sku_and_customer_part_number(
    p_value: str | None, digikey_part_number: str | None, audit: ScanAudit
) -> tuple[str | None, str | None]:
    """30P is the DigiKey part number; P is only the SKU when 30P is absent and P has DigiKey's -ND form.

    A P in -ND form that differs from 30P is a garbled scan: neither can be trusted.
    """
    if digikey_part_number:
        if p_value and is_digikey_part_number(p_value) and p_value != digikey_part_number:
            audit.mark_garbled(f'P "{p_value}" and 30P "{digikey_part_number}" disagree')
            return None, None
        customer_part_number = p_value if p_value and p_value != digikey_part_number else None
        return digikey_part_number, customer_part_number
    if p_value and is_digikey_part_number(p_value):
        return p_value, None
    if p_value:
        audit.warnings.append(
            f'Field P "{p_value}" is not a DigiKey part number (it is the customer part number) and the '
            'label has no 30P field, so the DigiKey SKU is unknown.'
        )
        return None, p_value
    audit.warnings.append('The label carries no DigiKey part number (neither P nor 30P).')
    return None, None


def parse_label_quantity(quantity_text: str | None, audit: ScanAudit) -> int | None:
    if quantity_text is None:
        return None
    if not quantity_text.isdigit() or int(quantity_text) <= 0:
        audit.mark_garbled(
            f'quantity {quantity_text!r} is not a positive whole number',
            f'Quantity "{quantity_text}" is not a positive whole number; enter it by hand.',
        )
        return None
    return int(quantity_text)


def _parse_separatorless_digikey_body(normalized_scan: str, body: str) -> ScannedLabel:
    """Recover only fields whose boundaries are fixed by neighbouring DigiKey structure; leave the rest None.

    The date code runs from 9D to the first following 1T, whatever its length; the lot code then runs from there to
    the 11K..4L..Q structure, so it is only recovered when the date code was located. A label printed without date
    code and lot (no 9D anywhere, and the invoice 10K directly followed by 11K..4L..Q) is intact, not garbled.
    """
    audit = ScanAudit([SEPARATORS_LOST_WARNING])
    supplier_sku = None
    manufacturer_part_number = None

    if repeated_sku_match := SEPARATORLESS_PART_NUMBERS_WITH_REPEATED_SKU.match(body):
        supplier_sku = repeated_sku_match.group('p_value')
        manufacturer_part_number = repeated_sku_match.group('manufacturer_part_number')
    elif sku_match := SEPARATORLESS_SKU_BEFORE_MANUFACTURER_PART_NUMBER.match(body):
        supplier_sku = sku_match.group('p_value')
        audit.warnings.append(
            'The manufacturer part number could not be isolated: its end is only known when the label '
            'repeats the DigiKey part number in field 30P.'
        )
    elif sku_only_match := SEPARATORLESS_SKU_WITHOUT_CUSTOMER_FIELD.match(body):
        supplier_sku = sku_only_match.group('digikey_part_number')
    else:
        raise UnrecognizedBarcodeError(
            'DigiKey DataMatrix arrived without field separators and its part numbers cannot be located. '
            'Configure the scanner to transmit GS (ASCII 29), or type the DigiKey part number by hand.'
        )

    quantity_match = SEPARATORLESS_QUANTITY.search(body)
    date_code_match = SEPARATORLESS_DATE_CODE.search(body)
    lot_code_match = (
        SEPARATORLESS_LOT_CODE_AFTER_DATE_CODE.match(body, date_code_match.end()) if date_code_match else None
    )
    country_match = SEPARATORLESS_COUNTRY.search(body)
    if DIGIKEY_PICK_MARKER_IDENTIFIER + DIGIKEY_PICK_MARKER_VALUE not in body:
        audit.mark_garbled('truncated: the 11ZPICK tail is missing')
    if quantity_match is None:
        audit.mark_garbled('the quantity could not be located', 'The quantity could not be located; enter it by hand.')
    label_has_no_date_code_or_lot = (
        date_code_match is None and '9D' not in body and SEPARATORLESS_INVOICE_FOLLOWED_BY_LINE_ITEM.search(body)
    )
    if date_code_match is None and not label_has_no_date_code_or_lot:
        audit.mark_garbled(
            'the date code could not be located',
            'The date code could not be located, so this scan may be garbled; rescan if lot traceability matters.',
        )

    supplier_sku = audit.checked_value(DIGIKEY_SKU_RULE, supplier_sku)
    manufacturer_part_number = audit.checked_value(MANUFACTURER_PART_NUMBER_RULE, manufacturer_part_number)
    warn_when_manufacturer_part_number_is_absent_from_embedding_sku(
        supplier_sku, manufacturer_part_number, audit
    )
    warn_when_digikey_part_number_underscore_is_not_in_the_manufacturer_part_number(
        supplier_sku, manufacturer_part_number, audit
    )
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.ISO15434_SEPARATORS_LOST,
        supplier_sku=supplier_sku,
        manufacturer_part_number=manufacturer_part_number,
        quantity=parse_label_quantity(quantity_match.group('quantity'), audit) if quantity_match else None,
        date_code=audit.checked_date_code(
            DATE_CODE_9D_FIELD_LABEL, date_code_match.group('date_code') if date_code_match else None
        ),
        lot_code=audit.checked_value(LOT_CODE_RULE, lot_code_match.group('lot_code') if lot_code_match else None),
        country_of_origin=country_match.group('country') if country_match else None,
        warnings=audit.final_warnings(),
        scan_is_garbled=audit.scan_is_garbled,
    )
