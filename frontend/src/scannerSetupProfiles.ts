/** Scanner setup profiles as data: wizard steps (a set code, a read code and a judge of the reply), undo codes and test-scan advice. */

import { withControlCharactersVisible } from './keyboardWedgeCapture.ts';
import type { TestScanProblem } from './testScanDiagnosis';

export type ScannerSetupCode = { title: string; explanation: string; content: string };

/** What the scanner typed in reply to a read code, Enter removed, with the Alt presses counted while it arrived. */
export type ScannerReplyCapture = { reply: string; altKeyPressCount: number };

/** A failed reply names the step whose set code to scan again; null means the step being checked. */
export type ScannerReplyVerdict =
  | { outcome: 'pass'; explanation: string }
  | { outcome: 'fail'; explanation: string; stepIdToRescan: string | null };

export type ScannerSetupStep = {
  stepId: string;
  title: string;
  setCode: ScannerSetupCode;
  checkCode: ScannerSetupCode;
  judgeReply: (capture: ScannerReplyCapture) => ScannerReplyVerdict;
};

export type ScannerSetupProfile = {
  scannerModel: string;
  introduction: string;
  keyboardLayoutNote: string;
  steps: ScannerSetupStep[];
  stepIdsReadByCheckMyScanner: string[];
  undoCodes: ScannerSetupCode[];
  adviceByTestScanProblem: Record<TestScanProblem, string>;
  stepIdToRedoByTestScanProblem: Partial<Record<TestScanProblem, string>>;
  /** Shown with every failed check and failed test scan: some computers drop characters sent over a wireless link. */
  wiredConnectionAdvice: string;
};

/**
 * Never rendered. The NETUM C750 manual lists `%KB#SP?` as "read keyboard speed", but it sets the slowest speed (15):
 * the scanner then sends a label in ~20-character chunks with ~2 s pauses. The real read code is `%KB#SP`.
 */
export const NETUM_C750_CODES_NEVER_TO_RENDER: readonly string[] = ['%KB#SP?'];

const ISO15434_ENVELOPE_HEADER = '[)>';
const NETUM_C750_SPEED_REPLY = /^KB SP=(?<speed>\d+)$/;
const NETUM_C750_FACTORY_SPEED = '1';
const NETUM_C750_SLOWEST_SPEED = '15';
const NETUM_C750_NO_REPLACEMENT_RULE_REPLY = 'nul';
const NETUM_C750_REPLACEMENT_RULE_REPLY = /^.*-.$/s;
const NETUM_C750_GS_TO_BACKTICK_RULE_IN_PLAIN_KEY_MODE_REPLY = '-`';
const NETUM_C750_GS_TO_BACKTICK_RULE_REPLY_WITH_GS_STILL_TYPED = /^[\x1d↔]-`$/;
const CONTROL_CHARACTER_OR_ITS_ALT_CODE_GLYPH = /[\x00-\x1f↔▲♦]/;

const pass = (explanation: string): ScannerReplyVerdict => ({ outcome: 'pass', explanation });
const fail = (explanation: string, stepIdToRescan: string | null = null): ScannerReplyVerdict => ({
  outcome: 'fail',
  explanation,
  stepIdToRescan,
});

/** For a reply that does not answer the read code shown: says what arrived instead. */
export function verdictForUnexpectedArrival(reply: string): ScannerReplyVerdict {
  if (reply.trim() === '') return fail('Only Enter arrived. Scan the read code shown.');
  if (reply.startsWith(ISO15434_ENVELOPE_HEADER)) {
    return fail("A 2D label arrived, not the scanner's reply. Scan the read code on the screen, not a bag.");
  }
  if (NETUM_C750_SPEED_REPLY.test(reply)) {
    return fail(`The keyboard speed reply "${reply}" arrived, but this step reads the replacement rule. Scan the code shown.`);
  }
  if (reply === NETUM_C750_NO_REPLACEMENT_RULE_REPLY || NETUM_C750_REPLACEMENT_RULE_REPLY.test(reply)) {
    return fail(
      `The replacement rule reply "${withControlCharactersVisible(reply)}" arrived, but this step reads the keyboard speed. Scan the code shown.`,
    );
  }
  return fail(`"${withControlCharactersVisible(reply)}" arrived, which is not a reply to the read code shown. Scan the code shown.`);
}

function judgeNetumC750FactorySpeedReply({ reply }: ScannerReplyCapture): ScannerReplyVerdict {
  const speedReply = NETUM_C750_SPEED_REPLY.exec(reply);
  if (!speedReply) return verdictForUnexpectedArrival(reply);
  const speed = speedReply.groups!.speed;
  if (speed === NETUM_C750_FACTORY_SPEED) return pass('Keyboard speed is the factory top speed.');
  if (speed === NETUM_C750_SLOWEST_SPEED) {
    return fail(
      "The slowest speed (15) is set: labels arrive in ~20-character chunks with 2 s pauses. Scan step 1's set code again.",
    );
  }
  return fail(`Keyboard speed ${speed} is set, not the factory top speed 1. Scan step 1's set code again.`);
}

function judgeNetumC750RulesClearedReply({ reply }: ScannerReplyCapture): ScannerReplyVerdict {
  if (reply === NETUM_C750_NO_REPLACEMENT_RULE_REPLY) return pass('No replacement rule is set.');
  if (NETUM_C750_REPLACEMENT_RULE_REPLY.test(reply)) {
    return fail('A replacement rule is still set: the clear code did not take. Scan the set code again.');
  }
  return verdictForUnexpectedArrival(reply);
}

/** Before plain-key mode is on, GS itself still arrives in front of the rule, as a control character or an Alt code. */
function judgeNetumC750GsToBacktickRuleReply({ reply }: ScannerReplyCapture): ScannerReplyVerdict {
  if (
    reply === NETUM_C750_GS_TO_BACKTICK_RULE_IN_PLAIN_KEY_MODE_REPLY ||
    NETUM_C750_GS_TO_BACKTICK_RULE_REPLY_WITH_GS_STILL_TYPED.test(reply)
  ) {
    return pass('GS is replaced by a backtick.');
  }
  if (reply === NETUM_C750_NO_REPLACEMENT_RULE_REPLY) {
    return fail('No replacement rule is set: the rule did not take. Scan the set code again.');
  }
  if (NETUM_C750_REPLACEMENT_RULE_REPLY.test(reply)) {
    return fail(
      'A different replacement rule is set (the scanner keeps only one). Scan step 2, then this step again.',
      'clear-replacement-rules',
    );
  }
  return verdictForUnexpectedArrival(reply);
}

function judgeNetumC750PlainKeyModeReply({ reply, altKeyPressCount }: ScannerReplyCapture): ScannerReplyVerdict {
  const gsStillTyped = altKeyPressCount > 0 || CONTROL_CHARACTER_OR_ITS_ALT_CODE_GLYPH.test(reply);
  if (reply === NETUM_C750_GS_TO_BACKTICK_RULE_IN_PLAIN_KEY_MODE_REPLY && !gsStillTyped) {
    return pass('GS is replaced by a backtick, and control characters are plain keys.');
  }
  if (reply.endsWith(NETUM_C750_GS_TO_BACKTICK_RULE_IN_PLAIN_KEY_MODE_REPLY) && gsStillTyped) {
    const howGsArrives = altKeyPressCount > 0 ? `an Alt code (${altKeyPressCount} Alt presses)` : 'a control character';
    return fail(`The plain-key code did not take: GS still arrives as ${howGsArrives}. Scan the set code again.`);
  }
  if (reply === NETUM_C750_NO_REPLACEMENT_RULE_REPLY) {
    return fail('The GS-to-backtick rule is gone. Scan step 3 again.', 'replace-gs-with-backtick');
  }
  if (NETUM_C750_REPLACEMENT_RULE_REPLY.test(reply)) {
    return fail(
      'A different replacement rule is set (the scanner keeps only one). Scan steps 2 and 3 again.',
      'clear-replacement-rules',
    );
  }
  return verdictForUnexpectedArrival(reply);
}

const NETUM_C750_READ_SPEED: ScannerSetupCode = {
  title: 'Read keyboard speed',
  explanation: 'The scanner types "KB SP=1" at the factory top speed.',
  content: '%KB#SP',
};

const NETUM_C750_READ_REPLACEMENT_RULE: ScannerSetupCode = {
  title: 'Read replacement rule',
  explanation: 'The scanner types its replacement rule, or "nul" when there is none.',
  content: '$DATA#700A#',
};

export const NETUM_C750_SETUP_PROFILE: ScannerSetupProfile = {
  scannerModel: 'NETUM C750',
  introduction:
    'At factory settings the NETUM C750 types the DataMatrix separators GS, RS and EOT as Windows Alt+Numpad ' +
    'codes. On Windows that can leave Shift or Alt stuck: scans come out garbled and Chrome shortcuts fire. ' +
    'This setup makes the scanner never press Alt: control characters are dropped and every GS is typed as a ' +
    'backtick, which the plugin turns back into GS. One code is on screen at a time, so the scanner cannot read the wrong one.',
  keyboardLayoutNote:
    "The scanner's keyboard layout must match the Windows keyboard layout. The backtick is a key position, so " +
    'with a mismatched layout (or a layout where ` is a dead key) the separators come out as another character.',
  steps: [
    {
      stepId: 'factory-speed',
      title: 'Factory keyboard speed',
      setCode: {
        title: 'Factory keyboard speed',
        explanation: 'Top speed: a label arrives in one burst of about 1 s.',
        content: '%KB#SP1',
      },
      checkCode: NETUM_C750_READ_SPEED,
      judgeReply: judgeNetumC750FactorySpeedReply,
    },
    {
      stepId: 'clear-replacement-rules',
      title: 'Clear replacement rules',
      setCode: {
        title: 'Clear replacement rules',
        explanation: 'The scanner keeps only one replacement rule; each new rule overwrites the previous one.',
        content: '$DATA#7000#',
      },
      checkCode: NETUM_C750_READ_REPLACEMENT_RULE,
      judgeReply: judgeNetumC750RulesClearedReply,
    },
    {
      stepId: 'replace-gs-with-backtick',
      title: 'Replace GS with a backtick',
      setCode: {
        title: 'Replace GS with a backtick',
        explanation: 'Each field separator is typed as ` instead of being dropped.',
        content: '$DATA#7001\\x1D01`#',
      },
      checkCode: NETUM_C750_READ_REPLACEMENT_RULE,
      judgeReply: judgeNetumC750GsToBacktickRuleReply,
    },
    {
      stepId: 'control-characters-as-plain-keys',
      title: 'Control characters as plain keys',
      setCode: {
        title: 'Control characters as plain keys',
        explanation: 'Normal-Key Config3: control characters below 0x20 are not typed at all, so Alt is never pressed.',
        content: '$KEY#M3',
      },
      checkCode: NETUM_C750_READ_REPLACEMENT_RULE,
      judgeReply: judgeNetumC750PlainKeyModeReply,
    },
  ],
  stepIdsReadByCheckMyScanner: ['factory-speed', 'control-characters-as-plain-keys'],
  undoCodes: [
    { title: 'Control characters as Alt codes (factory)', explanation: 'Combine-Key Off.', content: '$KEY#M0' },
    { title: 'Clear replacement rules (factory)', explanation: 'No character is replaced.', content: '$DATA#7000#' },
  ],
  adviceByTestScanProblem: {
    'separators-typed-as-control-characters':
      'The scanner still types control characters (Alt codes or Ctrl chords): control characters as plain keys is not set.',
    'arrived-in-chunks': 'The scan arrived in chunks with pauses over 500 ms: the keyboard speed is too slow.',
    'not-a-2d-label': 'This is not a 2D label (no "[)>" header). Scan the square DataMatrix code on a DigiKey bag.',
    'separator-replacement-missing':
      'No backticks: the separators were dropped without replacement. The GS-to-backtick rule is missing or was ' +
      'overwritten by another rule.',
    garbled:
      'The scan is garbled: characters are missing or came out as the wrong symbols. Rescan the label; if it ' +
      'happens again, connect the scanner with its USB cable.',
    'decode-failed': 'The plugin could not decode this scan.',
  },
  stepIdToRedoByTestScanProblem: {
    'separators-typed-as-control-characters': 'control-characters-as-plain-keys',
    'arrived-in-chunks': 'factory-speed',
    'separator-replacement-missing': 'clear-replacement-rules',
  },
  wiredConnectionAdvice:
    'Still failing? If the scanner is connected through its 2.4G receiver or Bluetooth, connect it with the USB ' +
    'cable instead: some computers drop characters or leave Shift stuck over a wireless link.',
};

export const SCANNER_SETUP_PROFILES: ScannerSetupProfile[] = [NETUM_C750_SETUP_PROFILE];

export function everyCodeOfProfile(profile: ScannerSetupProfile): ScannerSetupCode[] {
  return [...profile.steps.flatMap((step) => [step.setCode, step.checkCode]), ...profile.undoCodes];
}
