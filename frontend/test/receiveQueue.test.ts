import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { ReceiveRequestBody } from '../src/receiveEndpoint.ts';
import {
  attemptCanQueueReceive,
  attemptsWithReceiveAnswered,
  attemptsWithReceiveFormChanged,
  attemptsWithReceiveQueued,
  attemptsWithReceiveRequestFailed,
  attemptsWithReceiveStarted,
  currentReceiveResponse,
  oldestAttemptAwaitingReceive,
  previousReceiptsToConfirm,
  UNTOUCHED_RECEIVE_FORM,
  attemptsWithCategoryPicked,
  receiveOfAttempt,
} from '../src/receiveQueue.ts';
import {
  type ScanAttempt,
  attemptsWithAnswerQueued,
  attemptsWithDecodeSucceeded,
  attemptsWithLookupAnswered,
  attemptsWithLookupRequeued,
  attemptsWithLookupStarted,
  newScanAttempt,
} from '../src/scanQueue.ts';
import {
  identifyResponse,
  identifyResponseWithPlan,
  receiveResponse,
  scannedLabel,
  stockItem,
} from './identifyTestSupport.ts';

const BODY: ReceiveRequestBody = { barcode: 'X', stock_location_id: 11, quantity: 100, receive_duplicate_anyway: false, expected_receive_plan_kind: 'new_part' };

function lookedUpScans(attemptIds: number[], response = identifyResponseWithPlan()): ScanAttempt[] {
  let attempts = attemptIds.map((attemptId) => newScanAttempt(attemptId, `scan ${attemptId}`, { barcode: `scan ${attemptId}` }));
  for (const attemptId of attemptIds) {
    attempts = attemptsWithDecodeSucceeded(attempts, attemptId, scannedLabel());
    attempts = attemptsWithLookupStarted(attempts, attemptId, 1);
    attempts = attemptsWithLookupAnswered(attempts, attemptId, 1, response);
  }
  return attempts;
}

function attemptOf(attempts: ScanAttempt[], attemptId: number): ScanAttempt {
  return attempts.find((attempt) => attempt.attemptId === attemptId)!;
}

function receiveOf(attempts: ScanAttempt[], attemptId: number) {
  return receiveOfAttempt(attemptOf(attempts, attemptId));
}

function receivingScan(attemptId = 1): ScanAttempt[] {
  let attempts = lookedUpScans([attemptId]);
  attempts = attemptsWithReceiveQueued(attempts, attemptId, BODY, 'fresh-receive-id');
  return attemptsWithReceiveStarted(attempts, attemptId, 1);
}

describe('queueing a receive', () => {
  it('needs a settled lookup whose response has a receive plan', () => {
    const questionScan = lookedUpScans([1], identifyResponse('choose_manufacturer'));
    assert.equal(attemptCanQueueReceive(attemptOf(questionScan, 1)), false);
    assert.equal(receiveOf(attemptsWithReceiveQueued(questionScan, 1, BODY, 'fresh-receive-id'), 1).status, 'editing');

    const busyScan = attemptsWithLookupRequeued(lookedUpScans([1]), 1);
    assert.equal(receiveOf(attemptsWithReceiveQueued(busyScan, 1, BODY, 'fresh-receive-id'), 1).status, 'editing');

    const readyScan = attemptsWithReceiveQueued(lookedUpScans([1]), 1, BODY, 'fresh-receive-id');
    assert.deepEqual(
      { status: receiveOf(readyScan, 1).status, requestNumber: receiveOf(readyScan, 1).requestNumber, body: receiveOf(readyScan, 1).bodyToSend },
      { status: 'queued', requestNumber: 1, body: { ...BODY, receive_id: 'fresh-receive-id' } },
    );
  });

  it('never queues twice: a second click while queued or receiving changes nothing', () => {
    let attempts = attemptsWithReceiveQueued(lookedUpScans([1]), 1, BODY, 'fresh-receive-id');
    attempts = attemptsWithReceiveQueued(attempts, 1, { ...BODY, quantity: 5 }, 'fresh-receive-id');
    assert.equal(receiveOf(attempts, 1).requestNumber, 1);
    assert.equal(receiveOf(attempts, 1).bodyToSend?.quantity, 100);
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'fresh-receive-id');
    assert.equal(receiveOf(attempts, 1).status, 'receiving');
    assert.equal(receiveOf(attempts, 1).requestNumber, 1);
  });

  it('freezes the form and locks the lookup while the receive runs', () => {
    let attempts = receivingScan();
    attempts = attemptsWithReceiveFormChanged(attempts, 1, { quantityText: '3' });
    assert.equal(receiveOf(attempts, 1).form.quantityText, null);
    attempts = attemptsWithAnswerQueued(attempts, 1, { digikey_variant_product_number: 'A-ND' });
    attempts = attemptsWithLookupRequeued(attempts, 1);
    assert.equal(attemptOf(attempts, 1).lookup?.status, 'settled');
    assert.equal(attemptOf(attempts, 1).lookup?.requestNumber, 1);
  });

  it('keeps form edits while editing, across the card folding (the state is not the component)', () => {
    let attempts = attemptsWithReceiveFormChanged(lookedUpScans([1]), 1, { quantityText: '40' });
    attempts = attemptsWithReceiveFormChanged(attempts, 1, { locationOverrideId: 12 });
    assert.deepEqual(receiveOf(attempts, 1).form, {
      ...UNTOUCHED_RECEIVE_FORM,
      quantityText: '40',
      locationOverrideId: 12,
    });
  });

  it('a category pick identifies the bag again with it, so the card asks for that category\'s templates', () => {
    let attempts = attemptsWithCategoryPicked(lookedUpScans([1]), 1, 7);
    assert.equal(receiveOf(attempts, 1).form.pickedCategoryId, 7);
    assert.equal(attemptOf(attempts, 1).lookup?.status, 'queued');
    assert.equal(attemptOf(attempts, 1).lookup?.answersToSend.part_category_id, 7);
    attempts = attemptsWithLookupStarted(attempts, 1, 2);
    attempts = attemptsWithLookupAnswered(attempts, 1, 2, identifyResponseWithPlan());
    assert.equal(attemptOf(attempts, 1).lookup?.settledAnswers.part_category_id, 7);
    const samePickAgain = attemptsWithCategoryPicked(attempts, 1, 7);
    assert.equal(attemptOf(samePickAgain, 1).lookup?.status, 'settled');
  });

  it('runs oldest queued first', () => {
    let attempts = lookedUpScans([3, 2, 1]);
    attempts = attemptsWithReceiveQueued(attempts, 3, BODY, 'fresh-receive-id');
    attempts = attemptsWithReceiveQueued(attempts, 2, BODY, 'fresh-receive-id');
    assert.equal(oldestAttemptAwaitingReceive(attempts)?.attemptId, 2);
    attempts = attemptsWithReceiveStarted(attempts, 2, 1);
    assert.equal(oldestAttemptAwaitingReceive(attempts)?.attemptId, 3);
  });
});

describe('a receive answer', () => {
  it('lands only on its own card and request', () => {
    let attempts = lookedUpScans([2, 1]);
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'fresh-receive-id');
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    const answered = attemptsWithReceiveAnswered(attempts, 1, 2, receiveResponse('received', { stock_item: stockItem() }));
    assert.equal(receiveOf(answered, 1).status, 'receiving');
    const onOtherCard = attemptsWithReceiveAnswered(attempts, 2, 1, receiveResponse('received'));
    assert.equal(receiveOf(onOtherCard, 2).status, 'editing');
    assert.equal(receiveOf(onOtherCard, 2).lastResponse, null);
  });

  it('received is final: the card is never looked up, edited or received again, and a late failure is ignored', () => {
    let attempts = attemptsWithReceiveAnswered(receivingScan(), 1, 1, receiveResponse('received', { stock_item: stockItem() }));
    assert.equal(receiveOf(attempts, 1).status, 'received');
    attempts = attemptsWithReceiveRequestFailed(attempts, 1, 1, 'late network error');
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'fresh-receive-id');
    attempts = attemptsWithLookupRequeued(attempts, 1);
    attempts = attemptsWithReceiveFormChanged(attempts, 1, { quantityText: '1' });
    assert.equal(receiveOf(attempts, 1).status, 'received');
    assert.equal(receiveOf(attempts, 1).requestErrorMessage, null);
    assert.equal(receiveOf(attempts, 1).form.quantityText, null);
    assert.equal(attemptOf(attempts, 1).lookup?.requestNumber, 1);
  });

  it('not_receivable replaces the card identification, shown until the card is looked up again', () => {
    const changed = identifyResponse('choose_manufacturer');
    let attempts = attemptsWithReceiveAnswered(receivingScan(), 1, 1, receiveResponse('not_receivable', { identify: changed }));
    assert.equal(receiveOf(attempts, 1).status, 'editing');
    assert.equal(attemptOf(attempts, 1).lookup?.response, changed);
    assert.equal(currentReceiveResponse(attemptOf(attempts, 1))?.outcome, 'not_receivable');
    attempts = attemptsWithAnswerQueued(attempts, 1, { manufacturer_choice: { company_id: 4 } });
    assert.equal(currentReceiveResponse(attemptOf(attempts, 1)), null);
  });

  it('drops the answers the server rejected in its identification', () => {
    let attempts = lookedUpScans([1]);
    attempts = attemptsWithAnswerQueued(attempts, 1, { digikey_variant_product_number: 'BAD-ND' });
    attempts = attemptsWithLookupStarted(attempts, 1, 2);
    attempts = attemptsWithLookupAnswered(attempts, 1, 2, identifyResponseWithPlan());
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'fresh-receive-id');
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    const rejected = identifyResponse('new_part', {}, [
      { choice: 'digikey_variant_product_number', sent_value: 'BAD-ND', message: 'not a variant' },
    ]);
    attempts = attemptsWithReceiveAnswered(attempts, 1, 1, receiveResponse('variant_choice_needed', { identify: rejected }));
    assert.deepEqual(attemptOf(attempts, 1).lookup?.settledAnswers, {});
  });

  it('a network or HTTP failure keeps the card as it was and allows a retry under a new request number', () => {
    let attempts = attemptsWithReceiveRequestFailed(receivingScan(), 1, 1, 'HTTP 502');
    assert.equal(receiveOf(attempts, 1).status, 'editing');
    assert.equal(receiveOf(attempts, 1).requestErrorMessage, 'HTTP 502');
    assert.equal(attemptOf(attempts, 1).lookup?.response?.outcome, 'new_part');
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'fresh-receive-id');
    assert.equal(receiveOf(attempts, 1).requestNumber, 2);
    assert.equal(receiveOf(attempts, 1).requestErrorMessage, null);
    const staleAnswer = attemptsWithReceiveAnswered(attempts, 1, 1, receiveResponse('received'));
    assert.equal(receiveOf(staleAnswer, 1).status, 'queued');
  });

  it('cannot be queued again while the card is being looked up again', () => {
    let attempts = attemptsWithReceiveRequestFailed(receivingScan(), 1, 1, 'timeout');
    attempts = attemptsWithAnswerQueued(attempts, 1, { digikey_variant_product_number: 'A-ND' });
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'fresh-receive-id');
    assert.equal(receiveOf(attempts, 1).status, 'editing');
  });
});

describe('the receive id of a submission', () => {
  function failedOnce(receiveDuplicateAnyway = false): ScanAttempt[] {
    let attempts = attemptsWithReceiveQueued(lookedUpScans([1]), 1, { ...BODY, receive_duplicate_anyway: receiveDuplicateAnyway }, 'first-id');
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    return attemptsWithReceiveRequestFailed(attempts, 1, 1, 'network dropped');
  }

  it('is sent with the body', () => {
    const attempts = attemptsWithReceiveQueued(lookedUpScans([1]), 1, BODY, 'first-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'first-id');
  });

  it('is reused when Receive is pressed again after a request failed without an answer', () => {
    let attempts = attemptsWithReceiveFormChanged(failedOnce(), 1, { quantityText: '90' });
    attempts = attemptsWithReceiveQueued(attempts, 1, { ...BODY, quantity: 90 }, 'second-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'first-id');
    assert.equal(receiveOf(attempts, 1).requestNumber, 2);
    attempts = attemptsWithReceiveStarted(attempts, 1, 2);
    attempts = attemptsWithReceiveRequestFailed(attempts, 1, 2, 'network dropped again');
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'third-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'first-id');
  });

  it('is reused when a failed "receive again anyway" is retried', () => {
    const attempts = attemptsWithReceiveQueued(failedOnce(true), 1, { ...BODY, receive_duplicate_anyway: true }, 'second-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'first-id');
  });

  it('is new for a deliberate "receive again anyway" after the server answered duplicate_receipt', () => {
    let attempts = attemptsWithReceiveQueued(lookedUpScans([1]), 1, BODY, 'first-id');
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    attempts = attemptsWithReceiveAnswered(attempts, 1, 1, receiveResponse('duplicate_receipt', { previous_receipts: [] }));
    assert.equal(receiveOf(attempts, 1).unansweredSubmission, null);
    attempts = attemptsWithReceiveQueued(attempts, 1, { ...BODY, receive_duplicate_anyway: true }, 'second-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'second-id');
  });

  it('is new for a "receive again anyway" after a plain Receive failed without an answer', () => {
    const attempts = attemptsWithReceiveQueued(failedOnce(false), 1, { ...BODY, receive_duplicate_anyway: true }, 'second-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'second-id');
  });

  it('is new after any answer, for example a category_needed the user then fixed', () => {
    let attempts = attemptsWithReceiveQueued(lookedUpScans([1]), 1, BODY, 'first-id');
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    attempts = attemptsWithReceiveAnswered(attempts, 1, 1, receiveResponse('category_needed'));
    attempts = attemptsWithReceiveQueued(attempts, 1, BODY, 'second-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_id, 'second-id');
  });
});

describe('a bag that was already received', () => {
  const earlierReceipt = { stock_item: stockItem({ stock_item_id: 400 }), received_at: '2026-11-20T09:00:00Z', received_by_username: 'testuser' };

  it('shows the plan receipts first', () => {
    const attempts = lookedUpScans([1], identifyResponseWithPlan({ previous_receipts: [earlierReceipt] }));
    assert.deepEqual(previousReceiptsToConfirm(attemptOf(attempts, 1)), [earlierReceipt]);
  });

  it('a duplicate_receipt answer shows its receipts, and the next receive is queued with the explicit flag', () => {
    let attempts = attemptsWithReceiveAnswered(
      receivingScan(),
      1,
      1,
      receiveResponse('duplicate_receipt', { identify: identifyResponseWithPlan(), previous_receipts: [earlierReceipt] }),
    );
    assert.deepEqual(previousReceiptsToConfirm(attemptOf(attempts, 1)), [earlierReceipt]);
    attempts = attemptsWithReceiveQueued(attempts, 1, { ...BODY, receive_duplicate_anyway: true }, 'fresh-receive-id');
    assert.equal(receiveOf(attempts, 1).bodyToSend?.receive_duplicate_anyway, true);
    attempts = attemptsWithReceiveStarted(attempts, 1, 2);
    attempts = attemptsWithReceiveAnswered(attempts, 1, 2, receiveResponse('received', { stock_item: stockItem() }));
    assert.equal(receiveOf(attempts, 1).status, 'received');
  });

  it('nothing to confirm for a fresh bag', () => {
    assert.deepEqual(previousReceiptsToConfirm(attemptOf(lookedUpScans([1]), 1)), []);
  });
});
