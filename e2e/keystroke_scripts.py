"""Keystroke scripts: what a USB keyboard-wedge scanner makes Chrome deliver, as replayable CDP key events.

A script is a list of Keystroke, each a CDP Input.dispatchKeyEvent (rawKeyDown, char, keyUp) or Input.insertText
step, with the delay since the previous step. Scripts come from a recorded Windows Chrome event log
(windows_key_event_log_to_recording) or are generated from a barcode string (keystrokes_typing_barcode).
"""

import dataclasses
import enum
import json
import re
from pathlib import Path

RECORDINGS_DIRECTORY = Path(__file__).parent / 'recordings'

CDP_MODIFIER_BIT_BY_NAME = {'alt': 1, 'ctrl': 2, 'meta': 4, 'shift': 8}
MODIFIER_NAME_BY_KEY = {'Alt': 'alt', 'Control': 'ctrl', 'Meta': 'meta', 'Shift': 'shift'}
MODIFIER_NAMES_IN_LOG_ORDER = ('ctrl', 'alt', 'shift', 'meta')

WINDOWS_VIRTUAL_KEY_CODE_BY_CODE = {
    **{f'Key{letter}': ord(letter) for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'},
    **{f'Digit{digit}': 0x30 + digit for digit in range(10)},
    **{f'Numpad{digit}': 0x60 + digit for digit in range(10)},
    'Enter': 0x0D, 'NumpadEnter': 0x0D, 'Tab': 0x09, 'Space': 0x20, 'Backspace': 0x08, 'Escape': 0x1B,
    'ShiftLeft': 0x10, 'ShiftRight': 0x10, 'ControlLeft': 0x11, 'ControlRight': 0x11,
    'AltLeft': 0x12, 'AltRight': 0x12, 'MetaLeft': 0x5B, 'MetaRight': 0x5C,
    'Semicolon': 0xBA, 'Equal': 0xBB, 'Comma': 0xBC, 'Minus': 0xBD, 'Period': 0xBE, 'Slash': 0xBF,
    'Backquote': 0xC0, 'BracketLeft': 0xDB, 'Backslash': 0xDC, 'BracketRight': 0xDD, 'Quote': 0xDE,
    'NumpadMultiply': 0x6A, 'NumpadAdd': 0x6B, 'NumpadSubtract': 0x6D, 'NumpadDecimal': 0x6E, 'NumpadDivide': 0x6F,
}

US_LAYOUT_UNSHIFTED_CODE_BY_CHARACTER = {
    **{letter: f'Key{letter.upper()}' for letter in 'abcdefghijklmnopqrstuvwxyz'},
    **{str(digit): f'Digit{digit}' for digit in range(10)},
    ' ': 'Space', '-': 'Minus', '=': 'Equal', '[': 'BracketLeft', ']': 'BracketRight', '\\': 'Backslash',
    ';': 'Semicolon', "'": 'Quote', ',': 'Comma', '.': 'Period', '/': 'Slash', '`': 'Backquote',
}
US_LAYOUT_SHIFTED_CHARACTER_BY_UNSHIFTED = dict(
    zip('abcdefghijklmnopqrstuvwxyz1234567890-=[]\\;\',./`', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%^&*()_+{}|:"<>?~')
)
US_LAYOUT_SHIFTED_CODE_BY_CHARACTER = {
    shifted: US_LAYOUT_UNSHIFTED_CODE_BY_CHARACTER[unshifted]
    for unshifted, shifted in US_LAYOUT_SHIFTED_CHARACTER_BY_UNSHIFTED.items()
}
CTRL_CHORD_BY_CONTROL_CHARACTER = {
    '\x1d': (']', 'BracketRight', ('ctrl',)),
    '\x1e': ('^', 'Digit6', ('ctrl', 'shift')),
    '\x04': ('d', 'KeyD', ('ctrl',)),
}
WINDOWS_ALT_CODE_GLYPH_BY_CONTROL_CHARACTER = {'\x1d': '↔', '\x1e': '▲', '\x04': '♦'}
SCAN_TERMINATING_CHARACTERS = ('\r', '\n')


class SeparatorMode(enum.Enum):
    """How a scanner types the ASCII control characters (GS, RS, EOT) of a DataMatrix."""

    WINDOWS_ALT_CODE_KEYPRESS_ONLY = 'windows-alt-code-keypress-only'
    WINDOWS_ALT_CODE_GLYPH_INSERTED = 'windows-alt-code-glyph-inserted'
    CONTROL_CHARACTER_INSERTED = 'control-character-inserted'
    CTRL_CHORD = 'ctrl-chord'


@dataclasses.dataclass(frozen=True)
class Keystroke:
    """One CDP input step. type: rawKeyDown | char | keyUp | insertText. delay_ms: wait after the previous step."""

    type: str
    key: str = ''
    code: str = ''
    text: str = ''
    modifiers: tuple[str, ...] = ()
    location: int = 0
    delay_ms: float = 0.0

    def cdp_modifier_bits(self) -> int:
        return sum(CDP_MODIFIER_BIT_BY_NAME[name] for name in self.modifiers)

    def as_json_dict(self) -> dict:
        """type first, then only the fields that differ from their defaults."""
        json_dict = {'type': self.type}
        for field in dataclasses.fields(self):
            value = getattr(self, field.name)
            if field.name != 'type' and value != field.default:
                json_dict[field.name] = list(value) if isinstance(value, tuple) else value
        return json_dict

    @classmethod
    def from_json_dict(cls, json_dict: dict) -> 'Keystroke':
        return cls(**{**json_dict, 'modifiers': tuple(json_dict.get('modifiers', ()))})


@dataclasses.dataclass
class KeystrokeRecording:
    """A replayable scan: the keystrokes, the barcode they must yield, and the browser events Windows Chrome logged."""

    description: str
    barcode: str
    keystrokes: list[Keystroke]
    recorded_browser_events: list[str] = dataclasses.field(default_factory=list)
    source_user_agent: str = ''

    def save(self, path: Path) -> None:
        """One keystroke and one browser event per line, so recordings diff and review well."""
        header = json.dumps(
            {'description': self.description, 'source_user_agent': self.source_user_agent, 'barcode': self.barcode},
            indent=1,
            ensure_ascii=True,
        )[: -len('\n}')]
        keystroke_lines = ',\n  '.join(json.dumps(keystroke.as_json_dict(), ensure_ascii=True) for keystroke in self.keystrokes)
        event_lines = ',\n  '.join(json.dumps(line, ensure_ascii=True) for line in self.recorded_browser_events)
        path.write_text(
            f'{header},\n "keystrokes": [\n  {keystroke_lines}\n ],\n "recorded_browser_events": [\n  {event_lines}\n ]\n}}\n'
        )

    @classmethod
    def load(cls, path: Path) -> 'KeystrokeRecording':
        json_dict = json.loads(path.read_text())
        return cls(
            description=json_dict['description'],
            barcode=json_dict['barcode'],
            keystrokes=[Keystroke.from_json_dict(each) for each in json_dict['keystrokes']],
            recorded_browser_events=json_dict.get('recorded_browser_events', []),
            source_user_agent=json_dict.get('source_user_agent', ''),
        )


def visible_key_name(key: str) -> str:
    """The event-log spelling of a key value: control characters as <U+001D>, like the Windows recorder page."""
    return ''.join(f'<U+{ord(character):04X}>' if ord(character) < 0x20 else character for character in key)


def key_name_from_visible(visible: str) -> str:
    return re.sub(r'<U\+([0-9A-Fa-f]{4})>', lambda match: chr(int(match.group(1), 16)), visible)


def location_for_code(code: str) -> int:
    if code.endswith('Left'):
        return 1 if code[: -len('Left')] in ('Shift', 'Control', 'Alt', 'Meta') else 0
    if code.endswith('Right'):
        return 2 if code[: -len('Right')] in ('Shift', 'Control', 'Alt', 'Meta') else 0
    return 3 if code.startswith('Numpad') else 0


# ---- Windows Chrome event log -> recording ----

LOG_EVENT_LINE = re.compile(r'^\+(?P<delay>[0-9.]+)ms (?P<type>keydown|keyup|keypress|beforeinput|input)(?: (?P<rest>.*))?$')
KEY_EVENT_FIELDS = re.compile(r'^key=(?P<key>.*) code=(?P<code>\S*) mods=(?P<mods>\S*)(?: numlock=\S+)?$')
KEYPRESS_FIELDS = re.compile(r'^key=(?P<key>.*) charCode=(?P<char_code>\d+)$')
BEFOREINPUT_FIELDS = re.compile(r'^type=(?P<input_type>\S*) data=(?P<data>.*)$')
INPUT_FIELDS = re.compile(r'^data=(?P<data>.*)$')


@dataclasses.dataclass
class LoggedBrowserEvent:
    """One line of the Windows recorder page's EVENTS section, parsed; numlock and timing kept aside."""

    type: str
    delay_ms: float
    key: str = ''
    code: str = ''
    modifiers: tuple[str, ...] = ()
    char_code: int = 0
    input_type: str = ''
    data: str = ''

    def normalized_line(self) -> str:
        if self.type in ('keydown', 'keyup'):
            return f'{self.type} key={visible_key_name(self.key)} code={self.code} mods={"+".join(self.modifiers)}'
        if self.type == 'keypress':
            return f'keypress key={visible_key_name(self.key)} charCode={self.char_code}'
        if self.type == 'beforeinput':
            return f'beforeinput type={self.input_type} data={visible_key_name(self.data)}'
        return f'input data={visible_key_name(self.data)}'


def parse_windows_key_event_log(log_text: str) -> tuple[str, list[LoggedBrowserEvent]]:
    """(user agent line, events) from the recorder page's copy-out; VALUES and ENTER value= lines are ignored."""
    user_agent = log_text.splitlines()[0].strip() if log_text.strip() else ''
    events = []
    for line in log_text.splitlines():
        line_match = LOG_EVENT_LINE.match(line.rstrip('\r'))
        if not line_match:
            continue
        event_type, rest = line_match['type'], line_match['rest'] or ''
        event = LoggedBrowserEvent(type=event_type, delay_ms=float(line_match['delay']))
        if event_type in ('keydown', 'keyup'):
            fields = KEY_EVENT_FIELDS.match(rest)
            event.key, event.code = key_name_from_visible(fields['key']), fields['code']
            event.modifiers = tuple(name for name in fields['mods'].split('+') if name)
        elif event_type == 'keypress':
            fields = KEYPRESS_FIELDS.match(rest)
            event.key, event.char_code = key_name_from_visible(fields['key']), int(fields['char_code'])
        elif event_type == 'beforeinput':
            fields = BEFOREINPUT_FIELDS.match(rest)
            event.input_type, event.data = fields['input_type'], key_name_from_visible(fields['data'])
        else:
            event.data = key_name_from_visible(INPUT_FIELDS.match(rest)['data'])
        events.append(event)
    return user_agent, events


def text_typed_by_logged_events(events: list[LoggedBrowserEvent]) -> str:
    """Every keypress character in order, Enter excluded: what the scanner meant to type."""
    return ''.join(chr(event.char_code) for event in events if event.type == 'keypress' and event.char_code != 13)


def substitute_typed_digits(events: list[LoggedBrowserEvent], original: str, replacement: str) -> None:
    """Rewrites, in place, the keystrokes that typed `original` (once in the scan) so they type `replacement`.

    Only digit-for-digit changes of equal length are supported, so shift state and event shapes stay identical.
    """
    if len(original) != len(replacement):
        raise ValueError(f'{original!r} and {replacement!r} differ in length')
    typed_text = text_typed_by_logged_events(events)
    if typed_text.count(original) != 1:
        raise ValueError(f'{original!r} occurs {typed_text.count(original)} times in the scan, expected once')
    keypress_indices = [
        index for index, event in enumerate(events) if event.type == 'keypress' and event.char_code != 13
    ]
    start = typed_text.index(original)
    claimed_keyup_indices: set[int] = set()
    for offset, (old_character, new_character) in enumerate(zip(original, replacement)):
        if old_character == new_character:
            continue
        if not (old_character.isdigit() and new_character.isdigit()):
            raise ValueError(f'only digits can be substituted, not {old_character!r} -> {new_character!r}')
        keypress_index = keypress_indices[start + offset]
        previous_keypress_index = keypress_indices[start + offset - 1] if start + offset else -1
        next_keypress_index = keypress_indices[start + offset + 1] if start + offset + 1 < len(keypress_indices) else len(events)
        old_code, new_code = f'Digit{old_character}', f'Digit{new_character}'
        keydown_index = next(
            index
            for index in range(keypress_index - 1, previous_keypress_index, -1)
            if events[index].type == 'keydown' and events[index].code == old_code
        )
        keyup_index = next(
            index
            for index in range(keypress_index + 1, len(events))
            if events[index].type == 'keyup' and events[index].code == old_code and index not in claimed_keyup_indices
        )
        claimed_keyup_indices.add(keyup_index)
        for index in (keydown_index, keyup_index):
            events[index].key, events[index].code = new_character, new_code
        events[keypress_index].key, events[keypress_index].char_code = new_character, ord(new_character)
        for index in range(keypress_index + 1, next_keypress_index):
            if events[index].type in ('beforeinput', 'input') and events[index].data == old_character:
                events[index].data = new_character


def keystrokes_reproducing_logged_events(events: list[LoggedBrowserEvent]) -> list[Keystroke]:
    """keydown -> rawKeyDown, keypress -> char (text = the character), keyup -> keyUp; beforeinput and input are
    what Chrome derives from those, so they only add to the delay. The first keystroke gets no delay."""
    keystrokes: list[Keystroke] = []
    held_modifiers: tuple[str, ...] = ()
    code_of_last_keydown_by_key: dict[str, str] = {}
    pending_delay_ms = 0.0
    for event in events:
        pending_delay_ms += event.delay_ms
        if event.type in ('beforeinput', 'input'):
            continue
        delay_ms = round(pending_delay_ms, 3) if keystrokes else 0.0
        pending_delay_ms = 0.0
        if event.type == 'keypress':
            text = '\r' if event.char_code == 13 else chr(event.char_code)
            code = code_of_last_keydown_by_key.get(event.key, '')
            keystrokes.append(
                Keystroke('char', key=event.key, code=code, text=text, modifiers=held_modifiers, location=location_for_code(code), delay_ms=delay_ms)
            )
            continue
        held_modifiers = tuple(name for name in MODIFIER_NAMES_IN_LOG_ORDER if name in event.modifiers)
        if event.type == 'keydown':
            code_of_last_keydown_by_key[event.key] = event.code
        keystrokes.append(
            Keystroke(
                'rawKeyDown' if event.type == 'keydown' else 'keyUp',
                key=event.key,
                code=event.code,
                modifiers=held_modifiers,
                location=location_for_code(event.code),
                delay_ms=delay_ms,
            )
        )
    return keystrokes


def windows_key_event_log_to_recording(
    log_text: str, description: str, digit_substitutions: list[tuple[str, str]] = ()
) -> KeystrokeRecording:
    user_agent, events = parse_windows_key_event_log(log_text)
    for original, replacement in digit_substitutions:
        substitute_typed_digits(events, original, replacement)
    return KeystrokeRecording(
        description=description,
        barcode=text_typed_by_logged_events(events),
        keystrokes=keystrokes_reproducing_logged_events(events),
        recorded_browser_events=[event.normalized_line() for event in events],
        source_user_agent=user_agent,
    )


# ---- barcode string -> generated keystrokes ----


def keystrokes_typing_printable_character(character: str, inter_key_delay_ms: float) -> list[Keystroke]:
    """US layout; a shifted character is typed the way the recorded scanner does: Shift up before the key up."""
    if character in US_LAYOUT_UNSHIFTED_CODE_BY_CHARACTER:
        code = US_LAYOUT_UNSHIFTED_CODE_BY_CHARACTER[character]
        return [
            Keystroke('rawKeyDown', key=character, code=code, delay_ms=inter_key_delay_ms),
            Keystroke('char', key=character, code=code, text=character),
            Keystroke('keyUp', key=character, code=code, delay_ms=inter_key_delay_ms / 2),
        ]
    if character in US_LAYOUT_SHIFTED_CODE_BY_CHARACTER:
        code = US_LAYOUT_SHIFTED_CODE_BY_CHARACTER[character]
        unshifted = next(key for key, value in US_LAYOUT_SHIFTED_CHARACTER_BY_UNSHIFTED.items() if value == character)
        return [
            Keystroke('rawKeyDown', key='Shift', code='ShiftLeft', modifiers=('shift',), location=1, delay_ms=inter_key_delay_ms),
            Keystroke('rawKeyDown', key=character, code=code, modifiers=('shift',)),
            Keystroke('char', key=character, code=code, text=character, modifiers=('shift',)),
            Keystroke('keyUp', key='Shift', code='ShiftLeft', location=1, delay_ms=inter_key_delay_ms / 2),
            Keystroke('keyUp', key=unshifted, code=code),
        ]
    raise ValueError(f'no US-layout key types {character!r}; use a separator mode for control characters')


def keystrokes_typing_control_character(character: str, separator_mode: SeparatorMode, inter_key_delay_ms: float) -> list[Keystroke]:
    """GS/RS/EOT (or any C0 character) the way a scanner in `separator_mode` types it."""
    if separator_mode is SeparatorMode.CTRL_CHORD:
        chord_key, chord_code, chord_modifiers = CTRL_CHORD_BY_CONTROL_CHARACTER[character]
        modifier_downs = [
            Keystroke('rawKeyDown', key='Control', code='ControlLeft', modifiers=('ctrl',), location=1, delay_ms=inter_key_delay_ms)
        ]
        if 'shift' in chord_modifiers:
            modifier_downs.append(Keystroke('rawKeyDown', key='Shift', code='ShiftLeft', modifiers=('ctrl', 'shift'), location=1))
        modifier_ups = [Keystroke('keyUp', key='Control', code='ControlLeft', location=1)]
        if 'shift' in chord_modifiers:
            modifier_ups.insert(0, Keystroke('keyUp', key='Shift', code='ShiftLeft', modifiers=('ctrl',), location=1))
        return [
            *modifier_downs,
            Keystroke('rawKeyDown', key=chord_key, code=chord_code, modifiers=chord_modifiers),
            Keystroke('char', key=chord_key, code=chord_code, text=character, modifiers=chord_modifiers),
            Keystroke('keyUp', key=chord_key, code=chord_code, modifiers=chord_modifiers, delay_ms=inter_key_delay_ms / 2),
            *modifier_ups,
        ]
    if separator_mode is SeparatorMode.CONTROL_CHARACTER_INSERTED:
        return [Keystroke('insertText', text=character, delay_ms=inter_key_delay_ms)]
    keystrokes = [Keystroke('rawKeyDown', key='Alt', code='AltLeft', modifiers=('alt',), location=1, delay_ms=inter_key_delay_ms)]
    for digit in f'{ord(character):03d}':
        keystrokes += [
            Keystroke('rawKeyDown', key=digit, code=f'Numpad{digit}', modifiers=('alt',), location=3, delay_ms=inter_key_delay_ms / 2),
            Keystroke('keyUp', key=digit, code=f'Numpad{digit}', modifiers=('alt',), location=3, delay_ms=inter_key_delay_ms / 2),
        ]
    keystrokes.append(Keystroke('keyUp', key='Alt', code='AltLeft', location=1, delay_ms=inter_key_delay_ms / 2))
    if separator_mode is SeparatorMode.WINDOWS_ALT_CODE_GLYPH_INSERTED:
        glyph = WINDOWS_ALT_CODE_GLYPH_BY_CONTROL_CHARACTER[character]
        keystrokes.append(Keystroke('char', key=glyph, text=glyph))
    else:
        keystrokes.append(Keystroke('char', key=character, text=character))
    return keystrokes


def keystrokes_pressing_enter(inter_key_delay_ms: float) -> list[Keystroke]:
    return [
        Keystroke('rawKeyDown', key='Enter', code='Enter', delay_ms=inter_key_delay_ms),
        Keystroke('char', key='Enter', code='Enter', text='\r'),
        Keystroke('keyUp', key='Enter', code='Enter', delay_ms=inter_key_delay_ms / 2),
    ]


def keystrokes_typing_barcode(
    barcode: str,
    separator_mode: SeparatorMode = SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY,
    inter_key_delay_ms: float = 1.0,
    terminate_with_enter: bool = True,
) -> list[Keystroke]:
    """What a wedge scanner types for `barcode`. CR or LF anywhere in it is an Enter press, like a scanner sends it.

    inter_key_delay_ms is the gap before each key press; realistic scanners are 0 to 2 ms.
    """
    keystrokes: list[Keystroke] = []
    for character in barcode:
        if character in SCAN_TERMINATING_CHARACTERS:
            keystrokes += keystrokes_pressing_enter(inter_key_delay_ms)
        elif ord(character) < 0x20:
            keystrokes += keystrokes_typing_control_character(character, separator_mode, inter_key_delay_ms)
        else:
            keystrokes += keystrokes_typing_printable_character(character, inter_key_delay_ms)
    if terminate_with_enter:
        keystrokes += keystrokes_pressing_enter(inter_key_delay_ms)
    if keystrokes:
        keystrokes[0] = dataclasses.replace(keystrokes[0], delay_ms=0.0)
    return keystrokes


def keystrokes_typed_by_hand(text: str, inter_key_delay_ms: float = 80.0) -> list[Keystroke]:
    return keystrokes_typing_barcode(text, inter_key_delay_ms=inter_key_delay_ms)


NETUM_C750_FACTORY_SPEED_INTER_KEY_DELAY_MS = 4.0


def text_typed_by_plain_key_scanner_replacing_gs_with_backtick(datamatrix_content: str) -> str:
    """A scanner in plain-key mode (NETUM C750 $KEY#M3) drops every C0 control character; its one replacement rule
    turns GS into a backtick first, so only RS and EOT vanish."""
    with_backticks = datamatrix_content.replace('\x1d', '`')
    return ''.join(character for character in with_backticks if ord(character) >= 0x20 or character in SCAN_TERMINATING_CHARACTERS)


def keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick(
    datamatrix_content: str, inter_key_delay_ms: float = NETUM_C750_FACTORY_SPEED_INTER_KEY_DELAY_MS
) -> list[Keystroke]:
    """No Alt, no Ctrl: only printable keys (backtick is the Backquote key) and the Enter suffix."""
    return keystrokes_typing_barcode(
        text_typed_by_plain_key_scanner_replacing_gs_with_backtick(datamatrix_content), inter_key_delay_ms=inter_key_delay_ms
    )
