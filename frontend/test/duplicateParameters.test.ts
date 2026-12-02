import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  type DuplicateTemplate,
  type MergePreview,
  type MergePreviewRow,
  deleteBlockedReason,
  deleteConfirmed,
  duplicateUseLine,
  mergeActionCanBeTicked,
  mergeAnswerLine,
  mergeCanBeSent,
  mergeRequestBody,
  mergeRowLine,
  tickableRowIds,
} from '../src/duplicateParameters.ts';
import { parameterTemplate } from './identifyTestSupport.ts';

const PACKAGE = parameterTemplate({ parameter_template_id: 61, name: 'Package' });
const PACKAGE_CASE = parameterTemplate({ parameter_template_id: 62, name: 'Package / Case' });

function duplicateTemplate(overrides: Partial<DuplicateTemplate> = {}): DuplicateTemplate {
  return {
    duplicate: PACKAGE,
    canonical: PACKAGE_CASE,
    part_count: 4,
    other_model_count: 0,
    category_link_count: 1,
    merged_before: false,
    deletable: false,
    ...overrides,
  };
}

function row(partId: number, action: MergePreviewRow['action'], overrides: Partial<MergePreviewRow> = {}): MergePreviewRow {
  return {
    part_id: partId,
    part_name: `Cap ${partId}`,
    action,
    duplicate_value: '0402',
    canonical_value: null,
    value: null,
    reason: null,
    ...overrides,
  };
}

function preview(overrides: Partial<MergePreview> = {}): MergePreview {
  return {
    ...duplicateTemplate(),
    outcome: 'preview',
    rows: [
      row(1, 'move', { value: '0402' }),
      row(2, 'conflict', { canonical_value: '0805', reason: 'The part has "0805" in Package / Case and "0603" in Package.' }),
      row(3, 'remove_same', { canonical_value: '0402' }),
      row(4, 'remove_empty', { duplicate_value: '' }),
      row(5, 'unreadable', { reason: 'not a value InvenTree reads' }),
    ],
    counts: { move: 1, remove_same: 1, remove_empty: 1, conflict: 1, unreadable: 1 },
    may_merge: true,
    may_relink_categories: true,
    may_delete_templates: true,
    ...overrides,
  };
}

describe('the merge preview', () => {
  it('lets only moves and removals be ticked, and ticks none by itself', () => {
    assert.deepEqual(
      preview().rows.map((each) => mergeActionCanBeTicked(each.action)),
      [true, false, true, true, false],
    );
    assert.deepEqual(tickableRowIds(preview().rows), [1, 3, 4]);
    assert.deepEqual(mergeRequestBody(preview(), new Set()).parts, []);
  });

  it('sends only ticked parts that can be merged, with the action shown', () => {
    assert.deepEqual(mergeRequestBody(preview(), new Set([1, 2, 4, 99])), {
      duplicate_template_id: 61,
      canonical_template_id: 62,
      parts: [
        { part_id: 1, action: 'move' },
        { part_id: 4, action: 'remove_empty' },
      ],
    });
  });

  it('can be sent with nothing ticked only to move category links', () => {
    assert.equal(mergeCanBeSent(preview(), new Set()), true);
    assert.equal(mergeCanBeSent(preview({ may_relink_categories: false }), new Set()), false);
    assert.equal(mergeCanBeSent(preview({ category_link_count: 0 }), new Set()), false);
    assert.equal(mergeCanBeSent(preview({ category_link_count: 0 }), new Set([3])), true);
    assert.equal(mergeCanBeSent(preview({ may_merge: false }), new Set([1])), false);
  });

  it('says in one line what each row does', () => {
    const [move, conflict, same, empty] = preview().rows;
    assert.equal(mergeRowLine(move, 'Package / Case'), '"0402" → Package / Case "0402"');
    assert.match(mergeRowLine(conflict, 'Package / Case'), /"0805" in Package \/ Case/);
    assert.equal(mergeRowLine(same, 'Package / Case'), '"0402" is already in Package / Case');
    assert.equal(mergeRowLine(empty, 'Package / Case'), 'empty');
  });
});

describe('the duplicate list', () => {
  it('says what uses a duplicate', () => {
    assert.equal(duplicateUseLine(duplicateTemplate()), '4 parts, 1 category');
    assert.equal(duplicateUseLine(duplicateTemplate({ part_count: 1, category_link_count: 0 })), '1 part');
  });

  it('offers delete only to staff and only once nothing uses the template, after the exact name', () => {
    const unused = duplicateTemplate({ part_count: 0, category_link_count: 0, deletable: true });
    assert.equal(deleteBlockedReason(unused, { may_delete_templates: true }), null);
    assert.match(deleteBlockedReason(unused, { may_delete_templates: false })!, /staff/);
    assert.match(deleteBlockedReason(duplicateTemplate(), { may_delete_templates: true })!, /merge first/);
    assert.equal(deleteConfirmed(unused, ' Package '), true);
    assert.equal(deleteConfirmed(unused, 'package'), false);
  });

  it('sums up a merge', () => {
    assert.equal(
      mergeAnswerLine({
        outcome: 'merged',
        moved: [row(1, 'move')],
        removed: [row(3, 'remove_same'), row(4, 'remove_empty')],
        skipped: [{ part_id: 2, reason: null }],
        category_links_moved: 1,
        category_links_dropped: 0,
        category_links_left: 0,
        duplicate: null,
      }),
      'Merged: 1 moved, 2 removed, 1 skipped, 1 category link(s) moved.',
    );
    assert.equal(mergeAnswerLine({ outcome: 'permission_denied', message: 'No.' }), 'No.');
  });
});
