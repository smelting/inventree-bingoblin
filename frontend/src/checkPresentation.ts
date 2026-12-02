/**
 * The wording of check mode cards, pure so it is unit tested: the parameter row statuses, how a value reads in
 * InvenTree (the stored text followed by the template's units), the stock item choices, the check answers, and the
 * collapsed card's line once a check was written.
 */
import type {
  CheckOutcome,
  CheckResponse,
  ParameterCheck,
  ParameterCheckStatus,
  StockCheckCandidate,
} from './checkEndpoint.ts';
import { parameterRowIsWritable } from './checkQueue.ts';

export const PARAMETER_CHECK_STATUS_TITLES: Record<ParameterCheckStatus, string> = {
  fill: 'missing',
  same: 'same',
  reformat: 'reformat',
  different: 'different',
  no_value: 'no value',
  no_template: 'no template',
};

export const PARAMETER_CHECK_STATUS_COLORS: Record<ParameterCheckStatus, string> = {
  fill: 'blue',
  same: 'gray',
  reformat: 'teal',
  different: 'orange',
  no_value: 'gray',
  no_template: 'gray',
};

export const PARAMETER_CHECK_STATUS_EXPLANATIONS: Record<ParameterCheckStatus, string> = {
  fill: 'The part has no value for this parameter; DigiKey has one.',
  same: 'The part already has DigiKey\'s value.',
  reformat: 'Same value written another way (for example with doubled units); ticking rewrites the text only.',
  different: 'The part has another value than DigiKey. Tick only if DigiKey is right.',
  no_value: 'DigiKey\'s value cannot be stored for certain.',
  no_template: 'No InvenTree parameter template for this DigiKey parameter.',
};

export function textAsInvenTreeShowsIt(storedText: string | null | undefined, templateUnits: string | null | undefined): string {
  const text = (storedText ?? '').trim();
  if (!text) return '';
  return templateUnits ? `${text} ${templateUnits}` : text;
}

export function currentValueShown(row: ParameterCheck): string {
  return textAsInvenTreeShowsIt(row.current_value, row.template?.units) || '(none)';
}

export function digikeyValueShown(row: ParameterCheck): string {
  return row.value === null ? row.digikey_value || '(empty)' : textAsInvenTreeShowsIt(row.value, row.template?.units);
}

export type PartCheckRowGroups = { offered: ParameterCheck[]; same: ParameterCheck[]; notOffered: ParameterCheck[] };

/** Offered: rows Apply may write (fill, reformat, different), in DigiKey's order. */
export function partCheckRowGroups(rows: readonly ParameterCheck[]): PartCheckRowGroups {
  return {
    offered: rows.filter(parameterRowIsWritable),
    same: rows.filter((row) => row.status === 'same'),
    notOffered: rows.filter((row) => !parameterRowIsWritable(row) && row.status !== 'same'),
  };
}

function quantityText(quantity: number | null | undefined): string {
  return quantity === null || quantity === undefined ? '?' : String(quantity);
}

export function stockCheckCandidateLabel(candidate: StockCheckCandidate): string {
  const item = candidate.stock_item;
  const pieces = [
    `${quantityText(item.quantity)} pcs`,
    item.location?.pathstring ?? 'no location',
    item.batch ? `batch ${item.batch}` : null,
    `stock item ${item.stock_item_id}`,
  ];
  const text = pieces.filter((piece) => piece !== null).join(' · ');
  return candidate.received_from_this_bag ? `${text} (received from this bag)` : text;
}

export type CheckOutcomePresentation = { color: 'green' | 'yellow' | 'orange' | 'red'; title: string };

export const CHECK_PRESENTATION_BY_OUTCOME: Record<CheckOutcome, CheckOutcomePresentation> = {
  counted: { color: 'green', title: 'Counted' },
  checked: { color: 'green', title: 'Checked' },
  not_checkable: { color: 'orange', title: 'Not checked' },
  stock_item_invalid: { color: 'yellow', title: 'Pick the stock item again' },
  quantity_invalid: { color: 'yellow', title: 'Check the count' },
  permission_denied: { color: 'red', title: 'Permission needed' },
  category_parameters_missing: { color: 'yellow', title: 'Fill in the missing parameters, or tick "leave the rest empty"' },
  category_parameter_values_invalid: { color: 'yellow', title: 'A parameter value was refused' },
  check_failed: { color: 'red', title: 'Check failed, nothing written' },
};

export function checkOutcomePresentation(outcome: string): CheckOutcomePresentation {
  return CHECK_PRESENTATION_BY_OUTCOME[outcome as CheckOutcome] ?? { color: 'red', title: outcome };
}

/** The collapsed card of a written check. */
export function checkedSummaryText(response: CheckResponse): string {
  if (response.outcome === 'counted' && response.count) {
    const count = response.count;
    const location = count.stock_item.location?.pathstring ?? 'no location';
    return `stock item ${count.stock_item.stock_item_id} in ${location}: ${quantityText(count.quantity_before)} → ${quantityText(count.quantity_after)}`;
  }
  if (response.outcome === 'checked') {
    const changed = response.parameters_changed?.length ?? 0;
    const photo = response.photo_attached ? (response.photo_action === 'replace' ? ', photo replaced' : ', photo added') : '';
    const name = response.part?.full_name ?? 'part';
    return `${name}: ${changed} parameter${changed === 1 ? '' : 's'} changed${photo}`;
  }
  return response.message;
}

export function parameterChangedLine(row: {
  template: { name: string };
  value_before: string | null;
  value: string;
  status: ParameterCheckStatus;
}): string {
  const before = (row.value_before ?? '').trim();
  return before ? `${row.template.name}: ${before} → ${row.value} (${PARAMETER_CHECK_STATUS_TITLES[row.status]})` : `${row.template.name}: ${row.value} (filled)`;
}

/** The note on a part-check row whose quantity the part already holds in another template. */
export function sameQuantityHeldInLine(templateName: string): string {
  return `The part already has this in “${templateName}”; merge it in Settings › Duplicate parameters.`;
}
