/**
 * The receive page's scans, newest first, and the pure transitions of their decode and DigiKey lookup.
 *
 * Decodes run one at a time, oldest first; so do lookups. A request's answer is applied by attempt id and request
 * number, so it can only ever land on the scan it was sent for, and an answer to a superseded request is dropped.
 * A scan is looked up automatically once it decodes and is not garbled (decision 6); a garbled scan never is.
 * A scan whose receive or check is queued, running or done is never looked up again: its identification is what was
 * written. Each scan keeps the page mode it was scanned in (mode); a check mode scan sends it as check_mode.
 */
import { answersWithNewAnswer, answersWithoutRejectedChoices } from './identifyAnswers.ts';
import type { ScanCheck } from './checkQueue.ts';
import type { ScanMode } from './checkEndpoint.ts';
import type { IdentifyAnswers, IdentifyResponse } from './identifyEndpoint.ts';
import type { ScanReceive } from './receiveQueue.ts';
import type { ManualEntryHint, ScanRequestBody, ScannedLabel } from './scanEndpoint.ts';

export type ScanLookupStatus = 'queued' | 'looking_up' | 'settled';

/**
 * answersToSend go out with the queued or running request; settledAnswers are the ones behind response.
 * requestErrorMessage is set when the last request got no identify answer (HTTP error, network), and response then
 * still shows the previous answer, if any.
 */
export type ScanLookup = {
  status: ScanLookupStatus;
  requestNumber: number;
  answersToSend: IdentifyAnswers;
  settledAnswers: IdentifyAnswers;
  response: IdentifyResponse | null;
  requestErrorMessage: string | null;
};

export type ScanAttempt = {
  attemptId: number;
  typedText: string;
  requestBody: ScanRequestBody;
  state: 'waiting' | 'decoded' | 'failed';
  label?: ScannedLabel;
  errorMessage?: string;
  manualEntryHint?: ManualEntryHint | null;
  lookup: ScanLookup | null;
  receive: ScanReceive | null;
  mode: ScanMode;
  check: ScanCheck | null;
};

export function newScanAttempt(
  attemptId: number,
  typedText: string,
  requestBody: ScanRequestBody,
  mode: ScanMode = 'receive',
): ScanAttempt {
  return { attemptId, typedText, requestBody, state: 'waiting', lookup: null, receive: null, mode, check: null };
}

export function receiveLocksLookup(attempt: ScanAttempt): boolean {
  return (
    (attempt.receive !== null && attempt.receive.status !== 'editing') ||
    (attempt.check !== null && attempt.check.status !== 'editing')
  );
}

function oldestAttemptMatching(
  attemptsNewestFirst: readonly ScanAttempt[],
  isMatch: (attempt: ScanAttempt) => boolean,
): ScanAttempt | undefined {
  for (let index = attemptsNewestFirst.length - 1; index >= 0; index--) {
    if (isMatch(attemptsNewestFirst[index])) return attemptsNewestFirst[index];
  }
  return undefined;
}

export function oldestAttemptAwaitingDecode(attemptsNewestFirst: readonly ScanAttempt[]): ScanAttempt | undefined {
  return oldestAttemptMatching(attemptsNewestFirst, (attempt) => attempt.state === 'waiting');
}

export function oldestAttemptAwaitingLookup(attemptsNewestFirst: readonly ScanAttempt[]): ScanAttempt | undefined {
  return oldestAttemptMatching(attemptsNewestFirst, (attempt) => attempt.lookup?.status === 'queued');
}

function withAttemptUpdated(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  update: (attempt: ScanAttempt) => ScanAttempt,
): ScanAttempt[] {
  return attempts.map((attempt) => (attempt.attemptId === attemptId ? update(attempt) : attempt));
}

function queuedLookup(previous: ScanLookup | null, answersToSend: IdentifyAnswers): ScanLookup {
  return {
    status: 'queued',
    requestNumber: (previous?.requestNumber ?? 0) + 1,
    answersToSend,
    settledAnswers: previous?.settledAnswers ?? {},
    response: previous?.response ?? null,
    requestErrorMessage: null,
  };
}

export function attemptsWithDecodeSucceeded(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  label: ScannedLabel,
): ScanAttempt[] {
  return withAttemptUpdated(attempts, attemptId, (attempt) => ({
    ...attempt,
    state: 'decoded',
    label,
    lookup: label.scan_is_garbled ? null : queuedLookup(null, {}),
  }));
}

export function attemptsWithDecodeFailed(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  errorMessage: string,
  manualEntryHint: ManualEntryHint | null = null,
): ScanAttempt[] {
  return withAttemptUpdated(attempts, attemptId, (attempt) => ({
    ...attempt,
    state: 'failed',
    errorMessage,
    manualEntryHint,
  }));
}

function withLookupUpdated(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  update: (lookup: ScanLookup) => ScanLookup | null,
): ScanAttempt[] {
  return withAttemptUpdated(attempts, attemptId, (attempt) => {
    if (!attempt.lookup) return attempt;
    const updatedLookup = update(attempt.lookup);
    return updatedLookup === null ? attempt : { ...attempt, lookup: updatedLookup };
  });
}

export function attemptsWithLookupStarted(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
): ScanAttempt[] {
  return withLookupUpdated(attempts, attemptId, (lookup) =>
    lookup.requestNumber === requestNumber && lookup.status === 'queued' ? { ...lookup, status: 'looking_up' } : null,
  );
}

/** Rejected answers are dropped from the settled answers, so the next request does not send them again. */
export function attemptsWithLookupAnswered(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
  response: IdentifyResponse,
): ScanAttempt[] {
  return withLookupUpdated(attempts, attemptId, (lookup) =>
    lookup.requestNumber === requestNumber
      ? {
          ...lookup,
          status: 'settled',
          settledAnswers: answersWithoutRejectedChoices(lookup.answersToSend, response.rejected_choices),
          response,
          requestErrorMessage: null,
        }
      : null,
  );
}

/** The answers that were being sent are given up; the previous response and its answers stay. */
export function attemptsWithLookupRequestFailed(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
  requestErrorMessage: string,
): ScanAttempt[] {
  return withLookupUpdated(attempts, attemptId, (lookup) =>
    lookup.requestNumber === requestNumber
      ? { ...lookup, status: 'settled', answersToSend: lookup.settledAnswers, requestErrorMessage }
      : null,
  );
}

/** A follow-up answer to the question the scan's response asks; it goes out with the earlier answers. */
export function attemptsWithAnswerQueued(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  newAnswer: IdentifyAnswers,
): ScanAttempt[] {
  if (attempts.some((attempt) => attempt.attemptId === attemptId && receiveLocksLookup(attempt))) return [...attempts];
  return withLookupUpdated(attempts, attemptId, (lookup) =>
    lookup.status === 'settled' ? queuedLookup(lookup, answersWithNewAnswer(lookup.settledAnswers, newAnswer)) : null,
  );
}

/** Looks the scan up again with the given answers (by default the settled ones): a retry, or after forgetting. */
export function attemptsWithLookupRequeued(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  answers?: IdentifyAnswers,
): ScanAttempt[] {
  if (attempts.some((attempt) => attempt.attemptId === attemptId && receiveLocksLookup(attempt))) return [...attempts];
  return withLookupUpdated(attempts, attemptId, (lookup) =>
    lookup.status === 'settled' ? queuedLookup(lookup, answers ?? lookup.settledAnswers) : null,
  );
}
