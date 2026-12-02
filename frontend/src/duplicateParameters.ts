/**
 * Settings › Duplicate parameters (docs/api/duplicate-parameters.md): two templates for one quantity, such as LCSC's
 * "Package" beside "Package / Case". The tab lists them, previews a merge into the canonical template with one action
 * per part, and sends only the parts the user ticked (none is ticked at first). Conflicts and values the canonical
 * template cannot hold cannot be ticked: the part keeps both. Deleting the emptied template is a separate, confirmed
 * step for staff. The server plans every ticked part again and writes only what is still as shown.
 */
import type { ParameterTemplate } from './receiveEndpoint.ts';

export const DUPLICATE_PARAMETERS_ENDPOINT = '/plugin/bingoblin/parameter-duplicates/';
export const DUPLICATE_PARAMETERS_PREVIEW_ENDPOINT = '/plugin/bingoblin/parameter-duplicates/preview/';
export const DUPLICATE_PARAMETERS_MERGE_ENDPOINT = '/plugin/bingoblin/parameter-duplicates/merge/';
export const DUPLICATE_PARAMETERS_DELETE_ENDPOINT = '/plugin/bingoblin/parameter-duplicates/delete/';
export const DUPLICATE_PARAMETERS_FORGET_ENDPOINT = '/plugin/bingoblin/parameter-duplicates/forget/';

export type MergeAction = 'move' | 'remove_same' | 'remove_empty' | 'conflict' | 'unreadable';

export type DuplicateParameterPermissions = {
  may_merge: boolean;
  may_relink_categories: boolean;
  may_delete_templates: boolean;
};

export type DuplicateTemplate = {
  duplicate: ParameterTemplate;
  canonical: ParameterTemplate;
  part_count: number;
  other_model_count: number;
  category_link_count: number;
  merged_before: boolean;
  deletable: boolean;
};

export type MergedTemplateRecord = {
  duplicate_name: string;
  duplicate_template_id: number | null;
  canonical_template_id: number;
  canonical_name: string;
  canonical_is_usable: boolean;
  merged_by_username: string | null;
  merged_at: string;
  moved_count: number;
  removed_count: number;
  conflict_count: number;
};

export type DuplicateParametersListing = DuplicateParameterPermissions & {
  duplicates: DuplicateTemplate[];
  merged: MergedTemplateRecord[];
};

export type MergePreviewRow = {
  part_id: number;
  part_name: string;
  action: MergeAction;
  duplicate_value: string;
  canonical_value: string | null;
  value: string | null;
  reason: string | null;
};

export type MergePreview = DuplicateTemplate &
  DuplicateParameterPermissions & {
    outcome: 'preview';
    rows: MergePreviewRow[];
    counts: Record<MergeAction, number>;
  };

export type MergeAnswer =
  | {
      outcome: 'merged';
      moved: MergePreviewRow[];
      removed: MergePreviewRow[];
      skipped: { part_id: number; reason: string | null }[];
      category_links_moved: number;
      category_links_dropped: number;
      category_links_left: number;
      duplicate: DuplicateTemplate | null;
    }
  | { outcome: 'permission_denied' | 'not_a_duplicate' | 'canonical_changed'; message: string };

export type DeleteAnswer = {
  outcome: 'deleted' | 'permission_denied' | 'not_a_duplicate' | 'not_confirmed' | 'still_used';
  message: string;
};

export type ForgetAnswer = {
  outcome: 'forgotten' | 'permission_denied' | 'not_found';
  message: string;
};

export const MERGE_ACTION_WORDING: Record<MergeAction, string> = {
  move: 'move',
  remove_same: 'same value',
  remove_empty: 'empty',
  conflict: 'conflict',
  unreadable: 'cannot be stored',
};

export function mergeActionCanBeTicked(action: MergeAction): boolean {
  return action === 'move' || action === 'remove_same' || action === 'remove_empty';
}

export function duplicateUseLine(duplicate: DuplicateTemplate): string {
  const parts = `${duplicate.part_count} part${duplicate.part_count === 1 ? '' : 's'}`;
  const categories = duplicate.category_link_count
    ? `, ${duplicate.category_link_count} categor${duplicate.category_link_count === 1 ? 'y' : 'ies'}`
    : '';
  const others = duplicate.other_model_count ? `, ${duplicate.other_model_count} other parameters` : '';
  return `${parts}${categories}${others}`;
}

/** What the preview's row would do, in one line: "0402 → Package / Case" or the reason it is skipped. */
export function mergeRowLine(row: MergePreviewRow, canonicalName: string): string {
  if (row.action === 'move') return `"${row.duplicate_value}" → ${canonicalName} "${row.value ?? ''}"`;
  if (row.action === 'remove_same') return `"${row.duplicate_value}" is already in ${canonicalName}`;
  if (row.action === 'remove_empty') return 'empty';
  return row.reason ?? MERGE_ACTION_WORDING[row.action];
}

/** Only rows that can be ticked; a part id the preview does not hold (or one that cannot be ticked) is dropped. */
export function mergeRequestBody(preview: MergePreview, tickedPartIds: ReadonlySet<number>) {
  return {
    duplicate_template_id: preview.duplicate.parameter_template_id,
    canonical_template_id: preview.canonical.parameter_template_id,
    parts: preview.rows
      .filter((row) => tickedPartIds.has(row.part_id) && mergeActionCanBeTicked(row.action))
      .map((row) => ({ part_id: row.part_id, action: row.action })),
  };
}

/** A merge with no ticked part still moves the category links, when the user may change categories. */
export function mergeCanBeSent(preview: MergePreview, tickedPartIds: ReadonlySet<number>): boolean {
  if (!preview.may_merge) return false;
  if (mergeRequestBody(preview, tickedPartIds).parts.length > 0) return true;
  return preview.category_link_count > 0 && preview.may_relink_categories;
}

export function tickableRowIds(rows: readonly MergePreviewRow[]): number[] {
  return rows.filter((row) => mergeActionCanBeTicked(row.action)).map((row) => row.part_id);
}

export function mergeAnswerLine(answer: MergeAnswer): string {
  if (answer.outcome !== 'merged') return answer.message;
  const pieces = [
    `${answer.moved.length} moved`,
    `${answer.removed.length} removed`,
    answer.skipped.length ? `${answer.skipped.length} skipped` : '',
    answer.category_links_moved ? `${answer.category_links_moved} category link(s) moved` : '',
    answer.category_links_dropped ? `${answer.category_links_dropped} category link(s) dropped` : '',
    answer.category_links_left ? `${answer.category_links_left} category link(s) left (needs part_category.change)` : '',
  ];
  return `Merged: ${pieces.filter(Boolean).join(', ')}.`;
}

/** Why the delete step is not offered, or null when it is. */
export function deleteBlockedReason(
  duplicate: DuplicateTemplate,
  permissions: Pick<DuplicateParameterPermissions, 'may_delete_templates'>,
): string | null {
  if (!permissions.may_delete_templates) return 'Only staff users may delete parameter templates.';
  if (!duplicate.deletable) return `Still used (${duplicateUseLine(duplicate)}); merge first.`;
  return null;
}

export function deleteConfirmed(duplicate: DuplicateTemplate, typedName: string): boolean {
  return typedName.trim() === duplicate.duplicate.name;
}
