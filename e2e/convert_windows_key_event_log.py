"""Turns a Windows Chrome key-event log (the recorder page's "+Xms keydown key=..." copy-out) into a replayable
recording under e2e/recordings/.

    .dev/venv/bin/python e2e/convert_windows_key_event_log.py scan-copy.txt e2e/recordings/name.json \
        --description "..." --replace-digits 1K<real-sales-order>=1K10000001 --replace-digits 10K<real-invoice>=10K200000002

--replace-digits anonymises order or invoice numbers: digits only, same length, each must occur once in the scan.
"""

import argparse
from pathlib import Path

from keystroke_scripts import windows_key_event_log_to_recording


def parse_digit_substitution(argument: str) -> tuple[str, str]:
    original, separator, replacement = argument.partition('=')
    if not separator:
        raise argparse.ArgumentTypeError('expected ORIGINAL=REPLACEMENT')
    return original, replacement


def main() -> None:
    argument_parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    argument_parser.add_argument('event_log', type=Path)
    argument_parser.add_argument('recording', type=Path)
    argument_parser.add_argument('--description', required=True)
    argument_parser.add_argument('--replace-digits', type=parse_digit_substitution, action='append', default=[])
    arguments = argument_parser.parse_args()
    recording = windows_key_event_log_to_recording(
        arguments.event_log.read_text(encoding='utf-8-sig'), arguments.description, arguments.replace_digits
    )
    arguments.recording.parent.mkdir(parents=True, exist_ok=True)
    recording.save(arguments.recording)
    print(f'{arguments.recording}: {len(recording.keystrokes)} keystrokes typing {recording.barcode!r}')


if __name__ == '__main__':
    main()
