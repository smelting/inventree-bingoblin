"""The CDP replay reproduces, event for event, what Windows Chrome logged for a real scan. Needs no InvenTree."""

import pytest
from browser_event_log import (
    install_browser_event_log,
    recorded_browser_event_lines,
    untrusted_event_count,
)
from cdp_keystroke_replay import replay_keystrokes
from keystroke_scripts import SeparatorMode, keystrokes_typing_barcode

GS = '\x1d'
SEPARATOR_INTACT_SCAN = '[)>\x1e06' + GS + 'P738-RMCF0805FT51R0CT-ND' + GS + '1PRMCF0805FT51R0' + GS + 'Q100\x1e\x04'


@pytest.fixture
def plain_input_page(page):
    page.set_content('<input id="scan" autocomplete="off">')
    page.focus('#scan')
    install_browser_event_log(page)
    return page


def test_replayed_windows_recording_fires_exactly_the_recorded_browser_events(plain_input_page, windows_alt_code_recording):
    replay_keystrokes(plain_input_page, windows_alt_code_recording.keystrokes)
    assert recorded_browser_event_lines(plain_input_page) == windows_alt_code_recording.recorded_browser_events
    assert untrusted_event_count(plain_input_page) == 0


def test_alt_code_separator_is_a_keypress_that_chrome_does_not_insert(plain_input_page, windows_alt_code_recording):
    replay_keystrokes(plain_input_page, windows_alt_code_recording.keystrokes)
    lines = recorded_browser_event_lines(plain_input_page)
    first_group_separator = lines.index('keypress key=<U+001D> charCode=29')
    assert lines[first_group_separator - 8 : first_group_separator + 2] == [
        'keydown key=Alt code=AltLeft mods=alt',
        'keydown key=0 code=Numpad0 mods=alt',
        'keyup key=0 code=Numpad0 mods=alt',
        'keydown key=2 code=Numpad2 mods=alt',
        'keyup key=2 code=Numpad2 mods=alt',
        'keydown key=9 code=Numpad9 mods=alt',
        'keyup key=9 code=Numpad9 mods=alt',
        'keyup key=Alt code=AltLeft mods=',
        'keypress key=<U+001D> charCode=29',
        'keydown key=Shift code=ShiftLeft mods=shift',
    ]
    assert not any('<U+00' in line for line in lines if line.startswith(('beforeinput', 'input')))
    typed_without_separators = ''.join(c for c in windows_alt_code_recording.barcode if ord(c) >= 0x20)
    assert plain_input_page.input_value('#scan') == typed_without_separators


@pytest.mark.parametrize(
    ('separator_mode', 'expected_value', 'expected_separator_lines'),
    [
        (SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, SEPARATOR_INTACT_SCAN.translate({0x1d: None, 0x1e: None, 0x04: None}), ['keypress key=<U+001D> charCode=29']),
        (SeparatorMode.WINDOWS_ALT_CODE_GLYPH_INSERTED, SEPARATOR_INTACT_SCAN.translate({0x1d: '↔', 0x1e: '▲', 0x04: '♦'}), ['keypress key=↔ charCode=8596', 'beforeinput type=insertText data=↔', 'input data=↔']),
        (SeparatorMode.CONTROL_CHARACTER_INSERTED, SEPARATOR_INTACT_SCAN, ['beforeinput type=insertText data=<U+001D>', 'input data=<U+001D>']),
        (SeparatorMode.CTRL_CHORD, SEPARATOR_INTACT_SCAN.translate({0x1d: None, 0x1e: None, 0x04: None}), ['keydown key=] code=BracketRight mods=ctrl', 'keypress key=] charCode=29', 'keyup key=] code=BracketRight mods=ctrl', 'keyup key=Control code=ControlLeft mods=']),
    ],
    ids=lambda value: value.value if isinstance(value, SeparatorMode) else '',
)
def test_generated_separator_modes_fire_the_events_of_that_scanner_configuration(
    plain_input_page, separator_mode, expected_value, expected_separator_lines
):
    replay_keystrokes(plain_input_page, keystrokes_typing_barcode(SEPARATOR_INTACT_SCAN, separator_mode, terminate_with_enter=False))
    lines = recorded_browser_event_lines(plain_input_page)
    first_separator_line = lines.index(expected_separator_lines[0])
    assert lines[first_separator_line : first_separator_line + len(expected_separator_lines)] == expected_separator_lines
    assert plain_input_page.input_value('#scan') == expected_value
