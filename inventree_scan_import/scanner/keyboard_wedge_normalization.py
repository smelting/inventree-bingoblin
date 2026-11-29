"""Undo what a USB scanner in HID keyboard mode does to a 2D barcode on its way through the keyboard layer."""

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

LINE_TERMINATORS_AND_SPACES = ' \t\r\n'


def normalize_keyboard_wedge_scan(typed_text: str) -> str:
    """Map Alt-code glyphs back to GS/RS/EOT, repair a shift-stuck '{)>' header, trim Enter and spaces.

    Never uses str.strip(): Python treats GS and RS as whitespace and would eat the trailer.
    """
    normalized = ''.join(
        WINDOWS_ALT_CODE_GLYPH_TO_CONTROL_CHARACTER.get(character, character)
        for character in typed_text
    )
    normalized = normalized.strip(LINE_TERMINATORS_AND_SPACES)
    if normalized.startswith(SHIFTED_MESSAGE_HEADER_TYPED_BY_SCANNER):
        normalized = ISO15434_MESSAGE_HEADER + normalized[len(SHIFTED_MESSAGE_HEADER_TYPED_BY_SCANNER):]
    return normalized
