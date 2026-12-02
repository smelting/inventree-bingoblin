/**
 * The pure transitions of a check mode card: the form the user fills (which stock item, the count; which parameter
 * rows and whether the photo), the check request, and what its answer does to the card. Mirrors receiveQueue.ts.
 *
 * The plan is the check_plan of the card's settled lookup, and only when it is for the card's own mode. Checks run one
 * at a time, oldest queued first; an answer is applied by attempt id and check request number. A card queues a check
 * only from 'editing' with a plan that names a part, is not blocked and lacks no permission, and only when the form
 * is complete (checkDecision says what is missing). Once queued the lookup is locked and the body is the snapshot
 * taken at the click. A written check ('counted' or 'checked') is final: the card is done.
 *
 * Defaults: the stock item is the plan's suggested one (the bag's own receipt), else none until picked. The count
 * starts empty: the label says what the bag held when it shipped, not what is left, so the user types it (or takes
 * the label quantity with one click). A parameter row is ticked as the server says (fill and reformat ticked,
 * different not) until the user changes it; the photo likewise (add ticked, replace not).
 *
 * Category parameters (categoryParameterForm.ts): every template of the part's category the part has no value for is
 * filled by a ticked fill row, a kept proposal, a typed value, or left empty once the user ticks "leave the rest empty";
 * Apply waits while one is blank. The server's plan counts every fill row as ticked, so the card re-derives which
 * templates a fill row covers from the current ticks (categoryParametersAsTicked).
 *
 * Idempotency as for Receive: a request that failed without an answer may have been written anyway, so the next click
 * reuses its check id and the server answers with what was written; once any answer arrived the next click is a new
 * submission with a new id.
 */
import {
  type CategoryParameterInputs,
  type CategoryParameterPlan,
  type CategoryParameterRow,
  categoryParameterRequestFields,
  categoryParametersBlockerText,
  keptProposalTemplateIds,
} from './categoryParameterForm.ts';
import { answersWithoutRejectedChoices, identifyRequestBody } from './identifyAnswers.ts';
import type {
  CheckPlan,
  CheckRequestBody,
  CheckResponse,
  ParameterCheck,
  ParameterSelection,
  PartCheckPlan,
  PartCheckRequestBody,
  PartPhotoCheck,
  StockCheckCandidate,
  StockCheckPlan,
} from './checkEndpoint.ts';
import { type ScanAttempt, attemptsWithLookupRequeued } from './scanQueue.ts';

export type ScanCheckStatus = 'editing' | 'queued' | 'checking' | 'done';

/**
 * stockItemId null: the plan's suggestion. parameterTicks, photoTicked and categoryParameterTexts hold only what the
 * user changed.
 */
export type CheckForm = {
  stockItemId: number | null;
  countText: string;
  parameterTicks: Record<number, boolean>;
  photoTicked: boolean | null;
  categoryParameterTexts: Record<number, string>;
  leaveMissingParametersEmpty: boolean;
};

export type ScanCheck = {
  status: ScanCheckStatus;
  unansweredCheckId: string | null;
  requestNumber: number;
  form: CheckForm;
  bodyToSend: CheckRequestBody | null;
  lastResponse: CheckResponse | null;
  lastResponseForLookupRequestNumber: number | null;
  requestErrorMessage: string | null;
};

export const UNTOUCHED_CHECK_FORM: CheckForm = {
  stockItemId: null,
  countText: '',
  parameterTicks: {},
  photoTicked: null,
  categoryParameterTexts: {},
  leaveMissingParametersEmpty: false,
};

export const NOTHING_CHECKED_YET: ScanCheck = {
  status: 'editing',
  unansweredCheckId: null,
  requestNumber: 0,
  form: UNTOUCHED_CHECK_FORM,
  bodyToSend: null,
  lastResponse: null,
  lastResponseForLookupRequestNumber: null,
  requestErrorMessage: null,
};

export const WRITTEN_CHECK_OUTCOMES: ReadonlySet<string> = new Set(['counted', 'checked']);

const WRITABLE_PARAMETER_STATUSES: ReadonlySet<string> = new Set(['fill', 'reformat', 'different']);

export function checkOfAttempt(attempt: ScanAttempt): ScanCheck {
  return attempt.check ?? NOTHING_CHECKED_YET;
}

export function checkPlanOfAttempt(attempt: ScanAttempt): CheckPlan | null {
  if (attempt.mode === 'receive') return null;
  const plan = attempt.lookup?.response?.check_plan ?? null;
  return plan && plan.mode === attempt.mode ? plan : null;
}

/** The last check answer, while the card still shows the identification it came with; a written one always. */
export function currentCheckResponse(attempt: ScanAttempt): CheckResponse | null {
  const check = checkOfAttempt(attempt);
  if (!check.lastResponse) return null;
  if (WRITTEN_CHECK_OUTCOMES.has(check.lastResponse.outcome)) return check.lastResponse;
  return attempt.lookup?.requestNumber === check.lastResponseForLookupRequestNumber ? check.lastResponse : null;
}

export function chosenStockCheckCandidate(plan: StockCheckPlan, form: CheckForm): StockCheckCandidate | null {
  const stockItemId = form.stockItemId ?? plan.suggested_stock_item_id;
  return plan.candidates.find((candidate) => candidate.stock_item.stock_item_id === stockItemId) ?? null;
}

/** Null unless the label states a whole number of pieces above 0. */
export function offeredLabelQuantity(plan: StockCheckPlan): number | null {
  const quantity = plan.label_quantity;
  return quantity !== null && Number.isSafeInteger(quantity) && quantity > 0 ? quantity : null;
}

/** Whole numbers of 0 or more, typed as digits only; anything else is null. */
export function countFromText(countText: string): number | null {
  const trimmed = countText.trim();
  if (!/^[0-9]+$/.test(trimmed)) return null;
  const count = Number(trimmed);
  return Number.isSafeInteger(count) ? count : null;
}

export function parameterRowIsWritable(row: ParameterCheck): boolean {
  return row.template !== null && row.value !== null && WRITABLE_PARAMETER_STATUSES.has(row.status);
}

export function parameterRowIsTicked(row: ParameterCheck, form: CheckForm): boolean {
  if (!parameterRowIsWritable(row)) return false;
  return form.parameterTicks[row.template!.parameter_template_id] ?? row.ticked_by_default;
}

export function photoIsTicked(photo: PartPhotoCheck, form: CheckForm): boolean {
  if (photo.status === 'unavailable') return false;
  return form.photoTicked ?? photo.ticked_by_default;
}

export function tickedParameterSelections(rows: readonly ParameterCheck[], form: CheckForm): ParameterSelection[] {
  return rows
    .filter((row) => parameterRowIsTicked(row, form))
    .map((row) => ({
      parameter_template_id: row.template!.parameter_template_id,
      expected_current_value: row.current_value ?? null,
    }));
}

export function checkCategoryParameterInputsOf(form: CheckForm): CategoryParameterInputs {
  return { texts: form.categoryParameterTexts, leaveMissingEmpty: form.leaveMissingParametersEmpty };
}

function rowFilledByFillRow(row: CategoryParameterRow, fillRow: ParameterCheck): CategoryParameterRow {
  return { ...row, source: 'supplier', value: fillRow.value, proposed_value: null, proposed_source: null, error: null };
}

function rowNoLongerFilledByFillRow(row: CategoryParameterRow): CategoryParameterRow {
  return { ...row, source: 'missing', value: null };
}

/**
 * The part check's category parameters as the current ticks leave them: a template whose fill row is ticked is the
 * supplier's, one whose fill row the user unticked must be filled another way. Null when the part has no category.
 */
export function categoryParametersAsTicked(partPlan: PartCheckPlan, form: CheckForm): CategoryParameterPlan | null {
  const categoryParameters = partPlan.category_parameters ?? null;
  if (!categoryParameters) return null;
  const fillRowByTemplateId = new Map(
    partPlan.parameters
      .filter((row) => row.status === 'fill' && parameterRowIsWritable(row))
      .map((row) => [row.template!.parameter_template_id, row] as const),
  );
  const rows = categoryParameters.rows.map((row) => {
    const fillRow = fillRowByTemplateId.get(row.template.parameter_template_id);
    if (!fillRow) return row;
    if (parameterRowIsTicked(fillRow, form)) return row.source === 'supplier' ? row : rowFilledByFillRow(row, fillRow);
    return row.source === 'supplier' ? rowNoLongerFilledByFillRow(row) : row;
  });
  return { ...categoryParameters, rows };
}

/** body is what Apply sends (without check_id); when null, reason says what is missing (null while nothing to say). */
export type CheckDecision = { body: CheckRequestBody | null; reason: string | null };

function refused(reason: string | null): CheckDecision {
  return { body: null, reason };
}

export function checkDecision(attempt: ScanAttempt): CheckDecision {
  const plan = checkPlanOfAttempt(attempt);
  const lookup = attempt.lookup;
  if (!plan || !lookup || lookup.status !== 'settled') return refused(null);
  if (plan.blocked_reason) return refused(plan.blocked_reason);
  if (!plan.part) return refused('The identified part is unknown.');
  if (plan.missing_permissions.length) {
    return refused(`You need the InvenTree permission ${plan.missing_permissions.join(', ')} for this check.`);
  }
  const form = checkOfAttempt(attempt).form;
  const common = { ...identifyRequestBody(attempt.requestBody, lookup.settledAnswers), expected_part_id: plan.part.part_id };
  if (plan.mode === 'stock_check') {
    const stockPlan = plan.stock_check;
    if (!stockPlan) return refused(null);
    if (stockPlan.blocked_reason) return refused(stockPlan.blocked_reason);
    const candidate = chosenStockCheckCandidate(stockPlan, form);
    if (!candidate) return refused('Pick the stock item you counted.');
    const count = countFromText(form.countText);
    if (count === null) return refused('Type the counted quantity: a whole number, 0 or more.');
    if (count === 0 && candidate.delete_on_deplete) {
      return refused(
        'InvenTree deletes this stock item when it reaches 0, so a count of 0 is not taken here. Remove it in InvenTree.',
      );
    }
    return { body: { ...common, stock_item_id: candidate.stock_item.stock_item_id, counted_quantity: count }, reason: null };
  }
  const partPlan = plan.part_check;
  if (!partPlan) return refused(null);
  const partFields = partCheckFields(partPlan, form);
  return partFields.fields ? { body: { ...common, ...partFields.fields }, reason: null } : refused(partFields.reason);
}

export type PartCheckFields = Pick<
  PartCheckRequestBody,
  'parameter_selections' | 'photo_action' | 'category_parameter_values' | 'leave_missing_parameters_empty'
>;

/**
 * What a part check's Apply writes, from the plan and the ticks: the ticked rows and kept proposals, the photo action
 * and the category template values; null with the reason while a category template is blank or nothing is ticked.
 * Shared by the scan card and the part page panel, so both send the same decisions.
 */
export function partCheckFields(
  partPlan: PartCheckPlan,
  form: CheckForm,
): { fields: PartCheckFields | null; reason: string | null } {
  const categoryParameters = categoryParametersAsTicked(partPlan, form);
  const categoryInputs = checkCategoryParameterInputsOf(form);
  const parameterSelections = [
    ...tickedParameterSelections(partPlan.parameters, form),
    ...keptProposalTemplateIds(categoryParameters, categoryInputs).map((parameterTemplateId) => ({
      parameter_template_id: parameterTemplateId,
      expected_current_value: null,
    })),
  ];
  const categoryFields = categoryParameterRequestFields(categoryParameters, categoryInputs);
  const typedCategoryValues = categoryFields.category_parameter_values.filter((each) => each.value.trim() !== '');
  const photoAction = photoIsTicked(partPlan.photo, form) ? (partPlan.photo.status as 'add' | 'replace') : null;
  const categoryBlocker = categoryParametersBlockerText(categoryParameters, categoryInputs);
  if (categoryBlocker) return { fields: null, reason: categoryBlocker };
  if (parameterSelections.length === 0 && photoAction === null && typedCategoryValues.length === 0) {
    return { fields: null, reason: 'Nothing is ticked, so nothing would change.' };
  }
  return { fields: { parameter_selections: parameterSelections, photo_action: photoAction, ...categoryFields }, reason: null };
}

function withCheckUpdated(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  update: (attempt: ScanAttempt, check: ScanCheck) => ScanAttempt | null,
): ScanAttempt[] {
  return attempts.map((attempt) => {
    if (attempt.attemptId !== attemptId) return attempt;
    return update(attempt, checkOfAttempt(attempt)) ?? attempt;
  });
}

export function attemptsWithCheckFormChanged(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  formChange: Partial<CheckForm>,
): ScanAttempt[] {
  return withCheckUpdated(attempts, attemptId, (attempt, check) =>
    check.status === 'editing' ? { ...attempt, check: { ...check, form: { ...check.form, ...formChange } } } : null,
  );
}

export function attemptsWithParameterTicked(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  parameterTemplateId: number,
  ticked: boolean,
): ScanAttempt[] {
  return withCheckUpdated(attempts, attemptId, (attempt, check) =>
    check.status === 'editing'
      ? {
          ...attempt,
          check: {
            ...check,
            form: { ...check.form, parameterTicks: { ...check.form.parameterTicks, [parameterTemplateId]: ticked } },
          },
        }
      : null,
  );
}

/** freshCheckId is used only when this click starts a new submission. Ignored unless checkDecision has a body. */
export function attemptsWithCheckQueued(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  freshCheckId: string,
): ScanAttempt[] {
  return withCheckUpdated(attempts, attemptId, (attempt, check) => {
    if (check.status !== 'editing') return null;
    const decision = checkDecision(attempt);
    if (!decision.body) return null;
    const checkId = check.unansweredCheckId ?? freshCheckId;
    return {
      ...attempt,
      check: {
        ...check,
        status: 'queued',
        unansweredCheckId: checkId,
        requestNumber: check.requestNumber + 1,
        bodyToSend: { ...decision.body, check_id: checkId },
        requestErrorMessage: null,
      },
    };
  });
}

export function oldestAttemptAwaitingCheck(attemptsNewestFirst: readonly ScanAttempt[]): ScanAttempt | undefined {
  for (let index = attemptsNewestFirst.length - 1; index >= 0; index--) {
    if (attemptsNewestFirst[index].check?.status === 'queued') return attemptsNewestFirst[index];
  }
  return undefined;
}

export function attemptsWithCheckStarted(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
): ScanAttempt[] {
  return withCheckUpdated(attempts, attemptId, (attempt, check) =>
    check.status === 'queued' && check.requestNumber === requestNumber
      ? { ...attempt, check: { ...check, status: 'checking' } }
      : null,
  );
}

function isCheckRequestInFlight(check: ScanCheck, requestNumber: number): boolean {
  return (check.status === 'queued' || check.status === 'checking') && check.requestNumber === requestNumber;
}

/** A refusal's identify response becomes the card's (its plan as of that request); a written check is final. */
export function attemptsWithCheckAnswered(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
  response: CheckResponse,
): ScanAttempt[] {
  return withCheckUpdated(attempts, attemptId, (attempt, check) => {
    if (!isCheckRequestInFlight(check, requestNumber)) return null;
    const lookup = attempt.lookup;
    const updatedLookup =
      lookup && lookup.status === 'settled' && response.identify
        ? (() => {
            const settledAnswers = answersWithoutRejectedChoices(
              lookup.settledAnswers,
              response.identify.rejected_choices ?? [],
            );
            return { ...lookup, response: response.identify, settledAnswers, answersToSend: settledAnswers };
          })()
        : lookup;
    return {
      ...attempt,
      lookup: updatedLookup,
      check: {
        ...check,
        status: WRITTEN_CHECK_OUTCOMES.has(response.outcome) ? 'done' : 'editing',
        unansweredCheckId: null,
        lastResponse: response,
        lastResponseForLookupRequestNumber: updatedLookup?.requestNumber ?? null,
        requestErrorMessage: null,
      },
    };
  });
}

export function attemptsWithCheckRequestFailed(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
  requestErrorMessage: string,
): ScanAttempt[] {
  return withCheckUpdated(attempts, attemptId, (attempt, check) =>
    isCheckRequestInFlight(check, requestNumber)
      ? { ...attempt, check: { ...check, status: 'editing', requestErrorMessage } }
      : null,
  );
}

/** A check card whose part is not in InvenTree becomes a Receive card and is looked up again without check_mode. */
export function attemptsSwitchedToReceive(attempts: readonly ScanAttempt[], attemptId: number): ScanAttempt[] {
  const attempt = attempts.find((each) => each.attemptId === attemptId);
  if (!attempt || attempt.mode === 'receive' || checkOfAttempt(attempt).status !== 'editing') return [...attempts];
  const switched = attempts.map((each) => (each.attemptId === attemptId ? { ...each, mode: 'receive' as const, check: null } : each));
  return attemptsWithLookupRequeued(switched, attemptId);
}
