"""LCSC bag labels: the QR code, a brace-wrapped list of comma-separated key:value pairs.

    {pbn:PICK0000000001,on:SO00000000001,pc:C17168,pm:0402WGF0000TCE,qty:10000,mc:,cc:1,pdi:10000001}
    {pbn:PICK0000000011,on:GB0000000011,pc:C25105,pm:0402WGF330JTCE,qty:10000,mc:,cc:1,pdi:100000011,hp:0,wc:ZH}

(Order, pick and bag numbers here are dummies.) pc is the LCSC part number (C followed by digits) and the only key a
label must carry; pm is the manufacturer part number, qty the quantity in pieces, on the LCSC sales order (SO or GB
plus digits on the labels seen), pbn the pick batch (PICK plus digits) and pdi a number unique to the bag: one order
and one pick batch hold many bags, each with its own pdi, so pdi is what tells two bags apart. Every pair is also kept
verbatim in data_identifier_fields (the key as identifier), so the keys whose meaning is not known (mc, empty so far;
cc, 1 so far; hp, absent on older labels, else a number or the text "null"; wc, ZH so far) reach the receipt metadata
unchanged and are never judged. An unknown key is kept with a soft warning.

A keyboard-wedge scanner whose Shift is out of step changes the structure characters, and only those whose reading is
unambiguous are mapped back, each with a warning: '[' and ']' for the braces, ';' for a colon between a key and its
value. A key in upper case or a '<' where a comma belongs means Shift (or Caps Lock) was held while the scanner typed,
which may have changed the values too, so the scan is marked garbled. Values are never repaired: pc, pm, qty, on and
pbn must each obey their character rule or the scan is garbled, and LCSC's own answer is compared with the label's
pm exactly before anything is written.

Pairs are split only at a comma followed by a key and its colon, so a comma inside a manufacturer part number survives.
"""

import re

from .garbled_scan_detection import MANUFACTURER_PART_NUMBER_RULE, FieldCharacterRule, ScanAudit
from .scanned_label import BarcodeFormat, DataIdentifierField, ScannedLabel, Supplier

LCSC_PART_NUMBER_KEY = 'pc'
LCSC_MANUFACTURER_PART_NUMBER_KEY = 'pm'
LCSC_QUANTITY_KEY = 'qty'
LCSC_SALES_ORDER_KEY = 'on'
LCSC_PICK_BATCH_KEY = 'pbn'
LCSC_BAG_ID_KEY = 'pdi'
KNOWN_LCSC_LABEL_KEYS = frozenset(
    {
        LCSC_PART_NUMBER_KEY,
        LCSC_MANUFACTURER_PART_NUMBER_KEY,
        LCSC_QUANTITY_KEY,
        LCSC_SALES_ORDER_KEY,
        LCSC_PICK_BATCH_KEY,
        LCSC_BAG_ID_KEY,
        'mc',
        'cc',
        'hp',
        'wc',
    }
)

LCSC_PART_NUMBER_PATTERN = re.compile(r'C\d+')
LCSC_PART_NUMBER_RULE = FieldCharacterRule('LCSC part number', LCSC_PART_NUMBER_PATTERN, re.compile(r'[C0-9]'))
LCSC_ORDER_REFERENCE_CHARACTER = re.compile(r'[A-Za-z0-9\-]')
LCSC_SALES_ORDER_RULE = FieldCharacterRule(
    'LCSC sales order', re.compile(LCSC_ORDER_REFERENCE_CHARACTER.pattern + '+'), LCSC_ORDER_REFERENCE_CHARACTER
)
LCSC_PICK_BATCH_RULE = FieldCharacterRule(
    'LCSC pick batch', re.compile(LCSC_ORDER_REFERENCE_CHARACTER.pattern + '+'), LCSC_ORDER_REFERENCE_CHARACTER
)
LCSC_BAG_ID_RULE = FieldCharacterRule(
    'LCSC bag id', re.compile(LCSC_ORDER_REFERENCE_CHARACTER.pattern + '+'), LCSC_ORDER_REFERENCE_CHARACTER
)

LCSC_QR_START = re.compile(r'[{\[][A-Za-z]{1,12}[:;]')
OPENING_WRAPPERS = '{['
CLOSING_WRAPPERS = '}]'
PAIR_BOUNDARY = re.compile(r'[,<](?=[A-Za-z]{1,12}[:;])')
PAIR = re.compile(r'(?P<key>[A-Za-z]{1,12})(?P<separator>[:;])(?P<value>.*)', re.DOTALL)

BRACKETS_FOR_BRACES_WARNING = (
    'The scanner typed square brackets where the code has braces (Shift out of step); they were read as braces.'
)
SEMICOLON_FOR_COLON_WARNING = (
    'The scanner typed a semicolon where the code has a colon (Shift out of step); it was read as a colon.'
)


def looks_like_lcsc_qr_code(normalized_scan: str) -> bool:
    """A brace (or a bracket, Shift lost) followed by a key and a colon (or a semicolon); never an ISO 15434 '[)>'."""
    return LCSC_QR_START.match(normalized_scan) is not None


def _lcsc_label_value_of(label: ScannedLabel, key: str) -> str | None:
    if label.supplier is not Supplier.LCSC:
        return None
    return next(
        (each.value.strip() for each in label.data_identifier_fields if each.identifier == key and each.value.strip()),
        None,
    )


def lcsc_pick_batch_of(label: ScannedLabel) -> str | None:
    return _lcsc_label_value_of(label, LCSC_PICK_BATCH_KEY)


def lcsc_bag_id_of(label: ScannedLabel) -> str | None:
    """The label's pdi, unique to the bag (see the module docstring); None when the label has none."""
    return _lcsc_label_value_of(label, LCSC_BAG_ID_KEY)


def _unwrapped_pairs_text(normalized_scan: str, audit: ScanAudit) -> str | None:
    """The text between the wrappers, or None (with the scan marked garbled) when the code is not closed."""
    if normalized_scan[-1] not in CLOSING_WRAPPERS:
        audit.mark_garbled('the LCSC code does not end with its closing brace, so part of it may be missing')
        return None
    if normalized_scan[0] != '{' or normalized_scan[-1] != '}':
        audit.warnings.append(BRACKETS_FOR_BRACES_WARNING)
    return normalized_scan[1:-1]


def _parsed_pairs(pairs_text: str, audit: ScanAudit) -> dict[str, str]:
    """Each key once, in label order. A key repeated with another value, an upper-case key or a '<' between pairs
    marks the scan garbled."""
    if '<' in ''.join(match.group(0) for match in PAIR_BOUNDARY.finditer(pairs_text)):
        audit.mark_garbled('a "<" stands where a comma belongs, so Shift was held while the scanner typed')
    pairs: dict[str, str] = {}
    semicolon_seen = False
    for pair_text in PAIR_BOUNDARY.split(pairs_text):
        pair = PAIR.fullmatch(pair_text)
        if pair is None:
            audit.mark_garbled(f'{pair_text[:40]!r} is not a key:value pair')
            continue
        key, value = pair.group('key'), pair.group('value')
        semicolon_seen = semicolon_seen or pair.group('separator') == ';'
        if key != key.lower():
            audit.mark_garbled(f'the key {key!r} is in upper case, so Shift or Caps Lock was held while the scanner typed')
            key = key.lower()
        if key in pairs and pairs[key] != value:
            audit.mark_garbled(f'the key {key!r} appears twice with different values')
            continue
        pairs[key] = value
    if semicolon_seen:
        audit.warnings.append(SEMICOLON_FOR_COLON_WARNING)
    return pairs


def _checked_quantity(quantity_text: str | None, audit: ScanAudit) -> int | None:
    if quantity_text is None or quantity_text == '':
        return None
    if not quantity_text.isdigit() or int(quantity_text) <= 0:
        audit.mark_garbled(
            f'quantity {quantity_text!r} is not a positive whole number',
            f'The quantity "{quantity_text}" is not a positive whole number; it was discarded.',
        )
        return None
    return int(quantity_text)


def _present(value: str | None) -> str | None:
    return value if value else None


def parse_lcsc_qr_code(normalized_scan: str) -> ScannedLabel:
    """The label the QR code describes; a scan that breaks any rule above is returned marked garbled, never guessed."""
    audit = ScanAudit()
    pairs_text = _unwrapped_pairs_text(normalized_scan, audit)
    pairs = _parsed_pairs(pairs_text, audit) if pairs_text is not None else {}
    unknown_keys = [each for each in pairs if each not in KNOWN_LCSC_LABEL_KEYS]
    if unknown_keys:
        audit.warnings.append(
            f'The LCSC code has keys this plugin does not know ({", ".join(unknown_keys)}); they were kept as printed.'
        )
    if pairs_text is not None and not _present(pairs.get(LCSC_PART_NUMBER_KEY)):
        audit.mark_garbled('the LCSC code has no LCSC part number (pc)')

    supplier_sku = audit.checked_value(LCSC_PART_NUMBER_RULE, _present(pairs.get(LCSC_PART_NUMBER_KEY)))
    manufacturer_part_number = audit.checked_value(
        MANUFACTURER_PART_NUMBER_RULE, _present(pairs.get(LCSC_MANUFACTURER_PART_NUMBER_KEY))
    )
    quantity = _checked_quantity(pairs.get(LCSC_QUANTITY_KEY), audit)
    sales_order = audit.checked_value(LCSC_SALES_ORDER_RULE, _present(pairs.get(LCSC_SALES_ORDER_KEY)))
    audit.checked_value(LCSC_PICK_BATCH_RULE, _present(pairs.get(LCSC_PICK_BATCH_KEY)))
    audit.checked_value(LCSC_BAG_ID_RULE, _present(pairs.get(LCSC_BAG_ID_KEY)))
    return ScannedLabel(
        raw_barcode=normalized_scan,
        supplier=Supplier.LCSC,
        barcode_format=BarcodeFormat.LCSC_QR_CODE,
        supplier_sku=supplier_sku,
        manufacturer_part_number=manufacturer_part_number,
        quantity=quantity,
        supplier_sales_order=sales_order,
        data_identifier_fields=tuple(DataIdentifierField(key, value) for key, value in pairs.items()),
        warnings=audit.final_warnings(),
        scan_is_garbled=audit.scan_is_garbled,
    )
