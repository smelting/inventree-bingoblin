/**
 * The Starter categories tab's contract and pure logic (docs/api/starter-categories.md). plan/ lists the shipped tree
 * (families, their leaves and each leaf's templates) with create / exists / conflict for everything, under the chosen
 * parent; apply/ takes the selected leaf paths and creates what they miss. The page selects leaves only: a family is
 * created when one of its leaves is selected, and a leaf's templates and links come with it. Optional leaves start
 * unticked. Categories with children are structural: an existing family or chosen parent that is not comes with a
 * "Make structural" tick, unticked by default and offered only for a family of the selection or the parent; an existing
 * leaf that is structural is a conflict and gets no links. The summary before Create counts exactly what the server would do with the same plan; the server plans
 * again anyway, so a change in between only changes the result, never breaks it. A leaf that already exists (a tree
 * applied from an older BinGoblin) only gains the templates a newer tree added: its row and the summary name them.
 */
import type { PartCategoryListing } from './receiveEndpoint.ts';

export const STARTER_CATEGORIES_PLAN_ENDPOINT = '/plugin/bingoblin/starter-categories/plan/';
export const STARTER_CATEGORIES_APPLY_ENDPOINT = '/plugin/bingoblin/starter-categories/apply/';
export const TOP_LEVEL_PICKER_VALUE = 'top-level';

export type StarterStatus = 'create' | 'exists' | 'conflict';

export type StarterLeafTemplate = {
  name: string;
  units: string;
  template_status: StarterStatus;
  link_status: StarterStatus;
  conflict_reason: string | null;
  /** The template of the same quantity the existing category already links (link_status exists); none is added. */
  link_same_quantity_as?: string | null;
};

export type StarterStructuralChange = {
  warning: string;
  direct_part_count: number;
  can_make_structural: boolean;
  refusal: string | null;
};

export type StarterCategoryPlan = {
  existing_structural: boolean | null;
  structural_change: StarterStructuralChange | null;
  conflict_reason: string | null;
  path: string;
  name: string;
  description: string;
  structural: boolean;
  optional: boolean;
  status: StarterStatus;
  category_id: number | null;
  existing_pathstring: string | null;
  notes: string[];
};

export type StarterLeafPlan = StarterCategoryPlan & { templates: StarterLeafTemplate[] };

export type StarterFamilyPlan = StarterCategoryPlan & { leaves: StarterLeafPlan[] };

export type StarterTemplatePlan = {
  name: string;
  units: string;
  description: string;
  choices: string[];
  status: StarterStatus;
  parameter_template_id: number | null;
  existing_units: string | null;
  conflict_reason: string | null;
};

export type StarterStatusCounts = Record<StarterStatus, number>;

export type StarterPlanResponse = {
  tree: { name: string; description: string };
  parent_category: {
    category_id: number;
    pathstring: string;
    structural: boolean;
    structural_change: StarterStructuralChange | null;
  } | null;
  families: StarterFamilyPlan[];
  templates: StarterTemplatePlan[];
  counts: { categories: StarterStatusCounts; parameter_templates: StarterStatusCounts; category_parameters: StarterStatusCounts };
  missing_permissions: string[];
  can_apply: boolean;
};

export type StarterApplyRequestBody = {
  apply_id: string;
  parent_category_id: number | null;
  selected_leaf_paths: string[];
  make_structural_category_ids: number[];
};

export type OfferedStructuralChange = { categoryId: number; pathstring: string; change: StarterStructuralChange };

export type SkippedStarterItem = { kind: 'category' | 'parameter_template' | 'category_parameter'; name: string; reason: string };

export type StarterApplyResponse =
  | {
      outcome: 'applied';
      message: string;
      apply_id: string | null;
      replayed: boolean;
      notices: string[];
      created: {
        categories: { category_id: number; pathstring: string; structural: boolean }[];
        parameter_templates: { parameter_template_id: number; name: string; units: string }[];
        category_parameters: {
          category_parameter_id: number;
          category_id: number;
          category_pathstring: string;
          parameter_template_id: number;
          template_name: string;
        }[];
      };
      made_structural: { category_id: number; pathstring: string }[];
      existing: { categories: number; parameter_templates: number; category_parameters: number };
      skipped: SkippedStarterItem[];
    }
  | {
      outcome: 'permission_denied' | 'selection_invalid' | 'parent_category_missing' | 'apply_failed';
      message: string;
      missing_permissions?: string[];
      unknown_leaf_paths?: string[];
      ineligible_category_ids?: number[];
    };

export type FamilySelection = 'all' | 'some' | 'none';

export type StarterSelectionSummary = {
  selectedLeafCount: number;
  categories: StarterStatusCounts;
  parameterTemplates: StarterStatusCounts;
  categoryParameters: StarterStatusCounts;
  conflicts: { templateName: string; reason: string; leafCount: number }[];
  existingLeafAdditions: { path: string; templateNames: string[] }[];
};

export function starterPlanEndpoint(parentCategoryId: number | null): string {
  return parentCategoryId === null
    ? STARTER_CATEGORIES_PLAN_ENDPOINT
    : `${STARTER_CATEGORIES_PLAN_ENDPOINT}?parent_category_id=${parentCategoryId}`;
}

export function recommendedLeafPaths(plan: StarterPlanResponse): Set<string> {
  return new Set(plan.families.flatMap((family) => family.leaves.filter((leaf) => !leaf.optional).map((leaf) => leaf.path)));
}

export function everyLeafPath(plan: StarterPlanResponse): Set<string> {
  return new Set(plan.families.flatMap((family) => family.leaves.map((leaf) => leaf.path)));
}

/** The selection kept to leaves this plan still has, so a reloaded plan never sends a stale path. */
export function selectionWithinPlan(selected: ReadonlySet<string>, plan: StarterPlanResponse): Set<string> {
  const known = everyLeafPath(plan);
  return new Set([...selected].filter((path) => known.has(path)));
}

export function familySelection(family: StarterFamilyPlan, selected: ReadonlySet<string>): FamilySelection {
  const selectedCount = family.leaves.filter((leaf) => selected.has(leaf.path)).length;
  if (selectedCount === 0) return 'none';
  return selectedCount === family.leaves.length ? 'all' : 'some';
}

/** Ticking a family selects all its leaves unless all were already selected, which selects none. */
export function withFamilyToggled(selected: ReadonlySet<string>, family: StarterFamilyPlan): Set<string> {
  const next = new Set(selected);
  const selectAll = familySelection(family, selected) !== 'all';
  for (const leaf of family.leaves) {
    if (selectAll) next.add(leaf.path);
    else next.delete(leaf.path);
  }
  return next;
}

export function withLeafToggled(selected: ReadonlySet<string>, leafPath: string): Set<string> {
  const next = new Set(selected);
  if (next.has(leafPath)) next.delete(leafPath);
  else next.add(leafPath);
  return next;
}

/** One status per template row of a leaf: its link's, since a link to an existing template is still new. */
export function leafTemplateStatus(template: StarterLeafTemplate): StarterStatus {
  return template.link_status;
}

/** The templates an existing leaf would gain: a newer tree's additions to a leaf applied before. [] for a new leaf. */
export function templatesAddedToExistingLeaf(leaf: StarterLeafPlan): string[] {
  if (leaf.status !== 'exists') return [];
  return leaf.templates.filter((template) => template.link_status === 'create').map((template) => template.name);
}

/** A leaf's badge: conflict when any of its links is one, else new when it or any link is still to create. */
export function leafStatus(leaf: StarterLeafPlan): StarterStatus {
  if (leaf.status === 'conflict') return 'conflict';
  if (leaf.templates.some((template) => template.link_status === 'conflict')) return 'conflict';
  if (leaf.status === 'create' || leaf.templates.some((template) => template.link_status === 'create')) return 'create';
  return 'exists';
}

export function familyStatus(family: StarterFamilyPlan): StarterStatus {
  const leafStatuses = family.leaves.map(leafStatus);
  if (leafStatuses.includes('conflict')) return 'conflict';
  if (family.status === 'create' || leafStatuses.includes('create')) return 'create';
  return 'exists';
}

export function starterStatusLabel(status: StarterStatus): string {
  return status === 'create' ? 'new' : status;
}

export function starterStatusColor(status: StarterStatus): string {
  if (status === 'create') return 'blue';
  if (status === 'conflict') return 'orange';
  return 'gray';
}

function emptyCounts(): StarterStatusCounts {
  return { create: 0, exists: 0, conflict: 0 };
}

/** What Create would do with this plan and selection, counted the way the server applies it. */
export function selectionSummary(plan: StarterPlanResponse, selected: ReadonlySet<string>): StarterSelectionSummary {
  const summary: StarterSelectionSummary = {
    selectedLeafCount: 0,
    categories: emptyCounts(),
    parameterTemplates: emptyCounts(),
    categoryParameters: emptyCounts(),
    conflicts: [],
    existingLeafAdditions: [],
  };
  const templateStatusByLowercaseName = new Map<string, StarterStatus>();
  const conflictsByLowercaseName = new Map<string, StarterSelectionSummary['conflicts'][number]>();
  for (const family of plan.families) {
    const selectedLeaves = family.leaves.filter((leaf) => selected.has(leaf.path));
    if (selectedLeaves.length === 0) continue;
    summary.categories[family.status === 'exists' ? 'exists' : 'create'] += 1;
    for (const leaf of selectedLeaves) {
      summary.selectedLeafCount += 1;
      summary.categories[leaf.status] += 1;
      const added = templatesAddedToExistingLeaf(leaf);
      if (added.length > 0) summary.existingLeafAdditions.push({ path: leaf.path, templateNames: added });
      for (const template of leaf.templates) {
        templateStatusByLowercaseName.set(template.name.toLowerCase(), template.template_status);
        summary.categoryParameters[template.link_status] += 1;
        if (template.link_status !== 'conflict') continue;
        const key = template.name.toLowerCase();
        const conflict = conflictsByLowercaseName.get(key) ?? {
          templateName: template.name,
          reason: template.conflict_reason ?? '',
          leafCount: 0,
        };
        conflict.leafCount += 1;
        conflictsByLowercaseName.set(key, conflict);
      }
    }
  }
  for (const status of templateStatusByLowercaseName.values()) summary.parameterTemplates[status] += 1;
  summary.conflicts = [...conflictsByLowercaseName.values()];
  return summary;
}

/** The confirm step's question: creating the selected leaves while any category is new; once every selected category
exists, adding the missing parameters to the existing leaves that gain some, so it never offers to create what exists. */
export function confirmQuestion(summary: StarterSelectionSummary, parentLabel: string): string {
  const parameterCount = summary.categoryParameters.create;
  const leafCount = summary.existingLeafAdditions.length;
  if (summary.categories.create === 0 && parameterCount > 0 && leafCount > 0) {
    const parameters = parameterCount === 1 ? 'parameter' : 'parameters';
    const categories = leafCount === 1 ? 'existing category' : 'existing categories';
    return `Add ${parameterCount} ${parameters} to ${leafCount} ${categories}?`;
  }
  const leaves = summary.selectedLeafCount === 1 ? 'leaf' : 'leaves';
  return `Create ${summary.selectedLeafCount} ${leaves} under ${parentLabel}?`;
}

/** The "Make structural" ticks to show: the parent's, then each existing non-structural family with a selected leaf. */
export function offeredStructuralChanges(plan: StarterPlanResponse, selected: ReadonlySet<string>): OfferedStructuralChange[] {
  const offered: OfferedStructuralChange[] = [];
  const parent = plan.parent_category;
  if (parent?.structural_change) {
    offered.push({ categoryId: parent.category_id, pathstring: parent.pathstring, change: parent.structural_change });
  }
  for (const family of plan.families) {
    if (!family.structural_change || family.category_id === null) continue;
    if (!family.leaves.some((leaf) => selected.has(leaf.path))) continue;
    offered.push({
      categoryId: family.category_id,
      pathstring: family.existing_pathstring ?? family.path,
      change: family.structural_change,
    });
  }
  return offered;
}

/** Ticked ids the server would accept now: offered for this selection and allowed by InvenTree. */
export function structuralChangesToSend(
  plan: StarterPlanResponse,
  selected: ReadonlySet<string>,
  ticked: ReadonlySet<number>,
): OfferedStructuralChange[] {
  return offeredStructuralChanges(plan, selected).filter(
    (offered) => offered.change.can_make_structural && ticked.has(offered.categoryId),
  );
}

export function selectionCreatesNothing(summary: StarterSelectionSummary): boolean {
  return (
    summary.categories.create === 0 && summary.parameterTemplates.create === 0 && summary.categoryParameters.create === 0
  );
}

export function starterApplyRequestBody(
  applyId: string,
  parentCategoryId: number | null,
  selected: ReadonlySet<string>,
  plan: StarterPlanResponse,
  tickedStructuralCategoryIds: ReadonlySet<number> = new Set(),
): StarterApplyRequestBody {
  const selectedInTreeOrder = [...everyLeafPath(plan)].filter((path) => selected.has(path));
  return {
    apply_id: applyId,
    parent_category_id: parentCategoryId,
    selected_leaf_paths: selectedInTreeOrder,
    make_structural_category_ids: structuralChangesToSend(plan, selected, tickedStructuralCategoryIds).map(
      (offered) => offered.categoryId,
    ),
  };
}

export const STARTER_APPLY_MAXIMUM_ATTEMPTS = 4;
export const STARTER_APPLY_RETRY_DELAY_MILLISECONDS = 3000;
export const STARTER_APPLY_OUTCOME_UNKNOWN_MESSAGE =
  'InvenTree may still be creating them; reload this tab to see what exists.';
const GATEWAY_TIMEOUT_STATUSES = new Set([502, 503, 504]);

/**
 * True when a failed apply request tells nothing about what the server did: the client timed out or lost the
 * connection (no response at all), or a proxy in front of InvenTree gave up (502, 503, 504). The server may still
 * be creating, or have created, everything; any other answer, such as a 400 or 500, is a real refusal.
 */
export function applyOutcomeIsUnknown(error: any): boolean {
  const status = error?.response?.status;
  if (status === undefined || status === null) return true;
  return GATEWAY_TIMEOUT_STATUSES.has(status);
}

export type StarterApplyAttemptsResult =
  | { kind: 'answered'; data: StarterApplyResponse }
  | { kind: 'refused'; error: any }
  | { kind: 'outcome_unknown'; message: string };

/**
 * Sends the apply request, and while the outcome is unknown sends the very same body again (same apply_id), up to
 * maximumAttempts in all: the server answers a recorded apply with its first result and creates nothing twice, and a
 * retry that arrives while the first request still runs waits for its lock. A real refusal is returned as it is.
 */
export async function applyWithRetries(
  send: (body: StarterApplyRequestBody) => Promise<{ data: StarterApplyResponse }>,
  body: StarterApplyRequestBody,
  wait: (milliseconds: number) => Promise<void>,
  maximumAttempts: number = STARTER_APPLY_MAXIMUM_ATTEMPTS,
  delayMilliseconds: number = STARTER_APPLY_RETRY_DELAY_MILLISECONDS,
): Promise<StarterApplyAttemptsResult> {
  for (let attempt = 1; attempt <= maximumAttempts; attempt += 1) {
    try {
      const response = await send(body);
      return { kind: 'answered', data: response.data };
    } catch (error: any) {
      if (!applyOutcomeIsUnknown(error)) return { kind: 'refused', error };
      if (attempt < maximumAttempts) await wait(delayMilliseconds);
    }
  }
  return { kind: 'outcome_unknown', message: STARTER_APPLY_OUTCOME_UNKNOWN_MESSAGE };
}

export function parentPickerOptions(categories: readonly PartCategoryListing[] | null): { value: string; label: string }[] {
  const sorted = [...(categories ?? [])].sort((first, second) => first.pathstring.localeCompare(second.pathstring));
  return [
    { value: TOP_LEVEL_PICKER_VALUE, label: 'Top level' },
    ...sorted.map((category) => ({ value: String(category.category_id), label: category.pathstring })),
  ];
}

export function parentCategoryIdFromPicker(value: string | null): number | null {
  if (value === null || value === TOP_LEVEL_PICKER_VALUE) return null;
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

export function missingPermissionsText(missingPermissions: readonly string[]): string {
  const described = missingPermissions.map((permission) =>
    permission === 'staff' ? 'a staff account' : `the ${permission} role`,
  );
  return described.join(' and ');
}

export function unitsLabel(units: string): string {
  return units ? units : '—';
}
