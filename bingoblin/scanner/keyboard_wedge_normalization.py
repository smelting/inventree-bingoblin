"""Undo what a USB scanner in HID keyboard mode does to a 2D barcode on its way through the keyboard layer."""

import re

GROUP_SEPARATOR = '\x1d'
RECORD_SEPARATOR = '\x1e'
END_OF_TRANSMISSION = '\x04'

ISO15434_MESSAGE_HEADER = '[)>'

WINDOWS_ALT_CODE_GLYPH_TO_CONTROL_CHARACTER = {
    '↔': GROUP_SEPARATOR,
    '▲': RECORD_SEPARATOR,
    '♦': END_OF_TRANSMISSION,
}

SHIFTED_MESSAGE_HEADER_TYPED_BY_SCANNER = '{)>'

LEGACY_MOUSER_PREFIX = '>'
LINE_TERMINATORS_AND_SPACES = ' \t\r\n'

BACKTICK = '`'
BACKTICK_SEPARATED_ENVELOPE_START = re.compile(r'(>?\[\)>)([\x1e`]?)06`')


def restore_backtick_separators(scan: str) -> str:
    """Turn a scanner's GS-to-backtick replacement back into GS, only inside a ['>'] '[)>' [RS] '06' '`' envelope.

    The optional leading '>' is Mouser's legacy header and is kept so the envelope parser still sees it.

    A backtick standing in for the RS after the header becomes RS; control characters the scanner dropped stay absent.
    """
    envelope_start = BACKTICK_SEPARATED_ENVELOPE_START.match(scan)
    if envelope_start is None:
        return scan
    header_end = envelope_start.end(2)
    restored_header = envelope_start.group(1) + (RECORD_SEPARATOR if envelope_start.group(2) else '')
    return restored_header + scan[header_end:].replace(BACKTICK, GROUP_SEPARATOR)


def normalize_keyboard_wedge_scan(typed_text: str) -> str:
    """Map Alt-code glyphs back to GS/RS/EOT, repair a shift-stuck '{)>' header (also after Mouser's legacy '>'), trim Enter and spaces.

    Never uses str.strip(): Python treats GS and RS as whitespace and would eat the trailer.
    """
    normalized = ''.join(
        WINDOWS_ALT_CODE_GLYPH_TO_CONTROL_CHARACTER.get(character, character)
        for character in typed_text
    )
    normalized = normalized.strip(LINE_TERMINATORS_AND_SPACES)
    legacy_prefix = (
        LEGACY_MOUSER_PREFIX
        if normalized.startswith(LEGACY_MOUSER_PREFIX + SHIFTED_MESSAGE_HEADER_TYPED_BY_SCANNER)
        else ''
    )
    shifted_header_start = len(legacy_prefix)
    if normalized.startswith(SHIFTED_MESSAGE_HEADER_TYPED_BY_SCANNER, shifted_header_start):
        normalized = (
            legacy_prefix
            + ISO15434_MESSAGE_HEADER
            + normalized[shifted_header_start + len(SHIFTED_MESSAGE_HEADER_TYPED_BY_SCANNER):]
        )
    return restore_backtick_separators(normalized)
