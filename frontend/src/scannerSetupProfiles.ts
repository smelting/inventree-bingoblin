/** Scanner setup profiles as data: the configuration codes to scan, the read-back checks and the test-scan advice. */

import type { TestScanProblem } from './testScanDiagnosis';

export type ScannerSetupCode = { title: string; explanation: string; content: string };

export type ScannerReplyVerdict = { outcome: 'pass' | 'fail'; explanation: string };

/** judgeReply gets the reply without its Enter and returns null for a reply that does not answer this read code. */
export type ScannerReadCheck = ScannerSetupCode & { judgeReply: (reply: string) => ScannerReplyVerdict | null };

export type ScannerSetupProfile = {
  scannerModel: string;
  introduction: string;
  configurationSteps: ScannerSetupCode[];
  recommendedSteps: ScannerSetupCode[];
  keyboardLayoutNote: string;
  readChecks: ScannerReadCheck[];
  undoCodes: ScannerSetupCode[];
  adviceByTestScanProblem: Record<TestScanProblem, string>;
};

const NETUM_C750_SPEED_REPLY = /^KB SP=/;
const NETUM_C750_FACTORY_SPEED_REPLY_PREFIX = 'KB SP=1';
const NETUM_C750_REPLACEMENT_RULE_REPLY = /^(?<replacedCharacters>.*)-(?<replacement>.)$/s;
const NETUM_C750_GS_TO_BACKTICK_RULE_IN_PLAIN_KEY_MODE_REPLY = '-`';
const CONTROL_CHARACTER = /[\x00-\x1f]/;

function judgeNetumC750SpeedReply(reply: string): ScannerReplyVerdict | null {
  if (!NETUM_C750_SPEED_REPLY.test(reply)) return null;
  if (reply.startsWith(NETUM_C750_FACTORY_SPEED_REPLY_PREFIX)) {
    return { outcome: 'pass', explanation: 'Keyboard speed is the factory top speed.' };
  }
  return { outcome: 'fail', explanation: 'Keyboard speed is not the factory top speed: scan step 1.' };
}

function judgeNetumC750ReplacementRuleReply(reply: string): ScannerReplyVerdict | null {
  if (reply === 'nul') {
    return { outcome: 'fail', explanation: 'No replacement rule is set: scan steps 3 and 4.' };
  }
  if (reply === NETUM_C750_GS_TO_BACKTICK_RULE_IN_PLAIN_KEY_MODE_REPLY) {
    return { outcome: 'pass', explanation: 'GS is replaced by a backtick, and control characters are plain keys.' };
  }
  const rule = NETUM_C750_REPLACEMENT_RULE_REPLY.exec(reply);
  if (!rule) return null;
  if (rule.groups!.replacement === '`' && CONTROL_CHARACTER.test(rule.groups!.replacedCharacters)) {
    return {
      outcome: 'fail',
      explanation: 'GS is replaced by a backtick, but control characters are still typed as Alt codes: scan step 2.',
    };
  }
  return {
    outcome: 'fail',
    explanation: 'A different replacement rule is set (the scanner keeps only one): scan steps 3 and 4.',
  };
}

export const NETUM_C750_SETUP_PROFILE: ScannerSetupProfile = {
  scannerModel: 'NETUM C750',
  introduction:
    'At factory settings the NETUM C750 types the DataMatrix separators GS, RS and EOT as Windows Alt+Numpad ' +
    'codes. On Windows that can leave Shift or Alt stuck: scans come out garbled and Chrome shortcuts fire. ' +
    'These codes make the scanner never press Alt: control characters are dropped and every GS is typed as a ' +
    'backtick, which the plugin turns back into GS. Scan each code in order straight from the screen; the ' +
    'scanner beeps on each.',
  configurationSteps: [
    {
      title: 'Factory keyboard speed',
      explanation: 'Top speed, about 1 s per label. The slowest speed sends a label in chunks with 2 s pauses.',
      content: '%KB#SP1',
    },
    {
      title: 'Control characters as plain keys',
      explanation: 'Normal-Key Config3: control characters below 0x20 are not typed at all, so Alt is never pressed.',
      content: '$KEY#M3',
    },
    {
      title: 'Clear replacement rules',
      explanation: 'The scanner keeps only one replacement rule; each new rule overwrites the previous one.',
      content: '$DATA#7000#',
    },
    {
      title: 'Replace GS with a backtick',
      explanation: 'Each field separator is typed as ` instead of being dropped.',
      content: '$DATA#7001\\x1D01`#',
    },
  ],
  recommendedSteps: [
    {
      title: 'US English keyboard layout',
      explanation: 'The scanner types keys by position for this layout.',
      content: '$LAN#EN',
    },
    { title: 'Windows receiving device', explanation: 'Tells the scanner the host is a Windows PC.', content: '$KB#OS0' },
    { title: 'Case normal', explanation: 'Letters are typed in the case the label has.', content: '%LKLED#0' },
  ],
  keyboardLayoutNote:
    "The scanner's keyboard layout must match the Windows keyboard layout. The backtick is a key position, so " +
    'with a mismatched layout (or a layout where ` is a dead key) the separators come out as another character.',
  readChecks: [
    {
      title: 'Read keyboard speed',
      explanation: 'Factory speed replies "KB SP=15".',
      content: '%KB#SP?',
      judgeReply: judgeNetumC750SpeedReply,
    },
    {
      title: 'Read replacement rule',
      explanation: 'Replies "-`" when GS becomes a backtick and control characters are plain keys.',
      content: '$DATA#700A#',
      judgeReply: judgeNetumC750ReplacementRuleReply,
    },
    {
      title: 'Read keyboard layout',
      explanation: 'Reply format not verified yet; shown as it arrives.',
      content: '$LAN#',
      judgeReply: () => null,
    },
    {
      title: 'Read receiving device',
      explanation: 'Reply format not verified yet; shown as it arrives.',
      content: '$KB#OS',
      judgeReply: () => null,
    },
  ],
  undoCodes: [
    { title: 'Control characters as Alt codes (factory)', explanation: 'Combine-Key Off.', content: '$KEY#M0' },
    { title: 'Clear replacement rules (factory)', explanation: 'No character is replaced.', content: '$DATA#7000#' },
  ],
  adviceByTestScanProblem: {
    'separators-typed-as-control-characters':
      'The scanner still types control characters (Alt codes or Ctrl chords). Scan step 2, control characters as plain keys.',
    'arrived-in-chunks':
      'The scan arrived in chunks with pauses over 500 ms: the keyboard speed is too slow. Scan step 1, factory keyboard speed.',
    'not-a-2d-label': 'This is not a 2D label (no "[)>" header). Scan the square DataMatrix code on a DigiKey bag.',
    'separator-replacement-missing':
      'No backticks: the separators were dropped without replacement. The GS-to-backtick rule is missing or was ' +
      'overwritten by another rule. Scan steps 3 and 4.',
    garbled:
      "The scan is garbled. Rescan the label; if it happens again, check that the scanner's keyboard layout " +
      'matches Windows and that step 1 was scanned.',
    'decode-failed': 'The plugin could not decode this scan.',
  },
};

export const SCANNER_SETUP_PROFILES: ScannerSetupProfile[] = [NETUM_C750_SETUP_PROFILE];
