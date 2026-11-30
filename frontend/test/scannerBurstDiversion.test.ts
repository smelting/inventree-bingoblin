import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  SCANNER_KEYDOWN_GAP_MILLISECONDS,
  ScannerBurstDetector,
  keyIsReadOnlyFromKeydown,
  textInsertedBetween,
} from '../src/scannerBurstDiversion.ts';

function keydown(key: string, timeStamp: number, modifiers: { ctrlKey?: boolean; altKey?: boolean; code?: string } = {}) {
  return {
    key,
    code: modifiers.code ?? `Key${key.toUpperCase()}`,
    ctrlKey: modifiers.ctrlKey ?? false,
    altKey: modifiers.altKey ?? false,
    metaKey: false,
    timeStamp,
  };
}

function feed(detector: ScannerBurstDetector, keys: string, startingValue: string, gapMilliseconds: number) {
  let value = startingValue;
  const verdicts = [];
  for (const [index, key] of Array.from(keys).entries()) {
    verdicts.push(detector.observeKeydown(keydown(key, 1000 + index * gapMilliseconds), value));
    value += key;
  }
  return verdicts;
}

describe('ScannerBurstDetector', () => {
  it('never flags a person typing, however fast they think they are', () => {
    const verdicts = feed(new ScannerBurstDetector(), 'RMCF0805FT33R0', '', 60);
    assert.ok(verdicts.every((verdict) => !verdict.scannerBurstDetected));
  });

  it('flags the fourth key of a scanner run, with the value before the run', () => {
    const verdicts = feed(new ScannerBurstDetector(), 'RMCF', 'BAT', 2);
    assert.deepEqual(
      verdicts.map((verdict) => verdict.scannerBurstDetected),
      [false, false, false, true],
    );
    assert.deepEqual(verdicts[3], { scannerBurstDetected: true, valueBeforeBurst: 'BAT' });
  });

  it('starts a new run after a pause longer than a scanner leaves', () => {
    const detector = new ScannerBurstDetector();
    detector.observeKeydown(keydown('a', 0), '');
    detector.observeKeydown(keydown('b', 5), 'a');
    detector.observeKeydown(keydown('c', 10), 'ab');
    const afterPause = detector.observeKeydown(keydown('d', 10 + SCANNER_KEYDOWN_GAP_MILLISECONDS + 1), 'abc');
    assert.equal(afterPause.scannerBurstDetected, false);
  });

  it('ignores lone modifier keys', () => {
    const detector = new ScannerBurstDetector();
    const verdicts = ['Shift', 'Shift', 'Shift', 'Shift'].map((key, index) =>
      detector.observeKeydown(keydown(key, index), ''),
    );
    assert.ok(verdicts.every((verdict) => !verdict.scannerBurstDetected));
  });

  it('flags at once a Ctrl chord or Alt code only a scanner sends', () => {
    assert.equal(
      new ScannerBurstDetector().observeKeydown(keydown(']', 0, { ctrlKey: true, code: 'BracketRight' }), 'x')
        .scannerBurstDetected,
      true,
    );
    assert.equal(
      new ScannerBurstDetector().observeKeydown(keydown('0', 0, { altKey: true, code: 'Numpad0' }), 'x')
        .scannerBurstDetected,
      true,
    );
  });
});

describe('textInsertedBetween', () => {
  it('finds text typed at the end, in the middle, or over a selection', () => {
    assert.equal(textInsertedBetween('BAT', 'BAT54'), '54');
    assert.equal(textInsertedBetween('BT54', 'BAT54'), 'A');
    assert.equal(textInsertedBetween('', '[)>'), '[)>');
    assert.equal(textInsertedBetween('BAT', 'BAT'), '');
  });
});

describe('keyIsReadOnlyFromKeydown', () => {
  it('is true for Enter, Alt and Ctrl chords, false for printable keys', () => {
    assert.equal(keyIsReadOnlyFromKeydown(keydown('Enter', 0)), true);
    assert.equal(keyIsReadOnlyFromKeydown(keydown('Alt', 0)), true);
    assert.equal(keyIsReadOnlyFromKeydown(keydown('d', 0, { ctrlKey: true })), true);
    assert.equal(keyIsReadOnlyFromKeydown(keydown('d', 0)), false);
  });
});
