import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type {
  CheckPlan,
  CheckResponse,
  ParameterCheck,
  PartCheckPlan,
  StockCheckCandidate,
  StockCheckPlan,
} from '../src/checkEndpoint.ts';
import {
  checkedSummaryText,
  currentValueShown,
  digikeyValueShown,
  partCheckRowGroups,
  stockCheckCandidateLabel,
} from '../src/checkPresentation.ts';
import {
  attemptsSwitchedToReceive,
  attemptsWithCheckAnswered,
  attemptsWithCheckFormChanged,
  attemptsWithCheckQueued,
  attemptsWithCheckRequestFailed,
  attemptsWithCheckStarted,
  attemptsWithParameterTicked,
  categoryParametersAsTicked,
  checkDecision,
  checkOfAttempt,
  checkPlanOfAttempt,
  countFromText,
  currentCheckResponse,
  oldestAttemptAwaitingCheck,
  parameterRowIsTicked,
  UNTOUCHED_CHECK_FORM,
} from '../src/checkQueue.ts';
import { identifyRequestBodyForMode } from '../src/identifyAnswers.ts';
import type { IdentifyResponse } from '../src/identifyEndpoint.ts';
import { scanAttemptSummary } from '../src/identifyOutcomePresentation.ts';
import type { ScanMode } from '../src/checkEndpoint.ts';
import {
  REMEMBERED_SCAN_MODE_STORAGE_KEY,
  readRememberedScanMode,
  writeRememberedScanMode,
} from '../src/scanModeMemory.ts';
import {
  type ScanAttempt,
  attemptsWithDecodeSucceeded,
  attemptsWithLookupAnswered,
  attemptsWithLookupStarted,
  newScanAttempt,
  receiveLocksLookup,
} from '../src/scanQueue.ts';
import { attemptStanding } from '../src/sessionSummary.ts';
import type { KeyValueStorage } from '../src/stockLocationMemory.ts';
import { categoryParameterPlan, categoryParameterRow, identifyResponse, parameterTemplate, stockItem } from './identifyTestSupport.ts';

const PART = {
  part_id: 77,
  name: 'R 33 ohm 0805',
  full_name: 'R 33 ohm 0805',
  ipn: null,
  description: '',
  active: true,
  web_url: '/web/part/77/',
};

function candidate(overrides: Partial<StockCheckCandidate> = {}): StockCheckCandidate {
  return { stock_item: stockItem(), received_from_this_bag: true, received_at: null, delete_on_deplete: false, ...overrides };
}

function stockCheckPlan(overrides: Partial<StockCheckPlan> = {}): StockCheckPlan {
  return {
    candidates: [candidate()],
    suggested_stock_item_id: 501,
    candidates_truncated: false,
    label_quantity: 100,
    blocked_reason: null,
    ...overrides,
  };
}

const OHM_TEMPLATE = {
  parameter_template_id: 4,
  name: 'Resistance',
  units: 'ohm',
  description: '',
  checkbox: false,
  choices: [],
  model_type: 'part',
};

function parameterRow(overrides: Partial<ParameterCheck> = {}): ParameterCheck {
  return {
    digikey_parameter_id: 2085,
    digikey_name: 'Resistance',
    digikey_value: '33 Ohms',
    resolution: 'name_match',
    template: OHM_TEMPLATE,
    remembered_choice: null,
    value: '33',
    will_fill: true,
    skip_reason: null,
    status: 'fill',
    current_value: null,
    ticked_by_default: true,
    ...overrides,
  };
}

function partCheckPlan(overrides: Partial<PartCheckPlan> = {}): PartCheckPlan {
  return {
    parameters: [parameterRow()],
    photo: { status: 'unavailable', current_image_url: null, digikey_photo_url: null, ticked_by_default: false, reason: 'off' },
    ...overrides,
  };
}

function checkPlan(mode: 'stock_check' | 'part_check', overrides: Partial<CheckPlan> = {}): CheckPlan {
  return {
    mode,
    part: PART,
    identified_by: 'digikey_supplier_part',
    manufacturer_part: null,
    supplier_part: null,
    blocked_reason: null,
    offer_receive: false,
    missing_permissions: [],
    stock_check: mode === 'stock_check' ? stockCheckPlan() : null,
    part_check: mode === 'part_check' ? partCheckPlan() : null,
    ...overrides,
  };
}

function identifyWithCheckPlan(plan: CheckPlan | null): IdentifyResponse {
  return identifyResponse('add_stock_to_existing_part', { check_plan: plan });
}

function lookedUpScan(mode: ScanMode, response: IdentifyResponse): ScanAttempt[] {
  let attempts = [newScanAttempt(1, 'scan', { barcode: 'scan' }, mode)];
  attempts = attemptsWithDecodeSucceeded(attempts, 1, identifyResponse('new_part').label);
  attempts = attemptsWithLookupStarted(attempts, 1, 1);
  return attemptsWithLookupAnswered(attempts, 1, 1, response);
}

function counted(overrides: Partial<CheckResponse> = {}): CheckResponse {
  return {
    outcome: 'counted',
    message: 'Counted',
    identify: null,
    count: {
      stock_item: stockItem({ quantity: 85 }),
      quantity_before: 100,
      quantity_after: 85,
      checked_at: null,
      checked_by_username: 'alice',
    },
    notices: [],
    ...overrides,
  };
}

function memoryStorage(initial: Record<string, string> = {}): KeyValueStorage & { values: Record<string, string> } {
  const values = { ...initial };
  return {
    values,
    getItem: (key) => (key in values ? values[key] : null),
    setItem: (key, value) => {
      values[key] = value;
    },
    removeItem: (key) => {
      delete values[key];
    },
  };
}

describe('the remembered scan mode', () => {
  it('defaults to Receive and keeps a chosen mode', () => {
    const storage = memoryStorage();
    assert.equal(readRememberedScanMode(storage), 'receive');
    writeRememberedScanMode(storage, 'part_check');
    assert.equal(storage.values[REMEMBERED_SCAN_MODE_STORAGE_KEY], 'part_check');
    assert.equal(readRememberedScanMode(storage), 'part_check');
  });

  it('reads anything unknown, missing storage or throwing storage as Receive', () => {
    assert.equal(readRememberedScanMode(memoryStorage({ [REMEMBERED_SCAN_MODE_STORAGE_KEY]: 'delete_all' })), 'receive');
    assert.equal(readRememberedScanMode(null), 'receive');
    const throwing: KeyValueStorage = {
      getItem: () => {
        throw new Error('SecurityError');
      },
      setItem: () => {
        throw new Error('SecurityError');
      },
      removeItem: () => undefined,
    };
    assert.equal(readRememberedScanMode(throwing), 'receive');
    assert.doesNotThrow(() => writeRememberedScanMode(throwing, 'stock_check'));
  });
});

describe('the identify request of a scan', () => {
  it('sends check_mode only for a check mode scan', () => {
    assert.deepEqual(identifyRequestBodyForMode({ barcode: 'X' }, {}, 'receive'), { barcode: 'X' });
    assert.deepEqual(identifyRequestBodyForMode({ barcode: 'X' }, {}, 'stock_check'), {
      barcode: 'X',
      check_mode: 'stock_check',
    });
  });

  it('keeps the mode the scan was taken in', () => {
    assert.equal(newScanAttempt(1, 'x', { barcode: 'x' }).mode, 'receive');
    assert.equal(newScanAttempt(1, 'x', { barcode: 'x' }, 'part_check').mode, 'part_check');
  });
});

describe('the check plan of a card', () => {
  it('is used only for the card\'s own check mode', () => {
    const response = identifyWithCheckPlan(checkPlan('stock_check'));
    assert.equal(checkPlanOfAttempt(lookedUpScan('stock_check', response)[0])?.mode, 'stock_check');
    assert.equal(checkPlanOfAttempt(lookedUpScan('part_check', response)[0]), null);
    assert.equal(checkPlanOfAttempt(lookedUpScan('receive', response)[0]), null);
  });
});

describe('a stock check', () => {
  it('needs a typed count; the label quantity is never taken on its own', () => {
    const attempts = lookedUpScan('stock_check', identifyWithCheckPlan(checkPlan('stock_check')));
    const decision = checkDecision(attempts[0]);
    assert.equal(decision.body, null);
    assert.match(decision.reason ?? '', /counted quantity/);
  });

  it('counts the suggested stock item with the typed count', () => {
    let attempts = lookedUpScan('stock_check', identifyWithCheckPlan(checkPlan('stock_check')));
    attempts = attemptsWithCheckFormChanged(attempts, 1, { countText: ' 85 ' });
    const body = checkDecision(attempts[0]).body as any;
    assert.equal(body.stock_item_id, 501);
    assert.equal(body.counted_quantity, 85);
    assert.equal(body.expected_part_id, 77);
    assert.equal(body.barcode, 'scan');
  });

  it('asks for a stock item when none is suggested', () => {
    const plan = checkPlan('stock_check', {
      stock_check: stockCheckPlan({
        suggested_stock_item_id: null,
        candidates: [candidate({ received_from_this_bag: false }), candidate({ stock_item: stockItem({ stock_item_id: 502 }) })],
      }),
    });
    let attempts = lookedUpScan('stock_check', identifyWithCheckPlan(plan));
    attempts = attemptsWithCheckFormChanged(attempts, 1, { countText: '3' });
    assert.match(checkDecision(attempts[0]).reason ?? '', /Pick the stock item/);
    attempts = attemptsWithCheckFormChanged(attempts, 1, { stockItemId: 502 });
    assert.equal((checkDecision(attempts[0]).body as any).stock_item_id, 502);
  });

  it('refuses a count of 0 on a stock item InvenTree would delete', () => {
    const plan = checkPlan('stock_check', { stock_check: stockCheckPlan({ candidates: [candidate({ delete_on_deplete: true })] }) });
    let attempts = lookedUpScan('stock_check', identifyWithCheckPlan(plan));
    attempts = attemptsWithCheckFormChanged(attempts, 1, { countText: '0' });
    assert.equal(checkDecision(attempts[0]).body, null);
    assert.match(checkDecision(attempts[0]).reason ?? '', /deletes this stock item/);
  });

  it('reads only whole numbers of zero or more', () => {
    assert.equal(countFromText('12'), 12);
    assert.equal(countFromText('0'), 0);
    for (const text of ['', '-1', '1.5', '1e3', 'ten']) assert.equal(countFromText(text), null);
  });

  it('is refused while blocked or without permission', () => {
    const blocked = lookedUpScan('stock_check', identifyWithCheckPlan(checkPlan('stock_check', { blocked_reason: 'nope' })));
    assert.equal(checkDecision(blocked[0]).reason, 'nope');
    const unpermitted = lookedUpScan(
      'stock_check',
      identifyWithCheckPlan(checkPlan('stock_check', { missing_permissions: ['stock.change'] })),
    );
    assert.match(checkDecision(unpermitted[0]).reason ?? '', /stock\.change/);
    assert.equal(attemptStanding(unpermitted[0]), 'blocked');
  });
});

describe('a part check', () => {
  const rows = [
    parameterRow(),
    parameterRow({ template: { ...OHM_TEMPLATE, parameter_template_id: 5, name: 'Tolerance', units: '' }, status: 'different', current_value: '±5%', value: '±1%', ticked_by_default: false }),
    parameterRow({ template: { ...OHM_TEMPLATE, parameter_template_id: 6, name: 'Power', units: 'W' }, status: 'reformat', current_value: '0.125W', value: '0.125', ticked_by_default: true }),
    parameterRow({ template: { ...OHM_TEMPLATE, parameter_template_id: 7, name: 'Composition', units: '' }, status: 'same', current_value: 'Thick Film', value: 'Thick Film', ticked_by_default: false }),
    parameterRow({ template: null, status: 'no_template', resolution: 'unmatched', value: null, ticked_by_default: false }),
  ];
  const plan = checkPlan('part_check', { part_check: partCheckPlan({ parameters: rows }) });

  it('ticks fill and reformat rows, not different ones, until the user changes a tick', () => {
    let attempts = lookedUpScan('part_check', identifyWithCheckPlan(plan));
    const body = checkDecision(attempts[0]).body as any;
    assert.deepEqual(body.parameter_selections, [
      { parameter_template_id: 4, expected_current_value: null },
      { parameter_template_id: 6, expected_current_value: '0.125W' },
    ]);
    assert.equal(body.photo_action, null);
    attempts = attemptsWithParameterTicked(attempts, 1, 5, true);
    attempts = attemptsWithParameterTicked(attempts, 1, 4, false);
    assert.deepEqual(
      (checkDecision(attempts[0]).body as any).parameter_selections.map((each: any) => each.parameter_template_id),
      [5, 6],
    );
  });

  it('never ticks a same or template-less row', () => {
    assert.equal(parameterRowIsTicked(rows[3], { ...UNTOUCHED_CHECK_FORM, parameterTicks: { 7: true } }), false);
    assert.equal(parameterRowIsTicked(rows[4], UNTOUCHED_CHECK_FORM), false);
  });

  it('sends the photo as ticked: add by default, replace only when ticked', () => {
    const addPlan = checkPlan('part_check', {
      part_check: partCheckPlan({
        parameters: [],
        photo: { status: 'add', current_image_url: null, digikey_photo_url: 'https://mm.digikey.com/x.jpg', ticked_by_default: true, reason: null },
      }),
    });
    assert.equal((checkDecision(lookedUpScan('part_check', identifyWithCheckPlan(addPlan))[0]).body as any).photo_action, 'add');
    const replacePlan = checkPlan('part_check', {
      part_check: partCheckPlan({
        parameters: [],
        photo: { status: 'replace', current_image_url: '/media/a.jpg', digikey_photo_url: 'https://mm.digikey.com/x.jpg', ticked_by_default: false, reason: null },
      }),
    });
    let attempts = lookedUpScan('part_check', identifyWithCheckPlan(replacePlan));
    assert.match(checkDecision(attempts[0]).reason ?? '', /Nothing is ticked/);
    attempts = attemptsWithCheckFormChanged(attempts, 1, { photoTicked: true });
    assert.equal((checkDecision(attempts[0]).body as any).photo_action, 'replace');
  });

  it('groups the rows Apply may write first', () => {
    const groups = partCheckRowGroups(rows);
    assert.deepEqual(groups.offered.map((row) => row.status), ['fill', 'different', 'reformat']);
    assert.deepEqual(groups.same.map((row) => row.status), ['same']);
    assert.deepEqual(groups.notOffered.map((row) => row.status), ['no_template']);
  });

  it('shows values as InvenTree shows them', () => {
    assert.equal(currentValueShown(rows[0]), '(none)');
    assert.equal(digikeyValueShown(rows[0]), '33 ohm');
    assert.equal(currentValueShown(rows[2]), '0.125W W');
  });
});

describe('a part check of the category parameters', () => {
  const fillRow = parameterRow();
  const categoryParameters = categoryParameterPlan({
    rows: [
      categoryParameterRow({ template: OHM_TEMPLATE, source: 'supplier', value: '33', supplier_parameter_name: 'Resistance' }),
      categoryParameterRow({
        template: parameterTemplate({ parameter_template_id: 102, name: 'Package / Case' }),
        source: 'category_default',
        value: 'SMD',
        proposed_value: 'SMD',
        proposed_source: 'category_default',
      }),
      categoryParameterRow({ template: parameterTemplate({ parameter_template_id: 103, name: 'Power', units: 'W' }) }),
    ],
  });
  const plan = checkPlan('part_check', {
    part_check: partCheckPlan({ parameters: [fillRow], category_parameters: categoryParameters }),
  });

  it('waits for every blank template, then sends typed values and selects the kept proposal', () => {
    let attempts = lookedUpScan('part_check', identifyWithCheckPlan(plan));
    assert.equal(checkDecision(attempts[0]).reason, 'Fill in Power, or tick "leave the rest empty".');
    attempts = attemptsWithCheckFormChanged(attempts, 1, { categoryParameterTexts: { 103: '125m' } });
    const body = checkDecision(attempts[0]).body as any;
    assert.deepEqual(body.parameter_selections, [
      { parameter_template_id: 4, expected_current_value: null },
      { parameter_template_id: 102, expected_current_value: null },
    ]);
    assert.deepEqual(body.category_parameter_values, [{ parameter_template_id: 103, value: '125m' }]);
    assert.equal(body.leave_missing_parameters_empty, false);
  });

  it('a fill row the user unticks leaves its template to be filled another way', () => {
    let attempts = lookedUpScan('part_check', identifyWithCheckPlan(plan));
    attempts = attemptsWithCheckFormChanged(attempts, 1, { leaveMissingParametersEmpty: true });
    attempts = attemptsWithParameterTicked(attempts, 1, 4, false);
    const asTicked = categoryParametersAsTicked(plan.part_check!, checkOfAttempt(attempts[0]).form)!;
    assert.equal(asTicked.rows[0].source, 'missing');
    const body = checkDecision(attempts[0]).body as any;
    assert.deepEqual(body.parameter_selections, [{ parameter_template_id: 102, expected_current_value: null }]);
    assert.equal(body.leave_missing_parameters_empty, true);
  });

  it('a typed value alone is something to apply', () => {
    const onlyCategory = checkPlan('part_check', {
      part_check: partCheckPlan({
        parameters: [],
        category_parameters: categoryParameterPlan({ rows: [categoryParameters.rows[2]] }),
      }),
    });
    let attempts = lookedUpScan('part_check', identifyWithCheckPlan(onlyCategory));
    attempts = attemptsWithCheckFormChanged(attempts, 1, { leaveMissingParametersEmpty: true });
    assert.match(checkDecision(attempts[0]).reason ?? '', /Nothing is ticked/);
    attempts = attemptsWithCheckFormChanged(attempts, 1, { categoryParameterTexts: { 103: '0.25' } });
    assert.deepEqual((checkDecision(attempts[0]).body as any).category_parameter_values, [
      { parameter_template_id: 103, value: '0.25' },
    ]);
  });
});

describe('the check request', () => {
  function countableScan(): ScanAttempt[] {
    const attempts = lookedUpScan('stock_check', identifyWithCheckPlan(checkPlan('stock_check')));
    return attemptsWithCheckFormChanged(attempts, 1, { countText: '85' });
  }

  it('queues once with a check id and locks the lookup', () => {
    let attempts = attemptsWithCheckQueued(countableScan(), 1, 'first-id');
    assert.equal(checkOfAttempt(attempts[0]).status, 'queued');
    assert.equal((checkOfAttempt(attempts[0]).bodyToSend as any).check_id, 'first-id');
    assert.equal(receiveLocksLookup(attempts[0]), true);
    assert.equal(oldestAttemptAwaitingCheck(attempts)?.attemptId, 1);
    attempts = attemptsWithCheckQueued(attempts, 1, 'second-id');
    assert.equal(checkOfAttempt(attempts[0]).requestNumber, 1);
  });

  it('retries a failed request with the same check id, and an answered one gets a new id', () => {
    let attempts = attemptsWithCheckQueued(countableScan(), 1, 'first-id');
    attempts = attemptsWithCheckStarted(attempts, 1, 1);
    attempts = attemptsWithCheckRequestFailed(attempts, 1, 1, 'network down');
    assert.equal(checkOfAttempt(attempts[0]).status, 'editing');
    attempts = attemptsWithCheckQueued(attempts, 1, 'second-id');
    assert.equal((checkOfAttempt(attempts[0]).bodyToSend as any).check_id, 'first-id');
    attempts = attemptsWithCheckStarted(attempts, 1, 2);
    attempts = attemptsWithCheckAnswered(attempts, 1, 2, { outcome: 'quantity_invalid', message: 'no', identify: null });
    attempts = attemptsWithCheckQueued(attempts, 1, 'third-id');
    assert.equal((checkOfAttempt(attempts[0]).bodyToSend as any).check_id, 'third-id');
  });

  it('is done once counted, and the card says before and after', () => {
    let attempts = attemptsWithCheckQueued(countableScan(), 1, 'first-id');
    attempts = attemptsWithCheckStarted(attempts, 1, 1);
    attempts = attemptsWithCheckAnswered(attempts, 1, 1, counted());
    assert.equal(checkOfAttempt(attempts[0]).status, 'done');
    assert.equal(currentCheckResponse(attempts[0])?.outcome, 'counted');
    assert.equal(attemptStanding(attempts[0]), 'checked');
    const summary = scanAttemptSummary(attempts[0]);
    assert.equal(summary.badge, 'Counted');
    assert.match(summary.text, /100 → 85/);
    assert.equal(attemptsWithCheckFormChanged(attempts, 1, { countText: '1' })[0].check?.form.countText, '85');
  });

  it('drops an answer to a superseded request', () => {
    let attempts = attemptsWithCheckQueued(countableScan(), 1, 'first-id');
    attempts = attemptsWithCheckAnswered(attempts, 1, 9, counted());
    assert.equal(checkOfAttempt(attempts[0]).status, 'queued');
  });
});

describe('a part that is not in InvenTree', () => {
  it('switches the card to Receive and looks it up again without check_mode', () => {
    const plan = checkPlan('stock_check', { part: null, blocked_reason: 'not in InvenTree', offer_receive: true, stock_check: null });
    let attempts = lookedUpScan('stock_check', identifyWithCheckPlan(plan));
    assert.equal(attemptStanding(attempts[0]), 'waiting');
    attempts = attemptsSwitchedToReceive(attempts, 1);
    assert.equal(attempts[0].mode, 'receive');
    assert.equal(attempts[0].lookup?.status, 'queued');
    assert.equal(attempts[0].lookup?.requestNumber, 2);
  });
});

describe('check wording', () => {
  it('labels a stock item choice', () => {
    assert.equal(
      stockCheckCandidateLabel(candidate()),
      '100 pcs · Shelf A/Bin 3 · batch E2243101460 · stock item 501 (received from this bag)',
    );
  });

  it('summarizes a part check', () => {
    const text = checkedSummaryText({
      outcome: 'checked',
      message: '',
      identify: null,
      part: PART,
      parameters_changed: [
        { digikey_parameter_id: 1, digikey_name: 'Resistance', template: { parameter_template_id: 4, name: 'Resistance' }, value: '33', value_before: '33 Ohms', status: 'reformat' },
      ],
      photo_action: 'add',
      photo_attached: true,
    });
    assert.equal(text, 'R 33 ohm 0805: 1 parameter changed, photo added');
  });
});
