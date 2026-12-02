/**
 * How each identify outcome looks on the page, and the one-line summary of a scan card. Pure, so the mapping is unit
 * tested.
 *
 * Final outcomes are green (add stock) or blue (new part); questions are yellow and wait for the user; blocking
 * outcomes are red and lead nowhere but a rescan or another scan. Nothing is ever preselected for the user.
 */
import type { CheckMode, ScanMode } from './checkEndpoint.ts';
import type { DigiKeyRateLimit, IdentifyOutcome, IdentifyResponse } from './identifyEndpoint.ts';
import { checkedSummaryText } from './checkPresentation.ts';
import { DEFAULT_SUPPLIER_NAME, inSupplierWording, supplierNameOfLabel } from './supplierWording.ts';
import { checkOfAttempt, checkPlanOfAttempt } from './checkQueue.ts';
import { receivedSummaryText } from './receiveOutcomePresentation.ts';
import { receiveOfAttempt } from './receiveQueue.ts';
import type { ScanAttempt } from './scanQueue.ts';

export type OutcomeKind = 'final' | 'question' | 'blocking';

export type OutcomePresentation = {
  kind: OutcomeKind;
  color: 'green' | 'blue' | 'yellow' | 'red';
  title: string;
  badge: string;
  retryOffered: boolean;
};

const FINAL_ADD_STOCK: OutcomePresentation = {
  kind: 'final',
  color: 'green',
  title: 'Add stock to an existing part',
  badge: 'Add stock',
  retryOffered: false,
};

function question(title: string, badge: string): OutcomePresentation {
  return { kind: 'question', color: 'yellow', title, badge, retryOffered: false };
}

function blocking(title: string, badge: string, retryOffered = false): OutcomePresentation {
  return { kind: 'blocking', color: 'red', title, badge, retryOffered };
}

export const PRESENTATION_BY_OUTCOME: Record<IdentifyOutcome, OutcomePresentation> = {
  add_stock_to_existing_part: FINAL_ADD_STOCK,
  new_part: { kind: 'final', color: 'blue', title: 'New part', badge: 'New part', retryOffered: false },
  digikey_not_found: question('DigiKey part number not found', 'Type the MPN'),
  choose_digikey_candidate: question('Pick the DigiKey product on the bag', 'Pick product'),
  too_many_matches: question('Too many matches', 'Narrow down'),
  choose_manufacturer: question('Pick the manufacturer', 'Pick manufacturer'),
  choose_existing_part: question('Pick the InvenTree part', 'Pick part'),
  mpn_search_choose_manufacturer: question('Pick the manufacturer of this MPN', 'Pick manufacturer'),
  mpn_search_no_match: question('No supplier lists this MPN', 'Type the manufacturer'),
  ti_no_digikey_match: blocking('DigiKey has no exact match for this TI part number', 'No DigiKey match'),
  identity_conflict: blocking('Blocked: the label and DigiKey disagree', 'Blocked: label vs DigiKey'),
  inventree_conflict: blocking('Blocked: an InvenTree supplier part disagrees with DigiKey', 'Blocked: InvenTree conflict'),
  refused_garbled_scan: blocking('Garbled scan — rescan this label', 'Garbled'),
  nothing_to_look_up: blocking('Nothing to look up', 'Nothing to look up'),
  supplier_not_supported: blocking('Supplier not supported yet', 'Not supported'),
  credentials_not_set: blocking('DigiKey API credentials are not set', 'No credentials'),
  digikey_authentication_failed: blocking('DigiKey refused the credentials', 'DigiKey refused'),
  digikey_rate_limited: blocking("DigiKey's request limit is reached", 'Rate limited', true),
  digikey_unreachable: blocking('DigiKey did not answer', 'DigiKey unreachable', true),
  digikey_server_error: blocking('DigiKey server error', 'DigiKey error', true),
  digikey_request_rejected: blocking('DigiKey rejected the request', 'DigiKey rejected'),
  digikey_malformed_response: blocking('DigiKey answered with something unreadable', 'DigiKey unreadable'),
  digikey_supplier_company_unclear: blocking('Blocked: the DigiKey supplier company is unclear', 'Supplier unclear'),
  lcsc_lookups_off: blocking('LCSC lookups are switched off', 'LCSC off'),
  lcsc_rate_limited: blocking("BinGoblin's LCSC request limit is reached", 'Rate limited', true),
  lcsc_unreachable: blocking('LCSC did not answer', 'LCSC unreachable', true),
  lcsc_server_error: blocking('LCSC server error', 'LCSC error', true),
  lcsc_malformed_response: blocking('LCSC answered with something unreadable', 'LCSC unreadable'),
  lcsc_not_found: blocking('LCSC part number not found', 'Not found'),
  mouser_lookups_off: blocking('Mouser lookups are switched off', 'Mouser off'),
  mouser_api_key_not_set: blocking('The Mouser Search API key is not set', 'No Mouser key'),
  mouser_authentication_failed: blocking('Mouser refused the API key', 'Mouser refused'),
  mouser_rate_limited: blocking("Mouser's request limit is reached", 'Rate limited', true),
  mouser_unreachable: blocking('Mouser did not answer', 'Mouser unreachable', true),
  mouser_server_error: blocking('Mouser server error', 'Mouser error', true),
  mouser_request_rejected: blocking('Mouser rejected the search', 'Mouser rejected'),
  mouser_malformed_response: blocking('Mouser answered with something unreadable', 'Mouser unreadable'),
  mouser_not_found: question('Mouser has no part with this MPN', 'Type the MPN'),
};

/** An outcome this page does not know (a newer server) blocks, so it can never lead to receiving. */
export function presentationOfOutcome(outcome: string): OutcomePresentation {
  return (
    PRESENTATION_BY_OUTCOME[outcome as IdentifyOutcome] ??
    blocking(`Unknown outcome "${outcome}" — not usable by this page`, 'Unknown outcome')
  );
}

const RECEIVE_ADD_STOCK_SENTENCE_ENDING = ': the stock is added to it.';

const EXISTING_PART_WORDING_BY_CHECK_MODE: Record<CheckMode, { title: string; sentenceEnding: string }> = {
  stock_check: {
    title: 'Count stock of an existing part',
    sentenceEnding: ': its stock count is updated, nothing else changes.',
  },
  part_check: {
    title: 'Check an existing part',
    sentenceEnding: ': only the changes you tick below are written.',
  },
};

/**
 * The outcome's look on a card scanned in mode, worded for the label's supplier ("Blocked: the label and LCSC
 * disagree"). A check never adds stock, so on a stock or part check card the existing part box describes the check
 * instead; every other outcome, and every receive card, looks as always.
 */
export function presentationOfOutcomeInMode(
  outcome: string,
  mode: ScanMode,
  supplierName: string = DEFAULT_SUPPLIER_NAME,
): OutcomePresentation {
  const generic = presentationOfOutcome(outcome);
  const presentation = {
    ...generic,
    title: inSupplierWording(generic.title, supplierName),
    badge: inSupplierWording(generic.badge, supplierName),
  };
  if (mode === 'receive' || outcome !== 'add_stock_to_existing_part') {
    return presentation;
  }
  return { ...presentation, title: EXISTING_PART_WORDING_BY_CHECK_MODE[mode].title };
}

/**
 * The server's identify message as a card scanned in mode shows it. The server words an existing part for receiving
 * ("…: the stock is added to it."); a check card ends that sentence with what the check writes instead.
 */
export function identifyMessageInMode(response: IdentifyResponse, mode: ScanMode): string {
  if (
    mode === 'receive' ||
    response.outcome !== 'add_stock_to_existing_part' ||
    !response.message.endsWith(RECEIVE_ADD_STOCK_SENTENCE_ENDING)
  ) {
    return response.message;
  }
  return (
    response.message.slice(0, -RECEIVE_ADD_STOCK_SENTENCE_ENDING.length) +
    EXISTING_PART_WORDING_BY_CHECK_MODE[mode].sentenceEnding
  );
}

export function isOutcomeAQuestion(outcome: string): boolean {
  return presentationOfOutcome(outcome).kind === 'question';
}

/** Manufacturer and MPN as InvenTree will know them (the resolved company), else as DigiKey or the label has them. */
export function partIdentityText(response: IdentifyResponse): string {
  const chosenPart = response.inventree?.chosen_part;
  if (response.outcome === 'add_stock_to_existing_part' && chosenPart) {
    const ipnText = chosenPart.part.ipn ? ` (IPN ${chosenPart.part.ipn})` : '';
    return `${chosenPart.part.full_name || chosenPart.part.name}${ipnText} · ${chosenPart.manufacturer.name} ${chosenPart.manufacturer_part_number}`;
  }
  const product = response.digikey?.product;
  if (product) {
    const manufacturerName =
      response.outcome === 'new_part' && response.manufacturer?.company
        ? response.manufacturer.company.name
        : product.manufacturer_name;
    return `${manufacturerName} ${product.manufacturer_part_number}`;
  }
  const label = response.label;
  return [label.supplier_sku, label.manufacturer_part_number].filter(Boolean).join(' · ');
}

export type ScanSummary = { badge: string; color: string; text: string };

function labelText(attempt: ScanAttempt): string {
  const label = attempt.label;
  if (!label) return attempt.typedText;
  return [label.supplier, label.supplier_sku, label.manufacturer_part_number]
    .filter((part) => part !== null && part !== undefined && part !== '')
    .join(' · ');
}

function withQuantity(text: string, attempt: ScanAttempt): string {
  const quantity = attempt.label?.quantity;
  return quantity === null || quantity === undefined ? text : `${text} · qty ${quantity}`;
}

const CHECK_BADGES = {
  stock_check: { done: 'Counted', running: 'Counting', ready: 'Count it' },
  part_check: { done: 'Checked', running: 'Checking', ready: 'Check it' },
} as const;

/** A check mode card once its lookup settled with a check plan, or its check is under way; else null. */
function checkSummary(attempt: ScanAttempt): ScanSummary | null {
  if (attempt.mode === 'receive') return null;
  const badges = CHECK_BADGES[attempt.mode];
  const check = checkOfAttempt(attempt);
  if (check.status === 'done' && check.lastResponse) {
    return { badge: badges.done, color: 'green', text: checkedSummaryText(check.lastResponse) };
  }
  if (check.status === 'queued' || check.status === 'checking') {
    return { badge: badges.running, color: 'gray', text: withQuantity(labelText(attempt), attempt) };
  }
  const plan = checkPlanOfAttempt(attempt);
  if (!plan || attempt.lookup?.status !== 'settled' || !attempt.lookup.response) return null;
  const text = withQuantity(partIdentityText(attempt.lookup.response), attempt);
  if (plan.blocked_reason) return { badge: 'Not checkable', color: 'orange', text };
  return { badge: badges.ready, color: 'blue', text };
}

/**
 * The collapsed card: where the scan stands, and which part it is; a received bag says what went where, a counted
 * or checked one what changed.
 */
export function scanAttemptSummary(attempt: ScanAttempt): ScanSummary {
  const checked = checkSummary(attempt);
  if (checked) return checked;
  const receive = receiveOfAttempt(attempt);
  if (receive.status === 'received' && receive.lastResponse) {
    return { badge: 'Received', color: 'green', text: receivedSummaryText(receive.lastResponse) };
  }
  if (receive.status === 'queued' || receive.status === 'receiving') {
    return { badge: 'Receiving', color: 'gray', text: withQuantity(labelText(attempt), attempt) };
  }
  if (attempt.state === 'waiting') return { badge: 'Decoding', color: 'gray', text: attempt.typedText };
  if (attempt.state === 'failed') {
    return { badge: 'Not recognized', color: 'red', text: attempt.errorMessage ?? 'The scan was not recognized.' };
  }
  if (attempt.label?.scan_is_garbled) return { badge: 'Garbled', color: 'red', text: 'Rescan this label' };
  const lookup = attempt.lookup;
  if (!lookup) return { badge: 'Decoded', color: 'gray', text: withQuantity(labelText(attempt), attempt) };
  if (lookup.status === 'queued' || lookup.status === 'looking_up') {
    const badge = lookup.response ? 'Checking answer' : lookup.status === 'queued' ? 'Queued' : 'Looking up';
    return { badge, color: 'gray', text: withQuantity(labelText(attempt), attempt) };
  }
  if (!lookup.response) {
    return { badge: 'Lookup failed', color: 'red', text: lookup.requestErrorMessage ?? 'The lookup failed.' };
  }
  const presentation = presentationOfOutcomeInMode(
    lookup.response.outcome,
    'receive',
    supplierNameOfLabel(lookup.response.label),
  );
  return {
    badge: presentation.badge,
    color: presentation.color,
    text: withQuantity(partIdentityText(lookup.response), attempt),
  };
}

/** Small print for the page: how many DigiKey requests are left; null when DigiKey sent no limit headers. */
export function digikeyRequestsLeftText(rateLimit: DigiKeyRateLimit | null): string | null {
  if (!rateLimit) return null;
  const parts: string[] = [];
  if (rateLimit.daily_remaining !== null) {
    parts.push(
      rateLimit.daily_limit !== null
        ? `${rateLimit.daily_remaining} of ${rateLimit.daily_limit} today`
        : `${rateLimit.daily_remaining} today`,
    );
  }
  if (rateLimit.burst_remaining !== null) {
    parts.push(
      rateLimit.burst_limit_per_minute !== null
        ? `${rateLimit.burst_remaining} of ${rateLimit.burst_limit_per_minute} this minute`
        : `${rateLimit.burst_remaining} this minute`,
    );
  }
  return parts.length ? `DigiKey requests left: ${parts.join(', ')}` : null;
}
