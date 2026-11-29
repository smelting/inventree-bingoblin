/**
 * A HID-keyboard scanner can only send GS/RS/EOT as Ctrl chords (Ctrl+] = GS, Ctrl+^ = RS, Ctrl+D = EOT).
 * The browser never puts those into an input's value, so they are recovered from keydown here.
 */
const CONTROL_CHARACTER_BY_CTRL_CHORD_KEY: Record<string, string> = {
  ']': '\x1d',
  '^': '\x1e',
  '6': '\x1e',
  d: '\x04',
  D: '\x04',
};

export function controlCharacterForKeydown(event: {
  key: string;
  ctrlKey: boolean;
  altKey: boolean;
  metaKey: boolean;
}): string | null {
  if (event.key.length === 1 && event.key.charCodeAt(0) < 0x20) {
    return event.key;
  }
  if (!event.ctrlKey || event.altKey || event.metaKey) {
    return null;
  }
  return CONTROL_CHARACTER_BY_CTRL_CHORD_KEY[event.key] ?? null;
}

const VISIBLE_NAME_BY_CONTROL_CHARACTER: Record<string, string> = {
  '\x1d': '⟨GS⟩',
  '\x1e': '⟨RS⟩',
  '\x04': '⟨EOT⟩',
};

export function withControlCharactersVisible(rawBarcode: string): string {
  return Array.from(rawBarcode)
    .map((character) => VISIBLE_NAME_BY_CONTROL_CHARACTER[character] ?? character)
    .join('');
}
