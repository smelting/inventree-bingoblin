/**
 * The parameter lines of a new-part card. Before Receive: the DigiKey parameters that will fill an InvenTree parameter
 * (shown first), then the ones that will not, each with its reason and, when it has a DigiKey ParameterId and was not
 * matched by name, a template picker. The picker shows the plan's current resolution: the template it was chosen,
 * matched by merged name, starter alias, same quantity or remembered for, "skip always", or "not mapped". A template
 * outside the part's category says so, and while no category is known the matches are marked provisional. Picking "not mapped" drops this card's
 * pick, so the parameter falls back to its starter alias or remembered mapping when it has one. A filled value is shown as InvenTree will display it: the stored
 * text followed by the template's units ("1500p F"). After Receive: how many parameters were filled and skipped, and
 * which empty category parameters were left out. Pure, so the grouping, picker options and wording are unit tested.
 */
import type {
  ParameterTemplate,
  ReceivePlan,
  ReceivePlanParameter,
  ReceiveResponse,
} from './receiveEndpoint.ts';
import { DEFAULT_SUPPLIER_NAME } from './supplierWording.ts';

export const NOT_MAPPED_PICKER_VALUE = 'not-mapped';
export const SKIP_ALWAYS_PICKER_VALUE = 'skip-always';

export type PlanParameterGroups = { filled: ReceivePlanParameter[]; notFilled: ReceivePlanParameter[] };

export function planParameterGroups(plan: ReceivePlan): PlanParameterGroups {
  const parameters = plan.kind === 'new_part' ? (plan.parameters ?? []) : [];
  return {
    filled: parameters.filter((parameter) => parameter.will_fill),
    notFilled: parameters.filter((parameter) => !parameter.will_fill),
  };
}

export function notFilledSummary(notFilledCount: number, supplierName: string = DEFAULT_SUPPLIER_NAME): string {
  return `${notFilledCount} ${supplierName} parameter${notFilledCount === 1 ? '' : 's'} not filled`;
}

/**
 * A name match in the category (or, provisionally, anywhere) always wins, and a parameter without a ParameterId cannot
 * be remembered, so neither gets a picker; a name match outside the part's category can be mapped elsewhere.
 */
export function parameterCanBeMapped(parameter: ReceivePlanParameter): boolean {
  if (parameter.digikey_parameter_id === null) return false;
  return parameter.resolution !== 'name_match' || parameter.in_category === false;
}

export function parameterPickerValue(parameter: ReceivePlanParameter): string {
  if (parameter.resolution === 'chosen_skip' || parameter.resolution === 'remembered_skip') {
    return SKIP_ALWAYS_PICKER_VALUE;
  }
  const resolvedToTemplate =
    parameter.resolution === 'chosen' ||
    parameter.resolution === 'merged_name' ||
    parameter.resolution === 'starter_alias' ||
    parameter.resolution === 'same_quantity' ||
    parameter.resolution === 'remembered';
  if (resolvedToTemplate && parameter.template) {
    return String(parameter.template.parameter_template_id);
  }
  return NOT_MAPPED_PICKER_VALUE;
}

export type ParameterPickerOption = { value: string; label: string };

export function parameterTemplateLabel(template: Pick<ParameterTemplate, 'name' | 'units'>): string {
  return template.units ? `${template.name} (${template.units})` : template.name;
}

/** A template the plan names that the listing lacks (it loaded earlier, or is still loading) is offered first. */
export function parameterPickerOptions(
  parameter: ReceivePlanParameter,
  templates: readonly ParameterTemplate[] | null,
): ParameterPickerOption[] {
  const listed = templates ?? [];
  const planned = parameter.template;
  const offered =
    planned && !listed.some((template) => template.parameter_template_id === planned.parameter_template_id)
      ? [planned, ...listed]
      : listed;
  return [
    { value: NOT_MAPPED_PICKER_VALUE, label: 'Not mapped' },
    { value: SKIP_ALWAYS_PICKER_VALUE, label: 'Skip always' },
    ...offered.map((template) => ({
      value: String(template.parameter_template_id),
      label: `Map to ${parameterTemplateLabel(template)}`,
    })),
  ];
}

/** The pick a picker value means for parameterTemplateChoicesWithPick: a template id, null = skip, undefined = drop. */
export function parameterTemplatePickFromPickerValue(pickerValue: string | null): number | null | undefined {
  if (pickerValue === null || pickerValue === NOT_MAPPED_PICKER_VALUE) return undefined;
  if (pickerValue === SKIP_ALWAYS_PICKER_VALUE) return null;
  return Number(pickerValue);
}

/** The resolution note, with "outside the category" when the template is not one of the part category's. */
export function plannedParameterResolutionNote(parameter: ReceivePlanParameter): string | null {
  const note = resolutionNote(parameter);
  if (note === null || parameter.in_category !== false) return note;
  return `${note}, outside the category`;
}

/** The line above a card's parameters while no category is picked; null once one is. */
export function provisionalParametersLine(plan: ReceivePlan): string | null {
  return plan.kind === 'new_part' && plan.parameters_provisional && (plan.parameters ?? []).length > 0
    ? 'Provisional: matched again to the category\'s own templates once you pick a category.'
    : null;
}

function resolutionNote(parameter: ReceivePlanParameter): string | null {
  const remembered = parameter.remembered_choice;
  switch (parameter.resolution) {
    case 'name_match':
      return 'same name';
    case 'chosen':
    case 'chosen_skip':
      return 'your pick, remembered when received';
    case 'starter_alias':
      return 'matched by starter alias';
    case 'merged_name':
      return 'merged into this template';
    case 'same_quantity':
      return "same quantity, the category's template";
    case 'remembered':
    case 'remembered_skip':
      return `mapped earlier${remembered?.chosen_by_username ? ` by ${remembered.chosen_by_username}` : ''}`;
    default:
      return null;
  }
}

/** Null when the response carries no parameter rows (an add_stock receive, or an older server). */
export function receivedParametersLine(
  response: ReceiveResponse,
  supplierName: string = DEFAULT_SUPPLIER_NAME,
): string | null {
  const filled = response.parameters_filled ?? [];
  const skipped = response.parameters_skipped ?? [];
  if (filled.length === 0 && skipped.length === 0) return null;
  const filledText = `${filled.length} part parameter${filled.length === 1 ? '' : 's'} filled from ${supplierName}`;
  return skipped.length === 0 ? `${filledText}.` : `${filledText}, ${skipped.length} not filled.`;
}

/** What InvenTree's part page will show for a parameter that fills: the stored text, then the template's units. */
export function parameterValueAsInvenTreeShowsIt(parameter: ReceivePlanParameter): string {
  const storedText = parameter.value ?? '';
  const templateUnits = parameter.template?.units ?? '';
  return templateUnits ? `${storedText} ${templateUnits}` : storedText;
}

/** Null when no empty category parameter was left out (or the server is older and does not say). */
export function leftOutEmptyParametersLine(
  response: ReceiveResponse,
  supplierName: string = DEFAULT_SUPPLIER_NAME,
): string | null {
  const leftOut = response.parameters_left_out_empty ?? [];
  if (leftOut.length === 0) return null;
  const names = leftOut.map((parameter) => parameter.name).join(', ');
  return `Left out empty category parameter${leftOut.length === 1 ? '' : 's'} ${supplierName} has no value for: ${names}.`;
}
