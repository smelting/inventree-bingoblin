import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { NETUM_C750_SETUP_PROFILE, SCANNER_SETUP_PROFILES } from '../src/scannerSetupProfiles.ts';
import { code128CodeSetBSymbolValues } from '../src/code128.ts';
import { type TestScanObservation, judgeTestScan } from '../src/testScanDiagnosis.ts';

const GS = '\x1d';
const RS = '\x1e';
const EOT = '\x04';

const DIGIKEY_RMCF_33R0_FIELDS = [
  'PRMCF0805FT33R0CT-ND', '1PRMCF0805FT33R0', '30PRMCF0805FT33R0CT-ND', 'K', '1K10000001', '10K200000002', '9D2250',
  '1TE2243101460', '11K1', '4LTW', 'Q100', '11ZPICK', '12Z1000006', '13Z999999', '20Z' + '0'.repeat(71),
];
const BACKTICK_SEPARATED_SCAN = '[)>06`' + DIGIKEY_RMCF_33R0_FIELDS.join('`') + '\r';

function observation(typedText: string, overrides: Partial<TestScanObservation> = {}): TestScanObservation {
  return {
    typedText,
    largestGapBetweenArrivingCharactersMilliseconds: 5,
    altKeyPressCount: 0,
    decodeOutcome: { scanIsGarbled: false },
    ...overrides,
  };
}

describe('judgeTestScan', () => {
  it('accepts a backtick-separated scan the server decoded cleanly', () => {
    assert.deepEqual(judgeTestScan(observation(BACKTICK_SEPARATED_SCAN)), { scanIsUsable: true });
  });

  it('accepts a backtick standing in for the record separator', () => {
    assert.deepEqual(judgeTestScan(observation(BACKTICK_SEPARATED_SCAN.replace('[)>06', '[)>`06'))), { scanIsUsable: true });
  });

  const problemCases: [string, TestScanObservation, string][] = [
    ['GS/RS/EOT characters', observation('[)>' + RS + '06' + GS + DIGIKEY_RMCF_33R0_FIELDS.join(GS) + RS + EOT), 'separators-typed-as-control-characters'],
    ['Alt key presses', observation(BACKTICK_SEPARATED_SCAN, { altKeyPressCount: 3 }), 'separators-typed-as-control-characters'],
    ['Alt-code glyphs', observation('[)>▲06↔' + DIGIKEY_RMCF_33R0_FIELDS.join('↔')), 'separators-typed-as-control-characters'],
    ['2 s pauses inside the scan', observation(BACKTICK_SEPARATED_SCAN, { largestGapBetweenArrivingCharactersMilliseconds: 2000 }), 'arrived-in-chunks'],
    ['no backticks and no separators', observation('[)>06' + DIGIKEY_RMCF_33R0_FIELDS.join('')), 'separator-replacement-missing'],
    ['a 1D part number', observation('RMCF0805FT33R0CT-ND'), 'not-a-2d-label'],
    ['a backtick scan whose header is broken', observation(BACKTICK_SEPARATED_SCAN.replace('[)>06`', '[)>0`6`')), 'garbled'],
    ['a scan the server flagged garbled', observation(BACKTICK_SEPARATED_SCAN, { decodeOutcome: { scanIsGarbled: true } }), 'garbled'],
    ['a scan the server refused', observation(BACKTICK_SEPARATED_SCAN, { decodeOutcome: { decodeErrorMessage: 'no' } }), 'decode-failed'],
  ];
  for (const [description, scanObservation, expectedProblem] of problemCases) {
    it(`diagnoses ${description} as ${expectedProblem}`, () => {
      assert.deepEqual(judgeTestScan(scanObservation), { scanIsUsable: false, problem: expectedProblem });
    });
  }
});

function verdictForNetumC750Reply(reply: string) {
  return NETUM_C750_SETUP_PROFILE.readChecks.map((check) => check.judgeReply(reply)).find((verdict) => verdict !== null) ?? null;
}

describe('NETUM C750 read-back replies', () => {
  const outcomeCases: [string, 'pass' | 'fail' | null][] = [
    ['KB SP=15', 'pass'],
    ['KB SP=1', 'pass'],
    ['KB SP=95', 'fail'],
    ['-`', 'pass'],
    ['nul', 'fail'],
    [GS + '-`', 'fail'],
    ['x-y', 'fail'],
    ['EN', null],
  ];
  for (const [reply, expectedOutcome] of outcomeCases) {
    it(`judges ${JSON.stringify(reply)} as ${expectedOutcome ?? 'unknown'}`, () => {
      assert.equal(verdictForNetumC750Reply(reply)?.outcome ?? null, expectedOutcome);
    });
  }

  it('names step 2 when the rule is set but control characters are still Alt codes', () => {
    assert.match(verdictForNetumC750Reply(GS + '-`')!.explanation, /step 2/);
  });
});

describe('setup profiles', () => {
  it('every code is encodable in Code 128 Code Set B and short enough to scan off a monitor', () => {
    for (const profile of SCANNER_SETUP_PROFILES) {
      const codes = [...profile.configurationSteps, ...profile.recommendedSteps, ...profile.readChecks, ...profile.undoCodes];
      for (const code of codes) {
        assert.doesNotThrow(() => code128CodeSetBSymbolValues(code.content), code.content);
        assert.ok(code.content.length <= 20, code.content);
      }
    }
  });

  it('the GS replacement rule names GS as the four literal characters \\x1D', () => {
    assert.equal(NETUM_C750_SETUP_PROFILE.configurationSteps[3].content, '$DATA#7001' + '\\' + 'x1D01`#');
  });
});
