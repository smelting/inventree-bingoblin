/**
 * The receive part of a card whose identification is final (decisions 1 to 9 of milestone 3): what the receive would
 * create and what it reuses, the variant and category questions, the quantity and location, the earlier receipts of
 * this bag, and the Receive button with every reason it is disabled. Nothing is written until Receive is pressed; the
 * panel only reads the card's state and hands every change to its actions.
 *
 * A bag already received leads with its earlier stock items (to adjust or check out there); receiving it again is the
 * secondary "Receive again anyway" button. A plan the server blocked shows why, and Receive stays disabled.
 *
 * A new part's supplier (DigiKey, LCSC or Mouser) parameters are listed as the InvenTree parameters they fill, then a collapsed list of the ones
 * that will not be filled, with why and a template picker for each one that can be mapped. A pick re-identifies the
 * card and is remembered only when the bag is received.
 *
 * A card from a manufacturer part number search adds no supplier part unless the user ticks one of the "Also add
 * <supplier> <SKU> as a supplier part" options; each tick re-identifies the card so the plan says what it would create.
 */
import { Alert, Anchor, Badge, Button, Checkbox, Group, Image, Select, Stack, Table, Text, TextInput } from '@mantine/core';
import React, { useState } from 'react';

import { CategoryParametersSection } from './CategoryParametersSection.tsx';
import { recordedCategoryParameterLine, recordedRowsToList } from './categoryParameterForm.ts';
import { ExistingStockHint } from './ExistingStockHint.tsx';
import type { IdentifyResponse } from './identifyEndpoint.ts';
import { inSupplierWording, useSupplierName } from './supplierWording.ts';
import type {
  ParameterTemplate,
  PartCategory,
  PreviousReceipt,
  ReceivePlan,
  ReceivePlanMpnSupplierPartOption,
  ReceiveResponse,
  StockLocation,
} from './receiveEndpoint.ts';
import {
  type PickerListings,
  categoryParameterInputsOf,
  categoryParametersOfChosenCategory,
  chosenCategoryId,
  chosenCategoryIsTheEarlierChoice,
  chosenLocationId,
  planNeedsCategory,
  quantityTextShown,
  receiveBlockers,
  starterCategorySuggestionAwaitingConfirmation,
} from './receiveForm.ts';
import {
  leftOutEmptyParametersLine,
  notFilledSummary,
  provisionalParametersLine,
  parameterCanBeMapped,
  parameterPickerOptions,
  parameterPickerValue,
  parameterTemplatePickFromPickerValue,
  parameterValueAsInvenTreeShowsIt,
  planParameterGroups,
  plannedParameterResolutionNote,
  receivedParametersLine,
} from './partParameterPresentation.ts';
import { planPhotoLine, receivedDetailLines } from './partPhotoPresentation.ts';
import { storedPricesLines } from './pricing.ts';
import { missingPermissionText, receiveOutcomePresentation } from './receiveOutcomePresentation.ts';
import type { ReceiveForm, ScanReceive } from './receiveQueue.ts';
import type { ScannedLabel } from './scanEndpoint.ts';
import { variantPickerQuestion } from './tiLabel.ts';

export const PICKER_OPTIONS_SHOWN_AT_ONCE = 100;

export type ReceivePlanActions = {
  changeForm: (formChange: Partial<ReceiveForm>) => void;
  pickVariant: (digikeyProductNumber: string) => void;
  /** templateId null = skip it always; undefined = drop this card's pick. */
  pickParameterTemplate: (digikeyParameterId: number, templateId: number | null | undefined) => void;
  /** Manufacturer part number search: ticks or unticks one "also add as a supplier part" option. */
  tickMpnSupplierPart: (optionKey: string, ticked: boolean) => void;
  receive: (receiveDuplicateAnyway: boolean) => void;
};

function NewTabLink({ url, children }: { url: string | null | undefined; children: React.ReactNode }) {
  if (!url) return <>{children}</>;
  return (
    <Anchor href={url} target='_blank' rel='noreferrer'>
      {children}
    </Anchor>
  );
}

function CreateOrReuseBadge({ willCreate }: { willCreate: boolean }) {
  return willCreate ? (
    <Badge color='blue' variant='light' size='sm'>
      will be created
    </Badge>
  ) : (
    <Badge color='green' variant='light' size='sm'>
      exists, reused
    </Badge>
  );
}

function PlanRow({
  rowName,
  title,
  willCreate,
  children,
}: {
  rowName: string;
  title: string;
  willCreate: boolean;
  children: React.ReactNode;
}) {
  return (
    <Table.Tr data-receive-plan-row={rowName} data-will-create={willCreate ? 'true' : 'false'}>
      <Table.Td w={180}>
        <Text c='dimmed' size='sm'>
          {title}
        </Text>
      </Table.Td>
      <Table.Td w={140}>
        <CreateOrReuseBadge willCreate={willCreate} />
      </Table.Td>
      <Table.Td>{children}</Table.Td>
    </Table.Tr>
  );
}

function CreatedAndReusedTable({ plan }: { plan: ReceivePlan }) {
  const supplierName = useSupplierName();
  const existingSupplierPart = plan.supplier_part.existing;
  return (
    <Table withRowBorders={false} verticalSpacing={2} data-receive-plan={plan.kind}>
      <Table.Tbody>
        <PlanRow rowName='manufacturer' title='Manufacturer' willCreate={plan.manufacturer.will_create}>
          <NewTabLink url={plan.manufacturer.company?.web_url}>
            <Text size='sm' fw={500}>
              {plan.manufacturer.company?.name ?? plan.manufacturer.name}
            </Text>
          </NewTabLink>
        </PlanRow>
        <PlanRow rowName='part' title='Part' willCreate={plan.kind === 'new_part'}>
          {plan.part ? (
            <NewTabLink url={plan.part.web_url}>
              <Text size='sm' fw={500}>
                {plan.part.full_name || plan.part.name}
              </Text>
            </NewTabLink>
          ) : (
            <Stack gap={0}>
              <Text size='sm' fw={500}>
                {plan.proposed_part?.name}
              </Text>
              <Text size='xs' c='dimmed'>
                {plan.proposed_part?.description}
              </Text>
            </Stack>
          )}
        </PlanRow>
        <PlanRow rowName='manufacturer_part' title='Manufacturer part' willCreate={plan.manufacturer_part.will_create}>
          <NewTabLink url={plan.manufacturer_part.existing?.web_url}>
            <Text size='sm'>{plan.manufacturer_part.manufacturer_part_number}</Text>
          </NewTabLink>
        </PlanRow>
        {!plan.mpn_search && (
        <PlanRow rowName='supplier_part' title={`${supplierName} supplier part`} willCreate={plan.supplier_part.will_create}>
          <NewTabLink url={existingSupplierPart?.web_url}>
            <Text size='sm'>
              {plan.variant_choice_needed
                ? 'which variant: see below'
                : [existingSupplierPart?.sku ?? plan.supplier_part.sku, plan.supplier_part.packaging]
                    .filter(Boolean)
                    .join(' · ')}
            </Text>
          </NewTabLink>
        </PlanRow>
        )}
        {!plan.mpn_search && (
        <PlanRow rowName='digikey_supplier' title='Supplier company' willCreate={plan.digikey_supplier.will_create}>
          <NewTabLink url={plan.digikey_supplier.company?.web_url}>
            <Text size='sm'>{plan.digikey_supplier.company?.name ?? plan.digikey_supplier.name}</Text>
          </NewTabLink>
        </PlanRow>
        )}
        {plan.mpn_search?.supplier_part_options
          .filter((option) => option.will_be_created)
          .map((option) => (
            <PlanRow
              key={option.key}
              rowName='mpn_supplier_part'
              title={`${option.supplier} supplier part`}
              willCreate={true}
            >
              <Text size='sm'>
                {[option.sku, option.packaging].filter(Boolean).join(' · ')}
                {option.supplier_company ? '' : ` (and the ${option.supplier} supplier company)`}
              </Text>
            </PlanRow>
          ))}
      </Table.Tbody>
    </Table>
  );
}

function mpnSupplierPartOptionStatusText(option: ReceivePlanMpnSupplierPartOption): string | null {
  if (option.status === 'exists') return 'already on this part';
  if (option.status === 'blocked') return option.message;
  return option.supplier_company ? null : `creates the ${option.supplier} supplier company too`;
}

/**
 * Where a manufacturer part number search's card data comes from, and one unticked checkbox per supplier part number
 * of the chosen manufacturer: the bag has no supplier origin, so none is added unless ticked.
 */
function MpnSupplierPartOptions({
  plan,
  actions,
  disabled,
}: {
  plan: ReceivePlan;
  actions: ReceivePlanActions;
  disabled: boolean;
}) {
  const mpnSearch = plan.mpn_search;
  if (!mpnSearch) return null;
  return (
    <Stack gap={4} data-mpn-supplier-part-options={mpnSearch.supplier_part_options.length}>
      <Text size='sm' fw={600}>
        No supplier origin: no supplier part is added unless you tick one.
      </Text>
      {mpnSearch.supplier_part_options.length === 0 && (
        <Text size='xs' c='dimmed'>
          No supplier lists this manufacturer's part, so there is nothing to add.
        </Text>
      )}
      {mpnSearch.supplier_part_options.map((option) => {
        const statusText = mpnSupplierPartOptionStatusText(option);
        return (
          <Checkbox
            key={option.key}
            size='sm'
            checked={option.ticked}
            disabled={disabled || (option.status === 'exists' && !option.ticked)}
            onChange={(event) => actions.tickMpnSupplierPart(option.key, event.currentTarget.checked)}
            label={`Also add ${option.supplier} ${option.sku}${option.packaging ? ` (${option.packaging})` : ''} as a supplier part`}
            description={statusText ?? undefined}
            color={option.status === 'blocked' ? 'red' : undefined}
            wrapperProps={{
              'data-mpn-supplier-part-option': option.key,
              'data-mpn-supplier-part-status': option.status,
            }}
          />
        );
      })}
    </Stack>
  );
}

function PlanPhotoNote({ plan, identify }: { plan: ReceivePlan; identify: IdentifyResponse }) {
  const line = planPhotoLine(plan, identify);
  if (!line) return null;
  return (
    <Group gap='xs' wrap='nowrap' data-receive-plan-photo='true'>
      {line.thumbnailUrl && (
        <Image src={line.thumbnailUrl} alt='' referrerPolicy='no-referrer' h={28} w={28} fit='contain' />
      )}
      <Text size='xs' c='dimmed'>
        {line.text}
      </Text>
    </Group>
  );
}

function VariantPicker({
  plan,
  label,
  actions,
  disabled,
}: {
  plan: ReceivePlan;
  label: ScannedLabel | null;
  actions: ReceivePlanActions;
  disabled: boolean;
}) {
  const supplierName = useSupplierName();
  return (
    <Stack gap={4} data-variant-picker='true'>
      <Text size='sm' fw={600}>
        {variantPickerQuestion(supplierName, label)}
      </Text>
      <Group gap='xs'>
        {plan.variant_options.map((option) => (
          <Button
            key={option.digikey_product_number}
            variant='default'
            size='compact-sm'
            disabled={disabled}
            onClick={() => actions.pickVariant(option.digikey_product_number)}
            data-variant-option={option.digikey_product_number}
          >
            {option.digikey_product_number}
            {option.package_type_name ? ` (${option.package_type_name})` : ''}
          </Button>
        ))}
      </Group>
    </Stack>
  );
}

function PlanParametersSection({
  plan,
  parameterTemplates,
  disabled,
  actions,
}: {
  plan: ReceivePlan;
  parameterTemplates: readonly ParameterTemplate[] | null;
  disabled: boolean;
  actions: ReceivePlanActions;
}) {
  const supplierName = useSupplierName();
  const [notFilledShown, setNotFilledShown] = useState(false);
  const { filled, notFilled } = planParameterGroups(plan);
  if (filled.length === 0 && notFilled.length === 0) return null;
  return (
    <Stack gap={4} data-plan-parameters='true'>
      <Text size='sm' fw={600}>
        Part parameters from {supplierName}
      </Text>
      {provisionalParametersLine(plan) && (
        <Text size='xs' c='dimmed' data-plan-parameters-provisional='true'>
          {provisionalParametersLine(plan)}
        </Text>
      )}
      {filled.length === 0 && (
        <Text size='xs' c='dimmed'>
          None of {supplierName}'s parameters fill an InvenTree parameter yet.
        </Text>
      )}
      {filled.length > 0 && (
        <Table withRowBorders={false} verticalSpacing={0}>
          <Table.Tbody>
            {filled.map((parameter) => (
              <Table.Tr
                key={`${parameter.digikey_parameter_id}:${parameter.digikey_name}`}
                data-plan-parameter={parameter.template?.name ?? ''}
                data-plan-parameter-value={parameter.value ?? ''}
                data-plan-parameter-shown-as={parameterValueAsInvenTreeShowsIt(parameter)}
                data-plan-parameter-resolution={parameter.resolution}
              >
                <Table.Td w={180}>
                  <Text size='sm'>{parameter.template?.name}</Text>
                </Table.Td>
                <Table.Td>
                  <Text size='sm' fw={500}>
                    {parameterValueAsInvenTreeShowsIt(parameter)}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size='xs' c='dimmed'>
                    from {supplierName}'s {parameter.digikey_name}
                    {plannedParameterResolutionNote(parameter) ? ` (${plannedParameterResolutionNote(parameter)})` : ''}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      {notFilled.length > 0 && (
        <Stack gap={4}>
          <Button
            variant='subtle'
            size='compact-xs'
            onClick={() => setNotFilledShown((shown) => !shown)}
            style={{ alignSelf: 'flex-start' }}
            data-plan-parameters-not-filled-toggle={notFilled.length}
          >
            {notFilledShown ? '▾' : '▸'} {notFilledSummary(notFilled.length, supplierName)}
          </Button>
          {notFilledShown && (
            <Stack gap={6} data-plan-parameters-not-filled='true'>
              {notFilled.map((parameter) => (
                <Group
                  key={`${parameter.digikey_parameter_id}:${parameter.digikey_name}`}
                  gap='xs'
                  wrap='nowrap'
                  align='center'
                  data-plan-parameter-not-filled={parameter.digikey_parameter_id ?? ''}
                  data-plan-parameter-digikey-name={parameter.digikey_name}
                  data-plan-parameter-resolution={parameter.resolution}
                >
                  <Stack gap={0} style={{ flexGrow: 1 }}>
                    <Text size='sm'>
                      {parameter.digikey_name}: {parameter.digikey_value || '(empty)'}
                    </Text>
                    <Text size='xs' c='dimmed' data-plan-parameter-skip-reason='true'>
                      {parameter.skip_reason}
                    </Text>
                  </Stack>
                  {parameterCanBeMapped(parameter) && (
                    <Select
                      aria-label={`InvenTree parameter for ${supplierName}'s ${parameter.digikey_name}`}
                      data={parameterPickerOptions(parameter, parameterTemplates)}
                      value={parameterPickerValue(parameter)}
                      onChange={(value) =>
                        actions.pickParameterTemplate(
                          parameter.digikey_parameter_id as number,
                          parameterTemplatePickFromPickerValue(value),
                        )
                      }
                      searchable
                      allowDeselect={false}
                      limit={PICKER_OPTIONS_SHOWN_AT_ONCE}
                      nothingFoundMessage='No template matches'
                      disabled={disabled}
                      size='xs'
                      w={240}
                      autoComplete='off'
                      spellCheck={false}
                      data-plan-parameter-picker={parameter.digikey_parameter_id ?? ''}
                    />
                  )}
                </Group>
              ))}
            </Stack>
          )}
        </Stack>
      )}
    </Stack>
  );
}

type PickerOption = { value: string; label: string; disabled: boolean };

function categoryOptions(categories: readonly PartCategory[] | null, plan: ReceivePlan): PickerOption[] {
  const listed = categories ?? [];
  const plannedCategories = [plan.category.category, plan.category.starter_suggestion?.category ?? null].filter(
    (category): category is PartCategory => category !== null,
  );
  const missingFromListing = plannedCategories.filter(
    (planned, index) =>
      !listed.some((category) => category.category_id === planned.category_id) &&
      plannedCategories.findIndex((other) => other.category_id === planned.category_id) === index,
  );
  const all = [...missingFromListing, ...listed];
  return all.map((category) => ({
    value: String(category.category_id),
    label: category.structural ? `${category.pathstring} (structural)` : category.pathstring,
    disabled: category.structural,
  }));
}

export function stockLocationOptions(locations: readonly StockLocation[] | null): PickerOption[] {
  return (locations ?? []).map((location) => ({
    value: String(location.location_id),
    label: location.structural ? `${location.pathstring} (structural)` : location.pathstring,
    disabled: location.structural,
  }));
}

function idFromPicker(value: string | null): number | null {
  return value === null || value === '' ? null : Number(value);
}

function CategoryPicker({
  plan,
  form,
  categories,
  disabled,
  actions,
  afterPick,
}: {
  plan: ReceivePlan;
  form: ReceiveForm;
  categories: readonly PartCategory[] | null;
  disabled: boolean;
  actions: ReceivePlanActions;
  afterPick: () => void;
}) {
  const suggestion = starterCategorySuggestionAwaitingConfirmation(form, plan);
  const categoryId = chosenCategoryId(form, plan) ?? suggestion?.category_id ?? null;
  const isTheEarlierChoice = chosenCategoryIsTheEarlierChoice(form, plan);
  const remembered = plan.category.remembered_choice;
  const digikeyCategory = plan.category.digikey_category;
  const supplierName = useSupplierName();
  return (
    <Stack
      gap={2}
      data-category-picker='true'
      data-category-is-earlier-choice={isTheEarlierChoice ? 'true' : 'false'}
      data-category-is-starter-suggestion={suggestion ? 'true' : 'false'}
    >
      <Group gap='xs' align='end'>
        <Select
          label='InvenTree category for the new part'
          placeholder={categories === null ? 'Loading categories…' : 'Search categories'}
          data={categoryOptions(categories, plan)}
          value={categoryId === null ? null : String(categoryId)}
          onChange={(value) => {
            actions.changeForm({ pickedCategoryId: idFromPicker(value) });
            afterPick();
          }}
          searchable
          limit={PICKER_OPTIONS_SHOWN_AT_ONCE}
          nothingFoundMessage='No category matches'
          allowDeselect={false}
          disabled={disabled}
          autoComplete='off'
          spellCheck={false}
          style={{ flexGrow: 1 }}
          data-receive-category-input='true'
        />
        {isTheEarlierChoice && (
          <Badge color='grape' variant='light' mb={6} data-category-earlier-choice-badge='true'>
            your earlier choice
          </Badge>
        )}
        {suggestion && (
          <Badge color='teal' variant='light' mb={6} data-category-starter-suggestion-badge='true'>
            suggested by starter categories
          </Badge>
        )}
        {suggestion && (
          <Button
            size='xs'
            mb={4}
            disabled={disabled}
            onClick={() => {
              actions.changeForm({ pickedCategoryId: suggestion.category_id });
              afterPick();
            }}
            data-category-confirm-suggestion='true'
          >
            Use it
          </Button>
        )}
      </Group>
      <Text size='xs' c='dimmed'>
        {digikeyCategory ? `${supplierName} category: ${digikeyCategory.name}. ` : ''}
        {isTheEarlierChoice
          ? `Picked earlier${remembered?.chosen_by_username ? ` by ${remembered.chosen_by_username}` : ''}${
              remembered?.chosen_at ? ` on ${remembered.chosen_at.slice(0, 10)}` : ''
            }; change it if this part belongs elsewhere.`
          : suggestion
            ? `The starter leaf ${plan.category.starter_suggestion?.starter_leaf_path} lists this ${supplierName} category; press Use it or pick another. Your pick is remembered when the bag is received.`
            : digikeyCategory
              ? `Your pick is remembered for this ${supplierName} category when the bag is received.`
            : ''}
      </Text>
    </Stack>
  );
}

function LocationOverridePicker({
  form,
  pageLocationId,
  locations,
  disabled,
  actions,
  afterPick,
}: {
  form: ReceiveForm;
  pageLocationId: number | null;
  locations: readonly StockLocation[] | null;
  disabled: boolean;
  actions: ReceivePlanActions;
  afterPick: () => void;
}) {
  const pageLocation = locations?.find((location) => location.location_id === pageLocationId);
  return (
    <Select
      label='Stock location for this bag'
      placeholder={pageLocation ? `Page location: ${pageLocation.pathstring}` : 'No page location chosen'}
      data={stockLocationOptions(locations)}
      value={form.locationOverrideId === null ? null : String(form.locationOverrideId)}
      onChange={(value) => {
        actions.changeForm({ locationOverrideId: idFromPicker(value) });
        afterPick();
      }}
      searchable
      clearable
      limit={PICKER_OPTIONS_SHOWN_AT_ONCE}
      nothingFoundMessage='No location matches'
      disabled={disabled}
      autoComplete='off'
      spellCheck={false}
      style={{ flexGrow: 1 }}
      data-receive-location-override-input='true'
    />
  );
}

function PreviousReceiptsList({ receipts }: { receipts: PreviousReceipt[] }) {
  return (
    <Stack gap='xs'>
      {receipts.map((receipt, index) => {
        const stockItem = receipt.stock_item;
        const facts = [
          stockItem ? `${stockItem.quantity} pcs` : 'stock item no longer exists',
          stockItem?.location?.pathstring ?? (stockItem ? 'no location' : null),
          stockItem?.batch ? `lot ${stockItem.batch}` : null,
          receipt.received_at ? receipt.received_at.slice(0, 16).replace('T', ' ') : null,
          receipt.received_by_username ? `by ${receipt.received_by_username}` : null,
        ].filter(Boolean);
        return (
          <Group
            key={stockItem?.stock_item_id ?? `receipt-${index}`}
            justify='space-between'
            wrap='nowrap'
            data-previous-receipt={stockItem?.stock_item_id ?? ''}
          >
            <Text size='sm'>{facts.join(' · ')}</Text>
            {stockItem?.web_url && (
              <Button
                component='a'
                href={stockItem.web_url}
                target='_blank'
                rel='noreferrer'
                size='xs'
                data-open-previous-stock-item={stockItem.stock_item_id}
              >
                Open stock item to adjust or check out
              </Button>
            )}
          </Group>
        );
      })}
    </Stack>
  );
}

function ReceiveAnswerAlert({ response }: { response: ReceiveResponse }) {
  const supplierName = useSupplierName();
  const presentation = receiveOutcomePresentation(response.outcome, supplierName);
  return (
    <Alert
      color={presentation.color}
      variant='light'
      title={presentation.title}
      data-receive-answer={response.outcome}
    >
      <Stack gap={4}>
        <Text size='sm'>{response.message}</Text>
        {response.outcome === 'not_receivable' && (
          <Text size='sm'>Nothing was written. The card now shows the identification as it is now.</Text>
        )}
        {response.outcome === 'receive_failed' && (
          <Text size='sm'>Nothing was written. Press Receive to try again, or tell an admin if it keeps failing.</Text>
        )}
        {response.outcome === 'permission_denied' && (
          <Stack gap={0} data-missing-permissions={(response.missing_permissions ?? []).join(' ')}>
            <Text size='sm'>Missing InvenTree permissions; an admin can grant them:</Text>
            {(response.missing_permissions ?? []).map((permission) => (
              <Text key={permission} size='sm' fw={600}>
                {missingPermissionText(permission, supplierName)}
              </Text>
            ))}
          </Stack>
        )}
      </Stack>
    </Alert>
  );
}

/** The answer to the card's last receive, shown above its identification (a not_receivable replaced it). */
export function ReceiveAnswerNotice({
  response,
  requestErrorMessage,
}: {
  response: ReceiveResponse | null;
  requestErrorMessage: string | null;
}) {
  return (
    <>
      {response && response.outcome !== 'received' && <ReceiveAnswerAlert response={response} />}
      {requestErrorMessage && (
        <Alert color='red' title='The receive request failed' data-receive-request-error='true'>
          <Text size='sm'>{requestErrorMessage}</Text>
          <Text size='sm'>
            The card is unchanged; press Receive to try again. If the request did reach InvenTree, the retry shows
            what it wrote; the bag is never received twice by a retry.
          </Text>
        </Alert>
      )}
    </>
  );
}

export function ReceivePlanPanel({
  identify,
  plan,
  receive,
  previousReceipts,
  pageLocationId,
  locations,
  categories,
  parameterTemplates,
  listings,
  lookupInProgress,
  actions,
  afterPick,
}: {
  identify: IdentifyResponse;
  plan: ReceivePlan;
  receive: ScanReceive;
  previousReceipts: PreviousReceipt[];
  pageLocationId: number | null;
  locations: readonly StockLocation[] | null;
  categories: readonly PartCategory[] | null;
  parameterTemplates: readonly ParameterTemplate[] | null;
  listings: PickerListings;
  lookupInProgress: boolean;
  actions: ReceivePlanActions;
  afterPick: () => void;
}) {
  const supplierName = useSupplierName();
  const receiving = receive.status === 'queued' || receive.status === 'receiving';
  const formDisabled = receiving || lookupInProgress;
  const blockers = receiveBlockers({ plan, form: receive.form, pageLocationId, listings, supplierName });
  const receiveDisabled = formDisabled || blockers.length > 0;
  const alreadyReceived = previousReceipts.length > 0;
  const labelQuantity = plan.quantity_from_label;
  const locationId = chosenLocationId(receive.form, pageLocationId);
  const categoryParameters = categoryParametersOfChosenCategory(receive.form, plan);
  const chosenLocationName = locations?.find((location) => location.location_id === locationId)?.pathstring ?? null;
  return (
    <Stack
      gap='sm'
      data-receive-panel={identify.outcome}
      data-receive-status={receive.status}
      data-receive-blockers={blockers.map((blocker) => blocker.code).join(' ')}
      data-already-received={alreadyReceived ? 'true' : 'false'}
    >
      {alreadyReceived && (
        <Alert color='orange' variant='light' title='This bag was already received' data-previous-receipts='true'>
          <Stack gap='xs'>
            <Text size='sm'>
              Rescanning a received bag usually means its stock needs adjusting or checking out. Open its stock item
              for that.
            </Text>
            <PreviousReceiptsList receipts={previousReceipts} />
          </Stack>
        </Alert>
      )}
      {plan.blocked_reason && (
        <Alert color='red' variant='light' title='This bag cannot be received' data-receive-blocked-reason='true'>
          <Text size='sm'>{plan.blocked_reason}</Text>
        </Alert>
      )}
      <CreatedAndReusedTable plan={plan} />
      <MpnSupplierPartOptions plan={plan} actions={actions} disabled={formDisabled} />
      <PlanPhotoNote plan={plan} identify={identify} />
      <PlanParametersSection
        plan={plan}
        parameterTemplates={parameterTemplates}
        disabled={formDisabled}
        actions={actions}
      />
      {plan.variant_choice_needed && <VariantPicker plan={plan} label={identify.label} actions={actions} disabled={formDisabled} />}
      {planNeedsCategory(plan) && (
        <CategoryPicker
          plan={plan}
          form={receive.form}
          categories={categories}
          disabled={formDisabled}
          actions={actions}
          afterPick={afterPick}
        />
      )}
      {categoryParameters && (
        <CategoryParametersSection
          plan={categoryParameters}
          inputs={categoryParameterInputsOf(receive.form)}
          disabled={formDisabled}
          supplierName={supplierName}
          actions={{
            typeValue: (parameterTemplateId, text) =>
              actions.changeForm({
                categoryParameterTexts: { ...receive.form.categoryParameterTexts, [parameterTemplateId]: text },
              }),
            leaveMissingEmpty: (leave) => actions.changeForm({ leaveMissingParametersEmpty: leave }),
          }}
        />
      )}
      <ExistingStockHint
        existingStock={plan.existing_stock}
        chosenLocationId={locationId}
        chosenLocationName={chosenLocationName}
        disabled={formDisabled}
        receiveInto={(intoLocationId) => actions.changeForm({ locationOverrideId: intoLocationId })}
      />
      <Group align='start' gap='sm'>
        <TextInput
          label='Quantity'
          description={labelQuantity === null ? 'not on the label' : `label says ${labelQuantity}`}
          value={quantityTextShown(receive.form, plan)}
          onChange={(event) => actions.changeForm({ quantityText: event.currentTarget.value })}
          inputMode='numeric'
          autoComplete='off'
          spellCheck={false}
          disabled={formDisabled}
          w={140}
          data-receive-quantity-input='true'
        />
        <LocationOverridePicker
          form={receive.form}
          pageLocationId={pageLocationId}
          locations={locations}
          disabled={formDisabled}
          actions={actions}
          afterPick={afterPick}
        />
      </Group>
      {plan.batch && (
        <Text size='xs' c='dimmed'>
          Batch (lot on the label): {plan.batch}
        </Text>
      )}
      {blockers.length > 0 && (
        <Stack gap={0} data-receive-blocker-list='true'>
          {blockers.map((blocker) => (
            <Text key={blocker.code} size='sm' c='orange' data-receive-blocker={blocker.code}>
              {blocker.text}
            </Text>
          ))}
        </Stack>
      )}
      <Group>
        {alreadyReceived ? (
          <Button
            variant='outline'
            color='orange'
            size='xs'
            disabled={receiveDisabled}
            loading={receiving}
            onClick={() => actions.receive(true)}
            data-receive-again-anyway='true'
          >
            Receive again anyway
          </Button>
        ) : (
          <Button
            disabled={receiveDisabled}
            loading={receiving}
            onClick={() => actions.receive(false)}
            data-receive-submit='true'
            data-receive-location-id={locationId ?? ''}
          >
            Receive
          </Button>
        )}
      </Group>
    </Stack>
  );
}

const CREATED_RECORD_NAMES_IN_A_SENTENCE: [keyof NonNullable<ReceiveResponse['created']>, string][] = [
  ['manufacturer', 'manufacturer'],
  ['part', 'part'],
  ['manufacturer_part', 'manufacturer part'],
  ['supplier_part', 'DigiKey supplier part'],
  ['digikey_supplier', 'supplier company'],
];

function createdRecordName(record: any): string {
  return record?.full_name || record?.name || record?.manufacturer_part_number || record?.sku || 'created';
}

/** The links on a received card's line: the stock item and its part, each in a new tab. */
export function ReceivedLinks({ stockItemUrl, partUrl }: { stockItemUrl: string | null; partUrl: string | null }) {
  return (
    <Group gap='sm' wrap='nowrap'>
      {stockItemUrl && (
        <Anchor href={stockItemUrl} target='_blank' rel='noreferrer' size='sm' data-received-stock-item-link='true'>
          stock item
        </Anchor>
      )}
      {partUrl && (
        <Anchor href={partUrl} target='_blank' rel='noreferrer' size='sm' data-received-part-link='true'>
          part
        </Anchor>
      )}
    </Group>
  );
}

/** What the receive created; everything not listed already existed and was reused. */
export function ReceivedDetails({ response }: { response: ReceiveResponse }) {
  const supplierName = useSupplierName();
  const foundByMpnSearch = response.identify?.label?.barcode_format === 'mpn_search';
  const created = CREATED_RECORD_NAMES_IN_A_SENTENCE.filter(
    ([key]) => response.created?.[key] && !(foundByMpnSearch && (key === 'supplier_part' || key === 'digikey_supplier')),
  );
  const otherCreatedSupplierParts = (response.created?.supplier_parts ?? []).filter(
    (each) => foundByMpnSearch || each.supplier_part_id !== response.created?.supplier_part?.supplier_part_id,
  );
  const otherCreatedSupplierCompanies = (response.created?.supplier_companies ?? []).filter(
    (each) => foundByMpnSearch || each.company_id !== response.created?.digikey_supplier?.company_id,
  );
  const parametersLine = receivedParametersLine(response, supplierName);
  const leftOutLine = leftOutEmptyParametersLine(response, supplierName);
  return (
    <Alert color='green' variant='light' title='Received' data-received-details='true'>
      <Stack gap={2}>
        <Text size='sm'>{response.message}</Text>
        {created.length + otherCreatedSupplierParts.length + otherCreatedSupplierCompanies.length === 0 && <Text size='sm'>Only the stock item was created; everything else was reused.</Text>}
        {parametersLine && (
          <Text
            size='sm'
            data-received-parameters-filled={(response.parameters_filled ?? []).length}
            data-received-parameters-skipped={(response.parameters_skipped ?? []).length}
          >
            {parametersLine}
          </Text>
        )}
        {leftOutLine && (
          <Text size='xs' c='dimmed' data-received-parameters-left-out-empty={(response.parameters_left_out_empty ?? []).length}>
            {leftOutLine}
          </Text>
        )}
        {recordedRowsToList(
          response.category_parameters,
          (response.parameters_left_out_empty ?? []).map((each) => each.parameter_template_id),
        ).map((row) => (
          <Text
            key={`category:${row.parameter_template_id}`}
            size='sm'
            data-received-category-parameter={row.name}
            data-received-category-parameter-source={row.source}
          >
            {recordedCategoryParameterLine(row)}
          </Text>
        ))}
        {receivedDetailLines(response).map((line) =>
          line.kind === 'part_photo_attached' ? (
            <Text key={`photo:${line.text}`} size='sm' data-received-part-photo='attached'>
              {line.text}
            </Text>
          ) : (
            <Text key={`notice:${line.text}`} size='sm' c='orange' data-received-notice='true'>
              {line.text}
            </Text>
          ),
        )}
        {storedPricesLines(response.supplier_prices).map((line) => (
          <Text key={`prices:${line}`} size='sm' c='dimmed' data-received-prices='true'>
            {line}
          </Text>
        ))}
        {otherCreatedSupplierParts.map((record) => (
          <Text key={`supplier_part:${record.supplier_part_id}`} size='sm' data-created-record='mpn_supplier_part'>
            Created {record.supplier.name} supplier part: <NewTabLink url={record.web_url}>{record.sku}</NewTabLink>
          </Text>
        ))}
        {otherCreatedSupplierCompanies.map((record) => (
          <Text key={`supplier_company:${record.company_id}`} size='sm' data-created-record='mpn_supplier_company'>
            Created supplier company: <NewTabLink url={record.web_url}>{record.name}</NewTabLink>
          </Text>
        ))}
        {created.map(([key, recordName]) => {
          const record: any = response.created![key];
          return (
            <Text key={key} size='sm' data-created-record={key}>
              Created {inSupplierWording(recordName, supplierName)}:{' '}
              <NewTabLink url={record?.web_url}>{createdRecordName(record)}</NewTabLink>
            </Text>
          );
        })}
      </Stack>
    </Alert>
  );
}
