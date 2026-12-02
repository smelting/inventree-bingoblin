/**
 * Every parameter template of the part's category, each accounted for (docs/api/receive.md, "category_parameters"):
 * the server says which source fills each template (the supplier, the category's default, DigiKey as a fallback for a
 * non-DigiKey bag, the user, another template of the same quantity, or nothing) and is the only judge of a typed value;
 * the card shows an input for every template the supplier did not fill and no other template holds, and blocks Receive
 * (or a part check's Apply) while one is blank, until the user ticks "leave the rest empty".
 *
 * Inputs: texts holds only what the user typed or cleared, by template id; an untouched row shows the server's proposal
 * (category default or DigiKey value), or what was typed when the server's answer carried it back. A proposal is
 * accepted while its input still holds it: a receive sends only the touched rows (category_parameter_values, '' for a
 * cleared proposal), and a part check also names every untouched proposal in parameter_selections, since there a
 * proposal is written only when selected.
 */
import type { ParameterTemplate, PartCategory } from './receiveEndpoint.ts';

export type CategoryParameterSource =
  | 'supplier'
  | 'category_default'
  | 'digikey_fallback'
  | 'user'
  | 'left_empty'
  | 'same_quantity'
  | 'missing';

export type DigiKeyFallbackStatus =
  | 'not_needed'
  | 'filled'
  | 'no_values'
  | 'no_credentials'
  | 'quota_low'
  | 'no_exact_match'
  | 'failed';

/**
 * value is what will be written (null for missing or left empty). proposed_value / proposed_source: the category
 * default or DigiKey's value offered for the template; supplier_parameter_name: the supplier's (or DigiKey's) name
 * of the parameter it came from. typed_value and error echo what the request typed and why the server refused it.
 */
export type CategoryParameterRow = {
  template: ParameterTemplate;
  source: CategoryParameterSource;
  value: string | null;
  proposed_value: string | null;
  proposed_source: 'category_default' | 'digikey_fallback' | null;
  supplier_parameter_name: string | null;
  typed_value: string | null;
  error: string | null;
  /** source same_quantity: the template that holds this row's quantity instead; nothing is written for this row. */
  same_quantity_as?: string | null;
};

export type CategoryParameterPlan = {
  category: PartCategory;
  rows: CategoryParameterRow[];
  digikey_fallback: { status: DigiKeyFallbackStatus; message: string | null };
  missing_count: number;
  error_count: number;
  leave_missing_empty: boolean;
};

export type CategoryParameterValue = { parameter_template_id: number; value: string };

export type CategoryParameterError = { parameter_template_id: number; name: string; error: string };

/** A recorded row of a receipt or part check: which source filled the template, and with what. */
export type RecordedCategoryParameter = {
  parameter_template_id: number;
  name: string;
  source: Exclude<CategoryParameterSource, 'missing'>;
  value: string | null;
  digikey_parameter_name?: string;
  same_quantity_as?: string;
};

export type CategoryParameterInputs = {
  texts: Readonly<Record<number, string>>;
  leaveMissingEmpty: boolean;
};

export const UNTOUCHED_CATEGORY_PARAMETER_INPUTS: CategoryParameterInputs = { texts: {}, leaveMissingEmpty: false };

export function templateIdOf(row: CategoryParameterRow): number {
  return row.template.parameter_template_id;
}

/**
 * The rows the card asks about: every template the supplier did not fill and whose quantity no other template holds,
 * in the server's (name) order.
 */
export function rowsToAsk(plan: CategoryParameterPlan): CategoryParameterRow[] {
  return plan.rows.filter((row) => row.source !== 'supplier' && row.source !== 'same_quantity');
}

/** The rows whose quantity another template of the part holds; one template per quantity, so these stay empty. */
export function rowsHeldBySameQuantity(plan: CategoryParameterPlan): CategoryParameterRow[] {
  return plan.rows.filter((row) => row.source === 'same_quantity');
}

/** "Package: same quantity as Package / Case, which holds it". */
export function sameQuantityLine(row: Pick<CategoryParameterRow, 'template' | 'same_quantity_as'>): string {
  return `${row.template.name}: same quantity as ${row.same_quantity_as ?? 'another template'}, which holds it`;
}

export function rowsFilledBySupplier(plan: CategoryParameterPlan): CategoryParameterRow[] {
  return plan.rows.filter((row) => row.source === 'supplier');
}

export function rowIsTouched(row: CategoryParameterRow, inputs: CategoryParameterInputs): boolean {
  return inputs.texts[templateIdOf(row)] !== undefined;
}

export function textShown(row: CategoryParameterRow, inputs: CategoryParameterInputs): string {
  const typed = inputs.texts[templateIdOf(row)];
  if (typed !== undefined) return typed;
  return row.typed_value ?? row.proposed_value ?? '';
}

/** True while the row's input still holds the server's proposal untouched, so the proposal is what gets written. */
export function proposalIsKept(row: CategoryParameterRow, inputs: CategoryParameterInputs): boolean {
  return row.proposed_value !== null && !rowIsTouched(row, inputs) && row.typed_value === null;
}

/** "from DigiKey" or "category default" while the input still holds that proposal; null otherwise. */
export function proposalBadgeText(row: CategoryParameterRow, inputs: CategoryParameterInputs): string | null {
  if (!proposalIsKept(row, inputs)) return null;
  return row.proposed_source === 'digikey_fallback' ? 'from DigiKey' : 'category default';
}

export function blankRows(plan: CategoryParameterPlan, inputs: CategoryParameterInputs): CategoryParameterRow[] {
  return rowsToAsk(plan).filter((row) => textShown(row, inputs).trim() === '');
}

/** The server's per-row refusal, shown only while the input still holds the text it was about. */
export function rowErrorShown(row: CategoryParameterRow, inputs: CategoryParameterInputs): string | null {
  if (!row.error) return null;
  const typed = inputs.texts[templateIdOf(row)];
  return typed === undefined || typed === row.typed_value ? row.error : null;
}

/** Why Receive or Apply cannot go yet because of the category parameters, else null. */
export function categoryParametersBlockerText(
  plan: CategoryParameterPlan | null | undefined,
  inputs: CategoryParameterInputs,
): string | null {
  if (!plan || inputs.leaveMissingEmpty) return null;
  const blank = blankRows(plan, inputs);
  if (blank.length === 0) return null;
  const names = blank.map((row) => row.template.name).join(', ');
  return `Fill in ${names}, or tick "leave the rest empty".`;
}

/** What the request sends: the typed or cleared rows of this plan only, and the "leave the rest empty" tick. */
export function categoryParameterRequestFields(
  plan: CategoryParameterPlan | null | undefined,
  inputs: CategoryParameterInputs,
): { category_parameter_values: CategoryParameterValue[]; leave_missing_parameters_empty: boolean } {
  const values = (plan ? rowsToAsk(plan) : [])
    .filter((row) => rowIsTouched(row, inputs) || row.typed_value !== null)
    .map((row) => ({ parameter_template_id: templateIdOf(row), value: textShown(row, inputs) }));
  return { category_parameter_values: values, leave_missing_parameters_empty: inputs.leaveMissingEmpty };
}

/** A part check's selections for the proposals still kept, so the server writes them. */
export function keptProposalTemplateIds(
  plan: CategoryParameterPlan | null | undefined,
  inputs: CategoryParameterInputs,
): number[] {
  return (plan ? rowsToAsk(plan) : []).filter((row) => proposalIsKept(row, inputs)).map(templateIdOf);
}

/** The one-line note under the rows about DigiKey's fallback, or null when DigiKey was not needed. */
export function digikeyFallbackLine(plan: CategoryParameterPlan): string | null {
  return plan.digikey_fallback.status === 'not_needed' ? null : plan.digikey_fallback.message;
}

/** The kind of input a template takes: its choices, a checkbox, a value in its units, or free text. */
export type CategoryParameterInputKind = 'choices' | 'checkbox' | 'units' | 'text';

export function inputKindOf(template: ParameterTemplate): CategoryParameterInputKind {
  if (template.checkbox) return 'checkbox';
  if (template.choices.length > 0) return 'choices';
  if (template.units.trim() !== '') return 'units';
  return 'text';
}

const EXAMPLE_VALUE_BY_UNIT: Record<string, string> = {
  ohm: '4.7k',
  Ohm: '4.7k',
  'Ω': '4.7k',
  F: '100n',
  H: '10u',
  W: '0.25',
  V: '50',
  A: '1.5',
  Hz: '16M',
  degC: '85',
  '°C': '85',
  '%': '5',
  mm: '1.6',
};

/**
 * The placeholder of a value input in a template's units: an example that fits those units ("for example 0.25" for
 * W, "for example 4.7k" for ohm), or a neutral "number" for units without a known example (a prefixed unit such as
 * kohm, where "4.7k" would mean 4.7 megaohm).
 */
export function unitsPlaceholderOf(units: string): string {
  const example = EXAMPLE_VALUE_BY_UNIT[units.trim()];
  return example ? `for example ${example}` : 'number';
}

/** "Yes" / "No" / '' for a checkbox row's select; the server takes True/False, yes/no and the like. */
export const CHECKBOX_CHOICES: readonly { value: string; label: string }[] = [
  { value: 'True', label: 'Yes' },
  { value: 'False', label: 'No' },
];

const RECORDED_SOURCE_WORDING: Record<RecordedCategoryParameter['source'], string> = {
  supplier: 'from the supplier',
  category_default: 'category default',
  digikey_fallback: 'from DigiKey',
  user: 'typed',
  left_empty: 'left empty',
  same_quantity: 'same quantity as another template',
};

/** "Mounting Type: Surface Mount (from DigiKey)", or "Operating Temperature left empty". */
export function recordedCategoryParameterLine(row: RecordedCategoryParameter): string {
  if (row.source === 'same_quantity') return `${row.name}: same quantity as ${row.same_quantity_as ?? 'another template'}`;
  if (row.source === 'left_empty' || row.value === null) return `${row.name} left empty`;
  return `${row.name}: ${row.value} (${RECORDED_SOURCE_WORDING[row.source]})`;
}

/**
 * The recorded rows a received or checked card lists: every template not filled by the supplier, except one left empty
 * that the card already names among the empty category parameters deleted again (leftOutEmptyTemplateIds).
 */
export function recordedRowsToList(
  recorded: readonly RecordedCategoryParameter[] | null | undefined,
  leftOutEmptyTemplateIds: readonly number[] = [],
): RecordedCategoryParameter[] {
  return (recorded ?? []).filter(
    (row) =>
      row.source !== 'supplier' &&
      !(row.source === 'left_empty' && leftOutEmptyTemplateIds.includes(row.parameter_template_id)),
  );
}
