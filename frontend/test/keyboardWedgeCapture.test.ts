import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  ScanCompletionAfterQuietEnter,
  WindowsAltCodeDecoder,
  controlCharacterForKeydown,
  controlCharacterForKeypress,
  keydownIsStrayTypingForTheScanInput,
  scanInputMayTakeBackFocus,
  selectionHoldsSelectedText,
  type ScanInputRefocusFacts,
  type TimerFunctions,
} from '../src/keyboardWedgeCapture.ts';

const GS = '\x1d';
const RS = '\x1e';
const EOT = '\x04';

const DIGIKEY_RMCF_51R0_WITH_SEPARATORS =
  '[)>' + RS + '06' + GS +
  [
    'P738-RMCF0805FT51R0CT-ND', '1PRMCF0805FT51R0', '30P738-RMCF0805FT51R0CT-ND', 'K', '1K10000001',
    '10K200000002', '9D2222', '1TR182005010R', '11K1', '4LCN', 'Q100', '11ZPICK', '12Z1000008', '13Z999999',
    '20Z' + '0'.repeat(63),
  ].join(GS) +
  RS + EOT;

type BrowserBehaviour = 'keypress-after-alt-release' | 'keypress-before-alt-release' | 'no-keypress' | 'glyph-input';

const GLYPH_BY_CONTROL_CHARACTER: Record<string, string> = { [GS]: '↔', [RS]: '▲', [EOT]: '♦' };

function typeThroughDecoder(text: string, browserBehaviour: BrowserBehaviour): string {
  const decoder = new WindowsAltCodeDecoder();
  let typed = '';
  const deliver = (character: string) => {
    const verdict = decoder.judgeBrowserDeliveredCharacter(character);
    if (verdict.action === 'insert') typed += verdict.character;
    if (verdict.action === 'let-browser-insert') typed += character;
  };
  for (const character of text) {
    if (character.charCodeAt(0) >= 0x20) {
      decoder.observeKeydown({ key: character, code: 'KeyA', altKey: false });
      deliver(character);
      continue;
    }
    decoder.observeKeydown({ key: 'Alt', code: 'AltLeft', altKey: true });
    for (const digit of character.charCodeAt(0).toString().padStart(3, '0')) {
      decoder.observeKeydown({ key: digit, code: `Numpad${digit}`, altKey: true });
    }
    if (browserBehaviour === 'keypress-before-alt-release') deliver(character);
    const emitted = decoder.observeKeyup({ key: 'Alt', code: 'AltLeft', altKey: false });
    if (emitted !== null) typed += emitted;
    if (browserBehaviour === 'keypress-after-alt-release') deliver(character);
    if (browserBehaviour === 'glyph-input') deliver(GLYPH_BY_CONTROL_CHARACTER[character]);
  }
  return typed;
}

describe('WindowsAltCodeDecoder', () => {
  for (const browserBehaviour of [
    'keypress-after-alt-release',
    'keypress-before-alt-release',
    'no-keypress',
    'glyph-input',
  ] as const) {
    it(`recovers every separator exactly once when the browser shows ${browserBehaviour}`, () => {
      assert.equal(typeThroughDecoder(DIGIKEY_RMCF_51R0_WITH_SEPARATORS, browserBehaviour), DIGIKEY_RMCF_51R0_WITH_SEPARATORS);
    });
  }

  it('lets a genuine control character through once the next keystroke has ended the Alt code', () => {
    const decoder = new WindowsAltCodeDecoder();
    decoder.observeKeydown({ key: 'Alt', code: 'AltLeft', altKey: true });
    decoder.observeKeydown({ key: '4', code: 'Numpad4', altKey: true });
    assert.equal(decoder.observeKeyup({ key: 'Alt', code: 'AltLeft', altKey: false }), EOT);
    decoder.observeKeydown({ key: 'D', code: 'KeyD', altKey: false });
    assert.deepEqual(decoder.judgeBrowserDeliveredCharacter(EOT), { action: 'insert', character: EOT });
  });

  it('leaves printable Alt codes and glyphs typed outside an Alt code to the browser', () => {
    const decoder = new WindowsAltCodeDecoder();
    decoder.observeKeydown({ key: 'Alt', code: 'AltLeft', altKey: true });
    for (const digit of '0065') decoder.observeKeydown({ key: digit, code: `Numpad${digit}`, altKey: true });
    assert.equal(decoder.observeKeyup({ key: 'Alt', code: 'AltLeft', altKey: false }), null);
    decoder.observeKeydown({ key: 'x', code: 'KeyX', altKey: false });
    assert.deepEqual(decoder.judgeBrowserDeliveredCharacter('↔'), { action: 'let-browser-insert' });
  });

  it('ignores a lone Alt press and NumLock toggles around a scan', () => {
    const decoder = new WindowsAltCodeDecoder();
    decoder.observeKeydown({ key: 'NumLock', code: 'NumLock', altKey: false });
    decoder.observeKeydown({ key: 'Alt', code: 'AltLeft', altKey: true });
    assert.equal(decoder.observeKeyup({ key: 'Alt', code: 'AltLeft', altKey: false }), null);
  });
});

describe('control characters from key events', () => {
  it('reads keypress control characters but leaves Enter and printables alone', () => {
    assert.equal(controlCharacterForKeypress({ charCode: 29 }), GS);
    assert.equal(controlCharacterForKeypress({ charCode: 4 }), EOT);
    assert.equal(controlCharacterForKeypress({ charCode: 13 }), null);
    assert.equal(controlCharacterForKeypress({ charCode: 48 }), null);
    assert.equal(controlCharacterForKeypress({ charCode: 0 }), null);
  });

  it('reads Ctrl chords', () => {
    const chord = (key: string) => ({ key, ctrlKey: true, altKey: false, metaKey: false });
    assert.equal(controlCharacterForKeydown(chord(']')), GS);
    assert.equal(controlCharacterForKeydown(chord('^')), RS);
    assert.equal(controlCharacterForKeydown(chord('d')), EOT);
    assert.equal(controlCharacterForKeydown({ ...chord(']'), ctrlKey: false }), null);
  });
});

function manualTimers() {
  let now = 0;
  let nextHandle = 1;
  const pending = new Map<number, { dueAt: number; callback: () => void }>();
  const timers: TimerFunctions = {
    setTimeout: (callback, milliseconds) => {
      pending.set(nextHandle, { dueAt: now + milliseconds, callback });
      return nextHandle++;
    },
    clearTimeout: (handle) => pending.delete(handle as number),
  };
  const advanceMilliseconds = (milliseconds: number) => {
    now += milliseconds;
    for (const [handle, timer] of [...pending]) {
      if (timer.dueAt <= now) {
        pending.delete(handle);
        timer.callback();
      }
    }
  };
  return { timers, advanceMilliseconds };
}

describe('ScanCompletionAfterQuietEnter', () => {
  it('completes once the quiet period after Enter passes', () => {
    const { timers, advanceMilliseconds } = manualTimers();
    let completions = 0;
    const completion = new ScanCompletionAfterQuietEnter(() => completions++, 100, timers);
    completion.enterPressed();
    advanceMilliseconds(99);
    assert.equal(completions, 0);
    advanceMilliseconds(1);
    assert.equal(completions, 1);
    advanceMilliseconds(1000);
    assert.equal(completions, 1);
  });

  it('does not split a scan at a CR followed within the quiet period by more content', () => {
    const { timers, advanceMilliseconds } = manualTimers();
    let completions = 0;
    const completion = new ScanCompletionAfterQuietEnter(() => completions++, 100, timers);
    completion.enterPressed();
    advanceMilliseconds(3);
    completion.contentArrived();
    advanceMilliseconds(500);
    assert.equal(completions, 0);
    completion.enterPressed();
    advanceMilliseconds(100);
    assert.equal(completions, 1);
  });

  it('treats a repeated Enter as one completion', () => {
    const { timers, advanceMilliseconds } = manualTimers();
    let completions = 0;
    const completion = new ScanCompletionAfterQuietEnter(() => completions++, 100, timers);
    completion.enterPressed();
    advanceMilliseconds(2);
    completion.enterPressed();
    advanceMilliseconds(100);
    assert.equal(completions, 1);
  });
});

describe('the focus-keeper leaves a text selection alone', () => {
  const idlePage: ScanInputRefocusFacts = {
    scanPageIsActive: true,
    focusIsOnTheDocumentBody: true,
    pointerButtonIsHeld: false,
    textIsSelected: false,
  };

  it('takes focus back to the scan input when the page is idle', () => {
    assert.equal(scanInputMayTakeBackFocus(idlePage), true);
  });

  it('waits while a mouse button is held, so a drag-select is not cut short', () => {
    assert.equal(scanInputMayTakeBackFocus({ ...idlePage, pointerButtonIsHeld: true }), false);
  });

  it('leaves a finished selection in place for Ctrl+C', () => {
    assert.equal(scanInputMayTakeBackFocus({ ...idlePage, textIsSelected: true }), false);
  });

  it('never takes focus from a control the person moved to, or on another tab', () => {
    assert.equal(scanInputMayTakeBackFocus({ ...idlePage, focusIsOnTheDocumentBody: false }), false);
    assert.equal(scanInputMayTakeBackFocus({ ...idlePage, scanPageIsActive: false }), false);
  });

  it('counts only a non-collapsed selection with text as selected text', () => {
    assert.equal(selectionHoldsSelectedText(null), false);
    assert.equal(selectionHoldsSelectedText({ isCollapsed: true, toString: () => '' }), false);
    assert.equal(selectionHoldsSelectedText({ isCollapsed: false, toString: () => '' }), false);
    assert.equal(selectionHoldsSelectedText({ isCollapsed: false, toString: () => 'E2243101460' }), true);
  });
});

describe('which keydowns outside a text box are moved to the scan input', () => {
  const plainKey = (key: string) => ({ key, ctrlKey: false, metaKey: false });

  it('moves a printable key, which is what a scanner types first', () => {
    for (const key of ['[', '{', 'P', '7', '`']) assert.equal(keydownIsStrayTypingForTheScanInput(plainKey(key)), true);
  });

  it('leaves Ctrl+C, Cmd+C and other shortcuts to the browser so a copy is never scan input', () => {
    for (const key of ['c', 'C', 'a', 'f']) {
      assert.equal(keydownIsStrayTypingForTheScanInput({ key, ctrlKey: true, metaKey: false }), false);
      assert.equal(keydownIsStrayTypingForTheScanInput({ key, ctrlKey: false, metaKey: true }), false);
    }
  });

  it('leaves named keys alone', () => {
    for (const key of ['Control', 'Shift', 'Enter', 'Tab', 'ArrowDown']) {
      assert.equal(keydownIsStrayTypingForTheScanInput(plainKey(key)), false);
    }
  });
});
