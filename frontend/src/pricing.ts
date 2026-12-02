/**
 * Supplier prices in BinGoblin (docs/api/pricing.md): the receive card's compact price table (quantity to unit price,
 * in the supplier's own currency), what a receive or check did with the prices, and Settings › Pricing, which shows
 * the periodic refresh: last run, next run, counts per supplier, a staff-only "Refresh now", and the supplier parts a
 * supplier reports obsolete, discontinued or no longer listed. Prices stay strings as the server sent them, so no
 * floating point rounding ever shows a price the supplier did not state.
 */

export const PRICING_STATUS_ENDPOINT = '/plugin/bingoblin/pricing/status/';
export const PRICING_REFRESH_ENDPOINT = '/plugin/bingoblin/pricing/refresh/';

export type SupplierPriceBreak = { quantity: number; unit_price: string };
export type SupplierPrices = { currency: string; breaks: SupplierPriceBreak[] };

export type PriceStoreOutcome =
  | 'replaced'
  | 'unchanged'
  | 'no_prices'
  | 'currency_not_enabled'
  | 'refused'
  | 'not_permitted';

export type StoredSupplierPrices = {
  supplier_part_id: number;
  sku: string;
  outcome: PriceStoreOutcome;
  message: string;
  prices: SupplierPrices | null;
};

export type RefreshCounts = {
  refreshed: number;
  unchanged: number;
  no_prices: number;
  failed: number;
  flagged: number;
  skipped_for_quota: number;
};

export type SupplierRunSummary = RefreshCounts & { requests: number; stopped_because: string | null };

export type RefreshRun = {
  trigger: 'schedule' | 'manual';
  started_at: string;
  finished_at: string;
  counts: RefreshCounts;
  per_supplier: Record<string, SupplierRunSummary>;
  message: string;
};

export type FlaggedSupplierPart = {
  supplier_part_id: number;
  sku: string;
  supplier: string;
  part_id: number | null;
  part_name: string;
  reason: 'obsolete' | 'not_found';
  text: string;
  flagged_at: string | null;
  web_url: string | null;
};

export type PricingSupplierStatus = { supplier: string; included: boolean; problem: string | null; due: number };

export type PricingStatus = {
  enabled: boolean;
  interval_days: number;
  scheduler_enabled: boolean;
  next_run: string | null;
  running_since: string | null;
  last_run: RefreshRun | null;
  suppliers: PricingSupplierStatus[];
  flagged: FlaggedSupplierPart[];
  may_refresh_now: boolean;
};

export type RefreshNowAnswer = {
  outcome: 'refreshed' | 'not_run' | 'permission_denied';
  message: string;
  run?: RefreshRun | null;
  status?: PricingStatus;
};

export const REFRESH_COUNT_LABELS: { key: keyof RefreshCounts; label: string; color: string }[] = [
  { key: 'refreshed', label: 'Refreshed', color: 'green' },
  { key: 'unchanged', label: 'Unchanged', color: 'gray' },
  { key: 'no_prices', label: 'Without prices', color: 'yellow' },
  { key: 'failed', label: 'Failed', color: 'red' },
  { key: 'flagged', label: 'Flagged', color: 'orange' },
  { key: 'skipped_for_quota', label: 'Left for later (quota)', color: 'blue' },
];

const CURRENCY_SYMBOLS: Record<string, string> = { USD: '$', EUR: '€', GBP: '£', JPY: '¥', CNY: '¥' };

/** "0.1" to "0.10": at least two decimals, never fewer digits than the supplier sent. */
function atLeastTwoDecimals(unitPrice: string): string {
  const match = /^(\d+)(?:[.,](\d*))?$/.exec(unitPrice.trim());
  if (!match) return unitPrice;
  const separator = unitPrice.includes(',') ? ',' : '.';
  return `${match[1]}${separator}${(match[2] ?? '').padEnd(2, '0')}`;
}

/** "$0.027" for the currencies with a well-known symbol, "0.027 CAD" otherwise; the supplier's digits stay, padded
 * to two decimals. */
export function unitPriceText(unitPrice: string, currency: string): string {
  const symbol = CURRENCY_SYMBOLS[currency];
  const amount = atLeastTwoDecimals(unitPrice);
  return symbol ? `${symbol}${amount}` : `${amount} ${currency}`;
}

/** "1+", "10+", "1,000+": the quantity a break starts at. */
export function breakQuantityText(quantity: number): string {
  return `${quantity.toLocaleString('en-US')}+`;
}

/** The rows of the compact table, at most maximumRows, keeping the first ones (the small quantities a bag is). */
export function priceTableRows(
  prices: SupplierPrices | null | undefined,
  maximumRows = 6,
): { quantity: string; unitPrice: string }[] {
  if (!prices || prices.breaks.length === 0) return [];
  return prices.breaks.slice(0, maximumRows).map((each) => ({
    quantity: breakQuantityText(each.quantity),
    unitPrice: unitPriceText(each.unit_price, prices.currency),
  }));
}

export function hiddenBreakCount(prices: SupplierPrices | null | undefined, maximumRows = 6): number {
  return prices ? Math.max(0, prices.breaks.length - maximumRows) : 0;
}

/** One line for each supplier part a receive or check touched, or null when there is nothing worth saying (prices
 * unchanged, or none to save). */
export function storedPricesLine(stored: StoredSupplierPrices): string | null {
  if (stored.outcome === 'replaced' && stored.prices) {
    const count = stored.prices.breaks.length;
    return `Saved ${count} price break${count === 1 ? '' : 's'} (${stored.prices.currency}) on ${stored.sku}.`;
  }
  if (stored.outcome === 'unchanged' || stored.outcome === 'no_prices') return null;
  return stored.message;
}

export function storedPricesLines(stored: StoredSupplierPrices[] | null | undefined): string[] {
  return (stored ?? []).map(storedPricesLine).filter((line): line is string => line !== null);
}

/** "in 12 min", "3 h ago", "just now": relative to now, for the last and the next run. */
export function relativeTimeText(iso: string | null | undefined, now: Date): string | null {
  if (!iso) return null;
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return null;
  const seconds = Math.round((then.getTime() - now.getTime()) / 1000);
  const magnitude = Math.abs(seconds);
  if (magnitude < 60) return 'just now';
  const [amount, unit] =
    magnitude < 3600
      ? [Math.round(magnitude / 60), 'min']
      : magnitude < 86400 * 2
        ? [Math.round(magnitude / 3600), 'h']
        : [Math.round(magnitude / 86400), 'days'];
  return seconds > 0 ? `in ${amount} ${unit}` : `${amount} ${unit} ago`;
}

export const NEXT_RUN_OVERDUE_MILLISECONDS = 60 * 60 * 1000;

/** The Next run card: "in 12 min"; "any moment" once the scheduled time has passed (the worker picks it up on its
 * next poll); "overdue" with a hint once it is an hour late, which means no InvenTree worker is running. */
export function nextRunText(iso: string | null | undefined, now: Date): { text: string; hint: string | null } | null {
  if (!iso) return null;
  const next = new Date(iso);
  if (Number.isNaN(next.getTime())) return null;
  const lateBy = now.getTime() - next.getTime();
  if (lateBy >= NEXT_RUN_OVERDUE_MILLISECONDS) {
    return { text: 'overdue', hint: 'Is InvenTree’s background worker running?' };
  }
  if (lateBy >= 0) return { text: 'any moment', hint: null };
  return { text: relativeTimeText(iso, now) ?? '', hint: null };
}

export function intervalText(days: number): string {
  if (days === 1) return 'daily';
  if (days === 7) return 'weekly';
  if (days === 30) return 'monthly';
  return `every ${days} days`;
}

export const FLAG_REASON_WORDING: Record<FlaggedSupplierPart['reason'], string> = {
  obsolete: 'Obsolete',
  not_found: 'Not found',
};

/** Why nothing will happen on its own, or null while the refresh runs by itself. */
export function refreshIdleReason(status: PricingStatus): string | null {
  if (!status.enabled) {
    return 'The price refresh is off. Turn on “Refresh supplier prices” in Admin Center › Plugins › BinGoblin.';
  }
  if (!status.scheduler_enabled) {
    return (
      'InvenTree’s schedule integration is off, so the refresh never runs by itself. Turn on “Enable schedule ' +
      'integration” in Admin Center › Plugin settings.'
    );
  }
  if (!status.suppliers.some((each) => each.included && !each.problem)) {
    return 'No supplier is included, or none can be asked; see the suppliers below.';
  }
  return null;
}

export function refreshNowLine(answer: RefreshNowAnswer): string {
  return answer.outcome === 'refreshed' && answer.run ? `Refresh done: ${answer.run.message}.` : answer.message;
}
