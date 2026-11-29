/** Judges one test scan of a DigiKey 2D label against the plain-key, GS-to-backtick scanner configuration. */

export const LARGEST_GAP_WITHIN_ONE_SCAN_AT_FACTORY_SPEED_MILLISECONDS = 500;

const BACKTICK_SEPARATED_DIGIKEY_ENVELOPE_START = /^\[\)>[\x1e`]?06`/;
const ISO15434_ENVELOPE_HEADER = '[)>';
const CONTROL_CHARACTER = /[\x00-\x1f]/;
const WINDOWS_ALT_CODE_GLYPHS_OF_GS_RS_EOT = /[↔▲♦]/;
const TRAILING_LINE_TERMINATORS_AND_SPACES = /[\s]+$/;

export type TestScanProblem =
  | 'separators-typed-as-control-characters'
  | 'arrived-in-chunks'
  | 'not-a-2d-label'
  | 'separator-replacement-missing'
  | 'garbled'
  | 'decode-failed';

export type TestScanVerdict = { scanIsUsable: true } | { scanIsUsable: false; problem: TestScanProblem };

export type TestScanObservation = {
  typedText: string;
  largestGapBetweenArrivingCharactersMilliseconds: number;
  altKeyPressCount: number;
  decodeOutcome: { scanIsGarbled: boolean } | { decodeErrorMessage: string };
};

/** Checks in the order a fix should be applied: Alt/control characters, then speed, then the replacement rule. */
export function judgeTestScan(observation: TestScanObservation): TestScanVerdict {
  const scan = observation.typedText.replace(TRAILING_LINE_TERMINATORS_AND_SPACES, '');
  const unusable = (problem: TestScanProblem): TestScanVerdict => ({ scanIsUsable: false, problem });
  if (
    observation.altKeyPressCount > 0 ||
    CONTROL_CHARACTER.test(scan) ||
    WINDOWS_ALT_CODE_GLYPHS_OF_GS_RS_EOT.test(scan)
  ) {
    return unusable('separators-typed-as-control-characters');
  }
  if (observation.largestGapBetweenArrivingCharactersMilliseconds > LARGEST_GAP_WITHIN_ONE_SCAN_AT_FACTORY_SPEED_MILLISECONDS) {
    return unusable('arrived-in-chunks');
  }
  if (!scan.startsWith(ISO15434_ENVELOPE_HEADER)) return unusable('not-a-2d-label');
  if (!scan.includes('`')) return unusable('separator-replacement-missing');
  if (!BACKTICK_SEPARATED_DIGIKEY_ENVELOPE_START.test(scan)) return unusable('garbled');
  if ('decodeErrorMessage' in observation.decodeOutcome) return unusable('decode-failed');
  if (observation.decodeOutcome.scanIsGarbled) return unusable('garbled');
  return { scanIsUsable: true };
}
