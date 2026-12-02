import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { answersWithoutRejectedChoices, parameterTemplateChoicesWithPick } from '../src/identifyAnswers.ts';
import {
  NOT_MAPPED_PICKER_VALUE,
  SKIP_ALWAYS_PICKER_VALUE,
  leftOutEmptyParametersLine,
  notFilledSummary,
  parameterCanBeMapped,
  parameterPickerOptions,
  parameterPickerValue,
  parameterTemplatePickFromPickerValue,
  parameterValueAsInvenTreeShowsIt,
  planParameterGroups,
  plannedParameterResolutionNote,
  provisionalParametersLine,
  receivedParametersLine,
} from '../src/partParameterPresentation.ts';
import type { ParameterTemplate, ReceivePlanParameter } from '../src/receiveEndpoint.ts';
import { receivePlan, receiveResponse } from './identifyTestSupport.ts';

const RESISTANCE_TEMPLATE: ParameterTemplate = {
  parameter_template_id: 4,
  name: 'Resistance',
  units: 'ohm',
  description: '',
  checkbox: false,
  choices: [],
  model_type: 'part',
};

const PACKAGE_TEMPLATE: ParameterTemplate = { ...RESISTANCE_TEMPLATE, parameter_template_id: 6, name: 'Package', units: '' };

function plannedParameter(overrides: Partial<ReceivePlanParameter> = {}): ReceivePlanParameter {
  return {
    digikey_parameter_id: 2085,
    digikey_name: 'Resistance',
    digikey_value: '33 Ohms',
    resolution: 'name_match',
    template: RESISTANCE_TEMPLATE,
    remembered_choice: null,
    value: '33',
    will_fill: true,
    skip_reason: null,
    ...overrides,
  };
}

const UNMATCHED_CASE = plannedParameter({
  digikey_parameter_id: 16,
  digikey_name: 'Package / Case',
  digikey_value: '0805 (2012 Metric)',
  resolution: 'unmatched',
  template: null,
  value: null,
  will_fill: false,
  skip_reason: 'No InvenTree parameter template is named "Package / Case".',
});

describe('planParameterGroups', () => {
  it('puts the parameters that fill first and keeps DigiKey order within each group', () => {
    const tolerance = plannedParameter({ digikey_parameter_id: 3, digikey_name: 'Tolerance', will_fill: false });
    const groups = planParameterGroups(receivePlan({ parameters: [tolerance, plannedParameter(), UNMATCHED_CASE] }));
    assert.deepEqual(groups.filled, [plannedParameter()]);
    assert.deepEqual(groups.notFilled, [tolerance, UNMATCHED_CASE]);
  });

  it('shows nothing for a bag that adds stock', () => {
    assert.deepEqual(planParameterGroups(receivePlan({ kind: 'add_stock', parameters: [plannedParameter()] })), {
      filled: [],
      notFilled: [],
    });
  });

  it('counts the parameters not filled', () => {
    assert.equal(notFilledSummary(1), '1 DigiKey parameter not filled');
    assert.equal(notFilledSummary(9), '9 DigiKey parameters not filled');
  });
});

describe('parameterValueAsInvenTreeShowsIt', () => {
  it('shows the stored text followed by the template units, as InvenTree displays it', () => {
    assert.equal(parameterValueAsInvenTreeShowsIt(plannedParameter()), '33 ohm');
    const capacitanceTemplate = { ...RESISTANCE_TEMPLATE, name: 'Capacitance', units: 'F' };
    assert.equal(
      parameterValueAsInvenTreeShowsIt(plannedParameter({ template: capacitanceTemplate, value: '1500p' })),
      '1500p F',
    );
  });

  it('shows text of a template without units as it is stored', () => {
    assert.equal(
      parameterValueAsInvenTreeShowsIt(plannedParameter({ template: PACKAGE_TEMPLATE, value: '0805 (2012 Metric)' })),
      '0805 (2012 Metric)',
    );
  });
});

describe('the template picker', () => {
  it('is offered for every parameter with an id that was not matched by name', () => {
    assert.equal(parameterCanBeMapped(plannedParameter()), false);
    assert.equal(parameterCanBeMapped(UNMATCHED_CASE), true);
    assert.equal(parameterCanBeMapped({ ...UNMATCHED_CASE, digikey_parameter_id: null }), false);
    assert.equal(parameterCanBeMapped({ ...UNMATCHED_CASE, resolution: 'remembered_skip' }), true);
  });

  it('shows the resolution the plan settled on', () => {
    assert.equal(parameterPickerValue(UNMATCHED_CASE), NOT_MAPPED_PICKER_VALUE);
    assert.equal(parameterPickerValue({ ...UNMATCHED_CASE, resolution: 'chosen_skip' }), SKIP_ALWAYS_PICKER_VALUE);
    assert.equal(parameterPickerValue({ ...UNMATCHED_CASE, resolution: 'remembered_skip' }), SKIP_ALWAYS_PICKER_VALUE);
    assert.equal(parameterPickerValue({ ...UNMATCHED_CASE, resolution: 'chosen', template: PACKAGE_TEMPLATE }), '6');
    assert.equal(parameterPickerValue({ ...UNMATCHED_CASE, resolution: 'remembered', template: PACKAGE_TEMPLATE }), '6');
    assert.equal(parameterPickerValue({ ...UNMATCHED_CASE, resolution: 'starter_alias', template: PACKAGE_TEMPLATE }), '6');
  });

  it('offers not mapped, skip always, then every template with its units', () => {
    assert.deepEqual(parameterPickerOptions(UNMATCHED_CASE, [PACKAGE_TEMPLATE, RESISTANCE_TEMPLATE]), [
      { value: NOT_MAPPED_PICKER_VALUE, label: 'Not mapped' },
      { value: SKIP_ALWAYS_PICKER_VALUE, label: 'Skip always' },
      { value: '6', label: 'Map to Package' },
      { value: '4', label: 'Map to Resistance (ohm)' },
    ]);
  });

  it('keeps the planned template offered while the listing has not loaded', () => {
    const chosen = { ...UNMATCHED_CASE, resolution: 'chosen' as const, template: PACKAGE_TEMPLATE };
    assert.deepEqual(
      parameterPickerOptions(chosen, null).map((option) => option.value),
      [NOT_MAPPED_PICKER_VALUE, SKIP_ALWAYS_PICKER_VALUE, '6'],
    );
  });

  it('turns a picker value into a pick', () => {
    assert.equal(parameterTemplatePickFromPickerValue('6'), 6);
    assert.equal(parameterTemplatePickFromPickerValue(SKIP_ALWAYS_PICKER_VALUE), null);
    assert.equal(parameterTemplatePickFromPickerValue(NOT_MAPPED_PICKER_VALUE), undefined);
    assert.equal(parameterTemplatePickFromPickerValue(null), undefined);
  });

  it('notes where a resolution came from', () => {
    assert.equal(plannedParameterResolutionNote(plannedParameter()), 'same name');
    assert.equal(plannedParameterResolutionNote({ ...UNMATCHED_CASE, resolution: 'chosen' }), 'your pick, remembered when received');
    assert.equal(plannedParameterResolutionNote({ ...UNMATCHED_CASE, resolution: 'starter_alias' }), 'matched by starter alias');
    assert.equal(
      plannedParameterResolutionNote({
        ...UNMATCHED_CASE,
        resolution: 'remembered',
        remembered_choice: {
          digikey_parameter_id: 16,
          digikey_parameter_name: 'Package / Case',
          skip: false,
          template: PACKAGE_TEMPLATE,
          template_is_usable: true,
          chosen_by_username: 'alice',
          chosen_at: '2026-11-01T10:00:00+00:00',
        },
      }),
      'mapped earlier by alice',
    );
    assert.equal(plannedParameterResolutionNote(UNMATCHED_CASE), null);
  });
});

describe('parameterTemplateChoicesWithPick', () => {
  it('adds a pick, replaces it in place, and drops it', () => {
    const one = parameterTemplateChoicesWithPick(undefined, 16, 6);
    assert.deepEqual(one, [{ digikey_parameter_id: 16, parameter_template_id: 6 }]);
    const two = parameterTemplateChoicesWithPick(one, 1291, null);
    assert.deepEqual(two, [
      { digikey_parameter_id: 16, parameter_template_id: 6 },
      { digikey_parameter_id: 1291, parameter_template_id: null },
    ]);
    assert.deepEqual(parameterTemplateChoicesWithPick(two, 16, null), [
      { digikey_parameter_id: 16, parameter_template_id: null },
      { digikey_parameter_id: 1291, parameter_template_id: null },
    ]);
    assert.deepEqual(parameterTemplateChoicesWithPick(two, 16, undefined), [
      { digikey_parameter_id: 1291, parameter_template_id: null },
    ]);
  });

  it('drops only the picks the server rejected, and keeps the other answers', () => {
    const answers = {
      digikey_variant_product_number: 'RMCF0805FT33R0CT-ND',
      parameter_template_choices: [
        { digikey_parameter_id: 16, parameter_template_id: 6 },
        { digikey_parameter_id: 2085, parameter_template_id: 4 },
      ],
    };
    const rejected = [{ choice: 'parameter_template_choices' as const, sent_value: '2085', message: 'matched by name' }];
    assert.deepEqual(answersWithoutRejectedChoices(answers, rejected), {
      digikey_variant_product_number: 'RMCF0805FT33R0CT-ND',
      parameter_template_choices: [{ digikey_parameter_id: 16, parameter_template_id: 6 }],
    });
    const everyPickRejected = [{ ...rejected[0], sent_value: '16' }, rejected[0]];
    assert.deepEqual(answersWithoutRejectedChoices(answers, everyPickRejected), {
      digikey_variant_product_number: 'RMCF0805FT33R0CT-ND',
    });
  });
});

describe('receivedParametersLine', () => {
  const filledRow = {
    digikey_parameter_id: 2085,
    digikey_name: 'Resistance',
    template: { parameter_template_id: 4, name: 'Resistance' },
    value: '33',
  };
  const skippedRow = {
    digikey_parameter_id: 3,
    digikey_name: 'Tolerance',
    digikey_value: '±1%',
    template: null,
    reason: 'No InvenTree parameter template is named "Tolerance".',
  };

  it('counts what was filled and what was not', () => {
    assert.equal(
      receivedParametersLine(receiveResponse('received', { parameters_filled: [filledRow], parameters_skipped: [] })),
      '1 part parameter filled from DigiKey.',
    );
    assert.equal(
      receivedParametersLine(
        receiveResponse('received', { parameters_filled: [filledRow, filledRow], parameters_skipped: [skippedRow] }),
      ),
      '2 part parameters filled from DigiKey, 1 not filled.',
    );
  });

  it('says nothing when the receive wrote no parameters', () => {
    assert.equal(receivedParametersLine(receiveResponse('received', { parameters_filled: [], parameters_skipped: [] })), null);
    assert.equal(receivedParametersLine(receiveResponse('received', {})), null);
  });
});

describe('leftOutEmptyParametersLine', () => {
  it('names the empty category parameters that were left out', () => {
    assert.equal(
      leftOutEmptyParametersLine(
        receiveResponse('received', {
          parameters_left_out_empty: [
            { parameter_template_id: 7, name: 'ESR' },
            { parameter_template_id: 8, name: 'Ripple Current' },
          ],
        }),
      ),
      'Left out empty category parameters DigiKey has no value for: ESR, Ripple Current.',
    );
    assert.equal(
      leftOutEmptyParametersLine(
        receiveResponse('received', { parameters_left_out_empty: [{ parameter_template_id: 7, name: 'ESR' }] }),
      ),
      'Left out empty category parameter DigiKey has no value for: ESR.',
    );
  });

  it('says nothing when none was left out or the server does not say', () => {
    assert.equal(leftOutEmptyParametersLine(receiveResponse('received', { parameters_left_out_empty: [] })), null);
    assert.equal(leftOutEmptyParametersLine(receiveResponse('received', {})), null);
  });
});

describe('one template per quantity', () => {
  it('a name match outside the category can be remapped, one inside cannot', () => {
    assert.equal(parameterCanBeMapped(plannedParameter({ in_category: true })), false);
    assert.equal(parameterCanBeMapped(plannedParameter({ in_category: false })), true);
  });

  it('notes a merged name and a category template of the same quantity', () => {
    assert.equal(plannedParameterResolutionNote(plannedParameter({ resolution: 'merged_name' })), 'merged into this template');
    assert.equal(
      plannedParameterResolutionNote(plannedParameter({ resolution: 'same_quantity' })),
      "same quantity, the category's template",
    );
    assert.equal(parameterPickerValue({ ...UNMATCHED_CASE, resolution: 'same_quantity', template: PACKAGE_TEMPLATE }), '6');
  });

  it('says the matches are provisional until a category is picked', () => {
    const parameters = [plannedParameter()];
    assert.match(provisionalParametersLine(receivePlan({ parameters, parameters_provisional: true }))!, /Provisional/);
    assert.equal(provisionalParametersLine(receivePlan({ parameters, parameters_provisional: false })), null);
    assert.equal(provisionalParametersLine(receivePlan({ parameters: [], parameters_provisional: true })), null);
    assert.equal(provisionalParametersLine(receivePlan({ kind: 'add_stock', parameters, parameters_provisional: true })), null);
  });
});
