import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  NETUM_C750_CODES_NEVER_TO_RENDER,
  NETUM_C750_SETUP_PROFILE,
  SCANNER_SETUP_PROFILES,
  everyCodeOfProfile,
} from '../src/scannerSetupProfiles.ts';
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

const NETUM_C750_STEP_BY_ID = Object.fromEntries(NETUM_C750_SETUP_PROFILE.steps.map((step) => [step.stepId, step]));

function verdictAtStep(stepId: string, reply: string, altKeyPressCount = 0) {
  return NETUM_C750_STEP_BY_ID[stepId].judgeReply({ reply, altKeyPressCount });
}

const DIGIKEY_LABEL_TYPED_INSTEAD_OF_A_REPLY = BACKTICK_SEPARATED_SCAN.replace(/\r$/, '');

describe('NETUM C750 reply judges', () => {
  const cases: [string, string, number, 'pass' | 'fail', RegExp][] = [
    ['factory-speed', 'KB SP=1', 0, 'pass', /factory top speed/],
    ['factory-speed', 'KB SP=15', 0, 'fail', /slowest speed \(15\).*step 1/],
    ['factory-speed', 'KB SP=4', 0, 'fail', /speed 4 is set/],
    ['factory-speed', 'nul', 0, 'fail', /replacement rule reply/],
    ['factory-speed', '', 0, 'fail', /Only Enter arrived/],
    ['factory-speed', DIGIKEY_LABEL_TYPED_INSTEAD_OF_A_REPLY, 0, 'fail', /2D label arrived/],
    ['clear-replacement-rules', 'nul', 0, 'pass', /No replacement rule/],
    ['clear-replacement-rules', '-`', 0, 'fail', /still set/],
    ['clear-replacement-rules', GS + '-`', 2, 'fail', /still set/],
    ['clear-replacement-rules', 'KB SP=1', 0, 'fail', /keyboard speed reply/],
    ['clear-replacement-rules', '', 0, 'fail', /Only Enter arrived/],
    ['replace-gs-with-backtick', '-`', 0, 'pass', /backtick/],
    ['replace-gs-with-backtick', GS + '-`', 2, 'pass', /backtick/],
    ['replace-gs-with-backtick', '↔-`', 1, 'pass', /backtick/],
    ['replace-gs-with-backtick', 'nul', 0, 'fail', /did not take/],
    ['replace-gs-with-backtick', 'x-y', 0, 'fail', /different replacement rule/],
    ['replace-gs-with-backtick', DIGIKEY_LABEL_TYPED_INSTEAD_OF_A_REPLY, 0, 'fail', /2D label arrived/],
    ['control-characters-as-plain-keys', '-`', 0, 'pass', /plain keys/],
    ['control-characters-as-plain-keys', GS + '-`', 2, 'fail', /plain-key code did not take.*Alt code/],
    ['control-characters-as-plain-keys', '-`', 1, 'fail', /plain-key code did not take/],
    ['control-characters-as-plain-keys', GS + '-`', 0, 'fail', /control character/],
    ['control-characters-as-plain-keys', '↔-`', 0, 'fail', /plain-key code did not take/],
    ['control-characters-as-plain-keys', 'nul', 0, 'fail', /rule is gone.*step 3/],
    ['control-characters-as-plain-keys', 'x-y', 0, 'fail', /different replacement rule/],
    ['control-characters-as-plain-keys', '', 0, 'fail', /Only Enter arrived/],
    ['control-characters-as-plain-keys', DIGIKEY_LABEL_TYPED_INSTEAD_OF_A_REPLY, 0, 'fail', /2D label arrived/],
    ['control-characters-as-plain-keys', 'KB SP=15', 0, 'fail', /keyboard speed reply/],
  ];
  for (const [stepId, reply, altKeyPressCount, expectedOutcome, expectedExplanation] of cases) {
    it(`${stepId}: ${JSON.stringify(reply.slice(0, 20))} with ${altKeyPressCount} Alt presses is ${expectedOutcome}`, () => {
      const verdict = verdictAtStep(stepId, reply, altKeyPressCount);
      assert.equal(verdict.outcome, expectedOutcome);
      assert.match(verdict.explanation, expectedExplanation);
    });
  }

  it('a missing GS rule at step 4 sends the user back to step 3, a foreign rule back to step 2', () => {
    assert.deepEqual(
      [verdictAtStep('control-characters-as-plain-keys', 'nul'), verdictAtStep('control-characters-as-plain-keys', 'x-y')].map(
        (verdict) => verdict.outcome === 'fail' && verdict.stepIdToRescan,
      ),
      ['replace-gs-with-backtick', 'clear-replacement-rules'],
    );
  });

  it('a failed speed check rescans its own step', () => {
    const verdict = verdictAtStep('factory-speed', 'KB SP=15');
    assert.equal(verdict.outcome === 'fail' && verdict.stepIdToRescan, null);
  });
});

describe('setup profiles', () => {
  it('every code is encodable in Code 128 Code Set B and short enough to scan off a monitor', () => {
    for (const profile of SCANNER_SETUP_PROFILES) {
      for (const code of everyCodeOfProfile(profile)) {
        assert.doesNotThrow(() => code128CodeSetBSymbolValues(code.content), code.content);
        assert.ok(code.content.length <= 20, code.content);
      }
    }
  });

  it('no code is %KB#SP?, which sets the slowest speed although the manual calls it a read code', () => {
    assert.ok(NETUM_C750_CODES_NEVER_TO_RENDER.includes('%KB#SP?'));
    for (const profile of SCANNER_SETUP_PROFILES) {
      for (const code of everyCodeOfProfile(profile)) {
        assert.ok(!NETUM_C750_CODES_NEVER_TO_RENDER.includes(code.content), code.content);
      }
    }
  });

  it('steps are speed, clear, GS rule, plain keys, each with its verified set and read code', () => {
    assert.deepEqual(
      NETUM_C750_SETUP_PROFILE.steps.map((step) => [step.setCode.content, step.checkCode.content]),
      [
        ['%KB#SP1', '%KB#SP'],
        ['$DATA#7000#', '$DATA#700A#'],
        ['$DATA#7001' + '\\' + 'x1D01`#', '$DATA#700A#'],
        ['$KEY#M3', '$DATA#700A#'],
      ],
    );
  });

  it('check my scanner reads only known steps', () => {
    for (const stepId of NETUM_C750_SETUP_PROFILE.stepIdsReadByCheckMyScanner) assert.ok(NETUM_C750_STEP_BY_ID[stepId], stepId);
  });
});
