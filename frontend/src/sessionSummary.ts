/**
 * The Receive page's session tally: how many scans were received, how many wait (in progress, or for the user), and
 * how many are blocked.
 */
import { presentationOfOutcome } from './identifyOutcomePresentation.ts';
import { currentReceiveResponse, receiveOfAttempt } from './receiveQueue.ts';
import type { ScanAttempt } from './scanQueue.ts';

export type AttemptStanding = 'received' | 'waiting' | 'blocked';

/**
 * Blocked: nothing the user does on this card leads to a receive (an unreadable or garbled scan, a failed lookup,
 * a blocking outcome, missing permissions). Waiting: anything still in progress or waiting for the user.
 */
export function attemptStanding(attempt: ScanAttempt): AttemptStanding {
  if (receiveOfAttempt(attempt).status === 'received') return 'received';
  if (attempt.state === 'failed' || attempt.label?.scan_is_garbled) return 'blocked';
  const lookup = attempt.lookup;
  if (lookup && lookup.status === 'settled') {
    if (!lookup.response) return 'blocked';
    if (presentationOfOutcome(lookup.response.outcome).kind === 'blocking') return 'blocked';
    if (currentReceiveResponse(attempt)?.outcome === 'permission_denied') return 'blocked';
  }
  return 'waiting';
}

export type SessionSummary = Record<AttemptStanding, number>;

export function sessionSummary(attempts: readonly ScanAttempt[]): SessionSummary {
  const summary: SessionSummary = { received: 0, waiting: 0, blocked: 0 };
  for (const attempt of attempts) summary[attemptStanding(attempt)]++;
  return summary;
}

export function sessionSummaryText(summary: SessionSummary): string {
  return `${summary.received} received · ${summary.waiting} waiting · ${summary.blocked} blocked`;
}
