/**
 * Starter categories (docs/api/starter-categories.md): the shipped electronics tree as a checklist of families and
 * leaves, each leaf expandable to its parameter templates with units and a new / exists / conflict badge. "Under:" picks
 * the category the families go in (top level by default). "Create selected" first shows what would be created and what
 * is skipped, then creates it. A family or parent that exists but is not structural is flagged with a "Make structural"
 * tick, unticked by default; nothing existing is changed without it. It and shows the result above the reloaded plan. One apply id per confirmed Create, kept
 * when the same Create is retried after a failed request, so a lost answer is never applied twice.
 */
import {
  Alert,
  Badge,
  Button,
  Checkbox,
  Group,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Tooltip,
  UnstyledButton,
} from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useMemo, useState } from 'react';

import { PART_CATEGORIES_ENDPOINT, type PartCategoryListing } from './receiveEndpoint.ts';
import { newReceiveId } from './receiveId.ts';
import { PICKER_OPTIONS_SHOWN_AT_ONCE } from './ReceivePlanPanel.tsx';
import { LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS, errorMessageFromFailedRequest } from './scanEndpoint.ts';
import {
  STARTER_CATEGORIES_APPLY_ENDPOINT,
  type StarterApplyResponse,
  type StarterFamilyPlan,
  type StarterLeafPlan,
  type StarterPlanResponse,
  type StarterSelectionSummary,
  type StarterStatus,
  type StarterStructuralChange,
  TOP_LEVEL_PICKER_VALUE,
  confirmQuestion,
  applyWithRetries,
  everyLeafPath,
  familySelection,
  familyStatus,
  leafStatus,
  leafTemplateStatus,
  structuralChangesToSend,
  missingPermissionsText,
  parentCategoryIdFromPicker,
  parentPickerOptions,
  recommendedLeafPaths,
  selectionCreatesNothing,
  selectionSummary,
  templatesAddedToExistingLeaf,
  selectionWithinPlan,
  starterApplyRequestBody,
  starterPlanEndpoint,
  starterStatusColor,
  starterStatusLabel,
  unitsLabel,
  withFamilyToggled,
  withLeafToggled,
} from './starterCategories.ts';

function StatusBadge({ status, reason }: { status: StarterStatus; reason?: string | null }) {
  const badge = (
    <Badge color={starterStatusColor(status)} variant='light' size='sm' data-starter-status={status}>
      {starterStatusLabel(status)}
    </Badge>
  );
  return reason ? <Tooltip label={reason} multiline w={280}>{badge}</Tooltip> : badge;
}

function MakeStructuralTick({
  categoryId,
  change,
  ticked,
  disabled,
  onToggle,
}: {
  categoryId: number;
  change: StarterStructuralChange;
  ticked: boolean;
  disabled: boolean;
  onToggle: () => void;
}) {
  return (
    <Group gap='xs' wrap='nowrap' data-starter-structural-change={categoryId}>
      <Badge color='orange' variant='light' size='sm'>
        {change.warning}
      </Badge>
      {change.can_make_structural ? (
        <Checkbox
          size='xs'
          label='Make structural'
          checked={ticked}
          onChange={onToggle}
          disabled={disabled}
          data-starter-make-structural={categoryId}
        />
      ) : (
        <Text size='xs' c='dimmed'>
          {change.refusal}
        </Text>
      )}
    </Group>
  );
}

function LeafTemplateTable({ leaf }: { leaf: StarterLeafPlan }) {
  return (
    <Table withRowBorders={false} verticalSpacing={2} fz='sm' data-starter-leaf-templates={leaf.path}>
      <Table.Tbody>
        {leaf.templates.map((template) => (
          <Table.Tr key={template.name} data-starter-template={template.name}>
            <Table.Td>
              {template.name}
              {template.link_same_quantity_as && (
                <Text span size='xs' c='dimmed' data-starter-template-same-quantity-as={template.link_same_quantity_as}>
                  {' '}
                  (linked as “{template.link_same_quantity_as}”)
                </Text>
              )}
            </Table.Td>
            <Table.Td c='dimmed' w={60}>
              {unitsLabel(template.units)}
            </Table.Td>
            <Table.Td w={110} ta='right'>
              <StatusBadge status={leafTemplateStatus(template)} reason={template.conflict_reason} />
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function LeafRow({
  leaf,
  selected,
  expanded,
  disabled,
  onToggle,
  onExpand,
}: {
  leaf: StarterLeafPlan;
  selected: boolean;
  expanded: boolean;
  disabled: boolean;
  onToggle: () => void;
  onExpand: () => void;
}) {
  const notes = [...leaf.notes, ...(leaf.conflict_reason ? [leaf.conflict_reason] : []), ...(leaf.optional ? ['optional'] : [])];
  const addedTemplateCount = templatesAddedToExistingLeaf(leaf).length;
  return (
    <Stack gap={2} data-starter-leaf={leaf.path}>
      <Group gap='xs' wrap='nowrap'>
        <Checkbox
          checked={selected}
          onChange={onToggle}
          disabled={disabled}
          aria-label={`Create ${leaf.path}`}
          data-starter-leaf-checkbox={leaf.path}
        />
        <UnstyledButton onClick={onExpand} style={{ flexGrow: 1 }} data-starter-leaf-expand={leaf.path}>
          <Group gap={6} wrap='nowrap'>
            <Text size='sm' c='dimmed' w={10}>
              {expanded ? '▾' : '▸'}
            </Text>
            <Text size='sm'>{leaf.name}</Text>
            <Text size='xs' c='dimmed'>
              {leaf.templates.length}
            </Text>
            {addedTemplateCount > 0 && (
              <Text size='xs' c='blue' data-starter-leaf-additions={leaf.path}>
                +{addedTemplateCount} new {addedTemplateCount === 1 ? 'parameter' : 'parameters'}
              </Text>
            )}
            {notes.length > 0 && (
              <Text size='xs' c='dimmed' fs='italic'>
                {notes.join('; ')}
              </Text>
            )}
          </Group>
        </UnstyledButton>
        <StatusBadge status={leafStatus(leaf)} />
      </Group>
      {expanded && (
        <Stack gap={2} pl={28}>
          {leaf.description && (
            <Text size='xs' c='dimmed'>
              {leaf.description}
            </Text>
          )}
          <LeafTemplateTable leaf={leaf} />
        </Stack>
      )}
    </Stack>
  );
}

function FamilyCard({
  family,
  selected,
  expandedLeafPaths,
  disabled,
  onToggleFamily,
  onToggleLeaf,
  onExpandLeaf,
  makeStructuralTicked,
  onToggleMakeStructural,
}: {
  makeStructuralTicked: boolean;
  onToggleMakeStructural: () => void;
  family: StarterFamilyPlan;
  selected: ReadonlySet<string>;
  expandedLeafPaths: ReadonlySet<string>;
  disabled: boolean;
  onToggleFamily: () => void;
  onToggleLeaf: (leafPath: string) => void;
  onExpandLeaf: (leafPath: string) => void;
}) {
  const selection = familySelection(family, selected);
  const selectedCount = family.leaves.filter((leaf) => selected.has(leaf.path)).length;
  return (
    <Paper withBorder p='sm' data-starter-family={family.name}>
      <Stack gap={6}>
        <Group gap='xs' wrap='nowrap'>
          <Checkbox
            checked={selection === 'all'}
            indeterminate={selection === 'some'}
            onChange={onToggleFamily}
            disabled={disabled}
            label={<Text fw={600}>{family.name}</Text>}
            data-starter-family-checkbox={family.name}
            style={{ flexGrow: 1 }}
          />
          <Text size='xs' c='dimmed'>
            {selectedCount}/{family.leaves.length}
          </Text>
          <StatusBadge status={familyStatus(family)} />
        </Group>
        {family.structural_change && family.category_id !== null && (
          <MakeStructuralTick
            categoryId={family.category_id}
            change={family.structural_change}
            ticked={makeStructuralTicked}
            disabled={disabled || selection === 'none'}
            onToggle={onToggleMakeStructural}
          />
        )}
        <Stack gap={4} pl='md'>
          {family.leaves.map((leaf) => (
            <LeafRow
              key={leaf.path}
              leaf={leaf}
              selected={selected.has(leaf.path)}
              expanded={expandedLeafPaths.has(leaf.path)}
              disabled={disabled}
              onToggle={() => onToggleLeaf(leaf.path)}
              onExpand={() => onExpandLeaf(leaf.path)}
            />
          ))}
        </Stack>
      </Stack>
    </Paper>
  );
}

function CountCell({ counts, kind }: { counts: Record<StarterStatus, number>; kind: string }) {
  return (
    <Table.Tr data-starter-summary-row={kind}>
      <Table.Td>{kind}</Table.Td>
      <Table.Td data-starter-summary-create>{counts.create}</Table.Td>
      <Table.Td c='dimmed'>{counts.exists}</Table.Td>
      <Table.Td c={counts.conflict ? 'orange' : 'dimmed'}>{counts.conflict}</Table.Td>
    </Table.Tr>
  );
}

function SummaryTable({ summary }: { summary: StarterSelectionSummary }) {
  return (
    <Table withTableBorder w='auto' data-starter-summary='true'>
      <Table.Thead>
        <Table.Tr>
          <Table.Th />
          <Table.Th>New</Table.Th>
          <Table.Th>Exist</Table.Th>
          <Table.Th>Skipped</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        <CountCell counts={summary.categories} kind='Categories' />
        <CountCell counts={summary.parameterTemplates} kind='Parameter templates' />
        <CountCell counts={summary.categoryParameters} kind='Category parameters' />
      </Table.Tbody>
    </Table>
  );
}

function ConfirmPanel({
  summary,
  madeStructuralPathstrings,
  parentLabel,
  applying,
  onCreate,
  onBack,
}: {
  summary: StarterSelectionSummary;
  madeStructuralPathstrings: string[];
  parentLabel: string;
  applying: boolean;
  onCreate: () => void;
  onBack: () => void;
}) {
  return (
    <Paper withBorder p='md' data-starter-confirm='true'>
      <Stack gap='sm'>
        <Text fw={600} data-starter-confirm-question='true'>
          {confirmQuestion(summary, parentLabel)}
        </Text>
        <SummaryTable summary={summary} />
        {madeStructuralPathstrings.length > 0 && (
          <Text size='sm' data-starter-confirm-structural='true'>
            Made structural: {madeStructuralPathstrings.join(', ')}
          </Text>
        )}
        {summary.conflicts.length > 0 && (
          <Alert color='orange' title='Skipped: templates that exist differently' data-starter-conflicts='true'>
            <Stack gap={2}>
              {summary.conflicts.map((conflict) => (
                <Text size='sm' key={conflict.templateName}>
                  {conflict.reason} ({conflict.leafCount} {conflict.leafCount === 1 ? 'leaf' : 'leaves'})
                </Text>
              ))}
            </Stack>
          </Alert>
        )}
        {summary.existingLeafAdditions.length > 0 && (
          <Alert color='blue' title='Existing categories get new parameters' data-starter-existing-additions='true'>
            <Stack gap={2}>
              {summary.existingLeafAdditions.map((addition) => (
                <Text size='sm' key={addition.path}>
                  <b>{addition.path}</b>: {addition.templateNames.join(', ')}
                </Text>
              ))}
            </Stack>
          </Alert>
        )}
        <Text size='xs' c='dimmed'>
          Nothing that exists is deleted or renamed, and nothing is changed except what you ticked "Make structural".
        </Text>
        <Group gap='xs'>
          <Button onClick={onCreate} loading={applying} data-starter-confirm-create='true'>
            Create
          </Button>
          <Button variant='default' onClick={onBack} disabled={applying}>
            Back
          </Button>
        </Group>
      </Stack>
    </Paper>
  );
}

function ApplyResultAlert({ result, onClose }: { result: StarterApplyResponse; onClose: () => void }) {
  if (result.outcome !== 'applied') {
    return (
      <Alert color='red' title='Nothing was created' withCloseButton onClose={onClose} data-starter-result={result.outcome}>
        {result.message}
      </Alert>
    );
  }
  return (
    <Alert
      color={result.skipped.length ? 'orange' : 'green'}
      title={result.message}
      withCloseButton
      onClose={onClose}
      data-starter-result='applied'
    >
      <Stack gap={4}>
        {result.made_structural.length > 0 && (
          <Text size='sm'>Made structural: {result.made_structural.map((each) => each.pathstring).join(', ')}</Text>
        )}
        {result.notices.map((notice) => (
          <Text size='sm' key={notice}>
            {notice}
          </Text>
        ))}
        {result.skipped.length > 0 && (
          <Table fz='sm' verticalSpacing={2} data-starter-skipped='true'>
            <Table.Tbody>
              {result.skipped.map((skipped) => (
                <Table.Tr key={`${skipped.kind}:${skipped.name}`}>
                  <Table.Td>{skipped.name}</Table.Td>
                  <Table.Td c='dimmed'>{skipped.reason}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Stack>
    </Alert>
  );
}

export function StarterCategoriesTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const [plan, setPlan] = useState<StarterPlanResponse | null>(null);
  const [categories, setCategories] = useState<PartCategoryListing[] | null>(null);
  const [parentPickerValue, setParentPickerValue] = useState<string>(TOP_LEVEL_PICKER_VALUE);
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [tickedStructuralIds, setTickedStructuralIds] = useState<Set<number>>(new Set());
  const [expandedLeafPaths, setExpandedLeafPaths] = useState<Set<string>>(new Set());
  const [confirmingApplyId, setConfirmingApplyId] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [result, setResult] = useState<StarterApplyResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const parentCategoryId = parentCategoryIdFromPicker(parentPickerValue);

  const reloadPlan = useCallback(() => {
    return context.api
      .get(starterPlanEndpoint(parentCategoryId))
      .then((response: any) => {
        const loaded: StarterPlanResponse = response.data;
        setPlan(loaded);
        setSelected((previous) => (previous === null ? recommendedLeafPaths(loaded) : selectionWithinPlan(previous, loaded)));
        setErrorMessage(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api, parentCategoryId]);

  useEffect(() => {
    if (isActive) reloadPlan();
  }, [isActive, reloadPlan]);

  useEffect(() => {
    if (!isActive) return;
    context.api
      .get(PART_CATEGORIES_ENDPOINT)
      .then((response: any) => setCategories(response.data.categories))
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api, isActive]);

  const currentSelection = selected ?? new Set<string>();
  const summary = useMemo(() => (plan ? selectionSummary(plan, currentSelection) : null), [plan, currentSelection]);
  const parentOptions = useMemo(() => parentPickerOptions(categories), [categories]);
  const parentLabel = parentOptions.find((option) => option.value === parentPickerValue)?.label ?? 'Top level';
  const confirming = confirmingApplyId !== null;
  const structuralChanges = plan ? structuralChangesToSend(plan, currentSelection, tickedStructuralIds) : [];
  const parentStructuralChange = plan?.parent_category?.structural_change ?? null;
  const toggleMakeStructural = (categoryId: number) =>
    setTickedStructuralIds((previous) => {
      const next = new Set(previous);
      if (next.has(categoryId)) next.delete(categoryId);
      else next.add(categoryId);
      return next;
    });

  const create = () => {
    if (!plan || confirmingApplyId === null) return;
    setApplying(true);
    setErrorMessage(null);
    let messageToKeep: string | null = null;
    applyWithRetries(
      (body) => context.api.post(STARTER_CATEGORIES_APPLY_ENDPOINT, body, { timeout: LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS }),
      starterApplyRequestBody(confirmingApplyId, parentCategoryId, currentSelection, plan, tickedStructuralIds),
      (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)),
    )
      .then((attempts) => {
        if (attempts.kind === 'answered') {
          setResult(attempts.data);
          setConfirmingApplyId(null);
          setTickedStructuralIds(new Set());
        } else if (attempts.kind === 'refused') {
          messageToKeep = errorMessageFromFailedRequest(attempts.error);
        } else {
          messageToKeep = attempts.message;
        }
      })
      .finally(() => {
        setApplying(false);
        reloadPlan().then(() => {
          if (messageToKeep) setErrorMessage(messageToKeep);
        });
      });
  };

  const toggleExpanded = (leafPath: string) => setExpandedLeafPaths((previous) => withLeafToggled(previous, leafPath));

  return (
    <Stack gap='sm' pt='md' data-starter-categories='true'>
      <Text size='sm' c='dimmed'>
        A ready-made electronics category tree with parameter templates on each leaf, so received parts land in the
        right place with their supplier's parameters filled. Only what is missing is created.
      </Text>
      {errorMessage && (
        <Alert color='red' title='Could not load or create the starter categories'>
          {errorMessage}
        </Alert>
      )}
      {result && <ApplyResultAlert result={result} onClose={() => setResult(null)} />}
      {plan && !plan.can_apply && (
        <Alert color='yellow' title='View only' data-starter-permissions='true'>
          Creating these needs {missingPermissionsText(plan.missing_permissions)}.
        </Alert>
      )}
      {plan && summary && (
        <>
          <Group gap='sm' align='flex-end'>
            <Select
              label='Under'
              data={parentOptions}
              value={parentPickerValue}
              onChange={(value) => {
                setParentPickerValue(value ?? TOP_LEVEL_PICKER_VALUE);
                setTickedStructuralIds(new Set());
              }}
              searchable
              allowDeselect={false}
              limit={PICKER_OPTIONS_SHOWN_AT_ONCE}
              nothingFoundMessage='No category matches'
              disabled={confirming}
              w={280}
              data-starter-parent-picker='true'
            />
            <Button variant='default' size='sm' disabled={confirming} onClick={() => setSelected(everyLeafPath(plan))}>
              All
            </Button>
            <Button variant='default' size='sm' disabled={confirming} onClick={() => setSelected(new Set())}>
              None
            </Button>
            <Button
              variant='default'
              size='sm'
              disabled={confirming}
              onClick={() => setSelected(recommendedLeafPaths(plan))}
            >
              Recommended
            </Button>
            <Button
              disabled={
                confirming || !plan.can_apply || (selectionCreatesNothing(summary) && structuralChanges.length === 0)
              }
              onClick={() => {
                setResult(null);
                setConfirmingApplyId(newReceiveId());
              }}
              data-starter-create='true'
            >
              Create selected ({summary.selectedLeafCount})
            </Button>
          </Group>
          {parentStructuralChange && plan.parent_category && (
            <MakeStructuralTick
              categoryId={plan.parent_category.category_id}
              change={parentStructuralChange}
              ticked={tickedStructuralIds.has(plan.parent_category.category_id)}
              disabled={confirming}
              onToggle={() => toggleMakeStructural(plan.parent_category!.category_id)}
            />
          )}
          {confirming && (
            <ConfirmPanel
              summary={summary}
              madeStructuralPathstrings={structuralChanges.map((each) => each.pathstring)}
              parentLabel={parentLabel}
              applying={applying}
              onCreate={create}
              onBack={() => setConfirmingApplyId(null)}
            />
          )}
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing='sm'>
            {plan.families.map((family) => (
              <FamilyCard
                key={family.path}
                family={family}
                selected={currentSelection}
                expandedLeafPaths={expandedLeafPaths}
                disabled={confirming}
                onToggleFamily={() => setSelected(withFamilyToggled(currentSelection, family))}
                onToggleLeaf={(leafPath) => setSelected(withLeafToggled(currentSelection, leafPath))}
                onExpandLeaf={toggleExpanded}
                makeStructuralTicked={family.category_id !== null && tickedStructuralIds.has(family.category_id)}
                onToggleMakeStructural={() => family.category_id !== null && toggleMakeStructural(family.category_id)}
              />
            ))}
          </SimpleGrid>
        </>
      )}
    </Stack>
  );
}
