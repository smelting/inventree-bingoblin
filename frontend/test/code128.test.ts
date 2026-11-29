import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  CODE_128_MINIMUM_QUIET_ZONE_MODULES,
  Code128CodeSetBEncodingError,
  code128Bars,
  code128CodeSetBSymbolValues,
  code128ModulePattern,
} from '../src/code128.ts';

/** python-barcode 0.16 Code128(text).build()[0], for texts it encodes entirely in Code Set B. */
const PYTHON_BARCODE_MODULE_PATTERN_BY_TEXT: Record<string, string> = {
  '%KB#SP1':
    '1101001000010001001100101100011101000101100010010011000110111010001110111011010011100110100011011101100011101011',
  '%KB#SP?':
    '1101001000010001001100101100011101000101100010010011000110111010001110111011011011000110110100010001100011101011',
  '$KEY#M3':
    '1101001000010010001100101100011101000110100011101101000100100110001011101100011001011100111010011001100011101011',
  '$KEY#M0':
    '1101001000010010001100101100011101000110100011101101000100100110001011101100010011101100100100110001100011101011',
  '$DATA#700A#':
    '110100100001001000110010110001000101000110001101110001010100011000100100110001110110111010011101100100111011001010001100010010011000111010011001100011101011',
  '$LAN#EN':
    '1101001000010010001100100011011101010001100010111000110100100110001000110100010111000110100011001001100011101011',
  '%LKLED#0':
    '110100100001000100110010001101110101100011101000110111010001101000101100010001001001100010011101100110011101001100011101011',
  'Hello World 123':
    '11010010000110001010001011001000011001010000110010100001000111101011011001100111010001101000111101010010011110110010100001000010011011011001100100111001101100111001011001011100101001111001100011101011',
};

describe('Code 128 Code Set B', () => {
  for (const [text, expectedModulePattern] of Object.entries(PYTHON_BARCODE_MODULE_PATTERN_BY_TEXT)) {
    it(`matches python-barcode's modules for ${text}`, () => {
      assert.equal(code128ModulePattern(text), expectedModulePattern);
    });
  }

  it('computes the mod-103 check value over start B and weighted character values', () => {
    assert.deepEqual(code128CodeSetBSymbolValues('$DATA#7000#'), [104, 4, 36, 33, 52, 33, 3, 23, 16, 16, 16, 3, 60]);
  });

  it('encodes the backslash and backtick of the GS replacement rule literally', () => {
    const values = code128CodeSetBSymbolValues('$DATA#7001\\x1D01`#');
    assert.deepEqual(values.slice(11, 15), [60, 88, 17, 36]);
    assert.equal(values[17], 64);
  });

  it('is 11 modules per symbol plus a 13-module stop', () => {
    assert.equal(code128ModulePattern('$DATA#7001\\x1D01`#').length, 11 * (18 + 2) + 13);
  });

  it('places bars inside quiet zones on both sides', () => {
    const { bars, totalWidthModules } = code128Bars('%KB#SP1');
    assert.equal(bars[0].startModule, CODE_128_MINIMUM_QUIET_ZONE_MODULES);
    const lastBar = bars[bars.length - 1];
    assert.equal(totalWidthModules - (lastBar.startModule + lastBar.widthModules), CODE_128_MINIMUM_QUIET_ZONE_MODULES);
    assert.equal(bars.reduce((sum, bar) => sum + bar.widthModules, 0), [...code128ModulePattern('%KB#SP1')].filter((module) => module === '1').length);
  });

  for (const unencodable of ['\x1d', 'tab\there', 'é', '', 'DEL\x7f']) {
    it(`refuses ${JSON.stringify(unencodable)}`, () => {
      assert.throws(() => code128CodeSetBSymbolValues(unencodable), Code128CodeSetBEncodingError);
    });
  }
});
