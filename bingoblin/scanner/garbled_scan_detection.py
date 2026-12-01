"""Safety net for scans a keyboard-wedge scanner garbled (desynchronized Shift/Alt, dropped or reordered characters).

A field that breaks its character rule is never shown: it becomes None, gets its own warning and marks the whole
scan garbled, because a scan that is wrong in one place cannot be trusted anywhere.

Date codes are the exception to whole-value rules: 9D/10D carry the manufacturer's own date code, whose form varies
by manufacturer (YYWW, YYMMDD, YYYYWW, YYYYMMDD, YYWW with a letter, TI's YYWW+N, lot-style text). Only characters no
real label prints (a digit shifted to !@#$%^&*(), a control character) mark the scan garbled. '+' is printed (TI's
2325+5), so it is allowed although it is Shift+'=': a Shift desync that produced it would also have shifted digits
elsewhere in the scan. An unfamiliar but printable code is kept as raw text with a soft warning, because a date code
is never used to identify the part.

'_' is allowed in a DigiKey part number because DigiKey prints it where the MPN has one (Panjit's
3757-P4SMAJ70A_R1_00001CT-ND for P4SMAJ70A_R1_00001). It is Shift+'-', so a Shift desync could turn a '-' into '_':
an underscore the label's own MPN does not account for gets a soft warning
(warn_when_digikey_part_number_underscore_is_not_in_the_manufacturer_part_number). The opposite desync ('_' to '-')
needs no check here: that SKU is not DigiKey's, and the lookup or the label-versus-DigiKey conflict catches it.
"""

import datetime
import re
from dataclasses import dataclass

MANUFACTURER_PART_NUMBER_ALLOWED_CHARACTER = re.compile(r'[A-Za-z0-9\-./#+,()_ ]')


@dataclass(frozen=True)
class FieldCharacterRule:
    """full_pattern is the whole-value rule; allowed_character names the offenders when it fails."""

    field_label: str
    full_pattern: re.Pattern
    allowed_character: re.Pattern
    parentheses_must_balance: bool = False


DIGIKEY_SKU_RULE = FieldCharacterRule(
    'DigiKey part number',
    re.compile(r'[A-Z0-9](?:(?!-ND)[A-Z0-9\-/.#+_])*-ND'),
    re.compile(r'[A-Z0-9\-/.#+_]'),
)
MANUFACTURER_PART_NUMBER_RULE = FieldCharacterRule(
    'manufacturer part number',
    re.compile(MANUFACTURER_PART_NUMBER_ALLOWED_CHARACTER.pattern + '+'),
    MANUFACTURER_PART_NUMBER_ALLOWED_CHARACTER,
    parentheses_must_balance=True,
)
LOT_CODE_RULE = FieldCharacterRule(
    'lot code', re.compile(r'[A-Za-z0-9\-/.]+'), re.compile(r'[A-Za-z0-9\-/.]')
)
DATE_CODE_PRINTABLE_CHARACTER = re.compile(r'[A-Za-z0-9\-/.+]')
DATE_CODE_9D_FIELD_LABEL = 'date code (9D)'
DATE_CODE_10D_FIELD_LABEL = 'date code (10D)'
RECOGNIZED_DATE_CODE_FORM_NAMES = (
    'YYWW',
    'YYMMDD',
    'YYYYWW',
    'YYYYMMDD',
    'YYWW followed by a letter',
    'YYWW followed by + and one or two digits',
)
COUNTRY_RULE = FieldCharacterRule('country of origin', re.compile(r'[A-Z]{2}'), re.compile(r'[A-Z]'))


def _is_iso_week_number(week_text: str) -> bool:
    return 1 <= int(week_text) <= 53


def _is_calendar_date(year: int, month_text: str, day_text: str) -> bool:
    try:
        datetime.date(year, int(month_text), int(day_text))
    except ValueError:
        return False
    return True


def recognized_date_code_form(date_code: str) -> str | None:
    """The name of the manufacturer date-code form date_code has, or None when it has none of them.

    The YYWW forms (alone, with a letter, with TI's +N) need a week 01..53, YYMMDD and YYYYMMDD a real calendar date, and YYYYWW a
    19xx/20xx year. A six-digit code is read as YYMMDD first, then as YYYYWW.
    """
    if re.fullmatch(r'\d{4}', date_code) and _is_iso_week_number(date_code[2:]):
        return 'YYWW'
    if re.fullmatch(r'\d{4}[A-Z]', date_code) and _is_iso_week_number(date_code[2:4]):
        return 'YYWW followed by a letter'
    if re.fullmatch(r'\d{4}\+\d{1,2}', date_code) and _is_iso_week_number(date_code[2:4]):
        return 'YYWW followed by + and one or two digits'
    if re.fullmatch(r'\d{6}', date_code):
        if _is_calendar_date(2000 + int(date_code[:2]), date_code[2:4], date_code[4:]):
            return 'YYMMDD'
        if date_code[:2] in ('19', '20') and _is_iso_week_number(date_code[4:]):
            return 'YYYYWW'
    if re.fullmatch(r'\d{8}', date_code) and _is_calendar_date(int(date_code[:4]), date_code[4:6], date_code[6:]):
        return 'YYYYMMDD'
    return None


def _parentheses_balance(text: str) -> bool:
    depth = 0
    for character in text:
        depth += (character == '(') - (character == ')')
        if depth < 0:
            return False
    return depth == 0


class ScanAudit:
    """Collects warnings and garbled-scan reasons while one label is parsed."""

    def __init__(self, initial_warnings: tuple[str, ...] | list[str] = ()):
        self.warnings: list[str] = list(initial_warnings)
        self.garbled_reasons: list[str] = []

    @property
    def scan_is_garbled(self) -> bool:
        return bool(self.garbled_reasons)

    def mark_garbled(self, reason: str, specific_warning: str | None = None) -> None:
        self.garbled_reasons.append(reason)
        self.warnings.append(specific_warning or f'{reason[0].upper()}{reason[1:]}.')

    def checked_value(self, rule: FieldCharacterRule, value: str | None) -> str | None:
        """The value if it obeys the rule; otherwise None, with the offending characters named."""
        if value is None or (
            rule.full_pattern.fullmatch(value)
            and not (rule.parentheses_must_balance and not _parentheses_balance(value))
        ):
            return value
        offending = ''.join(sorted({each for each in value if not rule.allowed_character.fullmatch(each)}))
        detail = (
            f'contains characters that cannot be on a real label ({offending!r})'
            if offending
            else 'does not have the form a real label has'
        )
        self.mark_garbled(
            f'{rule.field_label} {value!r} {detail}',
            f'The {rule.field_label} "{value}" {detail}; it was discarded.',
        )
        return None

    def checked_date_code(self, field_label: str, date_code: str | None) -> str | None:
        """The date code as raw text unless it holds characters no label prints, which marks the scan garbled.

        A printable code in none of RECOGNIZED_DATE_CODE_FORM_NAMES is still kept, with a soft warning only.
        """
        if date_code is None:
            return None
        offending = ''.join(sorted({each for each in date_code if not DATE_CODE_PRINTABLE_CHARACTER.fullmatch(each)}))
        if offending:
            detail = f'contains characters that cannot be on a real label ({offending!r})'
            self.mark_garbled(
                f'{field_label} {date_code!r} {detail}',
                f'The {field_label} "{date_code}" {detail}; it was discarded.',
            )
            return None
        if recognized_date_code_form(date_code) is None:
            self.warnings.append(
                f'The {field_label} "{date_code}" is not in a common form '
                f'({", ".join(RECOGNIZED_DATE_CODE_FORM_NAMES)}); it was kept exactly as printed.'
            )
        return date_code

    def final_warnings(self) -> tuple[str, ...]:
        if not self.scan_is_garbled:
            return tuple(self.warnings)
        summary = (
            f'This scan looks garbled ({"; ".join(self.garbled_reasons)}). '
            'Rescan the label; nothing from it should be trusted.'
        )
        return (summary, *self.warnings)


def warn_when_manufacturer_part_number_is_absent_from_embedding_sku(
    supplier_sku: str | None, manufacturer_part_number: str | None, audit: ScanAudit
) -> None:
    """DigiKey SKUs usually embed the MPN; informational only, since many legitimate SKUs (399-16441-1-ND) do not."""
    if not supplier_sku or not manufacturer_part_number:
        return
    embedded_candidate = re.sub(r'^\d+-', '', supplier_sku).removesuffix('-ND')
    if not re.search(r'[A-Za-z]', embedded_candidate):
        return
    if manufacturer_part_number not in supplier_sku:
        audit.warnings.append(
            f'The manufacturer part number "{manufacturer_part_number}" does not appear inside the DigiKey '
            f'part number "{supplier_sku}"; check that they belong to the same component.'
        )


def warn_when_digikey_part_number_underscore_is_not_in_the_manufacturer_part_number(
    supplier_sku: str | None, manufacturer_part_number: str | None, audit: ScanAudit
) -> None:
    """A '_' in the DigiKey part number is trusted only when the label's MPN has an underscore too and appears inside
    the part number, as DigiKey embeds it; otherwise (including a label without an MPN) a soft warning says it may
    be a Shift-desynchronized '-'. Never garbled: the DigiKey lookup still has the last word."""
    if not supplier_sku or '_' not in supplier_sku:
        return
    if manufacturer_part_number and '_' in manufacturer_part_number and manufacturer_part_number in supplier_sku:
        return
    audit.warnings.append(
        f'The DigiKey part number "{supplier_sku}" contains "_", which the manufacturer part number on the label '
        'does not account for; a scanner Shift desync can turn "-" into "_", so check it against the bag.'
    )
