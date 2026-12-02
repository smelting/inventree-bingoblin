/**
 * The check part of a check mode card: which part the bag is (and by what it was identified), then for a stock check
 * the stock item to count and the count, for a part check every supplier (DigiKey, LCSC or Mouser) parameter next to the
 * part's current value
 * with a tick for each row Apply may write, and the photo. Nothing is written until Apply; the panel only reads the
 * card's state and hands every change to its actions.
 *
 * A plan that cannot be applied says why (blocked, missing permission); a bag whose part is not in InvenTree offers
 * switching the card to Receive. After Apply, CheckedDetails lists what changed.
 */
import { Alert, Anchor, Badge, Button, Checkbox, Group, Image, Radio, Select, Stack, Table, Text, TextInput } from '@mantine/core';
import React, { useState } from 'react';

import { CategoryParametersSection } from './CategoryParametersSection.tsx';
import { recordedCategoryParameterLine, recordedRowsToList } from './categoryParameterForm.ts';
import type { CheckPlan, CheckResponse, ParameterCheck, PartCheckPlan, StockCheckPlan } from './checkEndpoint.ts';
import {
  PARAMETER_CHECK_STATUS_COLORS,
  PARAMETER_CHECK_STATUS_EXPLANATIONS,
  PARAMETER_CHECK_STATUS_TITLES,
  checkOutcomePresentation,
  currentValueShown,
  digikeyValueShown,
  parameterChangedLine,
  partCheckRowGroups,
  stockCheckCandidateLabel,
  sameQuantityHeldInLine,
} from './checkPresentation.ts';
import {
  type CheckForm,
  type ScanCheck,
  categoryParametersAsTicked,
  checkCategoryParameterInputsOf,
  chosenStockCheckCandidate,
  offeredLabelQuantity,
  parameterRowIsTicked,
  photoIsTicked,
} from './checkQueue.ts';
import {
  parameterCanBeMapped,
  parameterPickerOptions,
  parameterPickerValue,
  parameterTemplatePickFromPickerValue,
  plannedParameterResolutionNote,
} from './partParameterPresentation.ts';
import type { ParameterTemplate } from './receiveEndpoint.ts';
import { storedPricesLines } from './pricing.ts';
import { missingPermissionText } from './receiveOutcomePresentation.ts';
import { PICKER_OPTIONS_SHOWN_AT_ONCE } from './ReceivePlanPanel';
import { inSupplierWording, useSupplierName } from './supplierWording.ts';

export type CheckPlanActions = {
  changeForm: (formChange: Partial<CheckForm>) => void;
  tickParameter: (parameterTemplateId: number, ticked: boolean) => void;
  /** templateId null = skip it always; undefined = drop this card's pick. */
  pickParameterTemplate: (digikeyParameterId: number, templateId: number | null | undefined) => void;
  apply: () => void;
  switchToReceive: () => void;
};

const IDENTIFIED_BY_TEXT = {
  digikey_supplier_part: 'by its DigiKey supplier part',
  manufacturer_part_number: 'by manufacturer part number and manufacturer',
} as const;

function IdentifiedPartLine({ plan }: { plan: CheckPlan }) {
  const supplierName = useSupplierName();
  if (!plan.part) return null;
  return (
    <Text size='sm' data-check-part={plan.part.part_id}>
      Part:{' '}
      {plan.part.web_url ? (
        <Anchor href={plan.part.web_url} target='_blank' rel='noreferrer' size='sm'>
          {plan.part.full_name}
        </Anchor>
      ) : (
        plan.part.full_name
      )}
      {plan.identified_by && (
        <Text component='span' size='xs' c='dimmed'>
          {' '}
          (identified {inSupplierWording(IDENTIFIED_BY_TEXT[plan.identified_by], supplierName)})
        </Text>
      )}
    </Text>
  );
}

function StockCheckSection({
  plan,
  form,
  disabled,
  actions,
}: {
  plan: StockCheckPlan;
  form: CheckForm;
  disabled: boolean;
  actions: CheckPlanActions;
}) {
  if (plan.blocked_reason) return null;
  const chosen = chosenStockCheckCandidate(plan, form);
  const labelQuantity = offeredLabelQuantity(plan);
  return (
    <Stack gap='xs' data-stock-check='true'>
      <Radio.Group
        label='Stock item you counted'
        description={
          plan.suggested_stock_item_id === null
            ? 'BinGoblin did not receive this bag into exactly one of these, so pick the one you counted.'
            : 'The stock item BinGoblin received this bag into is chosen.'
        }
        value={chosen ? String(chosen.stock_item.stock_item_id) : null}
        onChange={(value) => actions.changeForm({ stockItemId: Number(value) })}
      >
        <Stack gap={4} mt={4}>
          {plan.candidates.map((candidate) => (
            <Radio
              key={candidate.stock_item.stock_item_id}
              value={String(candidate.stock_item.stock_item_id)}
              label={stockCheckCandidateLabel(candidate)}
              disabled={disabled}
              data-stock-check-candidate={candidate.stock_item.stock_item_id}
              data-stock-check-candidate-from-this-bag={candidate.received_from_this_bag ? 'true' : 'false'}
            />
          ))}
        </Stack>
      </Radio.Group>
      {plan.candidates_truncated && (
        <Text size='xs' c='dimmed'>
          Only the first {plan.candidates.length} stock items are listed; count the others in InvenTree.
        </Text>
      )}
      <Group align='end' gap='sm'>
        <TextInput
          label='Counted quantity'
          description={chosen ? `InvenTree has ${chosen.stock_item.quantity}` : 'pick a stock item'}
          placeholder='count'
          value={form.countText}
          onChange={(event) => actions.changeForm({ countText: event.currentTarget.value })}
          inputMode='numeric'
          autoComplete='off'
          spellCheck={false}
          disabled={disabled}
          w={160}
          data-stock-check-count-input='true'
        />
        {labelQuantity !== null && (
          <Button
            variant='light'
            size='xs'
            disabled={disabled}
            onClick={() => actions.changeForm({ countText: String(labelQuantity) })}
            data-stock-check-use-label-quantity={labelQuantity}
          >
            Use label quantity ({labelQuantity})
          </Button>
        )}
      </Group>
    </Stack>
  );
}

function ParameterTemplatePicker({
  row,
  parameterTemplates,
  disabled,
  actions,
}: {
  row: ParameterCheck;
  parameterTemplates: readonly ParameterTemplate[] | null;
  disabled: boolean;
  actions: CheckPlanActions;
}) {
  const supplierName = useSupplierName();
  if (!parameterCanBeMapped(row)) return null;
  return (
    <Select
      aria-label={`InvenTree parameter for ${supplierName}'s ${row.digikey_name}`}
      data={parameterPickerOptions(row, parameterTemplates)}
      value={parameterPickerValue(row)}
      onChange={(value) =>
        actions.pickParameterTemplate(row.digikey_parameter_id as number, parameterTemplatePickFromPickerValue(value))
      }
      searchable
      allowDeselect={false}
      limit={PICKER_OPTIONS_SHOWN_AT_ONCE}
      nothingFoundMessage='No template matches'
      disabled={disabled}
      size='xs'
      w={220}
      autoComplete='off'
      spellCheck={false}
      data-check-parameter-picker={row.digikey_parameter_id ?? ''}
    />
  );
}

function StatusBadge({ row }: { row: ParameterCheck }) {
  const supplierName = useSupplierName();
  return (
    <Badge
      size='sm'
      variant='light'
      color={PARAMETER_CHECK_STATUS_COLORS[row.status]}
      title={inSupplierWording(PARAMETER_CHECK_STATUS_EXPLANATIONS[row.status], supplierName)}
    >
      {PARAMETER_CHECK_STATUS_TITLES[row.status]}
    </Badge>
  );
}

function OfferedParameterRows({
  rows,
  form,
  parameterTemplates,
  disabled,
  actions,
}: {
  rows: ParameterCheck[];
  form: CheckForm;
  parameterTemplates: readonly ParameterTemplate[] | null;
  disabled: boolean;
  actions: CheckPlanActions;
}) {
  const supplierName = useSupplierName();
  if (rows.length === 0) {
    return (
      <Text size='xs' c='dimmed'>
        No parameter of this part differs from {supplierName} or is missing.
      </Text>
    );
  }
  return (
    <Table withRowBorders verticalSpacing={2}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th w={32} />
          <Table.Th>Parameter</Table.Th>
          <Table.Th>Now in InvenTree</Table.Th>
          <Table.Th>From {supplierName}</Table.Th>
          <Table.Th />
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {rows.map((row) => {
          const templateId = row.template!.parameter_template_id;
          const ticked = parameterRowIsTicked(row, form);
          const note = plannedParameterResolutionNote(row);
          return (
            <Table.Tr
              key={`${templateId}:${row.digikey_name}`}
              data-check-parameter={row.template!.name}
              data-check-parameter-status={row.status}
              data-check-parameter-ticked={ticked ? 'true' : 'false'}
            >
              <Table.Td>
                <Checkbox
                  aria-label={`Write ${row.template!.name}`}
                  checked={ticked}
                  disabled={disabled}
                  onChange={(event) => actions.tickParameter(templateId, event.currentTarget.checked)}
                  data-check-parameter-tick={row.template!.name}
                />
              </Table.Td>
              <Table.Td>
                <Group gap={6} wrap='nowrap'>
                  <Text size='sm'>{row.template!.name}</Text>
                  <StatusBadge row={row} />
                </Group>
                <Text size='xs' c='dimmed'>
                  from {supplierName}'s {row.digikey_name}
                  {note ? ` (${note})` : ''}
                </Text>
                {row.same_quantity_held_in && (
                  <Text size='xs' c='orange' data-check-parameter-same-quantity-held-in={row.same_quantity_held_in}>
                    {sameQuantityHeldInLine(row.same_quantity_held_in)}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>
                <Text size='sm' c={row.status === 'fill' ? 'dimmed' : undefined} data-check-parameter-current='true'>
                  {currentValueShown(row)}
                </Text>
              </Table.Td>
              <Table.Td>
                <Text size='sm' fw={500} data-check-parameter-digikey='true'>
                  {digikeyValueShown(row)}
                </Text>
              </Table.Td>
              <Table.Td>
                <ParameterTemplatePicker
                  row={row}
                  parameterTemplates={parameterTemplates}
                  disabled={disabled}
                  actions={actions}
                />
              </Table.Td>
            </Table.Tr>
          );
        })}
      </Table.Tbody>
    </Table>
  );
}

function CollapsedParameterRows({
  title,
  rows,
  parameterTemplates,
  disabled,
  actions,
  dataName,
}: {
  title: string;
  rows: ParameterCheck[];
  parameterTemplates: readonly ParameterTemplate[] | null;
  disabled: boolean;
  actions: CheckPlanActions;
  dataName: string;
}) {
  const [shown, setShown] = useState(false);
  if (rows.length === 0) return null;
  return (
    <Stack gap={4}>
      <Button
        variant='subtle'
        size='compact-xs'
        onClick={() => setShown((wasShown) => !wasShown)}
        style={{ alignSelf: 'flex-start' }}
        data-check-parameters-toggle={dataName}
      >
        {shown ? '▾' : '▸'} {rows.length} {title}
      </Button>
      {shown && (
        <Stack gap={6} data-check-parameters-group={dataName}>
          {rows.map((row) => (
            <Group
              key={`${row.digikey_parameter_id}:${row.digikey_name}`}
              gap='xs'
              wrap='nowrap'
              data-check-parameter-other={row.digikey_name}
              data-check-parameter-status={row.status}
            >
              <Stack gap={0} style={{ flexGrow: 1 }}>
                <Text size='sm'>
                  {row.template ? `${row.template.name}: ` : `${row.digikey_name}: `}
                  {row.status === 'same' ? currentValueShown(row) : row.digikey_value || '(empty)'}
                </Text>
                {row.skip_reason && (
                  <Text size='xs' c='dimmed'>
                    {row.skip_reason}
                  </Text>
                )}
              </Stack>
              <ParameterTemplatePicker
                row={row}
                parameterTemplates={parameterTemplates}
                disabled={disabled}
                actions={actions}
              />
            </Group>
          ))}
        </Stack>
      )}
    </Stack>
  );
}

function PhotoRow({
  plan,
  form,
  disabled,
  actions,
}: {
  plan: PartCheckPlan;
  form: CheckForm;
  disabled: boolean;
  actions: CheckPlanActions;
}) {
  const supplierName = useSupplierName();
  const photo = plan.photo;
  if (photo.status === 'unavailable') {
    return (
      <Text size='xs' c='dimmed' data-check-photo='unavailable'>
        Photo: {photo.reason ?? `no ${supplierName} photo to offer.`}
      </Text>
    );
  }
  const ticked = photoIsTicked(photo, form);
  return (
    <Group gap='sm' align='center' data-check-photo={photo.status} data-check-photo-ticked={ticked ? 'true' : 'false'}>
      <Checkbox
        label={
          photo.status === 'add'
            ? `Add ${supplierName}'s photo as the part image`
            : `Replace the part image with ${supplierName}'s photo`
        }
        checked={ticked}
        disabled={disabled}
        onChange={(event) => actions.changeForm({ photoTicked: event.currentTarget.checked })}
        data-check-photo-tick='true'
      />
      {photo.current_image_url && <Image src={photo.current_image_url} alt='Current part image' h={48} w='auto' fit='contain' />}
      {photo.digikey_photo_url && <Image src={photo.digikey_photo_url} alt={`${supplierName}'s photo`} h={48} w='auto' fit='contain' />}
    </Group>
  );
}

function PartCheckSection({
  plan,
  form,
  parameterTemplates,
  disabled,
  actions,
}: {
  plan: PartCheckPlan;
  form: CheckForm;
  parameterTemplates: readonly ParameterTemplate[] | null;
  disabled: boolean;
  actions: CheckPlanActions;
}) {
  const supplierName = useSupplierName();
  const groups = partCheckRowGroups(plan.parameters);
  const categoryParameters = categoryParametersAsTicked(plan, form);
  return (
    <Stack gap='xs' data-part-check='true'>
      <Text size='sm' fw={600}>
        Part parameters compared with {supplierName}
      </Text>
      <OfferedParameterRows
        rows={groups.offered}
        form={form}
        parameterTemplates={parameterTemplates}
        disabled={disabled}
        actions={actions}
      />
      <CollapsedParameterRows
        title='already the same'
        rows={groups.same}
        parameterTemplates={parameterTemplates}
        disabled={disabled}
        actions={actions}
        dataName='same'
      />
      <CollapsedParameterRows
        title='not offered (no template or no certain value)'
        rows={groups.notOffered}
        parameterTemplates={parameterTemplates}
        disabled={disabled}
        actions={actions}
        dataName='not-offered'
      />
      {categoryParameters && (
        <CategoryParametersSection
          plan={categoryParameters}
          inputs={checkCategoryParameterInputsOf(form)}
          disabled={disabled}
          supplierName={supplierName}
          actions={{
            typeValue: (parameterTemplateId, text) =>
              actions.changeForm({
                categoryParameterTexts: { ...form.categoryParameterTexts, [parameterTemplateId]: text },
              }),
            leaveMissingEmpty: (leave) => actions.changeForm({ leaveMissingParametersEmpty: leave }),
          }}
        />
      )}
      <PhotoRow plan={plan} form={form} disabled={disabled} actions={actions} />
    </Stack>
  );
}

function MissingPermissions({ permissions }: { permissions: string[] }) {
  const supplierName = useSupplierName();
  return (
    <Stack gap={0} data-missing-permissions={permissions.join(' ')}>
      <Text size='sm'>Missing InvenTree permissions; an admin can grant them:</Text>
      {permissions.map((permission) => (
        <Text key={permission} size='sm' fw={600}>
          {missingPermissionText(permission, supplierName)}
        </Text>
      ))}
    </Stack>
  );
}

export function CheckPlanPanel({
  plan,
  check,
  blockingReason,
  parameterTemplates,
  lookupInProgress,
  actions,
}: {
  plan: CheckPlan;
  check: ScanCheck;
  /** What keeps Apply disabled (checkDecision's reason), or null. */
  blockingReason: string | null;
  parameterTemplates: readonly ParameterTemplate[] | null;
  lookupInProgress: boolean;
  actions: CheckPlanActions;
}) {
  const applying = check.status === 'queued' || check.status === 'checking';
  const disabled = applying || lookupInProgress;
  const applyTitle = plan.mode === 'stock_check' ? 'Record count' : 'Apply ticked changes';
  return (
    <Stack gap='sm' data-check-panel={plan.mode} data-check-status={check.status}>
      <IdentifiedPartLine plan={plan} />
      {plan.blocked_reason && (
        <Alert color='orange' variant='light' title='This bag cannot be checked' data-check-blocked-reason='true'>
          <Stack gap='xs'>
            <Text size='sm'>{plan.blocked_reason}</Text>
            {plan.offer_receive && (
              <Group>
                <Button size='xs' onClick={actions.switchToReceive} disabled={disabled} data-check-switch-to-receive='true'>
                  Switch this card to Receive
                </Button>
              </Group>
            )}
          </Stack>
        </Alert>
      )}
      {plan.missing_permissions.length > 0 && (
        <Alert color='red' variant='light' title='Permission needed to apply'>
          <MissingPermissions permissions={plan.missing_permissions} />
        </Alert>
      )}
      {plan.stock_check && (
        <>
          {plan.stock_check.blocked_reason && !plan.blocked_reason && (
            <Alert color='orange' variant='light' title='Nothing to count' data-check-blocked-reason='true'>
              <Text size='sm'>{plan.stock_check.blocked_reason}</Text>
            </Alert>
          )}
          <StockCheckSection plan={plan.stock_check} form={check.form} disabled={disabled} actions={actions} />
        </>
      )}
      {plan.part_check && !plan.blocked_reason && (
        <PartCheckSection
          plan={plan.part_check}
          form={check.form}
          parameterTemplates={parameterTemplates}
          disabled={disabled}
          actions={actions}
        />
      )}
      {!plan.blocked_reason && plan.part && (
        <Stack gap={4}>
          {blockingReason && (
            <Text size='sm' c='orange' data-check-apply-blocker='true'>
              {blockingReason}
            </Text>
          )}
          <Group>
            <Button
              disabled={disabled || blockingReason !== null}
              loading={applying}
              onClick={actions.apply}
              data-check-apply={plan.mode}
            >
              {applyTitle}
            </Button>
          </Group>
        </Stack>
      )}
    </Stack>
  );
}

/** The answer to the card's last check when nothing was written, shown above its identification. */
export function CheckAnswerNotice({
  response,
  requestErrorMessage,
}: {
  response: CheckResponse | null;
  requestErrorMessage: string | null;
}) {
  return (
    <>
      {response && response.outcome !== 'counted' && response.outcome !== 'checked' && (
        <Alert
          color={checkOutcomePresentation(response.outcome).color}
          variant='light'
          title={checkOutcomePresentation(response.outcome).title}
          data-check-answer={response.outcome}
        >
          <Stack gap={4}>
            <Text size='sm'>{response.message}</Text>
            <Text size='sm'>Nothing was written.</Text>
            {response.outcome === 'permission_denied' && <MissingPermissions permissions={response.missing_permissions ?? []} />}
          </Stack>
        </Alert>
      )}
      {requestErrorMessage && (
        <Alert color='red' title='The check request failed' data-check-request-error='true'>
          <Text size='sm'>{requestErrorMessage}</Text>
          <Text size='sm'>
            The card is unchanged; press the button again to retry. If the request did reach InvenTree, the retry
            shows what it wrote; a retry never writes twice.
          </Text>
        </Alert>
      )}
    </>
  );
}

/** What a written check changed: the count before and after, or each parameter and the photo. */
export function CheckedDetails({ response }: { response: CheckResponse }) {
  const supplierName = useSupplierName();
  const presentation = checkOutcomePresentation(response.outcome);
  const changed = response.parameters_changed ?? [];
  const notChanged = response.parameters_not_changed ?? [];
  return (
    <Alert color='green' variant='light' title={presentation.title} data-check-result={response.outcome}>
      <Stack gap={2}>
        <Text size='sm'>{response.message}</Text>
        {response.count && (
          <Text
            size='sm'
            data-check-quantity-before={response.count.quantity_before ?? ''}
            data-check-quantity-after={response.count.quantity_after ?? ''}
          >
            Before {response.count.quantity_before ?? '?'}, now {response.count.quantity_after ?? '?'}
            {response.count.stock_item.web_url && (
              <>
                {' · '}
                <Anchor href={response.count.stock_item.web_url} target='_blank' rel='noreferrer' size='sm'>
                  stock item
                </Anchor>
              </>
            )}
          </Text>
        )}
        {changed.map((row) => (
          <Text key={`changed:${row.template.parameter_template_id}`} size='sm' data-check-changed={row.template.name}>
            {parameterChangedLine(row)}
          </Text>
        ))}
        {notChanged.map((row) => (
          <Text
            key={`not-changed:${row.template?.parameter_template_id ?? row.digikey_name}`}
            size='sm'
            c='orange'
            data-check-not-changed={row.template?.name ?? row.digikey_name}
          >
            {row.template?.name ?? row.digikey_name} not changed: {row.reason}
          </Text>
        ))}
        {recordedRowsToList(response.category_parameters).map((row) => (
          <Text
            key={`category:${row.parameter_template_id}`}
            size='sm'
            data-check-category-parameter={row.name}
            data-check-category-parameter-source={row.source}
          >
            {recordedCategoryParameterLine(row)}
          </Text>
        ))}
        {response.photo_attached && (
          <Text size='sm' data-check-photo-attached='true'>
            {response.photo_action === 'replace'
              ? `The part image was replaced with ${supplierName}'s photo.`
              : `${supplierName}'s photo was added as the part image.`}
          </Text>
        )}
        {(response.notices ?? []).map((notice) => (
          <Text key={notice} size='sm' c='orange' data-check-notice='true'>
            {notice}
          </Text>
        ))}
        {storedPricesLines(response.supplier_prices).map((line) => (
          <Text key={`prices:${line}`} size='sm' c='dimmed' data-check-prices='true'>
            {line}
          </Text>
        ))}
        {response.part?.web_url && (
          <Anchor href={response.part.web_url} target='_blank' rel='noreferrer' size='sm'>
            Open the part
          </Anchor>
        )}
      </Stack>
    </Alert>
  );
}
