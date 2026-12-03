"""TI 2D standard labels: Texas Instruments' own manufacturer label on reels, tubes, trays and bags, an ISO/IEC 15434
format-06 DataMatrix with ANSI MH10.8.2-style data identifiers (TI, "TI 2D Standard Label", 2017).

TI field meanings: 1P the TI orderable part number (the MPN, with its packing suffix such as R or /NOPB, never
altered); P the customer's own part number (optional, usually empty, never the TI part number); Q the quantity in the
container; V TI's supplier id, always 0033317; 1T the ship trace code, unique per shipping container (not the lot);
31T the batch or lot; D the date code (YYWW, optionally +N extra shelf-life years); 23L the assembly country (ISO 3166
alpha-3, converted to alpha-2 with country_codes.py, an unknown code kept as printed). 4W (finish state, SWR for
engineering material), 2P (revision), 6P, 20L to 22L, 2T to 13T, 15T to 26T, E, 3Z and L are kept as fields only, as
are 7K (empty) and N (00), which real TI-store labels end with and TI's specification does not explain.

A TI label names no supplier part number and no order: BinGoblin receives it as a DigiKey part, found by searching
DigiKey for exactly the 1P with manufacturer Texas Instruments (suppliers/digikey_api/ti_label_lookup.py). Its
supplier is therefore DigiKey and its barcode format TI_2D_LABEL.

Recognised only by V0033317 together with 1P and at least one identifier TI prints and DigiKey and Mouser do not,
and none of the markers of DigiKey (11Z, 30P, 1K, 10K) or Mouser (11K); identify.py asks DigiKey and Mouser first. An
identifier outside KNOWN_TI_IDENTIFIERS, a repeated identifier with two values or a missing Q marks the scan garbled.
A TI scan whose separators were lost is refused: its fields have no fixed lengths to recover them by.
"""

import re

from .country_codes import alpha_2_country_code_or_unchanged
from .digikey import parse_label_quantity, single_value_per_identifier
from .garbled_scan_detection import LOT_CODE_RULE, MANUFACTURER_PART_NUMBER_RULE, FieldCharacterRule, ScanAudit
from .iso15434 import Iso15434Envelope
from .scanned_label import BarcodeFormat, DataIdentifierField, ScannedLabel, Supplier, UnrecognizedBarcodeError

TI_SUPPLIER_ID = '0033317'
TEXAS_INSTRUMENTS = 'Texas Instruments'
TI_SHIP_TRACE_CODE_IDENTIFIER = '1T'
IDENTIFIERS_ONLY_TI_PRINTS = frozenset({'4W', '31T', '20L', '21L', '22L', '23L', '3Z', 'E'})
IDENTIFIERS_OF_DIGIKEY_OR_MOUSER = frozenset({'11Z', '30P', '1K', '10K', '11K'})
KNOWN_TI_IDENTIFIERS = frozenset(
    {
        'P', '1P', '2P', '6P', 'Q', 'V', '1T', '31T', '4W', 'D', '20L', '21L', '22L', '23L', 'E', '3Z', 'L', '7K', 'N',
        *(f'{number}T' for number in range(2, 14)),
        *(f'{number}T' for number in range(15, 27)),
    }
)
DATE_CODE_D_FIELD_LABEL = 'date code (D)'
SHIP_TRACE_CODE_RULE = FieldCharacterRule(
    'ship trace code (1T)', LOT_CODE_RULE.full_pattern, LOT_CODE_RULE.allowed_character
)
ASSEMBLY_COUNTRY_RULE = FieldCharacterRule(
    'country of origin (23L)', re.compile(r'[A-Z0-9]{1,3}'), re.compile(r'[A-Z0-9]')
)
SEPARATORS_LOST_MESSAGE = (
    'This TI label arrived without its field separators, so its fields cannot be told apart. Configure the scanner '
    'to transmit GS (ASCII 29), then rescan it.'
)


def envelope_is_ti(envelope: Iso15434Envelope) -> bool:
    """Call only after envelope_is_digikey and envelope_is_mouser said no."""
    if envelope.fields is None:
        body = envelope.body_with_separators_lost or ''
        return f'V{TI_SUPPLIER_ID}' in body and '1P' in body
    identifiers = {each.identifier for each in envelope.fields if each.value}
    supplier_ids = {each.value for each in envelope.fields if each.identifier == 'V'}
    return (
        supplier_ids == {TI_SUPPLIER_ID}
        and '1P' in identifiers
        and bool(identifiers & IDENTIFIERS_ONLY_TI_PRINTS)
        and not identifiers & IDENTIFIERS_OF_DIGIKEY_OR_MOUSER
    )


def ti_ship_trace_code_of(label: ScannedLabel) -> str | None:
    """The 1T ship trace code of a TI label; None for every other label (whose 1T is its lot)."""
    if label.barcode_format is not BarcodeFormat.TI_2D_LABEL:
        return None
    return next(
        (
            each.value.strip()
            for each in label.data_identifier_fields
            if each.identifier == TI_SHIP_TRACE_CODE_IDENTIFIER and each.value.strip()
        ),
        None,
    )


def parse_ti_envelope(normalized_scan: str, envelope: Iso15434Envelope) -> ScannedLabel:
    if envelope.fields is None:
        raise UnrecognizedBarcodeError(SEPARATORS_LOST_MESSAGE)
    audit = ScanAudit(f'Ignored unreadable field "{text}".' for text in envelope.unparseable_field_texts)
    if envelope.unparseable_field_texts:
        audit.garbled_reasons.append('some fields could not be read')
    _audit_structure(envelope.fields, audit)
    values_by_identifier = single_value_per_identifier(envelope.fields, audit)
    audit.checked_value(SHIP_TRACE_CODE_RULE, values_by_identifier.get(TI_SHIP_TRACE_CODE_IDENTIFIER))
    assembly_country = audit.checked_value(ASSEMBLY_COUNTRY_RULE, values_by_identifier.get('23L'))
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.DIGIKEY,
        barcode_format=BarcodeFormat.TI_2D_LABEL,
        customer_part_number=values_by_identifier.get('P'),
        manufacturer_part_number=audit.checked_value(MANUFACTURER_PART_NUMBER_RULE, values_by_identifier.get('1P')),
        manufacturer_name=TEXAS_INSTRUMENTS,
        quantity=parse_label_quantity(values_by_identifier.get('Q'), audit),
        lot_code=audit.checked_value(LOT_CODE_RULE, values_by_identifier.get('31T')),
        date_code=audit.checked_date_code(DATE_CODE_D_FIELD_LABEL, values_by_identifier.get('D')),
        country_of_origin=alpha_2_country_code_or_unchanged(assembly_country) if assembly_country else None,
        data_identifier_fields=envelope.fields,
        warnings=audit.final_warnings(),
        scan_is_garbled=audit.scan_is_garbled,
    )


def _audit_structure(fields: tuple[DataIdentifierField, ...], audit: ScanAudit) -> None:
    unknown_identifiers = sorted({each.identifier for each in fields} - KNOWN_TI_IDENTIFIERS)
    if unknown_identifiers:
        audit.mark_garbled(f'unknown data identifiers {", ".join(unknown_identifiers)}')
    if not any(each.identifier == 'Q' and each.value for each in fields):
        audit.mark_garbled('truncated: field Q (quantity) is missing')
