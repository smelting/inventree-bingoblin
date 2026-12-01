import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { scanAttemptSummary } from '../src/identifyOutcomePresentation.ts';
import type { ReceiveOutcome } from '../src/receiveEndpoint.ts';
import {
  RECEIVE_PRESENTATION_BY_OUTCOME,
  missingPermissionText,
  receiveOutcomePresentation,
  receivedLinks,
  receivedSummaryText,
} from '../src/receiveOutcomePresentation.ts';
import { attemptsWithReceiveAnswered, attemptsWithReceiveQueued, attemptsWithReceiveStarted } from '../src/receiveQueue.ts';
import {
  type ScanAttempt,
  attemptsWithDecodeFailed,
  attemptsWithDecodeSucceeded,
  attemptsWithLookupAnswered,
  attemptsWithLookupStarted,
  newScanAttempt,
} from '../src/scanQueue.ts';
import { sessionSummary, sessionSummaryText } from '../src/sessionSummary.ts';
import { identifyResponse, identifyResponseWithPlan, receiveResponse, scannedLabel, stockItem } from './identifyTestSupport.ts';

const EVERY_RECEIVE_OUTCOME: ReceiveOutcome[] = [
  'received',
  'not_receivable',
  'variant_choice_needed',
  'category_needed',
  'location_invalid',
  'quantity_invalid',
  'category_parameters_missing',
  'category_parameter_values_invalid',
  'duplicate_receipt',
  'permission_denied',
  'receive_failed',
];

function lookedUp(attemptId: number, response = identifyResponseWithPlan()): ScanAttempt[] {
  let attempts = [newScanAttempt(attemptId, 'scan', { barcode: 'scan' })];
  attempts = attemptsWithDecodeSucceeded(attempts, attemptId, scannedLabel());
  attempts = attemptsWithLookupStarted(attempts, attemptId, 1);
  return attemptsWithLookupAnswered(attempts, attemptId, 1, response);
}

function receivedScan(attemptId: number): ScanAttempt[] {
  let attempts = attemptsWithReceiveQueued(lookedUp(attemptId), attemptId, {
    barcode: 'scan',
    stock_location_id: 11,
    quantity: 100,
    receive_duplicate_anyway: false,
    expected_receive_plan_kind: 'new_part',
  }, 'fresh-receive-id');
  attempts = attemptsWithReceiveStarted(attempts, attemptId, 1);
  return attemptsWithReceiveAnswered(attempts, attemptId, 1, receiveResponse('received', { stock_item: stockItem() }));
}

describe('receive outcome presentation', () => {
  it('every outcome of the contract has one, and only received is green', () => {
    assert.deepEqual(Object.keys(RECEIVE_PRESENTATION_BY_OUTCOME).sort(), [...EVERY_RECEIVE_OUTCOME].sort());
    for (const outcome of EVERY_RECEIVE_OUTCOME) {
      const presentation = receiveOutcomePresentation(outcome);
      assert.equal(presentation.color === 'green', outcome === 'received', outcome);
      assert.equal(presentation.title.startsWith('Not received'), outcome !== 'received', outcome);
    }
  });

  it('an unknown answer from a newer server is shown as not received', () => {
    const presentation = receiveOutcomePresentation('received_partially');
    assert.equal(presentation.color, 'red');
    assert.match(presentation.title, /^Not received: unknown answer "received_partially"/);
  });

  it('names missing permissions, known or not', () => {
    assert.equal(missingPermissionText('part.add'), 'part.add (add parts, manufacturer parts and supplier parts)');
    assert.match(missingPermissionText('purchase_order.add'), /^purchase_order\.add \(add companies/);
    assert.equal(missingPermissionText('stock.add'), 'stock.add (add stock)');
    assert.equal(missingPermissionText('plugin.secret'), 'plugin.secret');
  });
});

describe('a received bag', () => {
  it('folds to "Received N × MPN → location"', () => {
    assert.equal(receivedSummaryText(receiveResponse('received', { stock_item: stockItem() })), 'Received 100 × RMCF0805FT33R0 → Shelf A/Bin 3');
  });

  it('links to the stock item and to the created part, else the reused one', () => {
    const created = receiveResponse('received', {
      stock_item: stockItem(),
      created: {
        manufacturer: null,
        part: { part_id: 77, name: 'RMCF0805FT33R0', full_name: 'RMCF0805FT33R0', ipn: null, description: '', active: true, web_url: '/web/part/77/' },
        manufacturer_part: null,
        supplier_part: null,
        digikey_supplier: null,
      },
    });
    assert.deepEqual(receivedLinks(created), { stockItemUrl: '/web/stock/item/501/', partUrl: '/web/part/77/' });
    const reused = receiveResponse('received', {
      stock_item: stockItem(),
      identify: identifyResponseWithPlan({
        kind: 'add_stock',
        part: { part_id: 5, name: 'R33', full_name: 'R33', ipn: null, description: '', active: true, web_url: '/web/part/5/' },
      }),
    });
    assert.equal(receivedLinks(reused).partUrl, '/web/part/5/');
  });

  it('a retry answered without identify keeps the card identification for its summary and links', () => {
    let attempts = attemptsWithReceiveQueued(lookedUp(1), 1, { barcode: 'scan', stock_location_id: 11, quantity: 1, receive_duplicate_anyway: false, expected_receive_plan_kind: 'new_part' }, 'fresh-receive-id');
    attempts = attemptsWithReceiveStarted(attempts, 1, 1);
    attempts = attemptsWithReceiveAnswered(
      attempts,
      1,
      1,
      receiveResponse('received', { identify: null, stock_item: stockItem(), notices: ['already written'] }),
    );
    assert.equal(scanAttemptSummary(attempts[0]).text, 'Received 100 × RMCF0805FT33R0 → Shelf A/Bin 3');
    assert.equal(attempts[0].receive?.lastResponse?.identify?.outcome, 'new_part');
  });

  it('the card summary says Received, and Receiving while the request runs', () => {
    assert.deepEqual(scanAttemptSummary(receivedScan(1)[0]), {
      badge: 'Received',
      color: 'green',
      text: 'Received 100 × RMCF0805FT33R0 → Shelf A/Bin 3',
    });
    const receiving = attemptsWithReceiveQueued(lookedUp(1), 1, { barcode: 'scan', stock_location_id: 11, quantity: 1, receive_duplicate_anyway: false, expected_receive_plan_kind: 'new_part' }, 'fresh-receive-id');
    assert.equal(scanAttemptSummary(receiving[0]).badge, 'Receiving');
    assert.equal(scanAttemptSummary(lookedUp(1)[0]).badge, 'New part');
  });
});

describe('the session summary', () => {
  it('counts received, waiting and blocked scans', () => {
    const decoding = newScanAttempt(9, 'scan', { barcode: 'scan' });
    const unrecognized = attemptsWithDecodeFailed([newScanAttempt(8, 'x', { barcode: 'x' })], 8, 'not a barcode')[0];
    const garbled = attemptsWithDecodeSucceeded([newScanAttempt(7, 'g', { barcode: 'g' })], 7, scannedLabel({ scan_is_garbled: true }))[0];
    const conflict = lookedUp(6, identifyResponse('identity_conflict'))[0];
    const question = lookedUp(5, identifyResponse('choose_manufacturer'))[0];
    const ready = lookedUp(4)[0];
    const received = receivedScan(3)[0];
    let denied = attemptsWithReceiveQueued(lookedUp(2), 2, { barcode: 'scan', stock_location_id: 11, quantity: 1, receive_duplicate_anyway: false, expected_receive_plan_kind: 'new_part' }, 'fresh-receive-id');
    denied = attemptsWithReceiveStarted(denied, 2, 1);
    denied = attemptsWithReceiveAnswered(denied, 2, 1, receiveResponse('permission_denied', { missing_permissions: ['part.add'] }));
    const summary = sessionSummary([decoding, unrecognized, garbled, conflict, question, ready, received, denied[0]]);
    assert.deepEqual(summary, { received: 1, checked: 0, waiting: 3, blocked: 4 });
    assert.equal(sessionSummaryText(summary), '1 received · 3 waiting · 4 blocked');
  });
});
