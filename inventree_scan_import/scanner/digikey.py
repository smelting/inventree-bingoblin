"""DigiKey bag labels: the 2D DataMatrix (ISO/IEC 15434 format 06) and the 1D DigiKey part number barcode.

DigiKey field meanings: P customer part number, or the DigiKey part number when the order has none;
30P DigiKey part number; 1P manufacturer part number; Q quantity; 1T lot; 9D/10D date code; 4L country;
K customer PO; 1K sales order; 10K invoice; 11Z..20Z DigiKey internal (11Z is always 'PICK').
"""

import re

from .iso15434 import Iso15434Envelope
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
SEPARATORLESS_DATE_CODE = re.compile(r'9D(?P<date_code>\d{4})1T')
SEPARATORLESS_LOT_CODE = re.compile(r'9D\d{4}1T(?P<lot_code>.+?)11K\d+4L[A-Z]{2}Q')
SEPARATORLESS_COUNTRY = re.compile(r'4L(?P<country>[A-Z]{2})Q\d+?11ZPICK')


def is_digikey_part_number(text: str) -> bool:
    return DIGIKEY_PART_NUMBER_PATTERN.fullmatch(text) is not None


def envelope_is_digikey(envelope: Iso15434Envelope) -> bool:
    if envelope.fields is None:
        body = envelope.body_with_separators_lost
        return 'ND1P' in body or '11ZPICK' in body or body.startswith('30P')
    values_by_identifier = {each.identifier: each.value for each in envelope.fields}
    return (
        values_by_identifier.get(DIGIKEY_PICK_MARKER_IDENTIFIER) == DIGIKEY_PICK_MARKER_VALUE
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
    warnings = [f'Ignored unreadable field "{text}".' for text in envelope.unparseable_field_texts]
    values_by_identifier = _single_value_per_identifier(envelope.fields, warnings)

    supplier_sku, customer_part_number = _resolve_sku_and_customer_part_number(
        values_by_identifier.get('P'), values_by_identifier.get('30P'), warnings
    )
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.ISO15434_WITH_SEPARATORS,
        supplier_sku=supplier_sku,
        customer_part_number=customer_part_number,
        manufacturer_part_number=values_by_identifier.get('1P'),
        manufacturer_name=values_by_identifier.get('1V'),
        quantity=_parse_quantity(values_by_identifier.get('Q'), warnings),
        lot_code=values_by_identifier.get('1T'),
        date_code=values_by_identifier.get('9D') or values_by_identifier.get('10D'),
        country_of_origin=values_by_identifier.get('4L'),
        customer_purchase_order=values_by_identifier.get('K'),
        supplier_sales_order=values_by_identifier.get('1K'),
        supplier_invoice=values_by_identifier.get('10K'),
        data_identifier_fields=envelope.fields,
        warnings=tuple(warnings),
    )


def _single_value_per_identifier(
    fields: tuple[DataIdentifierField, ...], warnings: list[str]
) -> dict[str, str]:
    """Empty values count as absent; a repeated identifier with a different value is reported, first value kept."""
    values_by_identifier: dict[str, str] = {}
    for each in fields:
        if not each.value:
            continue
        previous_value = values_by_identifier.setdefault(each.identifier, each.value)
        if previous_value != each.value:
            warnings.append(
                f'Field {each.identifier} appears twice ("{previous_value}" and "{each.value}"); '
                f'using "{previous_value}".'
            )
    return values_by_identifier


def _resolve_sku_and_customer_part_number(
    p_value: str | None, digikey_part_number: str | None, warnings: list[str]
) -> tuple[str | None, str | None]:
    """30P is the DigiKey part number; P is only the SKU when 30P is absent and P has DigiKey's -ND form."""
    if digikey_part_number:
        if not is_digikey_part_number(digikey_part_number):
            warnings.append(f'DigiKey part number "{digikey_part_number}" does not end in -ND.')
        customer_part_number = p_value if p_value and p_value != digikey_part_number else None
        return digikey_part_number, customer_part_number
    if p_value and is_digikey_part_number(p_value):
        return p_value, None
    if p_value:
        warnings.append(
            f'Field P "{p_value}" is not a DigiKey part number (it is the customer part number) and the '
            'label has no 30P field, so the DigiKey SKU is unknown.'
        )
        return None, p_value
    warnings.append('The label carries no DigiKey part number (neither P nor 30P).')
    return None, None


def _parse_quantity(quantity_text: str | None, warnings: list[str]) -> int | None:
    if quantity_text is None:
        return None
    if not quantity_text.isdigit() or int(quantity_text) <= 0:
        warnings.append(f'Quantity "{quantity_text}" is not a positive whole number; enter it by hand.')
        return None
    return int(quantity_text)


def _parse_separatorless_digikey_body(normalized_scan: str, body: str) -> ScannedLabel:
    """Recover only fields whose boundaries are fixed by neighbouring DigiKey structure; leave the rest None."""
    warnings = [SEPARATORS_LOST_WARNING]
    supplier_sku = None
    manufacturer_part_number = None

    if repeated_sku_match := SEPARATORLESS_PART_NUMBERS_WITH_REPEATED_SKU.match(body):
        supplier_sku = repeated_sku_match.group('p_value')
        manufacturer_part_number = repeated_sku_match.group('manufacturer_part_number')
    elif sku_match := SEPARATORLESS_SKU_BEFORE_MANUFACTURER_PART_NUMBER.match(body):
        supplier_sku = sku_match.group('p_value')
        warnings.append(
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
    lot_code_match = SEPARATORLESS_LOT_CODE.search(body)
    country_match = SEPARATORLESS_COUNTRY.search(body)
    if quantity_match is None:
        warnings.append('The quantity could not be located; enter it by hand.')
    if date_code_match is None:
        warnings.append(
            'The date code could not be located, so this scan may be garbled; rescan if lot traceability matters.'
        )

    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.ISO15434_SEPARATORS_LOST,
        supplier_sku=supplier_sku,
        manufacturer_part_number=manufacturer_part_number,
        quantity=_parse_quantity(quantity_match.group('quantity'), warnings) if quantity_match else None,
        date_code=date_code_match.group('date_code') if date_code_match else None,
        lot_code=lot_code_match.group('lot_code') if lot_code_match else None,
        country_of_origin=country_match.group('country') if country_match else None,
        warnings=tuple(warnings),
    )
