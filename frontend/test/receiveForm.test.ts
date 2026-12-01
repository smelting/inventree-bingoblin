import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { ReceivePlan } from '../src/receiveEndpoint.ts';
import {
  type PickerListings,
  chosenCategoryIsTheEarlierChoice,
  listingById,
  parseReceiveQuantity,
  quantityTextShown,
  receiveBlockers,
  receiveDecision,
  starterCategorySuggestionAwaitingConfirmation,
} from '../src/receiveForm.ts';
import { type ReceiveForm, UNTOUCHED_RECEIVE_FORM } from '../src/receiveQueue.ts';
import {
  PASSIVES_CATEGORY,
  RESISTORS_CATEGORY,
  ROOM_LOCATION,
  SHELF_LOCATION,
  categoryParameterPlan,
  receivePlan,
} from './identifyTestSupport.ts';

const LISTINGS: PickerListings = {
  locationsById: listingById([SHELF_LOCATION, ROOM_LOCATION], (location) => location.location_id),
  categoriesById: listingById([RESISTORS_CATEGORY, PASSIVES_CATEGORY], (category) => category.category_id),
};

const NOT_LOADED: PickerListings = { locationsById: null, categoriesById: null };

function blockerCodes(plan: ReceivePlan, form: ReceiveForm, pageLocationId: number | null, listings = LISTINGS) {
  return receiveBlockers({ plan, form, pageLocationId, listings }).map((blocker) => blocker.code);
}

function rememberedResistorsPlan(): ReceivePlan {
  return receivePlan({
    category: {
      ...receivePlan().category,
      resolution: 'remembered',
      category: RESISTORS_CATEGORY,
      remembered_choice: {
        digikey_category_id: 52,
        digikey_category_name: 'Chip Resistor - Surface Mount',
        category: RESISTORS_CATEGORY,
        category_is_usable: true,
        chosen_by_username: 'testuser',
        chosen_at: '2026-11-01T10:00:00Z',
      },
    },
  });
}

describe('the receive quantity', () => {
  it('is a whole number above zero, written plainly', () => {
    assert.equal(parseReceiveQuantity('100'), 100);
    assert.equal(parseReceiveQuantity(' 7 '), 7);
    for (const refused of ['', '0', '-1', '1.5', '1.0', '1e3', '+5', '12a', '00', '99999999999999999999']) {
      assert.equal(parseReceiveQuantity(refused), null, refused);
    }
  });

  it('is prefilled from the label until the user edits it', () => {
    assert.equal(quantityTextShown(UNTOUCHED_RECEIVE_FORM, receivePlan()), '100');
    assert.equal(quantityTextShown({ ...UNTOUCHED_RECEIVE_FORM, quantityText: '' }, receivePlan()), '');
    assert.equal(quantityTextShown(UNTOUCHED_RECEIVE_FORM, receivePlan({ quantity_from_label: null })), '');
  });

  it('blocks when the label has none or the edit is not a whole number', () => {
    assert.deepEqual(blockerCodes(receivePlan({ quantity_from_label: null }), { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: 7 }, 11), [
      'quantity_invalid',
    ]);
    assert.deepEqual(blockerCodes(receivePlan(), { quantityText: '2.5', locationOverrideId: null, pickedCategoryId: 7 }, 11), [
      'quantity_invalid',
    ]);
  });
});

describe('the receive location', () => {
  const formWithCategory: ReceiveForm = { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: 7 };

  it('blocks while neither the page nor the card has one', () => {
    assert.deepEqual(blockerCodes(receivePlan(), formWithCategory, null), ['location_missing']);
  });

  it('is the card override, else the page location', () => {
    const fromPage = receiveDecision({ plan: receivePlan(), form: formWithCategory, pageLocationId: 11, listings: LISTINGS }, { barcode: 'X' }, {}, false);
    assert.equal(fromPage.body?.stock_location_id, 11);
    const fromOverride = receiveDecision(
      { plan: receivePlan(), form: { ...formWithCategory, locationOverrideId: 12 }, pageLocationId: 11, listings: NOT_LOADED },
      { barcode: 'X' },
      {},
      false,
    );
    assert.equal(fromOverride.body?.stock_location_id, 12);
  });

  it('is never structural', () => {
    assert.deepEqual(blockerCodes(receivePlan(), { ...formWithCategory, locationOverrideId: 10 }, 11), ['location_structural']);
  });
});

describe('the new part category', () => {
  it('must be picked when nothing was remembered', () => {
    assert.deepEqual(blockerCodes(receivePlan(), UNTOUCHED_RECEIVE_FORM, 11), ['category_missing']);
  });

  it('is preselected from the remembered choice and labelled as the earlier choice until changed', () => {
    const plan = rememberedResistorsPlan();
    assert.deepEqual(blockerCodes(plan, UNTOUCHED_RECEIVE_FORM, 11), []);
    assert.equal(chosenCategoryIsTheEarlierChoice(UNTOUCHED_RECEIVE_FORM, plan), true);
    const changed: ReceiveForm = { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: 8 };
    assert.equal(chosenCategoryIsTheEarlierChoice(changed, plan), false);
    const decision = receiveDecision({ plan, form: changed, pageLocationId: 11, listings: NOT_LOADED }, { barcode: 'X' }, {}, false);
    assert.equal(decision.body?.part_category_id, 8);
  });

  it('is never structural, picked or preselected', () => {
    assert.deepEqual(blockerCodes(receivePlan(), { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: 3 }, 11), ['category_structural']);
    const structuralRemembered = receivePlan({
      category: { ...receivePlan().category, resolution: 'remembered', category: PASSIVES_CATEGORY },
    });
    assert.deepEqual(blockerCodes(structuralRemembered, UNTOUCHED_RECEIVE_FORM, 11), ['category_missing']);
  });

  it('is only suggested by starter categories until the user confirms the suggestion as their pick', () => {
    const plan = receivePlan({
      category: {
        ...receivePlan().category,
        starter_suggestion: { category: RESISTORS_CATEGORY, starter_leaf_path: 'Resistors/SMD' },
      },
    });
    assert.equal(starterCategorySuggestionAwaitingConfirmation(UNTOUCHED_RECEIVE_FORM, plan), RESISTORS_CATEGORY);
    assert.deepEqual(blockerCodes(plan, UNTOUCHED_RECEIVE_FORM, 11), ['category_suggestion_unconfirmed']);
    const unconfirmed = receiveDecision({ plan, form: UNTOUCHED_RECEIVE_FORM, pageLocationId: 11, listings: LISTINGS }, { barcode: 'X' }, {}, false);
    assert.equal(unconfirmed.body, null);
    const confirmed: ReceiveForm = { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: RESISTORS_CATEGORY.category_id };
    assert.equal(starterCategorySuggestionAwaitingConfirmation(confirmed, plan), null);
    const decision = receiveDecision({ plan, form: confirmed, pageLocationId: 11, listings: LISTINGS }, { barcode: 'X' }, {}, false);
    assert.equal(decision.body?.part_category_id, RESISTORS_CATEGORY.category_id);
  });

  it('is never suggested structural, nor over a remembered choice', () => {
    const structuralSuggestion = receivePlan({
      category: {
        ...receivePlan().category,
        starter_suggestion: { category: PASSIVES_CATEGORY, starter_leaf_path: 'Passives' },
      },
    });
    assert.equal(starterCategorySuggestionAwaitingConfirmation(UNTOUCHED_RECEIVE_FORM, structuralSuggestion), null);
    assert.deepEqual(blockerCodes(structuralSuggestion, UNTOUCHED_RECEIVE_FORM, 11), ['category_missing']);
    const remembered = rememberedResistorsPlan();
    const rememberedWithSuggestion = receivePlan({
      category: {
        ...remembered.category,
        starter_suggestion: { category: PASSIVES_CATEGORY, starter_leaf_path: 'Passives' },
      },
    });
    assert.equal(starterCategorySuggestionAwaitingConfirmation(UNTOUCHED_RECEIVE_FORM, rememberedWithSuggestion), null);
  });

  it('is neither needed nor sent when adding stock', () => {
    const plan = receivePlan({
      kind: 'add_stock',
      proposed_part: null,
      category: { needed: false, resolution: 'not_needed', category: null, remembered_choice: null, digikey_category: null },
    });
    const decision = receiveDecision({ plan, form: UNTOUCHED_RECEIVE_FORM, pageLocationId: 11, listings: LISTINGS }, { barcode: 'X' }, {}, false);
    assert.ok(decision.body);
    assert.equal('part_category_id' in decision.body!, false);
  });
});

describe('the category parameters of a new part', () => {
  function planWithCategoryParameters(): ReceivePlan {
    return { ...rememberedResistorsPlan(), category_parameters: categoryParameterPlan() };
  }

  it('block Receive while a template is blank, until it is filled or "leave the rest empty" is ticked', () => {
    const plan = planWithCategoryParameters();
    assert.deepEqual(blockerCodes(plan, UNTOUCHED_RECEIVE_FORM, 11), ['category_parameters_missing']);
    assert.deepEqual(blockerCodes(plan, { ...UNTOUCHED_RECEIVE_FORM, categoryParameterTexts: { 103: '0.125' } }, 11), []);
    assert.deepEqual(blockerCodes(plan, { ...UNTOUCHED_RECEIVE_FORM, leaveMissingParametersEmpty: true }, 11), []);
  });

  it('wait while the plan still holds another category\'s templates than the one picked', () => {
    const plan = planWithCategoryParameters();
    const otherCategory = { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: 8, leaveMissingParametersEmpty: true };
    const listings = {
      ...LISTINGS,
      categoriesById: listingById(
        [RESISTORS_CATEGORY, { category_id: 8, pathstring: 'Passives/Capacitors', structural: false }],
        (category) => category.category_id,
      ),
    };
    assert.deepEqual(blockerCodes(plan, otherCategory, 11, listings), ['category_parameters_loading']);
  });

  it('send the typed values and the tick with Receive', () => {
    const decision = receiveDecision(
      {
        plan: planWithCategoryParameters(),
        form: { ...UNTOUCHED_RECEIVE_FORM, categoryParameterTexts: { 103: '0.125' }, leaveMissingParametersEmpty: true },
        pageLocationId: 11,
        listings: LISTINGS,
      },
      { barcode: 'X' },
      {},
      false,
    );
    assert.deepEqual((decision.body as any).category_parameter_values, [{ parameter_template_id: 103, value: '0.125' }]);
    assert.equal((decision.body as any).leave_missing_parameters_empty, true);
  });
});

describe('the receive request body', () => {
  it('is the identify request with every settled answer, plus location, category, quantity and the duplicate flag', () => {
    const decision = receiveDecision(
      { plan: rememberedResistorsPlan(), form: { ...UNTOUCHED_RECEIVE_FORM, quantityText: ' 25 ' }, pageLocationId: 11, listings: LISTINGS },
      { supplier: 'DigiKey', supplier_sku: 'RMCF0805FT33R0CT-ND' },
      { typed_manufacturer_part_number: ' RMCF0805FT33R0 ', manufacturer_choice: { company_id: 4 }, digikey_variant_product_number: 'A-ND' },
      true,
    );
    assert.deepEqual(decision, {
      blockers: [],
      body: {
        supplier: 'DigiKey',
        supplier_sku: 'RMCF0805FT33R0CT-ND',
        typed_manufacturer_part_number: 'RMCF0805FT33R0',
        manufacturer_choice: { company_id: 4 },
        digikey_variant_product_number: 'A-ND',
        stock_location_id: 11,
        quantity: 25,
        receive_duplicate_anyway: true,
        expected_receive_plan_kind: 'new_part',
        part_category_id: 7,
      },
    });
  });

  it('is not built while anything blocks, and lists every blocker', () => {
    const decision = receiveDecision(
      { plan: receivePlan({ variant_choice_needed: true, quantity_from_label: null }), form: UNTOUCHED_RECEIVE_FORM, pageLocationId: null, listings: LISTINGS },
      { barcode: 'X' },
      {},
      false,
    );
    assert.equal(decision.body, null);
    assert.deepEqual(
      decision.blockers.map((blocker) => blocker.code),
      ['variant_choice_needed', 'location_missing', 'category_missing', 'quantity_invalid'],
    );
  });
});

describe('a plan the server blocked', () => {
  it('blocks Receive and builds no body', () => {
    const plan = receivePlan({ blocked_reason: 'DigiKey supplier part "X" belongs to another part.' });
    const decision = receiveDecision(
      { plan, form: { ...UNTOUCHED_RECEIVE_FORM, pickedCategoryId: 7 }, pageLocationId: 11, listings: LISTINGS },
      { barcode: 'X' },
      {},
      false,
    );
    assert.equal(decision.body, null);
    assert.deepEqual(decision.blockers.map((blocker) => blocker.code), ['blocked']);
  });

  it('sends the plan kind the card showed', () => {
    const plan = receivePlan({ kind: 'add_stock' });
    const decision = receiveDecision({ plan, form: UNTOUCHED_RECEIVE_FORM, pageLocationId: 11, listings: LISTINGS }, { barcode: 'X' }, {}, false);
    assert.equal(decision.body?.expected_receive_plan_kind, 'add_stock');
  });
});
