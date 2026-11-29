"""ISO/IEC 15434 format-06 envelope: '[)>' RS '06' GS field GS field ... RS EOT."""

import re
from dataclasses import dataclass

from .keyboard_wedge_normalization import (
    END_OF_TRANSMISSION,
    GROUP_SEPARATOR,
    ISO15434_MESSAGE_HEADER,
    RECORD_SEPARATOR,
)
from .scanned_label import DataIdentifierField, UnrecognizedBarcodeError

LEGACY_MOUSER_MESSAGE_HEADER = '>' + ISO15434_MESSAGE_HEADER
SUPPORTED_FORMAT_CODE = '06'
DATA_IDENTIFIER_PATTERN = re.compile(r'(\d{0,3}[A-Z])(.*)', re.DOTALL)


@dataclass(frozen=True)
class Iso15434Envelope:
    """Either the split fields, or (when the scanner dropped every GS) the unsplit body for supplier-specific recovery."""

    fields: tuple[DataIdentifierField, ...] | None
    body_with_separators_lost: str | None
    unparseable_field_texts: tuple[str, ...] = ()


def looks_like_iso15434_envelope(normalized_scan: str) -> bool:
    return normalized_scan.startswith((ISO15434_MESSAGE_HEADER, LEGACY_MOUSER_MESSAGE_HEADER))


def parse_iso15434_envelope(normalized_scan: str) -> Iso15434Envelope:
    """Split a format-06 message into data identifier fields; tolerates a missing RS after the header."""
    body = normalized_scan
    if body.startswith(LEGACY_MOUSER_MESSAGE_HEADER):
        body = body[len(LEGACY_MOUSER_MESSAGE_HEADER):]
    elif body.startswith(ISO15434_MESSAGE_HEADER):
        body = body[len(ISO15434_MESSAGE_HEADER):]
    else:
        raise UnrecognizedBarcodeError('Not an ISO/IEC 15434 message: it does not start with "[)>".')

    body = body.removeprefix(RECORD_SEPARATOR)
    if not body.startswith(SUPPORTED_FORMAT_CODE):
        raise UnrecognizedBarcodeError(
            f'ISO/IEC 15434 format "{body[:2]}" is not supported; only format 06 labels can be read.'
        )
    body = body[len(SUPPORTED_FORMAT_CODE):]
    body = body.removesuffix(END_OF_TRANSMISSION).removesuffix(RECORD_SEPARATOR)

    if GROUP_SEPARATOR not in body:
        return Iso15434Envelope(fields=None, body_with_separators_lost=body)

    fields = []
    unparseable_field_texts = []
    for field_text in body.split(GROUP_SEPARATOR):
        if not field_text:
            continue
        identifier_match = DATA_IDENTIFIER_PATTERN.fullmatch(field_text)
        if identifier_match is None:
            unparseable_field_texts.append(field_text)
            continue
        fields.append(DataIdentifierField(identifier_match.group(1), identifier_match.group(2)))
    return Iso15434Envelope(
        fields=tuple(fields),
        body_with_separators_lost=None,
        unparseable_field_texts=tuple(unparseable_field_texts),
    )
