/**
 * The pure transitions of a scan card's receive: the form the user fills (quantity, location override, category), the
 * receive request, and what its answer does to the card.
 *
 * Receives run one at a time, oldest queued first, like lookups. A receive answer is applied by attempt id and receive
 * request number, so it only lands on the card it was sent for and an answer to a superseded request is dropped. A
 * card queues a receive only from 'editing' with a settled lookup whose response has a receive plan, so it can never
 * be sent twice; once queued, the card's lookup is locked (scanQueue.receiveLocksLookup) and its form is frozen, and
 * the request body is the snapshot taken at the click. A receive that was written ('received') is final.
 *
 * Any other answer carries the identify response as of that request: it becomes the card's state (when no newer
 * lookup is running), the answers the server rejected are dropped, and the answer stays shown only until the card is
 * looked up again (lastResponseForLookupRequestNumber). An answer whose identify is null keeps the card's own
 * identification, also inside the kept answer.
 *
 * Idempotency: each submission carries a receive id. A request that failed without an answer (network or HTTP error)
 * may have been written anyway, so the next click with the same "receive again anyway" flag is a retry of that
 * submission and reuses its id; the server then answers with what the first attempt wrote. Once any answer arrived the
 * submission is settled, so the next click (for example a deliberate "receive again anyway") is a new submission with
 * a new id.
 */
import { answersWithPartCategory, answersWithoutRejectedChoices } from './identifyAnswers.ts';
import type { PreviousReceipt, ReceiveRequestBody, ReceiveResponse } from './receiveEndpoint.ts';
import { type ScanAttempt, attemptsWithLookupRequeued } from './scanQueue.ts';

export type ScanReceiveStatus = 'editing' | 'queued' | 'receiving' | 'received';

/**
 * null means the user has not touched it: quantity from the label, the page's location, the plan's category.
 * categoryParameterTexts holds only the category parameter inputs the user typed or cleared (categoryParameterForm.ts).
 */
export type ReceiveForm = {
  quantityText: string | null;
  locationOverrideId: number | null;
  pickedCategoryId: number | null;
  categoryParameterTexts: Record<number, string>;
  leaveMissingParametersEmpty: boolean;
};

/** The submission whose request is queued, running, or failed without an answer; null once one was answered. */
export type UnansweredSubmission = { receiveId: string; receiveDuplicateAnyway: boolean };

export type ScanReceive = {
  status: ScanReceiveStatus;
  unansweredSubmission: UnansweredSubmission | null;
  requestNumber: number;
  form: ReceiveForm;
  bodyToSend: ReceiveRequestBody | null;
  lastResponse: ReceiveResponse | null;
  lastResponseForLookupRequestNumber: number | null;
  requestErrorMessage: string | null;
};

export const UNTOUCHED_RECEIVE_FORM: ReceiveForm = {
  quantityText: null,
  locationOverrideId: null,
  pickedCategoryId: null,
  categoryParameterTexts: {},
  leaveMissingParametersEmpty: false,
};

export const NOTHING_RECEIVED_YET: ScanReceive = {
  status: 'editing',
  unansweredSubmission: null,
  requestNumber: 0,
  form: UNTOUCHED_RECEIVE_FORM,
  bodyToSend: null,
  lastResponse: null,
  lastResponseForLookupRequestNumber: null,
  requestErrorMessage: null,
};

export function receiveOfAttempt(attempt: ScanAttempt): ScanReceive {
  return attempt.receive ?? NOTHING_RECEIVED_YET;
}

/** The last receive answer, while the card still shows the identification it came with; null once looked up again. */
export function currentReceiveResponse(attempt: ScanAttempt): ReceiveResponse | null {
  const receive = receiveOfAttempt(attempt);
  if (!receive.lastResponse) return null;
  if (receive.lastResponse.outcome === 'received') return receive.lastResponse;
  return attempt.lookup?.requestNumber === receive.lastResponseForLookupRequestNumber ? receive.lastResponse : null;
}

/** The earlier receipts the user must confirm past: the plan's, or those a duplicate_receipt answer just reported. */
export function previousReceiptsToConfirm(attempt: ScanAttempt): PreviousReceipt[] {
  const planReceipts = attempt.lookup?.response?.receive_plan?.previous_receipts ?? [];
  if (planReceipts.length) return planReceipts;
  const response = currentReceiveResponse(attempt);
  return response?.outcome === 'duplicate_receipt' ? (response.previous_receipts ?? []) : [];
}

export function attemptCanQueueReceive(attempt: ScanAttempt): boolean {
  return (
    receiveOfAttempt(attempt).status === 'editing' &&
    attempt.lookup?.status === 'settled' &&
    !!attempt.lookup.response?.receive_plan
  );
}

function withReceiveUpdated(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  update: (attempt: ScanAttempt, receive: ScanReceive) => ScanAttempt | null,
): ScanAttempt[] {
  return attempts.map((attempt) => {
    if (attempt.attemptId !== attemptId) return attempt;
    return update(attempt, receiveOfAttempt(attempt)) ?? attempt;
  });
}

/** Ignored once the receive is queued: the body already sent is what the server writes. */
export function attemptsWithReceiveFormChanged(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  formChange: Partial<ReceiveForm>,
): ScanAttempt[] {
  return withReceiveUpdated(attempts, attemptId, (attempt, receive) =>
    receive.status === 'editing' ? { ...attempt, receive: { ...receive, form: { ...receive.form, ...formChange } } } : null,
  );
}

/**
 * A category picked on the card: the form keeps it and the bag is identified again with it (part_category_id), so
 * the card asks for that category's parameter templates. A pick the lookup was already made with only changes the form.
 */
export function attemptsWithCategoryPicked(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  pickedCategoryId: number | null,
): ScanAttempt[] {
  const changed = attemptsWithReceiveFormChanged(attempts, attemptId, { pickedCategoryId });
  const attempt = changed.find((each) => each.attemptId === attemptId);
  const lookup = attempt?.lookup;
  if (!attempt || !lookup || lookup.status !== 'settled' || receiveOfAttempt(attempt).status !== 'editing') return changed;
  if ((lookup.settledAnswers.part_category_id ?? null) === pickedCategoryId) return changed;
  return attemptsWithLookupRequeued(changed, attemptId, answersWithPartCategory(lookup.settledAnswers, pickedCategoryId));
}

/** The unanswered submission's id when this click retries it, else freshReceiveId. */
export function receiveIdForSubmission(
  receive: ScanReceive,
  receiveDuplicateAnyway: boolean,
  freshReceiveId: string,
): string {
  const unanswered = receive.unansweredSubmission;
  return unanswered && unanswered.receiveDuplicateAnyway === receiveDuplicateAnyway ? unanswered.receiveId : freshReceiveId;
}

/** freshReceiveId is used only when this click starts a new submission (see receiveIdForSubmission). */
export function attemptsWithReceiveQueued(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  body: ReceiveRequestBody,
  freshReceiveId: string,
): ScanAttempt[] {
  return withReceiveUpdated(attempts, attemptId, (attempt, receive) => {
    if (!attemptCanQueueReceive(attempt)) return null;
    const receiveDuplicateAnyway = body.receive_duplicate_anyway;
    const receiveId = receiveIdForSubmission(receive, receiveDuplicateAnyway, freshReceiveId);
    return {
      ...attempt,
      receive: {
        ...receive,
        status: 'queued',
        unansweredSubmission: { receiveId, receiveDuplicateAnyway },
        requestNumber: receive.requestNumber + 1,
        bodyToSend: { ...body, receive_id: receiveId },
        requestErrorMessage: null,
      },
    };
  });
}

export function oldestAttemptAwaitingReceive(attemptsNewestFirst: readonly ScanAttempt[]): ScanAttempt | undefined {
  for (let index = attemptsNewestFirst.length - 1; index >= 0; index--) {
    if (attemptsNewestFirst[index].receive?.status === 'queued') return attemptsNewestFirst[index];
  }
  return undefined;
}

export function attemptsWithReceiveStarted(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
): ScanAttempt[] {
  return withReceiveUpdated(attempts, attemptId, (attempt, receive) =>
    receive.status === 'queued' && receive.requestNumber === requestNumber
      ? { ...attempt, receive: { ...receive, status: 'receiving' } }
      : null,
  );
}

function isRequestInFlight(receive: ScanReceive, requestNumber: number): boolean {
  return (receive.status === 'queued' || receive.status === 'receiving') && receive.requestNumber === requestNumber;
}

export function attemptsWithReceiveAnswered(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
  response: ReceiveResponse,
): ScanAttempt[] {
  return withReceiveUpdated(attempts, attemptId, (attempt, receive) => {
    if (!isRequestInFlight(receive, requestNumber)) return null;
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
    const responseWithIdentification = response.identify ? response : { ...response, identify: lookup?.response ?? null };
    return {
      ...attempt,
      lookup: updatedLookup,
      receive: {
        ...receive,
        status: response.outcome === 'received' ? 'received' : 'editing',
        unansweredSubmission: null,
        lastResponse: responseWithIdentification,
        lastResponseForLookupRequestNumber: updatedLookup?.requestNumber ?? null,
        requestErrorMessage: null,
      },
    };
  });
}

/** Nothing is known to be written (an HTTP or network failure); the card stays as it was and Receive can be retried. */
export function attemptsWithReceiveRequestFailed(
  attempts: readonly ScanAttempt[],
  attemptId: number,
  requestNumber: number,
  requestErrorMessage: string,
): ScanAttempt[] {
  return withReceiveUpdated(attempts, attemptId, (attempt, receive) =>
    isRequestInFlight(receive, requestNumber)
      ? { ...attempt, receive: { ...receive, status: 'editing', requestErrorMessage } }
      : null,
  );
}

/**
 * A new card entered by hand in place of a scan that could not go on: its receive form starts with the quantity read
 * from that scan's label, still editable. A missing or unusable quantity leaves the form untouched.
 */
export function attemptWithQuantityCarriedOver(attempt: ScanAttempt, labelQuantity: number | null): ScanAttempt {
  if (labelQuantity === null || !Number.isSafeInteger(labelQuantity) || labelQuantity <= 0) return attempt;
  const receive = receiveOfAttempt(attempt);
  return { ...attempt, receive: { ...receive, form: { ...receive.form, quantityText: String(labelQuantity) } } };
}
