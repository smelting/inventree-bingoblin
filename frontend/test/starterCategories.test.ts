import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  type StarterFamilyPlan,
  type StarterLeafPlan,
  type StarterLeafTemplate,
  type StarterPlanResponse,
  STARTER_APPLY_MAXIMUM_ATTEMPTS,
  STARTER_APPLY_OUTCOME_UNKNOWN_MESSAGE,
  applyOutcomeIsUnknown,
  applyWithRetries,
  confirmQuestion,
  everyLeafPath,
  familySelection,
  familyStatus,
  leafStatus,
  offeredStructuralChanges,
  missingPermissionsText,
  parentCategoryIdFromPicker,
  parentPickerOptions,
  recommendedLeafPaths,
  selectionCreatesNothing,
  selectionSummary,
  selectionWithinPlan,
  starterApplyRequestBody,
  starterPlanEndpoint,
  starterStatusLabel,
  templatesAddedToExistingLeaf,
  withFamilyToggled,
  withLeafToggled,
} from '../src/starterCategories.ts';

function template(name: string, overrides: Partial<StarterLeafTemplate> = {}): StarterLeafTemplate {
  return { name, units: '', template_status: 'create', link_status: 'create', conflict_reason: null, ...overrides };
}

function leaf(path: string, templates: StarterLeafTemplate[], overrides: Partial<StarterLeafPlan> = {}): StarterLeafPlan {
  const name = path.split('/')[1];
  return {
    existing_structural: null,
    structural_change: null,
    conflict_reason: null,
    path,
    name,
    description: '',
    structural: false,
    optional: false,
    status: 'create',
    category_id: null,
    existing_pathstring: null,
    notes: [],
    templates,
    ...overrides,
  };
}

function family(name: string, leaves: StarterLeafPlan[], overrides: Partial<StarterFamilyPlan> = {}): StarterFamilyPlan {
  return {
    existing_structural: null,
    structural_change: null,
    conflict_reason: null,
    path: name,
    name,
    description: '',
    structural: true,
    optional: false,
    status: 'create',
    category_id: null,
    existing_pathstring: null,
    notes: [],
    leaves,
    ...overrides,
  };
}

function plan(families: StarterFamilyPlan[]): StarterPlanResponse {
  const zero = { create: 0, exists: 0, conflict: 0 };
  return {
    tree: { name: 'Electronics', description: '' },
    parent_category: null,
    families,
    templates: [],
    counts: { categories: zero, parameter_templates: zero, category_parameters: zero },
    missing_permissions: [],
    can_apply: true,
  };
}

const RESISTANCE = template('Resistance', { units: 'ohm' });
const RESISTORS = family('Resistors', [
  leaf('Resistors/SMD', [RESISTANCE, template('Tolerance')]),
  leaf('Resistors/THT', [RESISTANCE]),
  leaf('Resistors/Thermistors', [template('B Value')], { optional: true }),
]);
const CAPACITORS = family('Capacitors', [leaf('Capacitors/MLCC', [template('Capacitance', { units: 'F' })])], {
  status: 'exists',
  category_id: 4,
});
const TREE = plan([RESISTORS, CAPACITORS]);

describe('the starter selection', () => {
  it('starts with every leaf that is not optional', () => {
    assert.deepEqual([...recommendedLeafPaths(TREE)], ['Resistors/SMD', 'Resistors/THT', 'Capacitors/MLCC']);
    assert.equal(everyLeafPath(TREE).size, 4);
  });

  it('ticks a whole family, or clears it when all of it was ticked', () => {
    const none = new Set<string>();
    assert.equal(familySelection(RESISTORS, none), 'none');
    const all = withFamilyToggled(none, RESISTORS);
    assert.equal(familySelection(RESISTORS, all), 'all');
    assert.equal(familySelection(RESISTORS, withLeafToggled(all, 'Resistors/THT')), 'some');
    assert.deepEqual([...withFamilyToggled(all, RESISTORS)], []);
    assert.equal(familySelection(RESISTORS, withFamilyToggled(withLeafToggled(all, 'Resistors/THT'), RESISTORS)), 'all');
  });

  it('drops leaves a reloaded plan no longer has', () => {
    assert.deepEqual([...selectionWithinPlan(new Set(['Resistors/SMD', 'Gone/Leaf']), TREE)], ['Resistors/SMD']);
  });

  it('is sent in the tree order with the apply id and the parent', () => {
    const selected = new Set(['Capacitors/MLCC', 'Resistors/THT']);
    assert.deepEqual(starterApplyRequestBody('id-1', 7, selected, TREE), {
      apply_id: 'id-1',
      parent_category_id: 7,
      selected_leaf_paths: ['Resistors/THT', 'Capacitors/MLCC'],
      make_structural_category_ids: [],
    });
  });
});

describe('the summary before Create', () => {
  it('counts families once, templates once and links per leaf', () => {
    const summary = selectionSummary(TREE, new Set(['Resistors/SMD', 'Resistors/THT', 'Capacitors/MLCC']));
    assert.equal(summary.selectedLeafCount, 3);
    assert.deepEqual(summary.categories, { create: 4, exists: 1, conflict: 0 });
    assert.deepEqual(summary.parameterTemplates, { create: 3, exists: 0, conflict: 0 });
    assert.deepEqual(summary.categoryParameters, { create: 4, exists: 0, conflict: 0 });
    assert.deepEqual(summary.conflicts, []);
    assert.deepEqual(summary.existingLeafAdditions, []);
  });

  it('names the templates a newer tree adds to a leaf that already exists', () => {
    const existingLink = template('Package / Case', { template_status: 'exists', link_status: 'exists' });
    const thermistors = leaf('Resistors/Thermistors', [RESISTANCE, existingLink, template('B25/50')], { status: 'exists' });
    const tree = plan([family('Resistors', [thermistors, leaf('Resistors/SMD', [RESISTANCE])], { status: 'exists' })]);
    assert.deepEqual(templatesAddedToExistingLeaf(thermistors), ['Resistance', 'B25/50']);
    assert.deepEqual(templatesAddedToExistingLeaf(leaf('Resistors/SMD', [RESISTANCE])), []);
    const summary = selectionSummary(tree, new Set(['Resistors/Thermistors', 'Resistors/SMD']));
    assert.deepEqual(summary.existingLeafAdditions, [{ path: 'Resistors/Thermistors', templateNames: ['Resistance', 'B25/50'] }]);
    assert.deepEqual(summary.categoryParameters, { create: 3, exists: 1, conflict: 0 });
  });

  it('asks to create leaves while any category is new, else to add parameters to the existing ones', () => {
    assert.equal(confirmQuestion(selectionSummary(TREE, new Set(['Resistors/SMD'])), 'Top level'), 'Create 1 leaf under Top level?');
    const existingLink = template('Package / Case', { template_status: 'exists', link_status: 'exists' });
    const thermistors = leaf('Resistors/Thermistors', [RESISTANCE, existingLink], { status: 'exists' });
    const smd = leaf('Resistors/SMD', [template('Tolerance'), existingLink], { status: 'exists' });
    const existingFamily = plan([family('Resistors', [thermistors, smd], { status: 'exists' })]);
    const bothExisting = selectionSummary(existingFamily, new Set(['Resistors/Thermistors', 'Resistors/SMD']));
    assert.equal(confirmQuestion(bothExisting, 'Top level'), 'Add 2 parameters to 2 existing categories?');
    const withNewLeaf = plan([family('Resistors', [thermistors, leaf('Resistors/THT', [RESISTANCE])], { status: 'exists' })]);
    const summary = selectionSummary(withNewLeaf, new Set(['Resistors/Thermistors', 'Resistors/THT']));
    assert.equal(confirmQuestion(summary, 'Electronics'), 'Create 2 leaves under Electronics?');
  });

  it('leaves out unselected families and lists each conflicting template once with its leaf count', () => {
    const reason = '"Resistance" exists with units "kohm"; the starter tree wants "ohm"';
    const conflicting = template('Resistance', { units: 'ohm', template_status: 'conflict', link_status: 'conflict', conflict_reason: reason });
    const tree = plan([
      family('Resistors', [leaf('Resistors/SMD', [conflicting]), leaf('Resistors/THT', [conflicting])]),
      CAPACITORS,
    ]);
    const summary = selectionSummary(tree, new Set(['Resistors/SMD', 'Resistors/THT']));
    assert.deepEqual(summary.categories, { create: 3, exists: 0, conflict: 0 });
    assert.deepEqual(summary.parameterTemplates, { create: 0, exists: 0, conflict: 1 });
    assert.deepEqual(summary.categoryParameters, { create: 0, exists: 0, conflict: 2 });
    assert.deepEqual(summary.conflicts, [{ templateName: 'Resistance', reason, leafCount: 2 }]);
  });

  it('knows when everything selected already exists', () => {
    const existing = template('Capacitance', { template_status: 'exists', link_status: 'exists' });
    const tree = plan([family('Capacitors', [leaf('Capacitors/MLCC', [existing], { status: 'exists' })], { status: 'exists' })]);
    assert.equal(selectionCreatesNothing(selectionSummary(tree, new Set(['Capacitors/MLCC']))), true);
    assert.equal(selectionCreatesNothing(selectionSummary(TREE, new Set(['Capacitors/MLCC']))), false);
    assert.equal(selectionCreatesNothing(selectionSummary(TREE, new Set())), true);
  });
});

describe('the status badges', () => {
  it('say new while anything of a leaf is to create, conflict when a link conflicts, else exists', () => {
    const existing = template('Capacitance', { template_status: 'exists', link_status: 'exists' });
    assert.equal(leafStatus(leaf('Capacitors/MLCC', [existing], { status: 'exists' })), 'exists');
    assert.equal(
      leafStatus(leaf('Capacitors/MLCC', [existing, template('Tolerance', { template_status: 'exists' })], { status: 'exists' })),
      'create',
    );
    assert.equal(leafStatus(leaf('Capacitors/MLCC', [template('X', { link_status: 'conflict' })])), 'conflict');
    assert.equal(familyStatus(CAPACITORS), 'create');
    assert.equal(starterStatusLabel('create'), 'new');
    assert.equal(starterStatusLabel('conflict'), 'conflict');
  });
});

describe('the Under picker', () => {
  it('offers the top level first, then every category by path', () => {
    const options = parentPickerOptions([
      { category_id: 2, pathstring: 'Mechanical', structural: false, parent_id: null },
      { category_id: 1, pathstring: 'Electronics', structural: true, parent_id: null },
    ]);
    assert.deepEqual(options.map((option) => option.label), ['Top level', 'Electronics', 'Mechanical']);
    assert.equal(parentCategoryIdFromPicker(options[0].value), null);
    assert.equal(parentCategoryIdFromPicker('1'), 1);
    assert.equal(parentCategoryIdFromPicker(null), null);
    assert.equal(parentCategoryIdFromPicker('nonsense'), null);
  });

  it('asks for the plan under the picked category', () => {
    assert.equal(starterPlanEndpoint(null), '/plugin/bingoblin/starter-categories/plan/');
    assert.equal(starterPlanEndpoint(5), '/plugin/bingoblin/starter-categories/plan/?parent_category_id=5');
  });
});

describe('a refusal for missing permissions', () => {
  it('names what is missing in words', () => {
    assert.equal(missingPermissionsText(['staff', 'part_category.add']), 'a staff account and the part_category.add role');
  });
});

describe('parents hold only categories', () => {
  const allowed = { warning: 'exists but is not structural', direct_part_count: 0, can_make_structural: true, refusal: null };
  const refused = {
    warning: 'exists but is not structural',
    direct_part_count: 2,
    can_make_structural: false,
    refusal: '2 parts sit directly in "Capacitors", so InvenTree keeps it non-structural',
  };
  const tree: StarterPlanResponse = {
    ...plan([
      family('Resistors', RESISTORS.leaves, { status: 'exists', category_id: 3, existing_pathstring: 'Resistors', structural_change: allowed }),
      { ...CAPACITORS, existing_pathstring: 'Capacitors', structural_change: refused },
    ]),
    parent_category: { category_id: 9, pathstring: 'Electronics', structural: false, structural_change: allowed },
  };

  it('offers the parent and the non-structural families of the selection, never others', () => {
    assert.deepEqual(
      offeredStructuralChanges(tree, new Set(['Resistors/SMD', 'Capacitors/MLCC'])).map((each) => each.pathstring),
      ['Electronics', 'Resistors', 'Capacitors'],
    );
    assert.deepEqual(
      offeredStructuralChanges(tree, new Set(['Capacitors/MLCC'])).map((each) => each.categoryId),
      [9, 4],
    );
  });

  it('sends only ticked changes that are offered and allowed', () => {
    const body = starterApplyRequestBody('id', 9, new Set(['Capacitors/MLCC']), tree, new Set([3, 4, 9]));
    assert.deepEqual(body.make_structural_category_ids, [9]);
    const untouched = starterApplyRequestBody('id', 9, new Set(['Resistors/SMD']), tree);
    assert.deepEqual(untouched.make_structural_category_ids, []);
  });

  it('counts a structural leaf as a conflict', () => {
    const structuralLeaf = leaf('Diodes/Zener', [template('Voltage - Zener', { link_status: 'conflict' })], {
      status: 'conflict',
      conflict_reason: 'exists but is structural, so parts cannot be filed in it',
    });
    assert.equal(leafStatus(structuralLeaf), 'conflict');
    const summary = selectionSummary(plan([family('Diodes', [structuralLeaf], { status: 'exists' })]), new Set(['Diodes/Zener']));
    assert.deepEqual(summary.categories, { create: 0, exists: 1, conflict: 1 });
  });
});

describe('applying with retries', () => {
  const body = { apply_id: 'apply-1', parent_category_id: null, selected_leaf_paths: ['Resistors/SMD'], make_structural_category_ids: [] };
  const answer = { data: { outcome: 'applied', apply_id: 'apply-1' } as any };
  const timeout = () => Object.assign(new Error('timeout of 5000ms exceeded'), { code: 'ECONNABORTED' });
  const refusal = (status: number) => Object.assign(new Error('refused'), { response: { status, data: { error: 'no' } } });
  const noWait = async () => {};

  it('treats a timeout, a lost connection and a gateway timeout as an unknown outcome', () => {
    assert.equal(applyOutcomeIsUnknown(timeout()), true);
    assert.equal(applyOutcomeIsUnknown(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' })), true);
    assert.equal(applyOutcomeIsUnknown(refusal(504)), true);
    assert.equal(applyOutcomeIsUnknown(refusal(502)), true);
  });

  it('treats a real refusal from the server as a failure', () => {
    for (const status of [400, 403, 500]) assert.equal(applyOutcomeIsUnknown(refusal(status)), false);
  });

  it('returns the answer of a first try without sending again', async () => {
    const sent: unknown[] = [];
    const outcome = await applyWithRetries(async (each) => (sent.push(each), answer), body, noWait);
    assert.deepEqual(outcome, { kind: 'answered', data: answer.data });
    assert.equal(sent.length, 1);
  });

  it('sends the same body again after a timeout and returns the replayed answer', async () => {
    const sent: unknown[] = [];
    const waits: number[] = [];
    const outcome = await applyWithRetries(
      async (each) => {
        sent.push(each);
        if (sent.length < 3) throw timeout();
        return answer;
      },
      body,
      async (milliseconds) => void waits.push(milliseconds),
      4,
      10,
    );
    assert.equal(outcome.kind, 'answered');
    assert.equal(sent.length, 3);
    assert.ok(sent.every((each) => each === body));
    assert.deepEqual(waits, [10, 10]);
  });

  it('gives up with the reload message after the maximum attempts and does not wait after the last', async () => {
    let attempts = 0;
    const waits: number[] = [];
    const outcome = await applyWithRetries(
      async () => {
        attempts += 1;
        throw timeout();
      },
      body,
      async (milliseconds) => void waits.push(milliseconds),
    );
    assert.deepEqual(outcome, { kind: 'outcome_unknown', message: STARTER_APPLY_OUTCOME_UNKNOWN_MESSAGE });
    assert.match(STARTER_APPLY_OUTCOME_UNKNOWN_MESSAGE, /reload this tab to see what exists/);
    assert.equal(attempts, STARTER_APPLY_MAXIMUM_ATTEMPTS);
    assert.equal(waits.length, STARTER_APPLY_MAXIMUM_ATTEMPTS - 1);
  });

  it('does not retry a real refusal', async () => {
    let attempts = 0;
    const failure = refusal(400);
    const outcome = await applyWithRetries(
      async () => {
        attempts += 1;
        throw failure;
      },
      body,
      noWait,
    );
    assert.deepEqual(outcome, { kind: 'refused', error: failure });
    assert.equal(attempts, 1);
  });
});
