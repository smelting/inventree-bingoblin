import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { IdentifyOutcome, InvenTreeCompany } from '../src/identifyEndpoint.ts';
import {
  PRESENTATION_BY_OUTCOME,
  digikeyRequestsLeftText,
  partIdentityText,
  presentationOfOutcome,
  scanAttemptSummary,
} from '../src/identifyOutcomePresentation.ts';
import {
  attemptsWithDecodeSucceeded,
  attemptsWithLookupAnswered,
  attemptsWithLookupStarted,
  newScanAttempt,
} from '../src/scanQueue.ts';
import { identifyResponse, scannedLabel } from './identifyTestSupport.ts';

const EVERY_OUTCOME = Object.keys(PRESENTATION_BY_OUTCOME) as IdentifyOutcome[];

const STACKPOLE: InvenTreeCompany = {
  company_id: 14,
  name: 'Stackpole',
  description: '',
  website: '',
  is_manufacturer: true,
  is_supplier: false,
  active: true,
  web_url: '/web/company/14/',
};

describe('presentationOfOutcome', () => {
  it('covers all 20 outcomes of the contract', () => {
    assert.equal(EVERY_OUTCOME.length, 20);
  });

  it('makes only add stock and new part final', () => {
    const finals = EVERY_OUTCOME.filter((outcome) => presentationOfOutcome(outcome).kind === 'final');
    assert.deepEqual(finals.sort(), ['add_stock_to_existing_part', 'new_part']);
  });

  it('shows every blocking outcome red', () => {
    for (const outcome of EVERY_OUTCOME) {
      if (presentationOfOutcome(outcome).kind === 'blocking') assert.equal(presentationOfOutcome(outcome).color, 'red');
    }
  });

  it('offers a retry exactly for the transient DigiKey errors', () => {
    const retried = EVERY_OUTCOME.filter((outcome) => presentationOfOutcome(outcome).retryOffered);
    assert.deepEqual(retried.sort(), ['digikey_rate_limited', 'digikey_server_error', 'digikey_unreachable']);
  });

  it('blocks on an outcome it does not know', () => {
    assert.equal(presentationOfOutcome('receive_everything').kind, 'blocking');
  });
});

describe('partIdentityText', () => {
  const product = {
    manufacturer_name: 'Stackpole Electronics Inc',
    digikey_manufacturer_id: 738,
    manufacturer_part_number: 'RMCF0805FT33R0',
    product_description: null,
    detailed_description: null,
    datasheet_url: null,
    product_url: null,
    product_status: 'Active',
    is_discontinued: false,
    is_end_of_life: false,
    date_last_buy_chance: null,
    digikey_product_numbers: [],
  };

  it('names the InvenTree part and IPN when adding stock', () => {
    const response = identifyResponse('add_stock_to_existing_part', {
      inventree: {
        matched_parts: [],
        chosen_part: {
          manufacturer_part_id: 55,
          manufacturer_part_number: 'RMCF0805FT33R0',
          manufacturer: STACKPOLE,
          part: { part_id: 7, name: 'R 33', full_name: 'R-0805-33R', ipn: 'R-0805-33R', description: '', active: true, web_url: null },
          web_url: null,
        },
        same_manufacturer_part_number_under_other_manufacturers: [],
        digikey_supplier: null,
        digikey_supplier_parts: [],
        unclear_digikey_suppliers: [],
      },
    });
    assert.equal(partIdentityText(response), 'R-0805-33R (IPN R-0805-33R) · Stackpole RMCF0805FT33R0');
  });

  it('names the resolved InvenTree manufacturer for a new part', () => {
    const response = identifyResponse('new_part', {
      digikey: { product } as never,
      manufacturer: {
        resolution: 'matched_by_remembered_choice',
        company: STACKPOLE,
        remembered_choice: null,
        options: [],
        new_manufacturer_allowed: true,
      },
    });
    assert.equal(partIdentityText(response), 'Stackpole RMCF0805FT33R0');
  });

  it('falls back to the label without a DigiKey product', () => {
    assert.equal(partIdentityText(identifyResponse('credentials_not_set')), 'RMCF0805FT33R0CT-ND · RMCF0805FT33R0');
  });
});

describe('scanAttemptSummary', () => {
  it('follows a scan from decoding to its outcome, with the quantity', () => {
    let attempts = [newScanAttempt(1, 'RMCF0805FT33R0CT-ND', { barcode: 'RMCF0805FT33R0CT-ND' })];
    assert.equal(scanAttemptSummary(attempts[0]).badge, 'Decoding');
    attempts = attemptsWithDecodeSucceeded(attempts, 1, scannedLabel());
    assert.equal(scanAttemptSummary(attempts[0]).badge, 'Queued');
    attempts = attemptsWithLookupStarted(attempts, 1, 1);
    assert.equal(scanAttemptSummary(attempts[0]).badge, 'Looking up');
    attempts = attemptsWithLookupAnswered(attempts, 1, 1, identifyResponse('credentials_not_set'));
    assert.deepEqual(scanAttemptSummary(attempts[0]), {
      badge: 'No credentials',
      color: 'red',
      text: 'RMCF0805FT33R0CT-ND · RMCF0805FT33R0 · qty 100',
    });
  });

  it('says to rescan a garbled scan', () => {
    const attempts = attemptsWithDecodeSucceeded(
      [newScanAttempt(1, 'x', { barcode: 'x' })],
      1,
      scannedLabel({ scan_is_garbled: true }),
    );
    assert.equal(scanAttemptSummary(attempts[0]).badge, 'Garbled');
  });
});

describe('digikeyRequestsLeftText', () => {
  it('shows the daily and per-minute limits it has', () => {
    assert.equal(
      digikeyRequestsLeftText({
        daily_limit: 1000,
        daily_remaining: 963,
        burst_limit_per_minute: 120,
        burst_remaining: 119,
        retry_after_seconds: null,
      }),
      'DigiKey requests left: 963 of 1000 today, 119 of 120 this minute',
    );
    assert.equal(digikeyRequestsLeftText(null), null);
    assert.equal(
      digikeyRequestsLeftText({
        daily_limit: null,
        daily_remaining: null,
        burst_limit_per_minute: null,
        burst_remaining: null,
        retry_after_seconds: 30,
      }),
      null,
    );
  });
});
