"""Safety net for scans a keyboard-wedge scanner garbled (desynchronized Shift/Alt, dropped or reordered characters).

A field that breaks its character rule is never shown: it becomes None, gets its own warning and marks the whole
scan garbled, because a scan that is wrong in one place cannot be trusted anywhere.
"""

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
    re.compile(r'[A-Z0-9](?:(?!-ND)[A-Z0-9\-/.#+])*-ND'),
    re.compile(r'[A-Z0-9\-/.#+]'),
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
DATE_CODE_9D_RULE = FieldCharacterRule('date code (9D)', re.compile(r'\d{4}'), re.compile(r'\d'))
DATE_CODE_10D_RULE = FieldCharacterRule('date code (10D)', re.compile(r'\d{6}|\d{8}'), re.compile(r'\d'))
COUNTRY_RULE = FieldCharacterRule('country of origin', re.compile(r'[A-Z]{2}'), re.compile(r'[A-Z]'))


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
