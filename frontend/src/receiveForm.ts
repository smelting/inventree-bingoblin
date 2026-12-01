/**
 * What a card's Receive button would send, and every reason it cannot be pressed yet (decisions 2 to 4, 7 and 9).
 *
 * The quantity is the label's until the user edits it, and must be a whole number above zero. The location is the
 * card's override, else the page's. The category is needed only for a new part: the user's pick, else the plan's
 * preselected remembered category. A starter-categories suggestion is shown in the picker but never sent: it blocks
 * until the user confirms it (which makes it their pick, remembered when received) or picks another. A structural location or category is never sent. A variant that is still undecided
 * blocks until the user picks it (which re-identifies the scan). A plan the server blocked (blocked_reason) cannot be
 * received at all. The body is the identify request the card's response came from, plus the plan kind the card showed,
 * so the server re-runs exactly that identification and refuses when it no longer leads to the same kind of receive.
 * A new part's category parameter templates must each be filled or the user must tick "leave the rest empty"
 * (categoryParameterForm.ts); while the plan's templates are those of another category than the chosen one (the card
 * is being looked up again for the new pick), Receive waits.
 */
import {
  type CategoryParameterInputs,
  categoryParameterRequestFields,
  categoryParametersBlockerText,
} from './categoryParameterForm.ts';
import { DEFAULT_SUPPLIER_NAME } from './supplierWording.ts';
import { identifyRequestBody } from './identifyAnswers.ts';
import type { IdentifyAnswers } from './identifyEndpoint.ts';
import type { PartCategory, ReceivePlan, ReceiveRequestBody, StockLocation } from './receiveEndpoint.ts';
import type { ReceiveForm } from './receiveQueue.ts';
import type { ScanRequestBody } from './scanEndpoint.ts';

const WHOLE_NUMBER = /^[0-9]+$/;

/** A whole number above zero, written plainly (no sign, decimals or exponent); anything else is null. */
export function parseReceiveQuantity(quantityText: string): number | null {
  const trimmed = quantityText.trim();
  if (!WHOLE_NUMBER.test(trimmed)) return null;
  const quantity = Number(trimmed);
  return Number.isSafeInteger(quantity) && quantity > 0 ? quantity : null;
}

export function quantityTextShown(form: ReceiveForm, plan: ReceivePlan): string {
  if (form.quantityText !== null) return form.quantityText;
  return plan.quantity_from_label === null || plan.quantity_from_label === undefined ? '' : String(plan.quantity_from_label);
}

export function chosenLocationId(form: ReceiveForm, pageLocationId: number | null): number | null {
  return form.locationOverrideId ?? pageLocationId;
}

/** The remembered category preselects only while it is usable; the user's own pick always wins. */
export function chosenCategoryId(form: ReceiveForm, plan: ReceivePlan): number | null {
  if (form.pickedCategoryId !== null) return form.pickedCategoryId;
  const preselected = plan.category.category;
  return preselected && !preselected.structural ? preselected.category_id : null;
}

/** True while the category on the card is the plan's remembered one, so the picker labels it "your earlier choice". */
export function chosenCategoryIsTheEarlierChoice(form: ReceiveForm, plan: ReceivePlan): boolean {
  const remembered = plan.category.resolution === 'remembered' ? plan.category.category : null;
  return remembered !== null && chosenCategoryId(form, plan) === remembered.category_id;
}

/** The plan's starter-categories suggestion while it is what the picker shows and the user has not confirmed it. */
export function starterCategorySuggestionAwaitingConfirmation(form: ReceiveForm, plan: ReceivePlan): PartCategory | null {
  if (!planNeedsCategory(plan) || chosenCategoryId(form, plan) !== null) return null;
  const suggested = plan.category.starter_suggestion?.category ?? null;
  return suggested && !suggested.structural ? suggested : null;
}

export function planNeedsCategory(plan: ReceivePlan): boolean {
  return plan.kind === 'new_part';
}

export type ReceiveBlockerCode =
  | 'blocked'
  | 'variant_choice_needed'
  | 'location_missing'
  | 'location_structural'
  | 'category_missing'
  | 'category_suggestion_unconfirmed'
  | 'category_structural'
  | 'quantity_invalid'
  | 'category_parameters_loading'
  | 'category_parameters_missing';

export type ReceiveBlocker = { code: ReceiveBlockerCode; text: string };

/** The picker listings, by id; null while not loaded, in which case only the server can refuse a structural pick. */
export type PickerListings = {
  locationsById: ReadonlyMap<number, StockLocation> | null;
  categoriesById: ReadonlyMap<number, PartCategory> | null;
};

export function categoryParameterInputsOf(form: ReceiveForm): CategoryParameterInputs {
  return { texts: form.categoryParameterTexts, leaveMissingEmpty: form.leaveMissingParametersEmpty };
}

/** The plan's category parameters while they are those of the category the card will send; null otherwise. */
export function categoryParametersOfChosenCategory(form: ReceiveForm, plan: ReceivePlan) {
  const categoryParameters = plan.category_parameters ?? null;
  if (!categoryParameters || !planNeedsCategory(plan)) return null;
  return categoryParameters.category.category_id === chosenCategoryId(form, plan) ? categoryParameters : null;
}

export type ReceiveFormInputs = {
  plan: ReceivePlan;
  form: ReceiveForm;
  pageLocationId: number | null;
  listings: PickerListings;
  supplierName?: string;
};

export function receiveBlockers({
  plan,
  form,
  pageLocationId,
  listings,
  supplierName = DEFAULT_SUPPLIER_NAME,
}: ReceiveFormInputs): ReceiveBlocker[] {
  const blockers: ReceiveBlocker[] = [];
  if (plan.blocked_reason) {
    blockers.push({ code: 'blocked', text: 'This bag cannot be received until the problem above is resolved.' });
  }
  if (plan.variant_choice_needed) {
    blockers.push({ code: 'variant_choice_needed', text: `Pick which ${supplierName} variant this bag is.` });
  }
  const locationId = chosenLocationId(form, pageLocationId);
  if (locationId === null) {
    blockers.push({ code: 'location_missing', text: 'Choose a stock location at the top of the page or on this card.' });
  } else if (listings.locationsById?.get(locationId)?.structural) {
    blockers.push({ code: 'location_structural', text: 'The chosen stock location is structural; choose another.' });
  }
  if (planNeedsCategory(plan)) {
    const categoryId = chosenCategoryId(form, plan);
    if (categoryId === null && starterCategorySuggestionAwaitingConfirmation(form, plan)) {
      blockers.push({
        code: 'category_suggestion_unconfirmed',
        text: 'Confirm the category suggested by starter categories, or pick another.',
      });
    } else if (categoryId === null) {
      blockers.push({ code: 'category_missing', text: 'Pick an InvenTree category for the new part.' });
    } else if (listings.categoriesById?.get(categoryId)?.structural) {
      blockers.push({ code: 'category_structural', text: 'The chosen category is structural; pick another.' });
    } else if (plan.category_parameters && !categoryParametersOfChosenCategory(form, plan)) {
      blockers.push({
        code: 'category_parameters_loading',
        text: 'Loading the parameter templates of the chosen category.',
      });
    } else {
      const missingText = categoryParametersBlockerText(
        categoryParametersOfChosenCategory(form, plan),
        categoryParameterInputsOf(form),
      );
      if (missingText) blockers.push({ code: 'category_parameters_missing', text: missingText });
    }
  }
  if (parseReceiveQuantity(quantityTextShown(form, plan)) === null) {
    blockers.push({ code: 'quantity_invalid', text: 'Enter the quantity as a whole number above zero.' });
  }
  return blockers;
}

export type ReceiveDecision =
  | { blockers: ReceiveBlocker[]; body: null }
  | { blockers: []; body: ReceiveRequestBody };

/**
 * receiveDuplicateAnyway is true only when the user pressed "Receive again anyway"; part_category_id is sent only for
 * a new part, since the server ignores it when adding stock.
 */
export function receiveDecision(
  inputs: ReceiveFormInputs,
  scanRequestBody: ScanRequestBody,
  settledAnswers: IdentifyAnswers,
  receiveDuplicateAnyway: boolean,
): ReceiveDecision {
  const blockers = receiveBlockers(inputs);
  if (blockers.length) return { blockers, body: null };
  const { plan, form, pageLocationId } = inputs;
  const body: ReceiveRequestBody = {
    ...identifyRequestBody(scanRequestBody, settledAnswers),
    stock_location_id: chosenLocationId(form, pageLocationId)!,
    quantity: parseReceiveQuantity(quantityTextShown(form, plan))!,
    receive_duplicate_anyway: receiveDuplicateAnyway,
    expected_receive_plan_kind: plan.kind,
  };
  if (planNeedsCategory(plan)) {
    body.part_category_id = chosenCategoryId(form, plan)!;
    const categoryParameters = categoryParametersOfChosenCategory(form, plan);
    if (categoryParameters) {
      Object.assign(body, categoryParameterRequestFields(categoryParameters, categoryParameterInputsOf(form)));
    }
  }
  return { blockers: [], body };
}

export function listingById<Listing, Key>(
  listings: readonly Listing[] | null,
  keyOf: (listing: Listing) => Key,
): ReadonlyMap<Key, Listing> | null {
  return listings ? new Map(listings.map((listing) => [keyOf(listing), listing])) : null;
}
