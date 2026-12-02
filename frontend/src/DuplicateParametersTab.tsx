/**
 * Settings › Duplicate parameters: templates that hold one quantity twice (duplicateParameters.ts), a merge preview
 * with nothing ticked, the merge of the ticked parts, the separate, confirmed delete of an emptied duplicate, and
 * forgetting a merge so its name no longer fills the canonical template. Reloaded each time the tab opens.
 */
import { Alert, Badge, Button, Card, Checkbox, Group, Stack, Table, Text, TextInput } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useState } from 'react';

import {
  DUPLICATE_PARAMETERS_DELETE_ENDPOINT,
  DUPLICATE_PARAMETERS_ENDPOINT,
  DUPLICATE_PARAMETERS_FORGET_ENDPOINT,
  DUPLICATE_PARAMETERS_MERGE_ENDPOINT,
  DUPLICATE_PARAMETERS_PREVIEW_ENDPOINT,
  type DeleteAnswer,
  type DuplicateParametersListing,
  type DuplicateTemplate,
  type ForgetAnswer,
  MERGE_ACTION_WORDING,
  type MergeAnswer,
  type MergePreview,
  deleteBlockedReason,
  deleteConfirmed,
  duplicateUseLine,
  mergeActionCanBeTicked,
  mergeAnswerLine,
  mergeCanBeSent,
  mergeRequestBody,
  mergeRowLine,
  tickableRowIds,
} from './duplicateParameters.ts';
import { parameterTemplateLabel } from './partParameterPresentation.ts';
import { LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS, errorMessageFromFailedRequest } from './scanEndpoint.ts';

const ACTION_COLOR = { move: 'blue', remove_same: 'teal', remove_empty: 'gray', conflict: 'orange', unreadable: 'red' };

function MergePreviewCard({
  preview,
  ticked,
  setTicked,
  onMerge,
  merging,
}: {
  preview: MergePreview;
  ticked: Set<number>;
  setTicked: (ticked: Set<number>) => void;
  onMerge: () => void;
  merging: boolean;
}) {
  const tickable = tickableRowIds(preview.rows);
  const toggle = (partId: number, checked: boolean) => {
    const next = new Set(ticked);
    if (checked) next.add(partId);
    else next.delete(partId);
    setTicked(next);
  };
  return (
    <Card withBorder padding='sm' data-merge-preview={preview.duplicate.parameter_template_id}>
      <Stack gap='xs'>
        <Text fw={600}>
          Merge “{preview.duplicate.name}” into “{preview.canonical.name}”
        </Text>
        <Text size='sm' c='dimmed'>
          Tick the parts to merge. Conflicts are never merged: the part keeps both values. The template “
          {preview.duplicate.name}” stays until you delete it below.
        </Text>
        {preview.rows.length === 0 && <Text size='sm'>No part has a “{preview.duplicate.name}” value.</Text>}
        {preview.rows.length > 0 && (
          <Table>
            <Table.Tbody>
              {preview.rows.map((row) => (
                <Table.Tr key={row.part_id} data-merge-row={row.part_id} data-merge-action={row.action}>
                  <Table.Td>
                    <Checkbox
                      aria-label={`Merge ${row.part_name}`}
                      checked={ticked.has(row.part_id)}
                      disabled={!mergeActionCanBeTicked(row.action) || !preview.may_merge}
                      onChange={(event) => toggle(row.part_id, event.currentTarget.checked)}
                      data-merge-tick={row.part_id}
                    />
                  </Table.Td>
                  <Table.Td>
                    <Text size='sm'>{row.part_name}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Badge color={ACTION_COLOR[row.action]} variant='light' size='sm'>
                      {MERGE_ACTION_WORDING[row.action]}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    <Text size='sm'>{mergeRowLine(row, preview.canonical.name)}</Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
        <Group gap='xs'>
          <Button
            size='xs'
            variant='default'
            disabled={tickable.length === 0 || !preview.may_merge}
            onClick={() => setTicked(new Set(tickable))}
            data-merge-tick-all='true'
          >
            Tick every mergeable part ({tickable.length})
          </Button>
          <Button
            size='xs'
            disabled={!mergeCanBeSent(preview, ticked)}
            loading={merging}
            onClick={onMerge}
            data-merge-apply='true'
          >
            Merge {ticked.size} part{ticked.size === 1 ? '' : 's'}
          </Button>
        </Group>
        {!preview.may_merge && (
          <Text size='sm' c='orange'>
            Merging needs the InvenTree permission part.change.
          </Text>
        )}
        {preview.may_merge && !preview.may_relink_categories && preview.category_link_count > 0 && (
          <Text size='sm' c='dimmed'>
            Category links stay on “{preview.duplicate.name}”: moving them needs part_category.change.
          </Text>
        )}
      </Stack>
    </Card>
  );
}

function DeleteDuplicate({
  duplicate,
  listing,
  onDelete,
}: {
  duplicate: DuplicateTemplate;
  listing: DuplicateParametersListing;
  onDelete: (typedName: string) => void;
}) {
  const [typedName, setTypedName] = useState('');
  const blocked = deleteBlockedReason(duplicate, listing);
  if (blocked) return null;
  return (
    <Group gap='xs' align='end' data-delete-duplicate={duplicate.duplicate.parameter_template_id}>
      <TextInput
        size='xs'
        label={`Type “${duplicate.duplicate.name}” to delete the unused template`}
        value={typedName}
        onChange={(event) => setTypedName(event.currentTarget.value)}
        data-delete-confirm-name='true'
      />
      <Button
        size='xs'
        color='red'
        variant='light'
        disabled={!deleteConfirmed(duplicate, typedName)}
        onClick={() => onDelete(typedName)}
        data-delete-apply='true'
      >
        Delete template
      </Button>
    </Group>
  );
}

export function DuplicateParametersTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const [listing, setListing] = useState<DuplicateParametersListing | null>(null);
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [merging, setMerging] = useState(false);
  const [notice, setNotice] = useState<{ color: string; text: string } | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const reload = useCallback(() => {
    context.api
      .get(DUPLICATE_PARAMETERS_ENDPOINT)
      .then((response: any) => {
        setListing(response.data);
        setErrorMessage(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api]);

  useEffect(() => {
    if (isActive) reload();
  }, [isActive, reload]);

  const showPreview = (duplicate: DuplicateTemplate) => {
    setNotice(null);
    setTicked(new Set());
    context.api
      .post(DUPLICATE_PARAMETERS_PREVIEW_ENDPOINT, {
        duplicate_template_id: duplicate.duplicate.parameter_template_id,
      })
      .then((response: any) => {
        if (response.data.outcome === 'preview') setPreview(response.data);
        else setNotice({ color: 'orange', text: response.data.message });
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  };

  const merge = () => {
    if (!preview) return;
    setMerging(true);
    context.api
      .post(DUPLICATE_PARAMETERS_MERGE_ENDPOINT, mergeRequestBody(preview, ticked), {
        timeout: LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS,
      })
      .then((response: any) => {
        const answer: MergeAnswer = response.data;
        setNotice({ color: answer.outcome === 'merged' ? 'green' : 'orange', text: mergeAnswerLine(answer) });
        setPreview(null);
        setTicked(new Set());
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)))
      .finally(() => {
        setMerging(false);
        reload();
      });
  };

  const deleteTemplate = (duplicate: DuplicateTemplate, typedName: string) => {
    context.api
      .post(DUPLICATE_PARAMETERS_DELETE_ENDPOINT, {
        duplicate_template_id: duplicate.duplicate.parameter_template_id,
        confirm_name: typedName,
      })
      .then((response: any) => {
        const answer: DeleteAnswer = response.data;
        setNotice({ color: answer.outcome === 'deleted' ? 'green' : 'orange', text: answer.message });
        if (preview?.duplicate.parameter_template_id === duplicate.duplicate.parameter_template_id) setPreview(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)))
      .finally(reload);
  };

  const forgetMerge = (duplicateName: string) => {
    context.api
      .post(DUPLICATE_PARAMETERS_FORGET_ENDPOINT, { duplicate_name: duplicateName })
      .then((response: any) => {
        const answer: ForgetAnswer = response.data;
        setNotice({ color: answer.outcome === 'forgotten' ? 'green' : 'orange', text: answer.message });
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)))
      .finally(reload);
  };

  return (
    <Stack gap='sm' pt='md' data-duplicate-parameters='true'>
      <Text size='sm' c='dimmed'>
        One quantity, one template. Here are templates that duplicate another one, such as LCSC's “Package” beside
        “Package / Case”. Merging moves each ticked part's value into the canonical template; later scans fill the
        canonical template too.
      </Text>
      {errorMessage && (
        <Alert color='red' title='Could not load or change the duplicate parameters'>
          {errorMessage}
        </Alert>
      )}
      {notice && (
        <Alert color={notice.color} data-duplicate-notice='true'>
          {notice.text}
        </Alert>
      )}
      {listing !== null && listing.duplicates.length === 0 && <Text>No duplicate parameter templates.</Text>}
      {listing !== null && listing.duplicates.length > 0 && (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Duplicate</Table.Th>
              <Table.Th>Canonical template</Table.Th>
              <Table.Th>Used by</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {listing.duplicates.map((duplicate) => (
              <Table.Tr
                key={duplicate.duplicate.parameter_template_id}
                data-duplicate-template={duplicate.duplicate.name}
                data-canonical-template={duplicate.canonical.name}
              >
                <Table.Td>
                  <Text>{parameterTemplateLabel(duplicate.duplicate)}</Text>
                  {duplicate.merged_before && (
                    <Badge color='gray' variant='light' size='sm'>
                      merged before
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>{parameterTemplateLabel(duplicate.canonical)}</Table.Td>
                <Table.Td>{duplicateUseLine(duplicate)}</Table.Td>
                <Table.Td>
                  <Stack gap={4} align='start'>
                    {(duplicate.part_count > 0 || duplicate.category_link_count > 0) && (
                      <Button
                        size='xs'
                        variant='light'
                        onClick={() => showPreview(duplicate)}
                        data-preview-merge={duplicate.duplicate.name}
                      >
                        Preview merge
                      </Button>
                    )}
                    <DeleteDuplicate
                      duplicate={duplicate}
                      listing={listing}
                      onDelete={(typedName) => deleteTemplate(duplicate, typedName)}
                    />
                  </Stack>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      {preview && (
        <MergePreviewCard preview={preview} ticked={ticked} setTicked={setTicked} onMerge={merge} merging={merging} />
      )}
      {listing !== null && listing.merged.length > 0 && (
        <Stack gap={4}>
          <Text fw={600} size='sm'>
            Merged names
          </Text>
          {listing.merged.map((record) => (
            <Group gap='xs' key={record.duplicate_name} data-merged-name={record.duplicate_name}>
              <Text size='sm'>
                “{record.duplicate_name}” → “{record.canonical_name}”
                {record.canonical_is_usable ? '' : ' (canonical template gone: no effect)'} ·{' '}
                {[record.merged_by_username, record.merged_at.slice(0, 10)].filter(Boolean).join(', ')} · moved{' '}
                {record.moved_count}, removed {record.removed_count}, skipped {record.conflict_count}
              </Text>
              {listing.may_merge && (
                <Button
                  size='compact-xs'
                  variant='subtle'
                  color='gray'
                  onClick={() => forgetMerge(record.duplicate_name)}
                  data-forget-merge={record.duplicate_name}
                >
                  Forget
                </Button>
              )}
            </Group>
          ))}
        </Stack>
      )}
    </Stack>
  );
}
