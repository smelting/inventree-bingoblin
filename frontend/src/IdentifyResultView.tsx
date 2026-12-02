/**
 * One scan's identification by its supplier (DigiKey, LCSC or Mouser, named on the card by SupplierNameContext): the outcome
 * (final, a question, or blocking), the verified supplier identity, the manufacturer as InvenTree knows it, and every notice the server sent. A question's answer is handed to
 * onAnswer, which re-sends the scan with all answers so far; nothing is ever preselected. A final outcome with a
 * receive plan shows the receive panel the page passes in.
 *
 * A typed manufacturer part number shows its search first (MpnSearchPanel): what each supplier answered, the
 * manufacturers the exact MPN belongs to (picked by the user when there are several, never preselected), which
 * supplier product fills the card, and, when no supplier lists it, the manufacturer typed by hand.
 */
import { Alert, Anchor, Badge, Button, Checkbox, Group, Image, Radio, Stack, Table, Text, TextInput } from '@mantine/core';
import React, { useState } from 'react';

import {
  chosenValueOfRow,
  type ConflictRowPick,
  conflictResolutionsToSend,
  pickWithChoice,
  typedManufacturerPartNumberProblem,
  valueToConfirmOnTheBag,
} from './conflictResolutionForm.ts';
import type {
  ConflictResolutionChoice,
  DigiKeyCandidate,
  DigiKeyProduct,
  IdentifyAnswers,
  IdentifyResponse,
  InvenTreeCompany,
  InvenTreeConflict,
  IdentityConflict,
  ManufacturerOption,
  MpnManufacturerGroup,
  MpnSearchProduct,
  MpnSearchSection,
  MpnSourceSearch,
} from './identifyEndpoint.ts';
import type { ScanMode } from './checkEndpoint.ts';
import {
  digikeyRequestsLeftText,
  identifyMessageInMode,
  presentationOfOutcomeInMode,
} from './identifyOutcomePresentation.ts';
import { SupplierNameContext, messageNamingItsSupplier, supplierNameOfLabel, useSupplierName } from './supplierWording.ts';
import { type SupplierPrices, hiddenBreakCount, priceTableRows } from './pricing.ts';

export const MANUFACTURER_OPTIONS_SHOWN_BEFORE_FILTERING = 8;
export const MANUFACTURER_OPTIONS_SHOWN_WHEN_FILTERED = 20;

const ANSWER_NAME_DESCRIPTIONS: Record<string, string> = {
  typed_manufacturer_part_number: 'The MPN you typed',
  narrow_by_manufacturer_name: 'The manufacturer name you narrowed by',
  digikey_candidate_key: 'The DigiKey product you picked',
  identity_conflict_resolutions: "Your choice for a difference between the label and its supplier's lookup",
  manufacturer_choice: 'The manufacturer you picked',
  manufacturer_part_choice: 'The InvenTree part you picked',
  digikey_variant_product_number: 'The DigiKey variant you picked',
  mpn_manufacturer_key: 'The manufacturer you picked for the MPN',
  mpn_data_source_key: 'The supplier product you took the data from',
  mpn_typed_manufacturer_name: 'The manufacturer you typed',
  mpn_supplier_part_keys: 'The supplier part you ticked',
};

export type IdentifyResultActions = {
  answer: (newAnswer: IdentifyAnswers) => void;
  retry: () => void;
  /** Forgets the remembered choice for that supplier's manufacturer id (ids are per supplier). */
  forgetRememberedManufacturer: (digikeyManufacturerId: number, supplierName: string) => void;
  /** Puts the label's supplier and SKU into the manual entry (quantity kept), for a scan that cannot go on as is. */
  enterManually?: () => void;
};

function InvenTreeLink({ webUrl, children }: { webUrl: string | null; children: React.ReactNode }) {
  if (!webUrl) return <>{children}</>;
  return (
    <Anchor href={webUrl} target='_blank' rel='noreferrer'>
      {children}
    </Anchor>
  );
}

function ExternalLink({ url, children }: { url: string | null; children: React.ReactNode }) {
  if (!url) return null;
  return (
    <Anchor href={url} target='_blank' rel='noreferrer' size='sm'>
      {children}
    </Anchor>
  );
}

function InactiveBadge({ active }: { active: boolean }) {
  return active ? null : (
    <Badge color='gray' variant='outline' size='sm'>
      inactive
    </Badge>
  );
}

function digikeyPartNumbersText(product: DigiKeyProduct): string {
  return product.digikey_product_numbers
    .map((each) =>
      each.package_type_name ? `${each.digikey_product_number} (${each.package_type_name})` : each.digikey_product_number,
    )
    .join(', ');
}

/** The matched SKU's price breaks, quantity to unit price, as the supplier stated them (pricing.ts). */
function SupplierPriceTable({ prices, supplierName }: { prices: SupplierPrices | null | undefined; supplierName: string }) {
  const rows = priceTableRows(prices);
  if (!prices || rows.length === 0) return null;
  const hidden = hiddenBreakCount(prices);
  return (
    <Stack gap={2} data-price-table={prices.currency}>
      <Text size='sm' c='dimmed'>
        {supplierName} price per unit ({prices.currency})
      </Text>
      <Table withTableBorder withColumnBorders={false} verticalSpacing={1} horizontalSpacing='xs' w='auto' fz='sm'>
        <Table.Thead>
          <Table.Tr>
            {rows.map((row) => (
              <Table.Th key={row.quantity} ta='right' data-price-break-quantity={row.quantity}>
                {row.quantity}
              </Table.Th>
            ))}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          <Table.Tr>
            {rows.map((row) => (
              <Table.Td key={row.quantity} ta='right' data-price-break-unit-price={row.unitPrice}>
                {row.unitPrice}
              </Table.Td>
            ))}
          </Table.Tr>
        </Table.Tbody>
      </Table>
      {hidden > 0 && (
        <Text size='xs' c='dimmed'>
          and {hidden} larger break{hidden === 1 ? '' : 's'}, saved with the others
        </Text>
      )}
    </Stack>
  );
}

function DigiKeyIdentityPanel({ response }: { response: IdentifyResponse }) {
  const supplierName = useSupplierName();
  const digikey = response.digikey;
  if (!digikey) return null;
  const product = digikey.product;
  return (
    <Stack gap={4} data-digikey-identity={digikey.verified ? 'verified' : 'unverified'}>
      <Group gap='xs'>
        <Badge color={digikey.verified ? 'green' : 'gray'} variant='light'>
          {digikey.verified ? `Verified by ${supplierName}` : 'Not verified'}
        </Badge>
        {digikey.explanation !== response.message && (
          <Text size='sm' c='dimmed'>
            {digikey.explanation}
          </Text>
        )}
      </Group>
      {product && (
        <Table withRowBorders={false} verticalSpacing={2}>
          <Table.Tbody>
            <Table.Tr>
              <Table.Td w={220}>
                <Text c='dimmed'>{supplierName} manufacturer</Text>
              </Table.Td>
              <Table.Td>
                <Text fw={500}>{product.manufacturer_name}</Text>
              </Table.Td>
            </Table.Tr>
            <Table.Tr>
              <Table.Td>
                <Text c='dimmed'>Manufacturer part number</Text>
              </Table.Td>
              <Table.Td>
                <Text fw={500}>{product.manufacturer_part_number}</Text>
              </Table.Td>
            </Table.Tr>
            {product.product_description && (
              <Table.Tr>
                <Table.Td>
                  <Text c='dimmed'>Description</Text>
                </Table.Td>
                <Table.Td>
                  <Text>{product.detailed_description || product.product_description}</Text>
                </Table.Td>
              </Table.Tr>
            )}
            <Table.Tr>
              <Table.Td>
                <Text c='dimmed'>{supplierName} part numbers</Text>
              </Table.Td>
              <Table.Td>
                <Text>{digikeyPartNumbersText(product)}</Text>
              </Table.Td>
            </Table.Tr>
            {product.category_path && product.category_path.length > 0 && (
              <Table.Tr data-digikey-category-path='true'>
                <Table.Td>
                  <Text c='dimmed'>{supplierName} category</Text>
                </Table.Td>
                <Table.Td>
                  <Text>{product.category_path.map((category) => category.name).join(' › ')}</Text>
                </Table.Td>
              </Table.Tr>
            )}
            {product.product_status && (
              <Table.Tr>
                <Table.Td>
                  <Text c='dimmed'>Status</Text>
                </Table.Td>
                <Table.Td>
                  <Text>{product.product_status}</Text>
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      )}
      {product && <SupplierPriceTable prices={digikey.supplier_prices} supplierName={supplierName} />}
      {product?.photo_url && (
        <Image
          src={product.photo_url}
          alt={`${supplierName} photo of ${product.manufacturer_part_number}`}
          referrerPolicy='no-referrer'
          h={72}
          w='auto'
          fit='contain'
          data-digikey-photo='true'
        />
      )}
      {product && (
        <Group gap='md'>
          <ExternalLink url={product.product_url}>{supplierName} page</ExternalLink>
          <ExternalLink url={product.datasheet_url}>Datasheet</ExternalLink>
        </Group>
      )}
    </Stack>
  );
}

/** The card's name for a conflict row; the part number row names the label's supplier (DigiKey, LCSC or Mouser). */
function conflictFieldName(conflict: IdentityConflict, supplierName: string): string {
  if (conflict.field === 'digikey_part_number') return `${supplierName} part number`;
  if (conflict.field === 'manufacturer_part_number') return 'Manufacturer part number (MPN)';
  return conflict.kind;
}

function skuChoiceExplanation(supplierName: string): string {
  return (
    `The label's number makes or reuses a ${supplierName} supplier part with that number and ${supplierName}'s ` +
    `product data; ${supplierName}'s number uses the supplier part ${supplierName} lists.`
  );
}

function radioValueOfPick(pick: ConflictRowPick | undefined): string | null {
  if (!pick) return null;
  if (pick.choice === 'digikey') return `digikey:${pick.value}`;
  return pick.choice;
}

function ConflictResolutionRow({
  conflict,
  pick,
  typedText,
  onPick,
  onTypedTextChange,
  onBagCheckedChange,
}: {
  conflict: IdentityConflict;
  pick: ConflictRowPick | undefined;
  typedText: string;
  onPick: (choice: ConflictResolutionChoice, value: string) => void;
  onTypedTextChange: (typedText: string) => void;
  onBagCheckedChange: (bagChecked: boolean) => void;
}) {
  const supplierName = useSupplierName();
  const fieldName = conflictFieldName(conflict, supplierName);
  const typedProblem = pick?.choice === 'typed' ? typedManufacturerPartNumberProblem(typedText) : null;
  const valueToConfirm = valueToConfirmOnTheBag(conflict, pick);
  return (
    <Stack
      gap='xs'
      p='sm'
      style={{
        border: `1px solid var(--mantine-color-${conflict.is_serious ? 'red' : 'default'}-${conflict.is_serious ? '6' : 'border'})`,
        borderRadius: 4,
      }}
      data-conflict-row={conflict.kind}
      data-conflict-row-complete={chosenValueOfRow(conflict, pick) === null ? 'false' : 'true'}
    >
      <Group gap='xs'>
        <Text fw={700}>{fieldName}</Text>
        {conflict.is_serious && (
          <Badge color='red' variant='filled' size='sm'>
            may be a different component
          </Badge>
        )}
        {conflict.packaging_variant && (
          <Badge color='blue' variant='light' size='sm'>
            other packaging
          </Badge>
        )}
      </Group>
      <Text size='sm' c={conflict.is_serious ? 'red' : undefined} fw={conflict.is_serious ? 600 : undefined}>
        {conflict.message}
      </Text>
      {conflict.packaging_variant && (
        <Text size='sm' data-packaging-variant='true'>
          {conflict.packaging_variant.explanation} Usually the label's number is right: it is what was bought.
        </Text>
      )}
      {conflict.field === 'digikey_part_number' && (
        <Text size='xs' c='dimmed'>
          {skuChoiceExplanation(supplierName)}
        </Text>
      )}
      <Radio.Group
        value={radioValueOfPick(pick)}
        onChange={(radioValue) => {
          if (radioValue === 'label') onPick('label', conflict.label_value);
          else if (radioValue === 'typed') onPick('typed', typedText);
          else onPick('digikey', radioValue.slice('digikey:'.length));
        }}
      >
        <Stack gap={6}>
          <Radio
            value='label'
            label={
              <>
                Use the label's value <Text span fw={700}>{conflict.label_value}</Text>
              </>
            }
            data-conflict-choice='label'
          />
          {conflict.digikey_values.map((digikeyValue) => (
            <Radio
              key={digikeyValue}
              value={`digikey:${digikeyValue}`}
              label={
                <>
                  Use {supplierName}'s value <Text span fw={700}>{digikeyValue}</Text>
                </>
              }
              data-conflict-choice={`digikey:${digikeyValue}`}
            />
          ))}
          {conflict.allows_typed_value && (
            <Radio value='typed' label='Type the correct value' data-conflict-choice='typed' />
          )}
        </Stack>
      </Radio.Group>
      {pick?.choice === 'typed' && (
        <TextInput
          label='The manufacturer part number printed on the bag'
          value={typedText}
          onChange={(event) => onTypedTextChange(event.currentTarget.value)}
          error={typedText.trim() !== '' ? typedProblem : null}
          autoComplete='off'
          spellCheck={false}
          data-conflict-typed-value={conflict.kind}
        />
      )}
      {conflict.needs_bag_check_confirmation && (
        <Checkbox
          checked={!!pick?.bagChecked}
          disabled={valueToConfirm === null}
          onChange={(event) => onBagCheckedChange(event.currentTarget.checked)}
          label={`I checked the bag and the part is ${valueToConfirm ?? '…'}`}
          data-conflict-bag-checked={conflict.kind}
        />
      )}
    </Stack>
  );
}

function initialPicksFromResolutions(conflicts: readonly IdentityConflict[]): Record<string, ConflictRowPick> {
  const picks: Record<string, ConflictRowPick> = {};
  for (const conflict of conflicts) {
    if (conflict.resolution) {
      picks[conflict.kind] = {
        choice: conflict.resolution.choice,
        value: conflict.resolution.chosen_value,
        bagChecked: conflict.resolution.bag_checked,
      };
    }
  }
  return picks;
}

/**
 * One row per label-versus-supplier conflict (DigiKey, LCSC or Mouser), nothing preselected (unless the user is changing
 * choices already made);
 * "Use these choices" sends every row together and stays disabled until each row is complete.
 */
function ConflictResolutionPanel({
  response,
  actions,
  onCancel,
}: {
  response: IdentifyResponse;
  actions: IdentifyResultActions;
  onCancel?: () => void;
}) {
  const conflicts = response.identity_conflicts;
  const [picks, setPicks] = useState<Record<string, ConflictRowPick>>(() => initialPicksFromResolutions(conflicts));
  const [typedTexts, setTypedTexts] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      conflicts.filter((each) => each.resolution?.choice === 'typed').map((each) => [each.kind, each.resolution!.chosen_value]),
    ),
  );
  const resolutions = conflictResolutionsToSend(conflicts, picks);
  const labelSku = response.label.supplier_sku;
  const updatePick = (kind: string, update: (previous: ConflictRowPick | undefined) => ConflictRowPick) =>
    setPicks((previous) => ({ ...previous, [kind]: update(previous[kind]) }));
  return (
    <Stack gap='sm' data-conflict-resolution-panel='true'>
      <Text size='sm' fw={600}>
        Choose for each difference which value is right. Nothing is received until every row has a choice.
      </Text>
      {conflicts.map((conflict) => (
        <ConflictResolutionRow
          key={conflict.kind}
          conflict={conflict}
          pick={picks[conflict.kind]}
          typedText={typedTexts[conflict.kind] ?? ''}
          onPick={(choice, value) => updatePick(conflict.kind, (previous) => pickWithChoice(previous, choice, value))}
          onTypedTextChange={(typedText) => {
            setTypedTexts((previous) => ({ ...previous, [conflict.kind]: typedText }));
            updatePick(conflict.kind, (previous) => pickWithChoice(previous, 'typed', typedText));
          }}
          onBagCheckedChange={(bagChecked) =>
            updatePick(conflict.kind, (previous) => ({ ...previous!, bagChecked }))
          }
        />
      ))}
      <Group gap='sm'>
        <Button
          disabled={resolutions === null}
          onClick={() => resolutions && actions.answer({ identity_conflict_resolutions: resolutions })}
          data-conflict-resolution-submit='true'
        >
          Use these choices
        </Button>
        {onCancel && (
          <Button variant='subtle' onClick={onCancel}>
            Keep the earlier choices
          </Button>
        )}
        {actions.enterManually && labelSku && (
          <Button variant='subtle' onClick={actions.enterManually} data-enter-manually='true'>
            Enter this part manually instead
          </Button>
        )}
      </Group>
      {resolutions === null && (
        <Text size='xs' c='dimmed'>
          Choose a value for every row{conflicts.some((each) => each.needs_bag_check_confirmation) ? ' and confirm the bag check' : ''}.
        </Text>
      )}
    </Stack>
  );
}

function choiceSourceName(choice: ConflictResolutionChoice, supplierName: string): string {
  if (choice === 'digikey') return `${supplierName}'s`;
  if (choice === 'label') return "the label's";
  return 'typed';
}

/** Once every conflict is resolved: what was chosen for each row, and a way to choose again. */
function ResolvedConflictsSummary({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  const [choosingAgain, setChoosingAgain] = useState(false);
  const supplierName = useSupplierName();
  const resolved = response.identity_conflicts.filter((each) => each.resolution);
  if (!resolved.length) return null;
  if (choosingAgain) {
    return <ConflictResolutionPanel response={response} actions={actions} onCancel={() => setChoosingAgain(false)} />;
  }
  return (
    <Alert color='orange' variant='light' title={`The label and ${supplierName} disagreed: your choices`} data-resolved-conflicts='true'>
      <Stack gap={4}>
        {resolved.map((conflict) => (
          <Text key={conflict.kind} size='sm' data-resolved-conflict={conflict.kind}>
            {conflictFieldName(conflict, supplierName)}: {choiceSourceName(conflict.resolution!.choice, supplierName)}{' '}
            <Text span fw={700}>
              {conflict.resolution!.chosen_value}
            </Text>{' '}
            (label {conflict.label_value}, {supplierName} {conflict.digikey_values.join(', ') || 'none'})
            {conflict.resolution!.bag_checked ? ', bag checked' : ''}
          </Text>
        ))}
        <Text size='xs' c='dimmed'>
          The choices are recorded with what is written.
        </Text>
        <Group>
          <Button size='compact-xs' variant='subtle' onClick={() => setChoosingAgain(true)}>
            Choose again
          </Button>
        </Group>
      </Stack>
    </Alert>
  );
}

function InvenTreeConflictTable({ conflicts }: { conflicts: InvenTreeConflict[] }) {
  const supplierName = useSupplierName();
  return (
    <Table withTableBorder data-inventree-conflicts='true'>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>InvenTree supplier part</Table.Th>
          <Table.Th>InvenTree has</Table.Th>
          <Table.Th>{supplierName} says</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {conflicts.map((conflict) => (
          <Table.Tr key={`${conflict.kind}:${conflict.supplier_part.supplier_part_id}`}>
            <Table.Td>
              <InvenTreeLink webUrl={conflict.supplier_part.web_url}>{conflict.supplier_part.sku}</InvenTreeLink>
              <Text size='sm' c='dimmed'>
                {conflict.message}
              </Text>
            </Table.Td>
            <Table.Td>
              <Text fw={600}>
                {[conflict.inventree_manufacturer_name, conflict.inventree_manufacturer_part_number]
                  .filter(Boolean)
                  .join(' ') || 'no manufacturer part'}
              </Text>
            </Table.Td>
            <Table.Td>
              <Text fw={600}>
                {conflict.digikey_manufacturer_name} {conflict.digikey_manufacturer_part_number}
              </Text>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function DigiKeyErrorDetails({ response }: { response: IdentifyResponse }) {
  const error = response.digikey_error;
  if (!error) return null;
  const facts = [
    error.http_status !== null ? `HTTP ${error.http_status}` : null,
    error.error_type,
    error.request_id ? `request id ${error.request_id}` : null,
    error.retry_after_seconds !== null ? `retry after ${error.retry_after_seconds} s` : null,
  ].filter(Boolean);
  return (
    <Stack gap={2} data-digikey-error='true'>
      <Text size='sm'>{error.error_text}</Text>
      <Text size='xs' opacity={0.85}>
        {facts.join(' · ')}
      </Text>
    </Stack>
  );
}

function UnclearDigiKeySuppliers({ suppliers }: { suppliers: InvenTreeCompany[] }) {
  const supplierName = useSupplierName();
  if (!suppliers.length) return null;
  return (
    <Stack gap={2}>
      <Text size='sm'>InvenTree suppliers that look like {supplierName}:</Text>
      {suppliers.map((supplier) => (
        <Text key={supplier.company_id} size='sm'>
          <InvenTreeLink webUrl={supplier.web_url}>{supplier.name}</InvenTreeLink>
        </Text>
      ))}
      <Text size='sm'>
        An admin sets "{supplierName} supplier company" in Admin Center &gt; Plugins &gt; BinGoblin.
      </Text>
    </Stack>
  );
}

/** A text box whose answer goes out on Enter or the button; it never takes a scan, which goes to the scan input. */
function TypedAnswerForm({
  label,
  placeholder,
  buttonText,
  initialValue,
  answerFieldName,
  onSubmit,
}: {
  label: string;
  placeholder: string;
  buttonText: string;
  initialValue: string;
  answerFieldName: string;
  onSubmit: (typedText: string) => void;
}) {
  const [typedText, setTypedText] = useState(initialValue);
  const submit = () => {
    if (typedText.trim() !== '') onSubmit(typedText);
  };
  return (
    <Group align='end' gap='sm'>
      <TextInput
        label={label}
        placeholder={placeholder}
        value={typedText}
        onChange={(event) => setTypedText(event.currentTarget.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault();
            submit();
          }
        }}
        data-identify-answer-input={answerFieldName}
        autoComplete='off'
        spellCheck={false}
        style={{ flexGrow: 1 }}
      />
      <Button onClick={submit} disabled={!typedText.trim()} data-identify-answer-submit={answerFieldName}>
        {buttonText}
      </Button>
    </Group>
  );
}

function TypedManufacturerPartNumberForm({
  response,
  actions,
}: {
  response: IdentifyResponse;
  actions: IdentifyResultActions;
}) {
  return (
    <TypedAnswerForm
      label='Type the manufacturer part number printed on the bag'
      placeholder='e.g. RMCF0805FT33R0'
      buttonText='Look up MPN'
      initialValue={
        response.digikey?.searched_manufacturer_part_number_source === 'typed_by_user'
          ? (response.digikey.searched_manufacturer_part_number ?? '')
          : ''
      }
      answerFieldName='typed_manufacturer_part_number'
      onSubmit={(typedText) => actions.answer({ typed_manufacturer_part_number: typedText })}
    />
  );
}

function DigiKeyCandidatePicker({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  const digikey = response.digikey!;
  const supplierName = useSupplierName();
  return (
    <Stack gap='xs'>
      {digikey.candidates.map((candidate: DigiKeyCandidate) => (
        <Group
          key={candidate.candidate_key}
          justify='space-between'
          wrap='nowrap'
          p='xs'
          style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 4 }}
          data-digikey-candidate={candidate.manufacturer_part_number}
        >
          <Stack gap={0}>
            <Text fw={600}>
              {candidate.manufacturer_name} {candidate.manufacturer_part_number}
            </Text>
            <Text size='sm'>{candidate.detailed_description || candidate.product_description}</Text>
            <Text size='xs' c='dimmed'>
              {digikeyPartNumbersText(candidate)}
              {candidate.product_status ? ` · ${candidate.product_status}` : ''}
            </Text>
          </Stack>
          <Button variant='light' onClick={() => actions.answer({ digikey_candidate_key: candidate.candidate_key })}>
            This one
          </Button>
        </Group>
      ))}
      {digikey.candidate_list_may_be_incomplete && (
        <>
          <Alert color='yellow' variant='light' title='The list may be incomplete'>
            {supplierName} had more results than it returned, so the right part may be missing. Rescan, or type the MPN from
            the bag.
          </Alert>
          <TypedManufacturerPartNumberForm response={response} actions={actions} />
        </>
      )}
    </Stack>
  );
}

function NarrowByManufacturerForm({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  const digikey = response.digikey!;
  const supplierName = useSupplierName();
  return (
    <Stack gap='xs'>
      <Text size='sm'>
        {digikey.exact_match_count ?? 'Many'} {supplierName} products have this MPN exactly. Their manufacturers:
      </Text>
      <Group gap='xs'>
        {digikey.exact_match_manufacturer_names.map((manufacturerName) => (
          <Button
            key={manufacturerName}
            size='compact-sm'
            variant='default'
            onClick={() => actions.answer({ narrow_by_manufacturer_name: manufacturerName })}
          >
            {manufacturerName}
          </Button>
        ))}
      </Group>
      <TypedAnswerForm
        label='Or type the manufacturer name on the bag'
        placeholder='e.g. Diotec'
        buttonText='Narrow down'
        initialValue=''
        answerFieldName='narrow_by_manufacturer_name'
        onSubmit={(typedText) => actions.answer({ narrow_by_manufacturer_name: typedText })}
      />
    </Stack>
  );
}

function manufacturerOptionsMatchingFilter(options: ManufacturerOption[], filterText: string): ManufacturerOption[] {
  const filter = filterText.trim().toLowerCase();
  return options.filter((option) => option.company.name.toLowerCase().includes(filter));
}

function ManufacturerOptionButton({
  option,
  actions,
  nameBadgesShown = true,
}: {
  option: ManufacturerOption;
  actions: IdentifyResultActions;
  nameBadgesShown?: boolean;
}) {
  return (
    <Group gap='xs' wrap='nowrap' data-manufacturer-option={option.company.name}>
      <Button
        variant={option.is_similar ? 'light' : 'default'}
        onClick={() => actions.answer({ manufacturer_choice: { company_id: option.company.company_id } })}
      >
        {option.company.name}
      </Button>
      {nameBadgesShown && option.is_exact_name_match && (
        <Badge color='green' variant='light' size='sm'>
          exact name
        </Badge>
      )}
      {nameBadgesShown && !option.is_exact_name_match && option.is_similar && (
        <Badge color='yellow' variant='light' size='sm'>
          similar name
        </Badge>
      )}
      <InactiveBadge active={option.company.active} />
      <InvenTreeLink webUrl={option.company.web_url}>
        <Text size='xs'>open</Text>
      </InvenTreeLink>
    </Group>
  );
}

function ManufacturerPicker({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  const manufacturer = response.manufacturer!;
  const supplierName = useSupplierName();
  const digikeyManufacturerName = response.digikey?.product?.manufacturer_name ?? `this ${supplierName} manufacturer`;
  const [filterText, setFilterText] = useState('');
  const similarOptions = manufacturer.options.filter((option) => option.is_similar);
  const otherOptions = manufacturer.options.filter((option) => !option.is_similar);
  const otherOptionsShown = filterText.trim()
    ? manufacturerOptionsMatchingFilter(otherOptions, filterText).slice(0, MANUFACTURER_OPTIONS_SHOWN_WHEN_FILTERED)
    : otherOptions.slice(0, MANUFACTURER_OPTIONS_SHOWN_BEFORE_FILTERING);
  const otherOptionsHidden = otherOptions.length - otherOptionsShown.length;
  const labelNameToConfirm = manufacturer.label_manufacturer_name_to_confirm;
  if (labelNameToConfirm) {
    return (
      <Stack gap='xs' data-label-manufacturer-confirmation='true'>
        <Text size='sm' fw={600}>
          Confirm the manufacturer
        </Text>
        {manufacturer.options.map((option) => (
          <ManufacturerOptionButton
            key={option.company.company_id}
            option={option}
            actions={actions}
            nameBadgesShown={false}
          />
        ))}
        <Text size='xs' c='dimmed' data-remembered-choice-note='true'>
          {`Confirming is remembered for the label's "${labelNameToConfirm}" and ${supplierName}'s "${digikeyManufacturerName}", so later scans use it without asking; you can forget it in `}
          <Anchor href='#settings/remembered-manufacturers' size='xs'>
            Settings, Remembered manufacturers
          </Anchor>
          .
        </Text>
      </Stack>
    );
  }
  return (
    <Stack gap='xs'>
      {similarOptions.length > 0 && (
        <Stack gap={4}>
          <Text size='sm' fw={600}>
            {similarOptions.some((option) => option.is_exact_name_match) ? 'Same name' : 'Similar names'}
          </Text>
          {similarOptions.map((option) => (
            <ManufacturerOptionButton key={option.company.company_id} option={option} actions={actions} />
          ))}
        </Stack>
      )}
      {otherOptions.length > 0 && (
        <Stack gap={4}>
          <Text size='sm' fw={600}>
            Other manufacturers
          </Text>
          {otherOptions.length > MANUFACTURER_OPTIONS_SHOWN_BEFORE_FILTERING && (
            <TextInput
              size='xs'
              placeholder='Filter manufacturers by name'
              value={filterText}
              onChange={(event) => setFilterText(event.currentTarget.value)}
              data-identify-answer-input='manufacturer_filter'
              autoComplete='off'
              spellCheck={false}
            />
          )}
          {otherOptionsShown.map((option) => (
            <ManufacturerOptionButton key={option.company.company_id} option={option} actions={actions} />
          ))}
          {otherOptionsHidden > 0 && (
            <Text size='xs' c='dimmed'>
              {otherOptionsHidden} more; type to filter.
            </Text>
          )}
        </Stack>
      )}
      {manufacturer.new_manufacturer_allowed && (
        <Group>
          <Button
            variant='outline'
            onClick={() => actions.answer({ manufacturer_choice: { new_manufacturer: true } })}
            data-new-manufacturer='true'
          >
            New manufacturer "{digikeyManufacturerName}"
          </Button>
        </Group>
      )}
      <Text size='xs' c='dimmed' data-remembered-choice-note='true'>
        {manufacturer.new_manufacturer_allowed ? (
          <>
            {`Picking an existing manufacturer is remembered for ${supplierName}'s "${digikeyManufacturerName}", so later scans use it without asking; you can forget it in `}
            <Anchor href='#settings/remembered-manufacturers' size='xs'>
              Settings, Remembered manufacturers
            </Anchor>
            . A new manufacturer is created when the bag is received, and remembered then.
          </>
        ) : (
          'Several InvenTree manufacturers have exactly this name, so you pick every time and nothing is remembered.'
        )}
      </Text>
    </Stack>
  );
}

function ExistingPartPicker({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  const matchedParts = response.inventree?.matched_parts ?? [];
  return (
    <Stack gap='xs'>
      {matchedParts.map((manufacturerPart) => (
        <Group
          key={manufacturerPart.manufacturer_part_id}
          justify='space-between'
          wrap='nowrap'
          p='xs'
          style={{ border: '1px solid var(--mantine-color-default-border)', borderRadius: 4 }}
          data-existing-part-option={manufacturerPart.manufacturer_part_id}
        >
          <Stack gap={0}>
            <Group gap='xs'>
              <InvenTreeLink webUrl={manufacturerPart.part.web_url}>
                <Text fw={600}>{manufacturerPart.part.full_name || manufacturerPart.part.name}</Text>
              </InvenTreeLink>
              {manufacturerPart.part.ipn && <Badge variant='light'>IPN {manufacturerPart.part.ipn}</Badge>}
              <InactiveBadge active={manufacturerPart.part.active} />
            </Group>
            <Text size='sm'>{manufacturerPart.part.description}</Text>
            <Text size='xs' c='dimmed'>
              {manufacturerPart.manufacturer.name} {manufacturerPart.manufacturer_part_number}
            </Text>
          </Stack>
          <Button
            variant='light'
            onClick={() => actions.answer({ manufacturer_part_choice: manufacturerPart.manufacturer_part_id })}
          >
            This part
          </Button>
        </Group>
      ))}
    </Stack>
  );
}

const MPN_SOURCE_STATUS_WORDING: Record<string, { text: string; color: string }> = {
  matched: { text: 'found', color: 'green' },
  no_match: { text: 'no exact match', color: 'gray' },
  not_configured: { text: 'not configured', color: 'gray' },
  not_searchable: { text: 'cannot search by MPN', color: 'gray' },
  failed: { text: 'failed', color: 'red' },
};

function MpnSourceBadges({ sources }: { sources: MpnSourceSearch[] }) {
  const explained = sources.filter((source) => source.status !== 'matched' || !source.returned_every_match);
  return (
    <Stack gap={2}>
      <Group gap='xs'>
        <Text size='sm' c='dimmed'>
          Searched:
        </Text>
        {sources.map((source) => {
          const wording = MPN_SOURCE_STATUS_WORDING[source.status] ?? { text: source.status, color: 'gray' };
          return (
            <Badge
              key={source.supplier}
              color={wording.color}
              variant={source.status === 'matched' ? 'light' : 'outline'}
              data-mpn-source={source.supplier}
              data-mpn-source-status={source.status}
            >
              {source.supplier}: {wording.text}
              {source.status === 'matched' ? ` (${source.products.length})` : ''}
            </Badge>
          );
        })}
      </Group>
      {explained.map((source) => (
        <Text key={source.supplier} size='xs' c='dimmed' data-mpn-source-message={source.supplier}>
          {messageNamingItsSupplier(source.supplier, source.message)}
        </Text>
      ))}
    </Stack>
  );
}

function mpnProductLine(product: MpnSearchProduct): string {
  return `${product.supplier} ${digikeyPartNumbersText(product)}`;
}

function MpnManufacturerCard({
  group,
  chosen,
  onPick,
  pickLabel,
}: {
  group: MpnManufacturerGroup;
  chosen: boolean;
  onPick: (() => void) | null;
  pickLabel: string;
}) {
  return (
    <Group
      justify='space-between'
      wrap='nowrap'
      p='xs'
      style={{
        border: `1px solid ${chosen ? 'var(--mantine-color-green-6)' : 'var(--mantine-color-default-border)'}`,
        borderRadius: 4,
      }}
      data-mpn-manufacturer-option={group.key}
      data-mpn-manufacturer-chosen={chosen ? 'true' : 'false'}
    >
      <Stack gap={0}>
        <Group gap='xs'>
          <Text fw={600}>{group.company?.name ?? group.name}</Text>
          {group.company ? (
            <InvenTreeLink webUrl={group.company.web_url}>
              <Badge size='sm' variant='light' color='green'>
                in InvenTree
              </Badge>
            </InvenTreeLink>
          ) : (
            <Badge size='sm' variant='outline' color='gray'>
              not in InvenTree yet
            </Badge>
          )}
          {group.inventree_parts.length > 0 && (
            <Badge size='sm' variant='light' color='blue'>
              InvenTree part exists
            </Badge>
          )}
        </Group>
        {group.company && group.company.name !== group.name && (
          <Text size='xs' c='dimmed'>
            listed as "{group.name}"
          </Text>
        )}
        {group.products.map((product) => (
          <Text key={product.data_source_key} size='xs' c='dimmed'>
            {mpnProductLine(product)}
            {product.product_description ? ` — ${product.product_description}` : ''}
          </Text>
        ))}
        {group.inventree_parts.map((manufacturerPart) => (
          <Text key={manufacturerPart.manufacturer_part_id} size='xs'>
            InvenTree:{' '}
            <InvenTreeLink webUrl={manufacturerPart.part.web_url}>
              {manufacturerPart.part.full_name || manufacturerPart.part.name}
            </InvenTreeLink>
          </Text>
        ))}
      </Stack>
      {onPick && (
        <Button variant='light' onClick={onPick} data-mpn-manufacturer-pick={group.key}>
          {pickLabel}
        </Button>
      )}
    </Group>
  );
}

function MpnDataSourcePicker({
  mpnSearch,
  group,
  actions,
}: {
  mpnSearch: MpnSearchSection;
  group: MpnManufacturerGroup;
  actions: IdentifyResultActions;
}) {
  if (group.products.length < 2) return null;
  return (
    <Radio.Group
      label='Fill the card from'
      description='The description, photo, category suggestion and parameters come from this product.'
      value={mpnSearch.data_source_key}
      onChange={(dataSourceKey) => actions.answer({ mpn_data_source_key: dataSourceKey })}
      data-mpn-data-source-picker='true'
    >
      <Stack gap={4} mt={4}>
        {group.products.map((product) => (
          <Radio
            key={product.data_source_key}
            value={product.data_source_key}
            label={mpnProductLine(product)}
            description={product.product_description ?? undefined}
            data-mpn-data-source-option={product.data_source_key}
          />
        ))}
      </Stack>
    </Radio.Group>
  );
}

function MpnTypedManufacturerForm({ actions }: { actions: IdentifyResultActions }) {
  const [typedName, setTypedName] = useState('');
  const submit = () => typedName.trim() && actions.answer({ mpn_typed_manufacturer_name: typedName.trim() });
  return (
    <Stack gap='xs' data-mpn-typed-manufacturer-form='true'>
      <Group align='end' gap='sm'>
        <TextInput
          label='Manufacturer on the bag'
          description='Creates the part by hand: its category and parameters are asked for as usual.'
          value={typedName}
          onChange={(event) => setTypedName(event.currentTarget.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault();
              submit();
            }
          }}
          autoComplete='off'
          spellCheck={false}
          style={{ flexGrow: 1 }}
          data-mpn-typed-manufacturer-input='true'
        />
        <Button onClick={submit} disabled={!typedName.trim()} data-mpn-typed-manufacturer-submit='true'>
          Use this manufacturer
        </Button>
      </Group>
      {actions.enterManually && (
        <Group>
          <Button variant='subtle' size='xs' onClick={actions.enterManually} data-mpn-retry-with-supplier-part-number='true'>
            Retry with a supplier part number instead
          </Button>
        </Group>
      )}
    </Stack>
  );
}

/** Everything a manufacturer part number search found and the answers it needs; null for any other scan. */
function MpnSearchPanel({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  const mpnSearch = response.mpn_search;
  if (!mpnSearch) return null;
  const chosenGroup = mpnSearch.manufacturers.find((group) => group.key === mpnSearch.chosen_manufacturer_key) ?? null;
  const pickingManufacturer = response.outcome === 'mpn_search_choose_manufacturer';
  const otherGroups = mpnSearch.manufacturers.filter((group) => group !== chosenGroup);
  return (
    <Stack gap='xs' data-mpn-search-panel={mpnSearch.typed_manufacturer_part_number}>
      <Group gap='xs'>
        <Badge color='violet' variant='filled' data-mpn-search-badge='true'>
          MPN search
        </Badge>
        <Text size='sm' fw={600}>
          {mpnSearch.typed_manufacturer_part_number}
        </Text>
        <Text size='xs' c='dimmed'>
          exact match only: letter for letter, case aside
        </Text>
      </Group>
      <MpnSourceBadges sources={mpnSearch.sources} />
      {pickingManufacturer && (
        <Stack gap='xs' data-mpn-manufacturer-picker='true'>
          <Text size='sm' fw={600}>
            Which manufacturer is on the bag?
          </Text>
          {mpnSearch.manufacturers.map((group) => (
            <MpnManufacturerCard
              key={group.key}
              group={group}
              chosen={false}
              pickLabel='This manufacturer'
              onPick={() => actions.answer({ mpn_manufacturer_key: group.key })}
            />
          ))}
        </Stack>
      )}
      {!pickingManufacturer && chosenGroup && (
        <Stack gap='xs'>
          <Group gap='xs'>
            <Text size='sm'>Manufacturer of this MPN:</Text>
            <Badge size='sm' variant='light' color={mpnSearch.manufacturer_chosen_by_user ? 'blue' : 'green'}>
              {mpnSearch.manufacturer_chosen_by_user ? 'your pick' : 'the only one'}
            </Badge>
          </Group>
          <MpnManufacturerCard group={chosenGroup} chosen={true} onPick={null} pickLabel='' />
          {mpnSearch.manufacturer_chosen_by_user &&
            otherGroups.map((group) => (
              <Group key={group.key} gap='xs'>
                <Button
                  size='compact-xs'
                  variant='subtle'
                  onClick={() => actions.answer({ mpn_manufacturer_key: group.key })}
                  data-mpn-manufacturer-pick={group.key}
                >
                  Use {group.company?.name ?? group.name} instead
                </Button>
              </Group>
            ))}
          <MpnDataSourcePicker mpnSearch={mpnSearch} group={chosenGroup} actions={actions} />
        </Stack>
      )}
      {mpnSearch.identified_by_hand && (
        <Text size='sm' data-mpn-identified-by-hand='true'>
          {mpnSearch.typed_manufacturer_name
            ? `Manufacturer typed by hand: "${mpnSearch.typed_manufacturer_name}". `
            : ''}
          No supplier data: the category and every parameter are asked for.
        </Text>
      )}
      {response.outcome === 'mpn_search_no_match' && <MpnTypedManufacturerForm actions={actions} />}
    </Stack>
  );
}

function QuestionForm({ response, actions }: { response: IdentifyResponse; actions: IdentifyResultActions }) {
  switch (response.outcome) {
    case 'digikey_not_found':
    case 'mouser_not_found':
      return <TypedManufacturerPartNumberForm response={response} actions={actions} />;
    case 'choose_digikey_candidate':
      return <DigiKeyCandidatePicker response={response} actions={actions} />;
    case 'too_many_matches':
      return <NarrowByManufacturerForm response={response} actions={actions} />;
    case 'choose_manufacturer':
      return <ManufacturerPicker response={response} actions={actions} />;
    case 'choose_existing_part':
      return <ExistingPartPicker response={response} actions={actions} />;
    default:
      return null;
  }
}

function FinalOutcomeDetails({ response }: { response: IdentifyResponse }) {
  if (response.outcome === 'add_stock_to_existing_part') {
    const chosenPart = response.inventree?.chosen_part;
    return (
      <Stack gap={2}>
        {chosenPart && (
          <Group gap='xs' data-chosen-part={chosenPart.part.part_id}>
            <InvenTreeLink webUrl={chosenPart.part.web_url}>
              <Text fw={700}>{chosenPart.part.full_name || chosenPart.part.name}</Text>
            </InvenTreeLink>
            {chosenPart.part.ipn && <Badge variant='light'>IPN {chosenPart.part.ipn}</Badge>}
            <InactiveBadge active={chosenPart.part.active} />
          </Group>
        )}
        {chosenPart && (
          <Text size='sm'>
            {chosenPart.part.name}
            {chosenPart.part.description ? ` — ${chosenPart.part.description}` : ''}
          </Text>
        )}
        {!response.receive_plan && (
          <Text size='sm' c='dimmed'>
            Receiving the stock comes in milestone 3: this server sent no receive plan.
          </Text>
        )}
      </Stack>
    );
  }
  if (response.outcome === 'new_part') {
    return (
      <Text size='sm' c='dimmed'>
        No InvenTree part has this manufacturer and MPN.
        {response.receive_plan ? '' : ' Creating the part comes in milestone 3: this server sent no receive plan.'}
      </Text>
    );
  }
  return null;
}

function ManufacturerResolutionLine({
  response,
  actions,
}: {
  response: IdentifyResponse;
  actions: IdentifyResultActions;
}) {
  const supplierName = useSupplierName();
  const manufacturer = response.manufacturer;
  if (!manufacturer || manufacturer.resolution === 'unresolved') return null;
  if (manufacturer.resolution === 'new_manufacturer') {
    return (
      <Text size='sm'>
        Manufacturer: <b>new</b> ("
        {response.digikey?.product?.manufacturer_name ?? response.mpn_search?.typed_manufacturer_name}"), created when
        the bag is received.
      </Text>
    );
  }
  const company = manufacturer.company;
  const remembered = manufacturer.remembered_choice;
  return (
    <Group gap='xs' data-manufacturer-resolution={manufacturer.resolution}>
      <Text size='sm'>
        InvenTree manufacturer:{' '}
        <InvenTreeLink webUrl={company?.web_url ?? null}>
          <b>{company?.name}</b>
        </InvenTreeLink>
      </Text>
      {manufacturer.resolution === 'exact_name_match' && (
        <Badge size='sm' variant='light' color='green'>
          exact name
        </Badge>
      )}
      {manufacturer.resolution === 'user_pick' && (
        <Badge size='sm' variant='light'>
          your pick
        </Badge>
      )}
      {manufacturer.resolution === 'matched_by_remembered_choice' && remembered && (
        <>
          <Badge size='sm' variant='light' color='grape' data-matched-by-remembered-choice='true'>
            matched by your earlier choice
          </Badge>
          <Text size='xs' c='dimmed'>
            {supplierName}'s "{remembered.digikey_manufacturer_name}"
            {remembered.chosen_by_username ? `, picked by ${remembered.chosen_by_username}` : ''}
            {remembered.chosen_at ? ` on ${remembered.chosen_at.slice(0, 10)}` : ''}
          </Text>
          <Button
            size='compact-xs'
            variant='subtle'
            color='red'
            onClick={() => actions.forgetRememberedManufacturer(remembered.digikey_manufacturer_id, supplierName)}
            data-forget-remembered-manufacturer={remembered.digikey_manufacturer_id}
          >
            Forget this choice
          </Button>
        </>
      )}
    </Group>
  );
}

function NoticeList({ notices, color }: { notices: string[]; color: string }) {
  if (!notices.length) return null;
  return (
    <Stack gap={2}>
      {notices.map((notice) => (
        <Text key={notice} size='sm' c={color}>
          {notice}
        </Text>
      ))}
    </Stack>
  );
}

function RejectedChoicesAlert({ response }: { response: IdentifyResponse }) {
  if (!response.rejected_choices.length) return null;
  return (
    <Alert color='orange' variant='light' title='An earlier answer no longer fits' data-rejected-choices='true'>
      <Stack gap={2}>
        {response.rejected_choices.map((rejected, index) => (
          <Text key={`${rejected.choice}:${index}`} size='sm'>
            {ANSWER_NAME_DESCRIPTIONS[rejected.choice] ?? rejected.choice} ({rejected.sent_value}) was not used:{' '}
            {rejected.message}
          </Text>
        ))}
        <Text size='sm'>It was dropped; answer the question again.</Text>
      </Stack>
    </Alert>
  );
}

export function IdentifyResultView({
  response,
  lookupInProgress,
  requestErrorMessage,
  actions,
  receiveNotice,
  receivePanel,
  checkPanel,
  scanMode = 'receive',
}: {
  response: IdentifyResponse | null;
  lookupInProgress: boolean;
  requestErrorMessage: string | null;
  actions: IdentifyResultActions;
  receiveNotice?: React.ReactNode;
  receivePanel?: React.ReactNode;
  /** A check mode card's panel; when given it stands in for the receive panel and the question form. */
  checkPanel?: React.ReactNode;
  /** The mode the card was scanned in; a check mode words the existing part box for the check. */
  scanMode?: ScanMode;
}) {
  if (!response) {
    return (
      <Stack gap='xs' data-identify-outcome={lookupInProgress ? 'looking_up' : 'request_failed'}>
        {lookupInProgress && <Text c='dimmed'>Looking up…</Text>}
        {requestErrorMessage && (
          <Alert color='red' title='The lookup request failed'>
            <Stack gap='xs'>
              <Text size='sm'>{requestErrorMessage}</Text>
              <Group>
                <Button size='xs' onClick={actions.retry}>
                  Retry
                </Button>
              </Group>
            </Stack>
          </Alert>
        )}
      </Stack>
    );
  }
  const supplierName = supplierNameOfLabel(response.label);
  const presentation = presentationOfOutcomeInMode(response.outcome, scanMode, supplierName);
  const rateLimitText = digikeyRequestsLeftText(response.rate_limit);
  return (
    <SupplierNameContext.Provider value={supplierName}>
    <Stack gap='sm' data-identify-outcome={response.outcome} data-identify-busy={lookupInProgress ? 'true' : 'false'}>
      {receiveNotice}
      <RejectedChoicesAlert response={response} />
      <Alert
        color={presentation.color}
        variant={presentation.kind === 'blocking' ? 'filled' : 'light'}
        title={presentation.title}
      >
        <Stack gap='xs'>
          <Text size='sm' data-identify-message='true'>
            {identifyMessageInMode(response, scanMode)}
          </Text>
          <FinalOutcomeDetails response={response} />
          {response.outcome === 'inventree_conflict' && (
            <InvenTreeConflictTable conflicts={response.inventree_conflicts} />
          )}
          <DigiKeyErrorDetails response={response} />
          {response.outcome === 'digikey_supplier_company_unclear' && (
            <UnclearDigiKeySuppliers suppliers={response.inventree?.unclear_digikey_suppliers ?? []} />
          )}
          {presentation.kind === 'blocking' && !presentation.retryOffered && response.outcome !== 'identity_conflict' && (
            <Text size='sm' fw={600}>
              This scan cannot be received. Fix the cause and rescan the label.
            </Text>
          )}
          {presentation.retryOffered && (
            <Group>
              <Button size='xs' variant='white' color='red' onClick={actions.retry} disabled={lookupInProgress}>
                Retry
              </Button>
            </Group>
          )}
        </Stack>
      </Alert>
      {requestErrorMessage && (
        <Alert color='red' title='The last answer could not be sent'>
          {requestErrorMessage}
        </Alert>
      )}
      {response.outcome === 'identity_conflict' && (
        <div style={lookupInProgress ? { opacity: 0.5, pointerEvents: 'none' } : undefined}>
          <ConflictResolutionPanel
            key={response.identity_conflicts.map((each) => `${each.kind}:${each.label_value}`).join('|')}
            response={response}
            actions={actions}
          />
        </div>
      )}
      {response.outcome !== 'identity_conflict' && <ResolvedConflictsSummary response={response} actions={actions} />}
      {response.mpn_search && (
        <div style={lookupInProgress ? { opacity: 0.5, pointerEvents: 'none' } : undefined}>
          <MpnSearchPanel response={response} actions={actions} />
        </div>
      )}
      {checkPanel}
      {!checkPanel && presentation.kind === 'final' && receivePanel}
      {!checkPanel && presentation.kind === 'question' && (
        <div style={lookupInProgress ? { opacity: 0.5, pointerEvents: 'none' } : undefined}>
          <QuestionForm response={response} actions={actions} />
        </div>
      )}
      <ManufacturerResolutionLine response={response} actions={actions} />
      <NoticeList notices={response.lifecycle_notices} color='orange' />
      <NoticeList notices={response.notices} color='dimmed' />
      <DigiKeyIdentityPanel response={response} />
      {rateLimitText && (
        <Text size='xs' c='dimmed' ta='right' data-digikey-rate-limit='true'>
          {rateLimitText}
        </Text>
      )}
    </Stack>
    </SupplierNameContext.Provider>
  );
}
