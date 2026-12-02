import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  UNTOUCHED_CATEGORY_PARAMETER_INPUTS,
  blankRows,
  categoryParameterRequestFields,
  categoryParametersBlockerText,
  digikeyFallbackLine,
  inputKindOf,
  keptProposalTemplateIds,
  proposalBadgeText,
  recordedCategoryParameterLine,
  recordedRowsToList,
  rowErrorShown,
  rowsHeldBySameQuantity,
  rowsToAsk,
  sameQuantityLine,
  textShown,
  unitsPlaceholderOf,
} from '../src/categoryParameterForm.ts';
import { categoryParameterPlan, categoryParameterRow, parameterTemplate } from './identifyTestSupport.ts';

const UNTOUCHED = UNTOUCHED_CATEGORY_PARAMETER_INPUTS;

function rowNamed(name: string, plan = categoryParameterPlan()) {
  return plan.rows.find((row) => row.template.name === name)!;
}

describe('which templates the card asks about', () => {
  it('every template the supplier did not fill, a DigiKey proposal prefilled', () => {
    const plan = categoryParameterPlan();
    assert.deepEqual(rowsToAsk(plan).map((row) => row.template.name), ['Package / Case', 'Power']);
    assert.equal(textShown(rowNamed('Package / Case'), UNTOUCHED), '0805');
    assert.equal(proposalBadgeText(rowNamed('Package / Case'), UNTOUCHED), 'from DigiKey');
    assert.equal(textShown(rowNamed('Power'), UNTOUCHED), '');
    assert.equal(proposalBadgeText(rowNamed('Power'), UNTOUCHED), null);
  });

  it('a category default is labelled as such, and the badge goes once the user edits the value', () => {
    const row = categoryParameterRow({ proposed_value: 'SMD', proposed_source: 'category_default', source: 'category_default' });
    assert.equal(proposalBadgeText(row, UNTOUCHED), 'category default');
    const typed = { ...UNTOUCHED, texts: { [row.template.parameter_template_id]: 'THT' } };
    assert.equal(proposalBadgeText(row, typed), null);
    assert.equal(textShown(row, typed), 'THT');
  });

  it('the input fits the template: checkbox, choices, units, else text', () => {
    assert.equal(inputKindOf(parameterTemplate({ checkbox: true, choices: ['x'] })), 'checkbox');
    assert.equal(inputKindOf(parameterTemplate({ choices: ['X7R', 'C0G'], units: 'F' })), 'choices');
    assert.equal(inputKindOf(parameterTemplate({ units: 'F' })), 'units');
    assert.equal(inputKindOf(parameterTemplate({ units: ' ' })), 'text');
  });

  it('gives a units input an example that fits its units, or a neutral placeholder', () => {
    assert.equal(unitsPlaceholderOf('ohm'), 'for example 4.7k');
    assert.equal(unitsPlaceholderOf('W'), 'for example 0.25');
    assert.equal(unitsPlaceholderOf(' V '), 'for example 50');
    assert.equal(unitsPlaceholderOf('kohm'), 'number');
    assert.equal(unitsPlaceholderOf('furlong'), 'number');
  });
});

describe('the blocker', () => {
  it('names every blank row until each is filled or "leave the rest empty" is ticked', () => {
    const plan = categoryParameterPlan();
    assert.equal(categoryParametersBlockerText(plan, UNTOUCHED), 'Fill in Power, or tick "leave the rest empty".');
    const cleared = { ...UNTOUCHED, texts: { 102: ' ' } };
    assert.equal(categoryParametersBlockerText(plan, cleared), 'Fill in Package / Case, Power, or tick "leave the rest empty".');
    assert.equal(categoryParametersBlockerText(plan, { ...UNTOUCHED, texts: { 103: '0.125' } }), null);
    assert.equal(categoryParametersBlockerText(plan, { ...UNTOUCHED, leaveMissingEmpty: true }), null);
    assert.equal(categoryParametersBlockerText(null, UNTOUCHED), null);
  });

  it('a plan with every template filled by the supplier blocks nothing', () => {
    const plan = categoryParameterPlan({ rows: [categoryParameterPlan().rows[0]] });
    assert.deepEqual(blankRows(plan, UNTOUCHED), []);
    assert.equal(categoryParametersBlockerText(plan, UNTOUCHED), null);
  });
});

describe('the request fields', () => {
  it('sends only the rows the user typed or cleared, and the tick', () => {
    const plan = categoryParameterPlan();
    assert.deepEqual(categoryParameterRequestFields(plan, UNTOUCHED), {
      category_parameter_values: [],
      leave_missing_parameters_empty: false,
    });
    assert.deepEqual(categoryParameterRequestFields(plan, { texts: { 102: '', 103: '125m', 101: '47' }, leaveMissingEmpty: true }), {
      category_parameter_values: [
        { parameter_template_id: 102, value: '' },
        { parameter_template_id: 103, value: '125m' },
      ],
      leave_missing_parameters_empty: true,
    });
  });

  it('a value the server refused is sent again while the card still shows it, with its error', () => {
    const plan = categoryParameterPlan();
    plan.rows[2] = { ...plan.rows[2], typed_value: 'lots', error: 'Could not convert lots to W' };
    assert.deepEqual(categoryParameterRequestFields(plan, UNTOUCHED).category_parameter_values, [
      { parameter_template_id: 103, value: 'lots' },
    ]);
    assert.equal(rowErrorShown(plan.rows[2], UNTOUCHED), 'Could not convert lots to W');
    assert.equal(rowErrorShown(plan.rows[2], { ...UNTOUCHED, texts: { 103: 'lots' } }), 'Could not convert lots to W');
    assert.equal(rowErrorShown(plan.rows[2], { ...UNTOUCHED, texts: { 103: '0.25' } }), null);
  });

  it('a part check names every proposal still kept, since only selected proposals are written', () => {
    const plan = categoryParameterPlan();
    assert.deepEqual(keptProposalTemplateIds(plan, UNTOUCHED), [102]);
    assert.deepEqual(keptProposalTemplateIds(plan, { ...UNTOUCHED, texts: { 102: '0603' } }), []);
  });
});

describe('the wording', () => {
  it('the DigiKey line is shown unless DigiKey was not needed', () => {
    assert.equal(digikeyFallbackLine(categoryParameterPlan()), 'DigiKey filled 1 of 2 parameters LCSC left empty.');
    assert.equal(
      digikeyFallbackLine(categoryParameterPlan({ digikey_fallback: { status: 'not_needed', message: null } })),
      null,
    );
  });

  it('a recorded row says where its value came from', () => {
    const recorded = { parameter_template_id: 1, name: 'Mounting Type' };
    assert.equal(
      recordedCategoryParameterLine({ ...recorded, source: 'digikey_fallback', value: 'Surface Mount' }),
      'Mounting Type: Surface Mount (from DigiKey)',
    );
    assert.equal(recordedCategoryParameterLine({ ...recorded, source: 'user', value: 'SMD' }), 'Mounting Type: SMD (typed)');
    assert.equal(recordedCategoryParameterLine({ ...recorded, source: 'left_empty', value: null }), 'Mounting Type left empty');
  });

  it('lists every recorded row but the supplier\'s, and a left-empty one only when the card does not already name it', () => {
    const recorded = [
      { parameter_template_id: 1, name: 'Capacitance', source: 'supplier' as const, value: '100nF' },
      { parameter_template_id: 2, name: 'Mounting Type', source: 'digikey_fallback' as const, value: 'Surface Mount' },
      { parameter_template_id: 3, name: 'ESR', source: 'left_empty' as const, value: null },
      { parameter_template_id: 4, name: 'Operating Temperature', source: 'left_empty' as const, value: null },
    ];
    assert.deepEqual(
      recordedRowsToList(recorded, [3]).map((row) => row.name),
      ['Mounting Type', 'Operating Temperature'],
    );
    assert.deepEqual(recordedRowsToList(undefined), []);
  });
});

describe('a template whose quantity another template holds', () => {
  it('is neither asked about nor written, and says which template holds it', () => {
    const held = categoryParameterRow({
      template: parameterTemplate({ parameter_template_id: 104, name: 'Package' }),
      source: 'same_quantity',
      same_quantity_as: 'Package / Case',
    });
    const plan = categoryParameterPlan();
    const withHeld = { ...plan, rows: [...plan.rows, held] };
    assert.deepEqual(rowsToAsk(withHeld).map((row) => row.template.name), ['Package / Case', 'Power']);
    assert.deepEqual(rowsHeldBySameQuantity(withHeld), [held]);
    assert.equal(sameQuantityLine(held), 'Package: same quantity as Package / Case, which holds it');
    assert.equal(
      recordedCategoryParameterLine({ name: 'Package', source: 'same_quantity', value: null, same_quantity_as: 'Package / Case' }),
      'Package: same quantity as Package / Case',
    );
  });
});
