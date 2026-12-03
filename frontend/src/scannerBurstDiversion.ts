/**
 * Keeps scans out of the text boxes meant for a person (manual part number, typed MPN, manufacturer filter): a run of
 * keystrokes at scanner speed, or a key only a scanner sends (a Ctrl chord or Alt code for GS/RS/EOT), arriving in such
 * a box is moved to the scan input, and the box gets back the text it had before the run started.
 *
 * A person never types SCANNER_BURST_KEYDOWNS_IN_A_ROW keys at most SCANNER_KEYDOWN_GAP_MILLISECONDS apart; a scanner
 * types a key every 1 to 4 ms. Detection happens on a keydown, before its character is inserted, so moving the focus
 * then makes the browser deliver that character, and every later one, to the scan input.
 */
import { controlCharacterForKeydown } from './keyboardWedgeCapture.ts';

export const SCANNER_KEYDOWN_GAP_MILLISECONDS = 30;
export const SCANNER_BURST_KEYDOWNS_IN_A_ROW = 4;

const KEYS_THAT_ARE_ONLY_MODIFIERS = new Set(['Shift', 'Control', 'Meta', 'CapsLock', 'NumLock']);
const NUMPAD_DIGIT_CODE = /^Numpad[0-9]$/;

export type KeydownFacts = {
  key: string;
  code: string;
  ctrlKey: boolean;
  altKey: boolean;
  metaKey: boolean;
  timeStamp: number;
};

export type BurstVerdict = { scannerBurstDetected: false } | { scannerBurstDetected: true; valueBeforeBurst: string };

export function keydownOnlyAScannerSends(event: KeydownFacts): boolean {
  if (controlCharacterForKeydown(event) !== null) return true;
  return event.altKey && NUMPAD_DIGIT_CODE.test(event.code);
}

/** Fed every keydown in a person's text box with the box's value before that key; says when a scanner is typing. */
export class ScannerBurstDetector {
  private previousKeydownTimeStamp: number | null = null;
  private keydownsInRapidRun = 0;
  private valueBeforeRapidRun = '';

  observeKeydown(event: KeydownFacts, valueBeforeThisKey: string): BurstVerdict {
    if (KEYS_THAT_ARE_ONLY_MODIFIERS.has(event.key)) return { scannerBurstDetected: false };
    const continuesRapidRun =
      this.previousKeydownTimeStamp !== null &&
      event.timeStamp - this.previousKeydownTimeStamp <= SCANNER_KEYDOWN_GAP_MILLISECONDS;
    if (!continuesRapidRun) {
      this.keydownsInRapidRun = 0;
      this.valueBeforeRapidRun = valueBeforeThisKey;
    }
    this.keydownsInRapidRun++;
    this.previousKeydownTimeStamp = event.timeStamp;
    const isScannerBurst =
      this.keydownsInRapidRun >= SCANNER_BURST_KEYDOWNS_IN_A_ROW || keydownOnlyAScannerSends(event);
    if (!isScannerBurst) return { scannerBurstDetected: false };
    const valueBeforeBurst = this.valueBeforeRapidRun;
    this.reset();
    return { scannerBurstDetected: true, valueBeforeBurst };
  }

  reset(): void {
    this.previousKeydownTimeStamp = null;
    this.keydownsInRapidRun = 0;
    this.valueBeforeRapidRun = '';
  }
}

/** What was typed into `before` to make `after`: the part between their common prefix and common suffix. */
export function textInsertedBetween(before: string, after: string): string {
  let commonPrefixLength = 0;
  while (
    commonPrefixLength < before.length &&
    commonPrefixLength < after.length &&
    before[commonPrefixLength] === after[commonPrefixLength]
  ) {
    commonPrefixLength++;
  }
  let commonSuffixLength = 0;
  while (
    commonSuffixLength < before.length - commonPrefixLength &&
    commonSuffixLength < after.length - commonPrefixLength &&
    before[before.length - 1 - commonSuffixLength] === after[after.length - 1 - commonSuffixLength]
  ) {
    commonSuffixLength++;
  }
  return after.slice(commonPrefixLength, after.length - commonSuffixLength);
}

export function keyIsReadOnlyFromKeydown(event: KeydownFacts): boolean {
  return event.key.length !== 1 || controlCharacterForKeydown(event) !== null;
}

/** Sets a React-controlled input's value the way typing does, so its onChange sees the new value. */
export function setInputValueAsIfTyped(input: HTMLInputElement, value: string): void {
  const nativeValueSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  nativeValueSetter?.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

/**
 * Moves a detected scanner burst from personTextBox to scanInput and focuses scanInput. A printable key is left to the
 * browser, which now delivers it to scanInput; every other key (Enter, Alt, a Ctrl chord) is replayed on scanInput,
 * since the scan capture reads those from keydown.
 */
export function divertScannerBurstToScanInput(
  triggeringKeydown: KeyboardEvent,
  personTextBox: HTMLInputElement,
  scanInput: HTMLInputElement,
  valueBeforeBurst: string,
): void {
  const burstTextAlreadyInBox = textInsertedBetween(valueBeforeBurst, personTextBox.value);
  setInputValueAsIfTyped(personTextBox, valueBeforeBurst);
  scanInput.focus({ preventScroll: true });
  if (burstTextAlreadyInBox) {
    const caretEnd = scanInput.value.length;
    scanInput.setRangeText(burstTextAlreadyInBox, caretEnd, caretEnd, 'end');
    scanInput.dispatchEvent(new Event('input', { bubbles: true }));
  }
  if (!keyIsReadOnlyFromKeydown(triggeringKeydown)) return;
  triggeringKeydown.preventDefault();
  triggeringKeydown.stopImmediatePropagation();
  scanInput.dispatchEvent(
    new KeyboardEvent('keydown', {
      key: triggeringKeydown.key,
      code: triggeringKeydown.code,
      ctrlKey: triggeringKeydown.ctrlKey,
      altKey: triggeringKeydown.altKey,
      shiftKey: triggeringKeydown.shiftKey,
      metaKey: triggeringKeydown.metaKey,
      bubbles: true,
      cancelable: true,
    }),
  );
}
