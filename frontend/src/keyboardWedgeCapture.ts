/**
 * A HID-keyboard scanner types GS/RS/EOT either as Ctrl chords (Ctrl+] = GS, Ctrl+^ = RS, Ctrl+D = EOT) or as
 * Windows Alt codes (Alt + Numpad 0 2 9). Browsers never put those into an input's value on their own:
 * Ctrl chords only show up in keydown, and Chrome on Windows delivers an Alt code only as a keypress.
 */
const CONTROL_CHARACTER_BY_CTRL_CHORD_KEY: Record<string, string> = {
  ']': '\x1d',
  '^': '\x1e',
  '6': '\x1e',
  d: '\x04',
  D: '\x04',
};

const CARRIAGE_RETURN_CHAR_CODE = 13;
const FIRST_PRINTABLE_CHAR_CODE = 0x20;

export const SCAN_COMPLETES_AFTER_QUIET_MILLISECONDS_FOLLOWING_ENTER = 100;

export function controlCharacterForKeydown(event: {
  key: string;
  ctrlKey: boolean;
  altKey: boolean;
  metaKey: boolean;
}): string | null {
  if (event.key.length === 1 && event.key.charCodeAt(0) < FIRST_PRINTABLE_CHAR_CODE) {
    return event.key;
  }
  if (!event.ctrlKey || event.altKey || event.metaKey) {
    return null;
  }
  return CONTROL_CHARACTER_BY_CTRL_CHORD_KEY[event.key] ?? null;
}

/** React drops keypress events below charCode 32, so this is fed from a native listener. Enter is left alone. */
export function controlCharacterForKeypress(event: { charCode: number }): string | null {
  const charCode = event.charCode;
  if (charCode <= 0 || charCode >= FIRST_PRINTABLE_CHAR_CODE || charCode === CARRIAGE_RETURN_CHAR_CODE) {
    return null;
  }
  return String.fromCharCode(charCode);
}

const CONTROL_CHARACTER_BY_WINDOWS_ALT_CODE_GLYPH: Record<string, string> = {
  '↔': '\x1d',
  '▲': '\x1e',
  '♦': '\x04',
};

const NUMPAD_DIGIT_CODE = /^Numpad([0-9])$/;

const KEYS_THAT_DO_NOT_INTERRUPT_AN_ALT_CODE = new Set(['Shift', 'Control', 'Meta', 'NumLock', 'CapsLock']);

type KeyEventFacts = { key: string; code: string; altKey: boolean };

export type BrowserDeliveredCharacterVerdict =
  | { action: 'insert'; character: string }
  | { action: 'swallow' }
  | { action: 'let-browser-insert' };

/**
 * Decodes Alt+Numpad sequences from keydown/keyup for browsers that deliver no keypress, without double insertion
 * on browsers that do. A copy the browser delivers itself (keypress, or beforeinput of the control character or
 * its glyph) while Alt is still held wins, and the Alt release then emits nothing. When the Alt release emits
 * first, the browser's copy that follows before the next real keystroke is swallowed.
 */
export class WindowsAltCodeDecoder {
  private digitsTypedWhileAltHeld: string | null = null;
  private browserAlreadyDeliveredThisAltCode = false;
  private emittedCharacterAwaitingBrowserCopy: string | null = null;

  observeKeydown(event: KeyEventFacts): void {
    if (KEYS_THAT_DO_NOT_INTERRUPT_AN_ALT_CODE.has(event.key)) {
      return;
    }
    this.emittedCharacterAwaitingBrowserCopy = null;
    if (event.key === 'Alt') {
      this.digitsTypedWhileAltHeld = '';
      this.browserAlreadyDeliveredThisAltCode = false;
      return;
    }
    const numpadDigit = NUMPAD_DIGIT_CODE.exec(event.code);
    if (event.altKey && numpadDigit) {
      this.digitsTypedWhileAltHeld = (this.digitsTypedWhileAltHeld ?? '') + numpadDigit[1];
      return;
    }
    this.digitsTypedWhileAltHeld = null;
  }

  /** The control character to insert as Alt is released; null when there is none or the browser already sent it. */
  observeKeyup(event: KeyEventFacts): string | null {
    if (event.key !== 'Alt') {
      return null;
    }
    const digits = this.digitsTypedWhileAltHeld;
    const browserAlreadyDelivered = this.browserAlreadyDeliveredThisAltCode;
    this.digitsTypedWhileAltHeld = null;
    this.browserAlreadyDeliveredThisAltCode = false;
    if (!digits || browserAlreadyDelivered) {
      return null;
    }
    const altCodeValue = Number.parseInt(digits, 10) % 256;
    if (altCodeValue <= 0 || altCodeValue >= FIRST_PRINTABLE_CHAR_CODE) {
      return null;
    }
    const controlCharacter = String.fromCharCode(altCodeValue);
    this.emittedCharacterAwaitingBrowserCopy = controlCharacter;
    return controlCharacter;
  }

  /** For a character arriving by keypress or beforeinput; a glyph only counts as a control character inside an Alt code. */
  judgeBrowserDeliveredCharacter(character: string): BrowserDeliveredCharacterVerdict {
    const withinAltCode =
      this.digitsTypedWhileAltHeld !== null || this.emittedCharacterAwaitingBrowserCopy !== null;
    const controlCharacterFromGlyph = withinAltCode
      ? CONTROL_CHARACTER_BY_WINDOWS_ALT_CODE_GLYPH[character]
      : undefined;
    const controlCharacter =
      controlCharacterFromGlyph ??
      (character.length === 1 && character.charCodeAt(0) < FIRST_PRINTABLE_CHAR_CODE ? character : null);
    if (controlCharacter === null) {
      return { action: 'let-browser-insert' };
    }
    if (this.emittedCharacterAwaitingBrowserCopy === controlCharacter) {
      this.emittedCharacterAwaitingBrowserCopy = null;
      return { action: 'swallow' };
    }
    if (this.digitsTypedWhileAltHeld !== null) {
      this.browserAlreadyDeliveredThisAltCode = true;
    }
    return { action: 'insert', character: controlCharacter };
  }
}

export type TimerFunctions = {
  setTimeout: (callback: () => void, milliseconds: number) => unknown;
  clearTimeout: (handle: unknown) => void;
};

const BROWSER_TIMERS: TimerFunctions = {
  setTimeout: (callback, milliseconds) => globalThis.setTimeout(callback, milliseconds),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/**
 * Enter only completes a scan once nothing more is typed for the quiet period, so a CR inside a scanner burst
 * does not split the scan in two; content arriving during the quiet period cancels that Enter.
 */
export class ScanCompletionAfterQuietEnter {
  private readonly completeScan: () => void;
  private readonly quietMilliseconds: number;
  private readonly timers: TimerFunctions;
  private pendingCompletionTimer: unknown = null;

  constructor(
    completeScan: () => void,
    quietMilliseconds = SCAN_COMPLETES_AFTER_QUIET_MILLISECONDS_FOLLOWING_ENTER,
    timers: TimerFunctions = BROWSER_TIMERS,
  ) {
    this.completeScan = completeScan;
    this.quietMilliseconds = quietMilliseconds;
    this.timers = timers;
  }

  enterPressed(): void {
    this.cancelPendingCompletion();
    this.pendingCompletionTimer = this.timers.setTimeout(() => {
      this.pendingCompletionTimer = null;
      this.completeScan();
    }, this.quietMilliseconds);
  }

  contentArrived(): void {
    this.cancelPendingCompletion();
  }

  cancelPendingCompletion(): void {
    if (this.pendingCompletionTimer !== null) {
      this.timers.clearTimeout(this.pendingCompletionTimer);
      this.pendingCompletionTimer = null;
    }
  }
}

export type CompletedKeyboardWedgeScan = {
  typedText: string;
  largestGapBetweenArrivingCharactersMilliseconds: number;
  altKeyPressCount: number;
};

/**
 * Makes `input` a scanner capture: Ctrl chords, Alt codes and their glyphs become GS/RS/EOT, printable characters
 * (backtick included) are left to the browser, and a scan completes after the quiet period following Enter.
 * Returns the detach function.
 */
export function attachKeyboardWedgeCapture(
  input: HTMLInputElement,
  onScanCompleted: (scan: CompletedKeyboardWedgeScan) => void,
): () => void {
  const altCodeDecoder = new WindowsAltCodeDecoder();
  let arrivalTimestamps: number[] = [];
  let altKeyPressCount = 0;
  const scanCompletion = new ScanCompletionAfterQuietEnter(() => {
    const typedText = input.value;
    const gaps = arrivalTimestamps.slice(1).map((timestamp, index) => timestamp - arrivalTimestamps[index]);
    const completedScan = {
      typedText,
      largestGapBetweenArrivingCharactersMilliseconds: Math.max(0, ...gaps),
      altKeyPressCount,
    };
    input.value = '';
    arrivalTimestamps = [];
    altKeyPressCount = 0;
    if (typedText.trim() !== '') onScanCompleted(completedScan);
  });
  const contentArrived = () => {
    arrivalTimestamps.push(performance.now());
    scanCompletion.contentArrived();
  };
  const insertAtCaret = (character: string) => {
    const caretEnd = input.value.length;
    input.setRangeText(character, input.selectionStart ?? caretEnd, input.selectionEnd ?? caretEnd, 'end');
    contentArrived();
  };
  const onKeydown = (event: KeyboardEvent) => {
    altCodeDecoder.observeKeydown(event);
    if (event.key === 'Alt') altKeyPressCount++;
    if (event.key === 'Enter') {
      event.preventDefault();
      scanCompletion.enterPressed();
      return;
    }
    const controlCharacter = controlCharacterForKeydown(event);
    if (controlCharacter !== null) {
      event.preventDefault();
      insertAtCaret(controlCharacter);
    }
  };
  const onKeyup = (event: KeyboardEvent) => {
    const controlCharacter = altCodeDecoder.observeKeyup(event);
    if (controlCharacter !== null) insertAtCaret(controlCharacter);
  };
  const onKeypress = (event: KeyboardEvent) => {
    const controlCharacter = controlCharacterForKeypress(event);
    if (controlCharacter === null) return;
    event.preventDefault();
    const verdict = altCodeDecoder.judgeBrowserDeliveredCharacter(controlCharacter);
    if (verdict.action === 'insert') insertAtCaret(verdict.character);
  };
  const onBeforeinput = (event: InputEvent) => {
    if (event.inputType !== 'insertText' || !event.data) return;
    const verdict = altCodeDecoder.judgeBrowserDeliveredCharacter(event.data);
    if (verdict.action === 'let-browser-insert') return;
    event.preventDefault();
    if (verdict.action === 'insert') insertAtCaret(verdict.character);
  };
  input.addEventListener('keydown', onKeydown);
  input.addEventListener('keyup', onKeyup);
  input.addEventListener('keypress', onKeypress);
  input.addEventListener('beforeinput', onBeforeinput);
  input.addEventListener('input', contentArrived);
  return () => {
    scanCompletion.cancelPendingCompletion();
    input.removeEventListener('keydown', onKeydown);
    input.removeEventListener('keyup', onKeyup);
    input.removeEventListener('keypress', onKeypress);
    input.removeEventListener('beforeinput', onBeforeinput);
    input.removeEventListener('input', contentArrived);
  };
}

export function isEditableElement(element: Element | null): boolean {
  if (!element) return false;
  if ((element as HTMLElement).isContentEditable) return true;
  const tagName = element.tagName;
  if (tagName === 'TEXTAREA' || tagName === 'SELECT') return true;
  return tagName === 'INPUT' && !(element as HTMLInputElement).readOnly;
}

/**
 * A printable key pressed while focus is outside every text box, which the page moves to the scan input so it lands
 * there. A chord with Ctrl or Meta (Ctrl+C copying a selection, Ctrl+A, Ctrl+F) is the person's, never scan input.
 */
export function keydownIsStrayTypingForTheScanInput(event: { key: string; ctrlKey: boolean; metaKey: boolean }): boolean {
  return event.key.length === 1 && !event.ctrlKey && !event.metaKey;
}

export function selectionHoldsSelectedText(selection: { isCollapsed: boolean; toString(): string } | null): boolean {
  return !!selection && !selection.isCollapsed && selection.toString() !== '';
}

export function documentHasTextSelected(): boolean {
  return selectionHoldsSelectedText(typeof window === 'undefined' ? null : window.getSelection());
}

export type ScanInputRefocusFacts = {
  scanPageIsActive: boolean;
  focusIsOnTheDocumentBody: boolean;
  pointerButtonIsHeld: boolean;
  textIsSelected: boolean;
};

/**
 * Whether the focus-keeper may pull focus back into the scan input. Focusing an input replaces the document selection,
 * so it waits while a mouse button is held (a drag-select in progress) and leaves a finished selection alone for
 * Ctrl+C; scanner keystrokes still reach the scan input, because the first printable one moves focus there.
 */
export function scanInputMayTakeBackFocus(facts: ScanInputRefocusFacts): boolean {
  return facts.scanPageIsActive && facts.focusIsOnTheDocumentBody && !facts.pointerButtonIsHeld && !facts.textIsSelected;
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
