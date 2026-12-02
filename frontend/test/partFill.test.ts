import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { CheckPlan, ParameterCheck } from '../src/checkEndpoint.ts';
import { UNTOUCHED_CHECK_FORM } from '../src/checkQueue.ts';
import type { DigiKeyProduct } from '../src/identifyEndpoint.ts';
import {
  type PartFillPreviewRequest,
  type PartFillPreviewResponse,
  type PartFillSource,
  type PartFillSourcesResponse,
  checkPlanOfPreview,
  matchedProductLines,
  partFillApplyDecision,
  partFillApplyEndpoint,
  partFillPreviewEndpoint,
  partFillSourcesEndpoint,
  previewRequestBody,
  sourceKeyShown,
  sourceOptionLabel,
} from '../src/partFillPanel.ts';
import { identifyResponse } from './identifyTestSupport.ts';

const PART = { part_id: 77, name: 'R 33', full_name: 'R 33', ipn: null, description: '', active: true, web_url: null };

const TEMPLATE = {
  parameter_template_id: 4,
  name: 'Tolerance',
  units: '',
  description: '',
  checkbox: false,
  choices: [],
  model_type: 'part',
};

function source(key: string, overrides: Partial<PartFillSource> = {}): PartFillSource {
  return {
    key,
    kind: 'supplier_part',
    title: `DigiKey ${key}`,
    supplier: 'DigiKey',
    sku: 'DUMMY-ND',
    supplier_part: null,
    manufacturer_part: null,
    asks_digikey: true,
    ...overrides,
  };
}

function sources(overrides: Partial<PartFillSourcesResponse> = {}): PartFillSourcesResponse {
  return {
    part: PART,
    sources: [source('supplier_part:1'), source('supplier_part:2')],
    default_source_key: 'supplier_part:1',
    default_reason: 'The part\'s DigiKey supplier part is DUMMY-ND.',
    notices: [],
    missing_permissions: [],
    ...overrides,
  };
}

function row(overrides: Partial<ParameterCheck> = {}): ParameterCheck {
  return {
    digikey_parameter_id: 3,
    digikey_name: 'Tolerance',
    digikey_value: '±1%',
    resolution: 'name_match',
    template: TEMPLATE,
    remembered_choice: null,
    value: '±1%',
    will_fill: true,
    skip_reason: null,
    status: 'fill',
    current_value: null,
    ticked_by_default: true,
    ...overrides,
  };
}

function plan(parameters: ParameterCheck[] = [row()], overrides: Partial<CheckPlan> = {}): CheckPlan {
  return {
    mode: 'part_check',
    part: PART,
    identified_by: 'digikey_supplier_part',
    manufacturer_part: null,
    supplier_part: null,
    blocked_reason: null,
    offer_receive: false,
    missing_permissions: [],
    stock_check: null,
    part_check: {
      parameters,
      photo: { status: 'add', current_image_url: null, digikey_photo_url: 'x', ticked_by_default: false, reason: null },
    },
    ...overrides,
  };
}

const PRODUCT: DigiKeyProduct = {
  manufacturer_name: 'Dummy Maker',
  digikey_manufacturer_id: 1,
  manufacturer_part_number: 'DUMMY-1',
  product_description: null,
  detailed_description: null,
  datasheet_url: null,
  product_url: 'https://example.invalid/dummy',
  product_status: null,
  is_discontinued: false,
  is_end_of_life: false,
  date_last_buy_chance: null,
  digikey_product_numbers: [],
};

function preview(checkPlan: CheckPlan | null = plan(), outcome: PartFillPreviewResponse['outcome'] = 'previewed'): PartFillPreviewResponse {
  return {
    outcome,
    message: 'DigiKey part number DUMMY-ND is Dummy Maker DUMMY-1.',
    identify: identifyResponse('add_stock_to_existing_part', {
      check_plan: checkPlan,
      digikey: {
        verified: true,
        looked_up_by: 'digikey_part_number',
        looked_up_value: 'DUMMY-ND',
        explanation: '',
        label_sku_unknown_to_digikey: null,
        searched_manufacturer_part_number: null,
        searched_manufacturer_part_number_source: null,
        manual_mpn_entry_offered: false,
        product: PRODUCT,
        matched_digikey_product_number: 'DUMMY-ND',
        matched_package_type_name: null,
        candidates: [],
        exact_match_count: null,
        exact_match_manufacturer_names: [],
        candidate_list_may_be_incomplete: false,
      },
    }),
    source: source('supplier_part:1'),
  };
}

const REQUEST: PartFillPreviewRequest = { source_key: 'supplier_part:1', parameter_template_choices: [], mpn_data_source_key: null };

describe('part fill endpoints', () => {
  it('are under the part id', () => {
    assert.equal(partFillSourcesEndpoint(5), '/plugin/bingoblin/part-fill/5/');
    assert.equal(partFillPreviewEndpoint(5), '/plugin/bingoblin/part-fill/5/preview/');
    assert.equal(partFillApplyEndpoint(5), '/plugin/bingoblin/part-fill/5/apply/');
  });
});

describe('the source shown', () => {
  it('is the default until the user picks one of the part\'s sources', () => {
    assert.equal(sourceKeyShown(sources(), null), 'supplier_part:1');
    assert.equal(sourceKeyShown(sources(), 'supplier_part:2'), 'supplier_part:2');
    assert.equal(sourceKeyShown(sources(), 'supplier_part:99'), 'supplier_part:1');
  });

  it('is nothing without a default: the user picks, nothing is guessed', () => {
    assert.equal(sourceKeyShown(sources({ default_source_key: null }), null), null);
  });

  it('marks the default in the picker', () => {
    assert.equal(sourceOptionLabel(source('supplier_part:1'), 'supplier_part:1'), 'DigiKey supplier_part:1 (default)');
    assert.equal(sourceOptionLabel(source('supplier_part:2'), 'supplier_part:1'), 'DigiKey supplier_part:2');
  });
});

describe('the preview body', () => {
  it('names only the source and the picks, never a part number or part id', () => {
    assert.deepEqual(previewRequestBody(REQUEST), { parameter_template_choices: [], source_key: 'supplier_part:1' });
    assert.deepEqual(previewRequestBody({ ...REQUEST, source_key: null, mpn_data_source_key: 'Mouser|1' }), {
      parameter_template_choices: [],
      mpn_data_source_key: 'Mouser|1',
    });
  });
});

describe('the apply decision', () => {
  it('sends the ticked rows with the source', () => {
    const decision = partFillApplyDecision(preview(), REQUEST, REQUEST, UNTOUCHED_CHECK_FORM, []);
    assert.equal(decision.reason, null);
    assert.deepEqual(decision.body, {
      parameter_selections: [{ parameter_template_id: 4, expected_current_value: null }],
      photo_action: null,
      category_parameter_values: [],
      leave_missing_parameters_empty: false,
      parameter_template_choices: [],
      source_key: 'supplier_part:1',
    });
  });

  it('leaves a differing value unticked until the user ticks it', () => {
    const differing = preview(plan([row({ status: 'different', current_value: '±5%', ticked_by_default: false })]));
    assert.equal(partFillApplyDecision(differing, REQUEST, REQUEST, UNTOUCHED_CHECK_FORM, []).body, null);
    const ticked = { ...UNTOUCHED_CHECK_FORM, parameterTicks: { 4: true } };
    const decision = partFillApplyDecision(differing, REQUEST, REQUEST, ticked, []);
    assert.deepEqual((decision.body as any).parameter_selections, [{ parameter_template_id: 4, expected_current_value: '±5%' }]);
  });

  it('sends the photo when ticked', () => {
    const form = { ...UNTOUCHED_CHECK_FORM, photoTicked: true, parameterTicks: { 4: false } };
    assert.equal((partFillApplyDecision(preview(), REQUEST, REQUEST, form, []).body as any).photo_action, 'add');
  });

  it('waits for a new preview when the source or a pick changed', () => {
    const changed = { ...REQUEST, source_key: 'supplier_part:2' };
    const decision = partFillApplyDecision(preview(), REQUEST, changed, UNTOUCHED_CHECK_FORM, []);
    assert.equal(decision.body, null);
    assert.match(decision.reason ?? '', /Preview again/);
  });

  it('is refused without part.change', () => {
    const decision = partFillApplyDecision(preview(), REQUEST, REQUEST, UNTOUCHED_CHECK_FORM, ['part.change']);
    assert.equal(decision.body, null);
    assert.match(decision.reason ?? '', /part\.change/);
  });

  it('offers nothing for a refused preview', () => {
    const refused = { ...preview(null, 'other_part'), identify: null };
    assert.equal(checkPlanOfPreview(refused), null);
    assert.deepEqual(partFillApplyDecision(refused, REQUEST, REQUEST, UNTOUCHED_CHECK_FORM, []), { body: null, reason: null });
  });
});

describe('the matched product', () => {
  it('names the product and says why it is this part', () => {
    const lines = matchedProductLines(preview());
    assert.equal(lines.product, 'Dummy Maker DUMMY-1');
    assert.equal(lines.supplierNumber, 'DUMMY-ND');
    assert.equal(lines.productUrl, 'https://example.invalid/dummy');
    assert.deepEqual(lines.why, [
      'DigiKey part number DUMMY-ND is Dummy Maker DUMMY-1.',
      'The supplier part number names this part in InvenTree.',
    ]);
  });
});
