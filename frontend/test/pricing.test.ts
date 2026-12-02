import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  type PricingStatus,
  breakQuantityText,
  hiddenBreakCount,
  intervalText,
  nextRunText,
  priceTableRows,
  refreshIdleReason,
  refreshNowLine,
  relativeTimeText,
  storedPricesLines,
  unitPriceText,
} from '../src/pricing.ts';

const DIGIKEY_PRICES = {
  currency: 'USD',
  breaks: [
    { quantity: 1, unit_price: '0.1' },
    { quantity: 10, unit_price: '0.027' },
    { quantity: 5000, unit_price: '0.00497' },
  ],
};

function pricingStatus(overrides: Partial<PricingStatus> = {}): PricingStatus {
  return {
    enabled: true,
    interval_days: 1,
    scheduler_enabled: true,
    next_run: null,
    running_since: null,
    last_run: null,
    suppliers: [{ supplier: 'DigiKey', included: true, problem: null, due: 3 }],
    flagged: [],
    may_refresh_now: true,
    ...overrides,
  };
}

describe('the price table', () => {
  it('shows quantities and unit prices exactly as sent', () => {
    assert.deepEqual(priceTableRows(DIGIKEY_PRICES), [
      { quantity: '1+', unitPrice: '$0.10' },
      { quantity: '10+', unitPrice: '$0.027' },
      { quantity: '5,000+', unitPrice: '$0.00497' },
    ]);
  });

  it('names a currency without a well-known symbol', () => {
    assert.equal(unitPriceText('0.12', 'CAD'), '0.12 CAD');
    assert.equal(unitPriceText('0,12', 'EUR'), '€0,12');
    assert.equal(unitPriceText('2', 'USD'), '$2.00');
    assert.equal(unitPriceText('0.00497', 'USD'), '$0.00497');
  });

  it('keeps the small quantities and counts the rest', () => {
    assert.deepEqual(priceTableRows(DIGIKEY_PRICES, 2).map((row) => row.quantity), ['1+', '10+']);
    assert.equal(hiddenBreakCount(DIGIKEY_PRICES, 2), 1);
    assert.deepEqual(priceTableRows(null), []);
    assert.equal(breakQuantityText(1000), '1,000+');
  });
});

describe('what a receive did with the prices', () => {
  it('says what was saved and why nothing was, and nothing when the supplier sells it without a price list', () => {
    assert.deepEqual(
      storedPricesLines([
        { supplier_part_id: 1, sku: 'A-ND', outcome: 'replaced', message: '', prices: DIGIKEY_PRICES },
        { supplier_part_id: 2, sku: 'B-ND', outcome: 'unchanged', message: 'unchanged', prices: DIGIKEY_PRICES },
        { supplier_part_id: 3, sku: 'C-ND', outcome: 'not_permitted', message: 'Prices were not saved.', prices: null },
        { supplier_part_id: 4, sku: 'D-ND', outcome: 'no_prices', message: 'Mouser gave no prices.', prices: null },
      ]),
      ['Saved 3 price breaks (USD) on A-ND.', 'Prices were not saved.'],
    );
    assert.deepEqual(storedPricesLines(undefined), []);
  });
});

describe('the Pricing tab', () => {
  const now = new Date('2026-12-02T06:00:00Z');

  it('says when the last and the next run are', () => {
    assert.equal(relativeTimeText('2026-12-02T06:12:00Z', now), 'in 12 min');
    assert.equal(relativeTimeText('2026-12-02T03:00:00Z', now), '3 h ago');
    assert.equal(relativeTimeText('2026-11-28T06:00:00Z', now), '4 days ago');
    assert.equal(relativeTimeText('2026-12-02T06:00:20Z', now), 'just now');
    assert.equal(relativeTimeText(null, now), null);
    assert.equal(relativeTimeText('not a time', now), null);
  });

  it('says a next run whose time has passed is due any moment, and overdue once no worker took it for an hour', () => {
    assert.deepEqual(nextRunText('2026-12-02T06:30:00Z', now), { text: 'in 30 min', hint: null });
    assert.deepEqual(nextRunText('2026-12-02T05:59:00Z', now), { text: 'any moment', hint: null });
    assert.equal(nextRunText('2026-12-02T04:30:00Z', now)?.text, 'overdue');
    assert.match(nextRunText('2026-12-02T04:30:00Z', now)?.hint ?? '', /worker/);
    assert.equal(nextRunText(null, now), null);
  });

  it('names the interval', () => {
    assert.equal(intervalText(1), 'daily');
    assert.equal(intervalText(7), 'weekly');
    assert.equal(intervalText(3), 'every 3 days');
  });

  it('says why the refresh would not run by itself', () => {
    assert.equal(refreshIdleReason(pricingStatus()), null);
    assert.match(refreshIdleReason(pricingStatus({ enabled: false })) ?? '', /is off/);
    assert.match(refreshIdleReason(pricingStatus({ scheduler_enabled: false })) ?? '', /schedule integration/);
    assert.match(
      refreshIdleReason(
        pricingStatus({ suppliers: [{ supplier: 'DigiKey', included: true, problem: 'no key', due: 0 }] }),
      ) ?? '',
      /No supplier/,
    );
  });

  it('sums up a refresh now', () => {
    const run = {
      trigger: 'manual' as const,
      started_at: '',
      finished_at: '',
      counts: { refreshed: 2, unchanged: 0, no_prices: 0, failed: 0, flagged: 0, skipped_for_quota: 0 },
      per_supplier: {},
      message: '2 refreshed',
    };
    assert.equal(refreshNowLine({ outcome: 'refreshed', message: '', run }), 'Refresh done: 2 refreshed.');
    assert.equal(refreshNowLine({ outcome: 'not_run', message: 'A price refresh is already running.' }), 'A price refresh is already running.');
  });
});
