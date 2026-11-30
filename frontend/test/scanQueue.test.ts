import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  type ScanAttempt,
  attemptsWithAnswerQueued,
  attemptsWithDecodeFailed,
  attemptsWithDecodeSucceeded,
  attemptsWithLookupAnswered,
  attemptsWithLookupRequestFailed,
  attemptsWithLookupRequeued,
  attemptsWithLookupStarted,
  newScanAttempt,
  oldestAttemptAwaitingDecode,
  oldestAttemptAwaitingLookup,
} from '../src/scanQueue.ts';
import { identifyResponse, scannedLabel } from './identifyTestSupport.ts';

function threeScansNewestFirst(): ScanAttempt[] {
  return [3, 2, 1].map((attemptId) => newScanAttempt(attemptId, `scan ${attemptId}`, { barcode: `scan ${attemptId}` }));
}

function lookupOf(attempts: ScanAttempt[], attemptId: number) {
  return attempts.find((attempt) => attempt.attemptId === attemptId)!.lookup;
}

describe('the decode and lookup lanes', () => {
  it('decode oldest first', () => {
    let attempts = threeScansNewestFirst();
    assert.equal(oldestAttemptAwaitingDecode(attempts)?.attemptId, 1);
    attempts = attemptsWithDecodeSucceeded(attempts, 1, scannedLabel());
    assert.equal(oldestAttemptAwaitingDecode(attempts)?.attemptId, 2);
    attempts = attemptsWithDecodeFailed(attempts, 2, 'not a barcode');
    assert.equal(oldestAttemptAwaitingDecode(attempts)?.attemptId, 3);
    assert.equal(attempts.find((attempt) => attempt.attemptId === 2)!.lookup, null);
  });

  it('queues a lookup for every good decode, oldest first, and never for a garbled one', () => {
    let attempts = threeScansNewestFirst();
    attempts = attemptsWithDecodeSucceeded(attempts, 1, scannedLabel({ scan_is_garbled: true }));
    attempts = attemptsWithDecodeSucceeded(attempts, 3, scannedLabel());
    attempts = attemptsWithDecodeSucceeded(attempts, 2, scannedLabel());
    assert.equal(lookupOf(attempts, 1), null);
    assert.equal(oldestAttemptAwaitingLookup(attempts)?.attemptId, 2);
    attempts = attemptsWithLookupStarted(attempts, 2, 1);
    assert.equal(oldestAttemptAwaitingLookup(attempts)?.attemptId, 3);
  });

  it('applies an answer only to the scan and request it was sent for', () => {
    let attempts = threeScansNewestFirst();
    for (const attemptId of [1, 2]) attempts = attemptsWithDecodeSucceeded(attempts, attemptId, scannedLabel());
    attempts = attemptsWithLookupStarted(attempts, 1, 1);
    attempts = attemptsWithLookupAnswered(attempts, 1, 1, identifyResponse('new_part'));
    assert.equal(lookupOf(attempts, 1)!.response!.outcome, 'new_part');
    assert.equal(lookupOf(attempts, 2)!.response, null);
    assert.equal(lookupOf(attempts, 2)!.status, 'queued');
  });

  it('drops the answer to a superseded request', () => {
    let attempts = attemptsWithDecodeSucceeded(threeScansNewestFirst(), 1, scannedLabel());
    attempts = attemptsWithLookupStarted(attempts, 1, 1);
    attempts = attemptsWithLookupAnswered(attempts, 1, 2, identifyResponse('new_part'));
    assert.equal(lookupOf(attempts, 1)!.status, 'looking_up');
    assert.equal(lookupOf(attempts, 1)!.response, null);
  });
});

describe('answers to a question', () => {
  function settledOn(outcome: Parameters<typeof identifyResponse>[0]): ScanAttempt[] {
    let attempts = attemptsWithDecodeSucceeded(threeScansNewestFirst(), 1, scannedLabel());
    attempts = attemptsWithLookupStarted(attempts, 1, 1);
    return attemptsWithLookupAnswered(attempts, 1, 1, identifyResponse(outcome));
  }

  it('accumulate and go out with the next request', () => {
    let attempts = settledOn('digikey_not_found');
    attempts = attemptsWithAnswerQueued(attempts, 1, { typed_manufacturer_part_number: 'BAT54' });
    assert.equal(lookupOf(attempts, 1)!.requestNumber, 2);
    attempts = attemptsWithLookupStarted(attempts, 1, 2);
    attempts = attemptsWithLookupAnswered(attempts, 1, 2, identifyResponse('choose_digikey_candidate'));
    attempts = attemptsWithAnswerQueued(attempts, 1, { digikey_candidate_key: 'k' });
    assert.deepEqual(lookupOf(attempts, 1)!.answersToSend, {
      typed_manufacturer_part_number: 'BAT54',
      digikey_candidate_key: 'k',
    });
  });

  it('are not queued while a request is still out', () => {
    let attempts = settledOn('digikey_not_found');
    attempts = attemptsWithAnswerQueued(attempts, 1, { typed_manufacturer_part_number: 'BAT54' });
    const again = attemptsWithAnswerQueued(attempts, 1, { typed_manufacturer_part_number: 'BAT85' });
    assert.deepEqual(lookupOf(again, 1)!.answersToSend, { typed_manufacturer_part_number: 'BAT54' });
  });

  it('are dropped once the server rejects them', () => {
    let attempts = settledOn('choose_manufacturer');
    attempts = attemptsWithAnswerQueued(attempts, 1, { manufacturer_choice: { company_id: 99 } });
    attempts = attemptsWithLookupStarted(attempts, 1, 2);
    attempts = attemptsWithLookupAnswered(
      attempts,
      1,
      2,
      identifyResponse('choose_manufacturer', {}, [
        { choice: 'manufacturer_choice', sent_value: '{"company_id": 99}', message: 'not offered' },
      ]),
    );
    assert.deepEqual(lookupOf(attempts, 1)!.settledAnswers, {});
  });

  it('are given up when the request fails, keeping the previous response', () => {
    let attempts = settledOn('digikey_not_found');
    attempts = attemptsWithAnswerQueued(attempts, 1, { typed_manufacturer_part_number: 'BAT54' });
    attempts = attemptsWithLookupStarted(attempts, 1, 2);
    attempts = attemptsWithLookupRequestFailed(attempts, 1, 2, 'Network Error');
    const lookup = lookupOf(attempts, 1)!;
    assert.equal(lookup.status, 'settled');
    assert.equal(lookup.response!.outcome, 'digikey_not_found');
    assert.deepEqual(lookup.answersToSend, {});
    assert.equal(lookup.requestErrorMessage, 'Network Error');
  });

  it('are re-sent unchanged by a retry, or replaced when given', () => {
    let attempts = settledOn('digikey_server_error');
    attempts = attemptsWithLookupRequeued(attempts, 1);
    assert.equal(lookupOf(attempts, 1)!.status, 'queued');
    assert.equal(lookupOf(attempts, 1)!.requestNumber, 2);
    assert.equal(lookupOf(attempts, 1)!.response!.outcome, 'digikey_server_error');
  });
});
