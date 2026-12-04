import {
  Alert,
  Badge,
  Button,
  Code,
  Group,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  UnstyledButton,
} from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { CheckAnswerNotice, CheckedDetails, CheckPlanPanel, type CheckPlanActions } from './CheckPlanPanel';
import { IdentifyResultView, type IdentifyResultActions } from './IdentifyResultView';
import { type ScanMode, checkEndpointOfMode } from './checkEndpoint';
import {
  attemptsSwitchedToReceive,
  attemptsWithCheckAnswered,
  attemptsWithCheckFormChanged,
  attemptsWithCheckQueued,
  attemptsWithCheckRequestFailed,
  attemptsWithCheckStarted,
  attemptsWithParameterTicked,
  checkDecision,
  checkOfAttempt,
  checkPlanOfAttempt,
  currentCheckResponse,
  oldestAttemptAwaitingCheck,
} from './checkQueue';
import {
  ReceiveAnswerNotice,
  ReceivedDetails,
  ReceivedLinks,
  ReceivePlanPanel,
  type ReceivePlanActions,
  PICKER_OPTIONS_SHOWN_AT_ONCE,
  stockLocationOptions,
} from './ReceivePlanPanel';
import { DuplicateParametersTab } from './DuplicateParametersTab';
import { PricingTab } from './PricingTab';
import { ParameterMappingTab } from './ParameterMappingTab';
import { RememberedCategoriesTab } from './RememberedCategoriesTab';
import { StarterCategoriesTab } from './StarterCategoriesTab';
import { RememberedManufacturersTab } from './RememberedManufacturersTab';
import { ScannerSetupTab } from './ScannerSetupTab';
import {
  type PageTab,
  SCAN_PAGE_TAB,
  SETTINGS_SUB_TABS,
  type SettingsSubTab,
  formatPageTabHash,
  initialPageTab,
  isSettingsSubTab,
  parsePageTab,
  settingsPageTab,
} from './pageTabs';
import { identifyRequestBodyForMode, parameterTemplateChoicesWithPick, supplierPartKeysWithTick } from './identifyAnswers';
import { IDENTIFY_ENDPOINT, type IdentifyAnswers, rememberedManufacturerEndpoint } from './identifyEndpoint';
import { isOutcomeAQuestion, scanAttemptSummary } from './identifyOutcomePresentation';
import {
  attachKeyboardWedgeCapture,
  documentHasTextSelected,
  isEditableElement,
  keydownIsStrayTypingForTheScanInput,
  scanInputMayTakeBackFocus,
  withControlCharactersVisible,
} from './keyboardWedgeCapture';
import {
  PARAMETER_TEMPLATES_ENDPOINT,
  PART_CATEGORIES_ENDPOINT,
  type ParameterTemplate,
  type PartCategoryListing,
  RECEIVE_ENDPOINT,
  STOCK_LOCATIONS_ENDPOINT,
  type StockLocationListing,
} from './receiveEndpoint';
import { type PickerListings, listingById, receiveDecision } from './receiveForm';
import { newReceiveId } from './receiveId';
import { receivedLinks } from './receiveOutcomePresentation';
import {
  attemptCanQueueReceive,
  attemptWithQuantityCarriedOver,
  attemptsWithReceiveAnswered,
  attemptsWithCategoryPicked,
  attemptsWithReceiveFormChanged,
  attemptsWithReceiveQueued,
  attemptsWithReceiveRequestFailed,
  attemptsWithReceiveStarted,
  currentReceiveResponse,
  oldestAttemptAwaitingReceive,
  previousReceiptsToConfirm,
  receiveOfAttempt,
} from './receiveQueue';
import {
  SCAN_ENDPOINT,
  type ScanRequestBody,
  type ScannedLabel,
  type ManualEntryHint,
  errorMessageFromFailedRequest,
  manualEntryHintFromFailedRequest,
} from './scanEndpoint';
import {
  type ScanAttempt,
  attemptsWithAnswerQueued,
  attemptsWithDecodeFailed,
  attemptsWithDecodeSucceeded,
  attemptsWithLookupAnswered,
  attemptsWithLookupRequestFailed,
  attemptsWithLookupRequeued,
  attemptsWithLookupStarted,
  newScanAttempt,
  oldestAttemptAwaitingDecode,
  oldestAttemptAwaitingLookup,
} from './scanQueue';
import { ScannerBurstDetector, divertScannerBurstToScanInput } from './scannerBurstDiversion';
import {
  SCAN_MODES,
  SCAN_MODE_TITLES,
  isScanMode,
  readRememberedScanMode,
  writeRememberedScanMode,
} from './scanModeMemory';
import { NETUM_C750_SETUP_PROFILE } from './scannerSetupProfiles';
import { sessionSummary, sessionSummaryText } from './sessionSummary';
import {
  browserLocalStorage,
  readRememberedStockLocationId,
  usableStockLocationId,
  writeRememberedStockLocationId,
} from './stockLocationMemory';
import { SupplierNameContext, supplierNameOfLabel } from './supplierWording';
import { TI_2D_LABEL_FORMAT, TI_LABEL_EXPLANATION, TI_SHIP_TRACE_CODE_FIELD_NAME, isTiLabel, tiShipTraceCodeOf } from './tiLabel';

const MANUFACTURER_PART_NUMBER_CHOICE = 'Manufacturer part number';
const SUPPLIER_CHOICES = ['DigiKey', 'Mouser', 'LCSC'];
const MANUAL_ENTRY_CHOICES = [...SUPPLIER_CHOICES, MANUFACTURER_PART_NUMBER_CHOICE];

const BARCODE_FORMAT_DESCRIPTIONS: Record<string, string> = {
  iso15434: '2D label',
  iso15434_separators_lost: '2D label, separators lost',
  supplier_sku_only: 'Part number barcode',
  manual_entry: 'Typed by hand',
  mpn_search: 'Manufacturer part number search',
  [TI_2D_LABEL_FORMAT]: 'TI 2D label, matched to DigiKey',
};

function ValueOrAbsent({ value }: { value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === '') {
    return <Text c='dimmed'>not on label</Text>;
  }
  return <Text fw={500}>{value}</Text>;
}

function labelFieldRows(label: ScannedLabel): [string, string | number | null][] {
  return [
    ['Supplier SKU', label.supplier_sku],
    ['Manufacturer part number', label.manufacturer_part_number],
    ['Manufacturer', label.manufacturer_name],
    ['Quantity', label.quantity],
    ['Lot', label.lot_code],
    ['Date code', label.date_code],
    ['Country of origin', label.country_of_origin],
    ['Customer part number', label.customer_part_number],
    ...(isTiLabel(label) ? ([[TI_SHIP_TRACE_CODE_FIELD_NAME, tiShipTraceCodeOf(label)]] as [string, string | null][]) : []),
  ];
}

function LabelBadges({ label }: { label: ScannedLabel }) {
  return (
    <Group gap='sm'>
      {label.barcode_format !== 'mpn_search' && <Badge size='lg'>{label.supplier}</Badge>}
      <Badge size='lg' variant='light' data-barcode-format={label.barcode_format}>
        {BARCODE_FORMAT_DESCRIPTIONS[label.barcode_format] ?? label.barcode_format}
      </Badge>
    </Group>
  );
}

/** The first warning says to rescan; the fields are shown only struck through, behind a disclosure. */
function GarbledLabelCard({ label, typedText }: { label: ScannedLabel; typedText: string }) {
  const [rescanWarning, ...otherWarnings] = label.warnings;
  return (
    <Stack gap='sm' data-scan-is-garbled='true'>
      <Alert color='red' variant='filled' title='Garbled scan — rescan this label'>
        {rescanWarning ?? 'The scanner garbled this label; nothing from it is used.'}
      </Alert>
      <details>
        <summary>
          <Text component='span' c='dimmed'>
            Fields read from the garbled scan: unreliable, not used
          </Text>
        </summary>
        <Stack gap='xs' mt='xs'>
          <LabelBadges label={label} />
          <Table withRowBorders={false} verticalSpacing={2}>
            <Table.Tbody>
              {labelFieldRows(label).map(([fieldName, value]) => (
                <Table.Tr key={fieldName}>
                  <Table.Td w={220}>
                    <Text c='dimmed'>{fieldName}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Text c='dimmed' td='line-through'>
                      {value === null || value === '' ? '—' : value}
                    </Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          {otherWarnings.map((warning) => (
            <Text key={warning} size='sm' c='dimmed'>
              {warning}
            </Text>
          ))}
        </Stack>
      </details>
      <Code block>{withControlCharactersVisible(typedText)}</Code>
    </Stack>
  );
}

/** The raw scan block shows the text as typed (a backtick stays a backtick), not the server's normalized form. */
function DecodedLabelCard({ label, typedText }: { label: ScannedLabel; typedText: string }) {
  if (label.scan_is_garbled) return <GarbledLabelCard label={label} typedText={typedText} />;
  return (
    <Stack gap='sm'>
      <LabelBadges label={label} />
      {isTiLabel(label) && (
        <Alert color='blue' variant='light' title='TI label' data-ti-label-explanation='true'>
          {TI_LABEL_EXPLANATION}
        </Alert>
      )}
      <Table withRowBorders={false} verticalSpacing={4}>
        <Table.Tbody>
          {labelFieldRows(label).map(([fieldName, value]) => (
            <Table.Tr key={fieldName}>
              <Table.Td w={220}>
                <Text c='dimmed'>{fieldName}</Text>
              </Table.Td>
              <Table.Td>
                <ValueOrAbsent value={value} />
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {label.warnings.map((warning) => (
        <Alert key={warning} color='yellow' title='Check this label'>
          {warning}
        </Alert>
      ))}
      <Code block>{withControlCharactersVisible(typedText)}</Code>
    </Stack>
  );
}

/**
 * A refused scan shows why. A short one-dimensional code (a reel or warehouse code) is "Not a supplier label" and
 * offers a button to the manual entry, with the supplier the code hints at (LCSC for its reel codes) preselected.
 */
function ScanDecodeView({
  attempt,
  typePartNumberInstead,
}: {
  attempt: ScanAttempt;
  typePartNumberInstead: (hint: ManualEntryHint) => void;
}) {
  if (attempt.state === 'waiting') {
    return <Text c='dimmed'>Decoding {withControlCharactersVisible(attempt.typedText)}</Text>;
  }
  if (attempt.state === 'failed') {
    const manualEntryHint = attempt.manualEntryHint ?? null;
    return (
      <Alert color='red' title={manualEntryHint ? 'Not a supplier label' : 'Scan not recognized'}>
        <Stack gap='xs'>
          <Text>{attempt.errorMessage}</Text>
          {manualEntryHint && (
            <Group>
              <Button
                size='xs'
                variant='light'
                onClick={() => typePartNumberInstead(manualEntryHint)}
                data-type-part-number={manualEntryHint.suggestedSupplier ?? ''}
              >
                {manualEntryHint.suggestedSupplier
                  ? `Type the ${manualEntryHint.suggestedSupplier} part number`
                  : 'Type the part number'}
              </Button>
            </Group>
          )}
          <Code block>{withControlCharactersVisible(attempt.typedText)}</Code>
        </Stack>
      </Alert>
    );
  }
  return <DecodedLabelCard label={attempt.label!} typedText={attempt.typedText} />;
}

/**
 * Expanded unless the user folded it: the newest scan, any scan whose lookup waits for an answer, and any bag that
 * waits for its Receive click. A received bag folds to its one line.
 */
function isExpandedByDefault(attempt: ScanAttempt, isNewest: boolean): boolean {
  const receive = receiveOfAttempt(attempt);
  const check = checkOfAttempt(attempt);
  if (receive.status === 'received' || check.status === 'done') return false;
  if (isNewest || receive.status !== 'editing' || check.status !== 'editing') return true;
  const response = attempt.lookup?.response;
  if (!response) return false;
  if (attempt.mode !== 'receive') return isOutcomeAQuestion(response.outcome) || !!checkPlanOfAttempt(attempt);
  return isOutcomeAQuestion(response.outcome) || !!response.receive_plan;
}

/** What every card's receive panel needs from the page: its location, the picker listings, and the scan input. */
type ReceiveContext = {
  pageLocationId: number | null;
  locations: StockLocationListing[] | null;
  categories: PartCategoryListing[] | null;
  parameterTemplates: ParameterTemplate[] | null;
  listings: PickerListings;
  focusScanInput: () => void;
  typePartNumberInstead: (hint: ManualEntryHint) => void;
};

/** A click that ends a drag-select inside the summary line selects its text; it does not fold or unfold the card. */
function toggleUnlessTextWasJustSelected(toggleExpanded: () => void): void {
  if (documentHasTextSelected()) return;
  toggleExpanded();
}

function ScanAttemptCard({
  attempt,
  isExpanded,
  toggleExpanded,
  actions,
  receiveActions,
  checkActions,
  receiveContext,
}: {
  attempt: ScanAttempt;
  isExpanded: boolean;
  toggleExpanded: () => void;
  actions: IdentifyResultActions;
  receiveActions: ReceivePlanActions;
  checkActions: CheckPlanActions;
  receiveContext: ReceiveContext;
}) {
  const summary = scanAttemptSummary(attempt);
  const lookup = attempt.lookup;
  const receive = receiveOfAttempt(attempt);
  const check = checkOfAttempt(attempt);
  const inCheckMode = attempt.mode !== 'receive';
  const receivedResponse = receive.status === 'received' ? receive.lastResponse : null;
  const checkedResponse = check.status === 'done' ? check.lastResponse : null;
  const links = receivedResponse ? receivedLinks(receivedResponse) : null;
  const identify = lookup?.response ?? null;
  const plan = inCheckMode ? null : (identify?.receive_plan ?? null);
  const checkPlan = checkPlanOfAttempt(attempt);
  const lookupInProgress = !!lookup && lookup.status !== 'settled';
  return (
    <Paper
      withBorder
      p='xs'
      bg={receivedResponse || checkedResponse ? 'var(--mantine-color-green-light)' : undefined}
      data-scan-attempt={attempt.attemptId}
      data-scan-mode={attempt.mode}
      data-check-status={check.status}
      data-check-outcome={check.lastResponse?.outcome ?? ''}
      data-scan-summary-badge={summary.badge}
      data-scan-expanded={isExpanded ? 'true' : 'false'}
      data-lookup-outcome={lookup?.response?.outcome ?? ''}
      data-lookup-busy={lookupInProgress ? 'true' : 'false'}
      data-receive-status={receive.status}
      data-receive-outcome={receive.lastResponse?.outcome ?? ''}
      data-received-stock-item={receivedResponse?.stock_item?.stock_item_id ?? ''}
    >
      <Group gap='sm' wrap='nowrap'>
        <UnstyledButton
          component='div'
          role='button'
          onClick={() => toggleUnlessTextWasJustSelected(toggleExpanded)}
          tabIndex={-1}
          style={{ flex: 1, minWidth: 0 }}
          data-scan-summary-line='true'
        >
          <Group gap='sm' wrap='nowrap'>
            <Text size='sm' c='dimmed' w={28}>
              #{attempt.attemptId}
            </Text>
            <Badge color={summary.color} variant='light' miw={110}>
              {summary.badge}
            </Badge>
            {inCheckMode && (
              <Badge color='grape' variant='outline' size='sm' data-scan-mode-badge={attempt.mode}>
                {SCAN_MODE_TITLES[attempt.mode]}
              </Badge>
            )}
            <Text size='sm' truncate='end' style={{ flex: 1 }} data-scan-summary-text='true'>
              {withControlCharactersVisible(summary.text)}
            </Text>
            <Text size='xs' c='dimmed'>
              {isExpanded ? 'hide' : 'show'}
            </Text>
          </Group>
        </UnstyledButton>
        {links && <ReceivedLinks stockItemUrl={links.stockItemUrl} partUrl={links.partUrl} />}
      </Group>
      {isExpanded && (
        <SupplierNameContext.Provider value={supplierNameOfLabel(lookup?.response?.label ?? attempt.label)}>
        <Stack gap='sm' mt='sm'>
          {receivedResponse && <ReceivedDetails response={receivedResponse} />}
          {checkedResponse && <CheckedDetails response={checkedResponse} />}
          {lookup && (
            <IdentifyResultView
              response={lookup.response}
              lookupInProgress={lookupInProgress}
              requestErrorMessage={lookup.requestErrorMessage}
              actions={actions}
              scanMode={attempt.mode}
              receiveNotice={
                inCheckMode ? (
                  <CheckAnswerNotice
                    response={currentCheckResponse(attempt)}
                    requestErrorMessage={check.requestErrorMessage}
                  />
                ) : (
                  <ReceiveAnswerNotice
                    response={currentReceiveResponse(attempt)}
                    requestErrorMessage={receive.requestErrorMessage}
                  />
                )
              }
              checkPanel={
                checkPlan && !checkedResponse ? (
                  <CheckPlanPanel
                    plan={checkPlan}
                    check={check}
                    blockingReason={checkDecision(attempt).reason}
                    parameterTemplates={receiveContext.parameterTemplates}
                    lookupInProgress={lookupInProgress}
                    actions={checkActions}
                  />
                ) : null
              }
              receivePanel={
                identify && plan && !receivedResponse ? (
                  <ReceivePlanPanel
                    identify={identify}
                    plan={plan}
                    receive={receive}
                    previousReceipts={previousReceiptsToConfirm(attempt)}
                    pageLocationId={receiveContext.pageLocationId}
                    locations={receiveContext.locations}
                    categories={receiveContext.categories}
                    parameterTemplates={receiveContext.parameterTemplates}
                    listings={receiveContext.listings}
                    lookupInProgress={lookupInProgress}
                    actions={receiveActions}
                    afterPick={receiveContext.focusScanInput}
                  />
                ) : null
              }
            />
          )}
          <ScanDecodeView attempt={attempt} typePartNumberInstead={receiveContext.typePartNumberInstead} />
        </Stack>
        </SupplierNameContext.Provider>
      )}
    </Paper>
  );
}

/** Decision 3: one location for the page, kept in this browser; Receive is disabled while there is none. */
function StockLocationBar({
  locations,
  storedLocationId,
  pageLocationId,
  pickerErrorMessage,
  chooseLocation,
}: {
  locations: StockLocationListing[] | null;
  storedLocationId: number | null;
  pageLocationId: number | null;
  pickerErrorMessage: string | null;
  chooseLocation: (locationId: number | null) => void;
}) {
  const storedLocationUnusable = storedLocationId !== null && pageLocationId === null;
  return (
    <Stack gap={4} data-page-location-bar='true' data-page-location-id={pageLocationId ?? ''}>
      <Select
        label='Receive into stock location'
        placeholder={locations === null ? 'Loading stock locations…' : 'Search stock locations'}
        data={stockLocationOptions(locations)}
        value={pageLocationId === null ? null : String(pageLocationId)}
        onChange={(value) => chooseLocation(value === null || value === '' ? null : Number(value))}
        searchable
        clearable
        limit={PICKER_OPTIONS_SHOWN_AT_ONCE}
        nothingFoundMessage='No location matches'
        autoComplete='off'
        spellCheck={false}
        data-page-location-input='true'
      />
      {pageLocationId === null && (
        <Alert color='yellow' variant='light' p='xs' data-page-location-missing='true'>
          <Text size='sm'>
            {storedLocationUnusable
              ? 'The stock location remembered in this browser no longer exists or is structural. Choose one; Receive stays disabled until then.'
              : 'No stock location chosen. Choose one; Receive stays disabled until then (a card can also choose its own).'}
          </Text>
        </Alert>
      )}
      {pickerErrorMessage && (
        <Alert color='red' variant='light' p='xs' title='Could not load the stock locations or categories'>
          <Text size='sm'>{pickerErrorMessage}</Text>
        </Alert>
      )}
    </Stack>
  );
}

function ReceiveTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const scanInputRef = useRef<HTMLInputElement>(null);
  const nextAttemptId = useRef(1);
  const [attempts, setAttempts] = useState<ScanAttempt[]>([]);
  const [expandedOverrides, setExpandedOverrides] = useState<Record<number, boolean>>({});
  const [manualSupplier, setManualSupplier] = useState<string | null>('DigiKey');
  const [manualSku, setManualSku] = useState('');
  const [manualEntryCarriedQuantity, setManualEntryCarriedQuantity] = useState<number | null>(null);
  const manualSkuInputRef = useRef<HTMLInputElement>(null);
  const decodeRequestInFlight = useRef(false);
  const identifyRequestInFlight = useRef(false);
  const receiveRequestInFlight = useRef(false);
  const checkRequestInFlight = useRef(false);
  const [scanMode, setScanMode] = useState<ScanMode>(() => readRememberedScanMode(browserLocalStorage()));
  const scanModeForNewScans = useRef(scanMode);
  scanModeForNewScans.current = scanMode;
  const [storedLocationId, setStoredLocationId] = useState<number | null>(() =>
    readRememberedStockLocationId(browserLocalStorage()),
  );
  const [locations, setLocations] = useState<StockLocationListing[] | null>(null);
  const [categories, setCategories] = useState<PartCategoryListing[] | null>(null);
  const [parameterTemplates, setParameterTemplates] = useState<ParameterTemplate[] | null>(null);
  const [pickerErrorMessage, setPickerErrorMessage] = useState<string | null>(null);
  const pageLocationId = usableStockLocationId(storedLocationId, locations);
  const listings: PickerListings = useMemo(
    () => ({
      locationsById: listingById(locations, (location) => location.location_id),
      categoriesById: listingById(categories, (category) => category.category_id),
    }),
    [locations, categories],
  );

  const pointerButtonIsHeld = useRef(false);
  const scanPageIsActive = useRef(isActive);
  scanPageIsActive.current = isActive;
  const focusScanInput = useCallback(() => {
    if (!documentHasTextSelected()) scanInputRef.current?.focus({ preventScroll: true });
  }, []);
  const bringScanInputToTheTopOfThePage = useCallback(() => {
    window.scrollTo({ top: 0 });
    scanInputRef.current?.focus({ preventScroll: true });
  }, []);
  const returnFocusToScanInputWhenIdle = useCallback(() => {
    const focusedElement = document.activeElement;
    const facts = {
      scanPageIsActive: scanPageIsActive.current,
      focusIsOnTheDocumentBody: focusedElement === null || focusedElement === document.body,
      pointerButtonIsHeld: pointerButtonIsHeld.current,
      textIsSelected: documentHasTextSelected(),
    };
    if (scanInputMayTakeBackFocus(facts)) scanInputRef.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const notePointerPressed = () => {
      pointerButtonIsHeld.current = true;
    };
    const notePointerReleased = () => {
      pointerButtonIsHeld.current = false;
      window.setTimeout(returnFocusToScanInputWhenIdle, 0);
    };
    window.addEventListener('pointerdown', notePointerPressed, true);
    window.addEventListener('pointerup', notePointerReleased, true);
    window.addEventListener('pointercancel', notePointerReleased, true);
    return () => {
      window.removeEventListener('pointerdown', notePointerPressed, true);
      window.removeEventListener('pointerup', notePointerReleased, true);
      window.removeEventListener('pointercancel', notePointerReleased, true);
    };
  }, [returnFocusToScanInputWhenIdle]);

  const enqueueScan = useCallback(
    (typedText: string, requestBody: ScanRequestBody, carriedLabelQuantity: number | null = null) => {
      const attemptId = nextAttemptId.current++;
      const mode = scanModeForNewScans.current;
      const attempt = attemptWithQuantityCarriedOver(
        newScanAttempt(attemptId, typedText, requestBody, mode),
        carriedLabelQuantity,
      );
      setAttempts((previous) => [attempt, ...previous]);
    },
    [],
  );

  useEffect(() => {
    if (decodeRequestInFlight.current) return;
    const oldestWaiting = oldestAttemptAwaitingDecode(attempts);
    if (!oldestWaiting) return;
    decodeRequestInFlight.current = true;
    context.api
      .post(SCAN_ENDPOINT, oldestWaiting.requestBody)
      .then((response: any) => {
        decodeRequestInFlight.current = false;
        setAttempts((previous) => attemptsWithDecodeSucceeded(previous, oldestWaiting.attemptId, response.data.label));
      })
      .catch((error: any) => {
        decodeRequestInFlight.current = false;
        setAttempts((previous) =>
          attemptsWithDecodeFailed(
            previous,
            oldestWaiting.attemptId,
            errorMessageFromFailedRequest(error),
            manualEntryHintFromFailedRequest(error),
          ),
        );
      });
  }, [attempts, context.api]);

  useEffect(() => {
    if (identifyRequestInFlight.current) return;
    const oldestQueued = oldestAttemptAwaitingLookup(attempts);
    if (!oldestQueued?.lookup) return;
    const { attemptId } = oldestQueued;
    const { requestNumber, answersToSend } = oldestQueued.lookup;
    identifyRequestInFlight.current = true;
    setAttempts((previous) => attemptsWithLookupStarted(previous, attemptId, requestNumber));
    context.api
      .post(IDENTIFY_ENDPOINT, identifyRequestBodyForMode(oldestQueued.requestBody, answersToSend, oldestQueued.mode))
      .then((response: any) => {
        identifyRequestInFlight.current = false;
        setAttempts((previous) => attemptsWithLookupAnswered(previous, attemptId, requestNumber, response.data));
      })
      .catch((error: any) => {
        identifyRequestInFlight.current = false;
        setAttempts((previous) =>
          attemptsWithLookupRequestFailed(previous, attemptId, requestNumber, errorMessageFromFailedRequest(error)),
        );
      });
  }, [attempts, context.api]);

  useEffect(() => {
    if (!isActive) return;
    const reportPickerFailure = (error: any) => setPickerErrorMessage(errorMessageFromFailedRequest(error));
    setPickerErrorMessage(null);
    context.api
      .get(STOCK_LOCATIONS_ENDPOINT)
      .then((response: any) => setLocations(response.data.locations))
      .catch(reportPickerFailure);
    context.api
      .get(PART_CATEGORIES_ENDPOINT)
      .then((response: any) => setCategories(response.data.categories))
      .catch(reportPickerFailure);
    context.api
      .get(PARAMETER_TEMPLATES_ENDPOINT)
      .then((response: any) => setParameterTemplates(response.data.parameter_templates))
      .catch(reportPickerFailure);
  }, [context.api, isActive]);

  useEffect(() => {
    if (receiveRequestInFlight.current) return;
    const oldestQueued = oldestAttemptAwaitingReceive(attempts);
    const bodyToSend = oldestQueued?.receive?.bodyToSend;
    if (!oldestQueued?.receive || !bodyToSend) return;
    const { attemptId } = oldestQueued;
    const { requestNumber } = oldestQueued.receive;
    receiveRequestInFlight.current = true;
    setAttempts((previous) => attemptsWithReceiveStarted(previous, attemptId, requestNumber));
    context.api
      .post(RECEIVE_ENDPOINT, bodyToSend)
      .then((response: any) => {
        receiveRequestInFlight.current = false;
        if (response.data?.outcome === 'received') {
          setExpandedOverrides(({ [attemptId]: _foldedNow, ...others }) => others);
        }
        setAttempts((previous) => attemptsWithReceiveAnswered(previous, attemptId, requestNumber, response.data));
      })
      .catch((error: any) => {
        receiveRequestInFlight.current = false;
        setAttempts((previous) =>
          attemptsWithReceiveRequestFailed(previous, attemptId, requestNumber, errorMessageFromFailedRequest(error)),
        );
      });
  }, [attempts, context.api]);

  useEffect(() => {
    if (checkRequestInFlight.current) return;
    const oldestQueued = oldestAttemptAwaitingCheck(attempts);
    const bodyToSend = oldestQueued?.check?.bodyToSend;
    if (!oldestQueued?.check || !bodyToSend || oldestQueued.mode === 'receive') return;
    const { attemptId } = oldestQueued;
    const { requestNumber } = oldestQueued.check;
    checkRequestInFlight.current = true;
    setAttempts((previous) => attemptsWithCheckStarted(previous, attemptId, requestNumber));
    context.api
      .post(checkEndpointOfMode(oldestQueued.mode), bodyToSend)
      .then((response: any) => {
        checkRequestInFlight.current = false;
        if (response.data?.outcome === 'counted' || response.data?.outcome === 'checked') {
          setExpandedOverrides(({ [attemptId]: _foldedNow, ...others }) => others);
        }
        setAttempts((previous) => attemptsWithCheckAnswered(previous, attemptId, requestNumber, response.data));
      })
      .catch((error: any) => {
        checkRequestInFlight.current = false;
        setAttempts((previous) =>
          attemptsWithCheckRequestFailed(previous, attemptId, requestNumber, errorMessageFromFailedRequest(error)),
        );
      });
  }, [attempts, context.api]);

  const chooseScanMode = (mode: string) => {
    if (!isScanMode(mode)) return;
    setScanMode(mode);
    writeRememberedScanMode(browserLocalStorage(), mode);
    focusScanInput();
  };

  const chooseLocation = (locationId: number | null) => {
    setStoredLocationId(locationId);
    writeRememberedStockLocationId(browserLocalStorage(), locationId);
    focusScanInput();
  };

  useEffect(() => {
    if (!isActive) return;
    focusScanInput();
    const scannerBurstDetector = new ScannerBurstDetector();
    let personTextBoxBeingWatched: HTMLInputElement | null = null;
    const keepScansInScanInput = (event: KeyboardEvent) => {
      const scanInput = scanInputRef.current;
      const activeElement = document.activeElement;
      if (!scanInput || activeElement === scanInput) {
        scannerBurstDetector.reset();
        return;
      }
      if (activeElement instanceof HTMLInputElement && isEditableElement(activeElement)) {
        if (activeElement !== personTextBoxBeingWatched) {
          scannerBurstDetector.reset();
          personTextBoxBeingWatched = activeElement;
        }
        const verdict = scannerBurstDetector.observeKeydown(event, activeElement.value);
        if (verdict.scannerBurstDetected) {
          divertScannerBurstToScanInput(event, activeElement, scanInput, verdict.valueBeforeBurst);
        }
        return;
      }
      if (isEditableElement(activeElement)) return;
      if (keydownIsStrayTypingForTheScanInput(event)) scanInput.focus({ preventScroll: true });
    };
    window.addEventListener('keydown', keepScansInScanInput, true);
    return () => window.removeEventListener('keydown', keepScansInScanInput, true);
  }, [focusScanInput, isActive]);

  useEffect(() => {
    const scanInput = scanInputRef.current;
    if (!scanInput) return;
    return attachKeyboardWedgeCapture(scanInput, ({ typedText }) =>
      enqueueScan(typedText, { barcode: typedText }),
    );
  }, [enqueueScan]);

  const submitManualEntry = () => {
    if (!manualSupplier || manualSku.trim() === '') return;
    if (manualSupplier === MANUFACTURER_PART_NUMBER_CHOICE) {
      enqueueScan(manualSku, { manufacturer_part_number: manualSku }, manualEntryCarriedQuantity);
    } else {
      enqueueScan(manualSku, { supplier: manualSupplier, supplier_sku: manualSku }, manualEntryCarriedQuantity);
    }
    setManualSku('');
    setManualEntryCarriedQuantity(null);
    focusScanInput();
  };

  const actionsForAttempt = (attemptId: number): IdentifyResultActions => ({
    answer: (newAnswer: IdentifyAnswers) => {
      setAttempts((previous) => attemptsWithAnswerQueued(previous, attemptId, newAnswer));
      focusScanInput();
    },
    retry: () => {
      setAttempts((previous) => attemptsWithLookupRequeued(previous, attemptId));
      focusScanInput();
    },
    enterManually: () => {
      const label = attempts.find((each) => each.attemptId === attemptId)?.lookup?.response?.label;
      if (label?.barcode_format === 'mpn_search') {
        setManualSupplier('DigiKey');
        setManualSku('');
        setManualEntryCarriedQuantity(null);
      } else {
        if (!label?.supplier_sku) return;
        setManualSupplier(SUPPLIER_CHOICES.includes(label.supplier) ? label.supplier : 'DigiKey');
        setManualSku(label.supplier_sku);
        setManualEntryCarriedQuantity(label.quantity);
      }
      window.setTimeout(() => {
        manualSkuInputRef.current?.focus();
        manualSkuInputRef.current?.scrollIntoView({ block: 'center' });
      }, 0);
    },
    forgetRememberedManufacturer: (digikeyManufacturerId: number, supplierName: string) => {
      const lookUpAgainEveryScanThatUsedIt = () =>
        setAttempts((previous) =>
          previous.reduce(
            (updated, attempt) =>
              attempt.lookup?.response?.manufacturer?.remembered_choice?.digikey_manufacturer_id ===
                digikeyManufacturerId && supplierNameOfLabel(attempt.lookup?.response?.label) === supplierName
                ? attemptsWithLookupRequeued(updated, attempt.attemptId)
                : updated,
            previous,
          ),
        );
      context.api
        .delete(rememberedManufacturerEndpoint(digikeyManufacturerId, supplierName))
        .catch(() => undefined)
        .finally(lookUpAgainEveryScanThatUsedIt);
      focusScanInput();
    },
  });

  const receiveActionsForAttempt = (attemptId: number): ReceivePlanActions => ({
    changeForm: (formChange) =>
      setAttempts((previous) => {
        const { pickedCategoryId, ...otherChanges } = formChange;
        const changed = attemptsWithReceiveFormChanged(previous, attemptId, otherChanges);
        return pickedCategoryId === undefined ? changed : attemptsWithCategoryPicked(changed, attemptId, pickedCategoryId);
      }),
    pickVariant: (digikeyProductNumber) => {
      setAttempts((previous) =>
        attemptsWithAnswerQueued(previous, attemptId, { digikey_variant_product_number: digikeyProductNumber }),
      );
      focusScanInput();
    },
    pickParameterTemplate: pickParameterTemplateForAttempt(attemptId),
    tickMpnSupplierPart: (optionKey, ticked) => {
      setAttempts((previous) => {
        const settledKeys = previous.find((each) => each.attemptId === attemptId)?.lookup?.settledAnswers
          .mpn_supplier_part_keys;
        const keys = supplierPartKeysWithTick(settledKeys, optionKey, ticked);
        return attemptsWithAnswerQueued(previous, attemptId, { mpn_supplier_part_keys: keys });
      });
      focusScanInput();
    },
    receive: (receiveDuplicateAnyway) => {
      setAttempts((previous) => {
        const attempt = previous.find((each) => each.attemptId === attemptId);
        const plan = attempt?.lookup?.response?.receive_plan;
        if (!attempt?.lookup || !plan || !attemptCanQueueReceive(attempt)) return previous;
        const decision = receiveDecision(
          { plan, form: receiveOfAttempt(attempt).form, pageLocationId, listings },
          attempt.requestBody,
          attempt.lookup.settledAnswers,
          receiveDuplicateAnyway,
        );
        return decision.body ? attemptsWithReceiveQueued(previous, attemptId, decision.body, newReceiveId()) : previous;
      });
      bringScanInputToTheTopOfThePage();
    },
  });

  const pickParameterTemplateForAttempt = (attemptId: number) => (digikeyParameterId: number, templateId: number | null | undefined) => {
    setAttempts((previous) => {
      const settledPicks = previous.find((each) => each.attemptId === attemptId)?.lookup?.settledAnswers
        .parameter_template_choices;
      const picks = parameterTemplateChoicesWithPick(settledPicks, digikeyParameterId, templateId);
      return attemptsWithAnswerQueued(previous, attemptId, { parameter_template_choices: picks });
    });
    focusScanInput();
  };

  const checkActionsForAttempt = (attemptId: number): CheckPlanActions => ({
    changeForm: (formChange) => setAttempts((previous) => attemptsWithCheckFormChanged(previous, attemptId, formChange)),
    tickParameter: (parameterTemplateId, ticked) =>
      setAttempts((previous) => attemptsWithParameterTicked(previous, attemptId, parameterTemplateId, ticked)),
    pickParameterTemplate: pickParameterTemplateForAttempt(attemptId),
    apply: () => {
      setAttempts((previous) => attemptsWithCheckQueued(previous, attemptId, newReceiveId()));
      focusScanInput();
    },
    switchToReceive: () => {
      setAttempts((previous) => attemptsSwitchedToReceive(previous, attemptId));
      focusScanInput();
    },
  });

  const typePartNumberInstead = (hint: ManualEntryHint) => {
    if (hint.suggestedSupplier) setManualSupplier(hint.suggestedSupplier);
    setManualEntryCarriedQuantity(null);
    manualSkuInputRef.current?.focus();
  };

  const receiveContext: ReceiveContext = {
    pageLocationId,
    locations,
    categories,
    parameterTemplates,
    listings,
    focusScanInput,
    typePartNumberInstead,
  };
  const summaryOfSession = sessionSummary(attempts);

  const toggleExpanded = (attemptId: number, currentlyExpanded: boolean) => {
    setExpandedOverrides((previous) => ({ ...previous, [attemptId]: !currentlyExpanded }));
    focusScanInput();
  };

  return (
    <Stack gap='md' pt='md'>
      <Stack gap={4}>
        <SegmentedControl
          value={scanMode}
          onChange={chooseScanMode}
          data={SCAN_MODES.map((mode) => ({ value: mode, label: SCAN_MODE_TITLES[mode] }))}
          data-scan-mode-toggle={scanMode}
        />
        {scanMode !== 'receive' && (
          <Text size='xs' c='dimmed' data-scan-mode-explanation={scanMode}>
            {scanMode === 'stock_check'
              ? 'Stock check: scan a bag, count it, and record the count on its stock item. Nothing is received.'
              : 'Part check: scan a bag to compare its part with its supplier (DigiKey, LCSC or Mouser); only what you tick is written.'}
          </Text>
        )}
      </Stack>
      {scanMode === 'receive' ? (
        <StockLocationBar
          locations={locations}
          storedLocationId={storedLocationId}
          pageLocationId={pageLocationId}
          pickerErrorMessage={pickerErrorMessage}
          chooseLocation={chooseLocation}
        />
      ) : (
        pickerErrorMessage && (
          <Alert color='red' variant='light' p='xs' title='Could not load the parameter templates'>
            <Text size='sm'>{pickerErrorMessage}</Text>
          </Alert>
        )
      )}
      <TextInput
        ref={scanInputRef}
        size='xl'
        label='Scan a component bag'
        placeholder='Scanner input lands here'
        onBlur={() => window.setTimeout(returnFocusToScanInputWhenIdle, 0)}
        autoComplete='off'
        spellCheck={false}
        data-scan-input='true'
      />
      <Group align='end' gap='sm'>
        <Select
          label='Supplier'
          data={MANUAL_ENTRY_CHOICES}
          value={manualSupplier}
          onChange={setManualSupplier}
          allowDeselect={false}
          w={230}
          data-manual-supplier-select='true'
        />
        <TextInput
          ref={manualSkuInputRef}
          label={
            manualSupplier === MANUFACTURER_PART_NUMBER_CHOICE
              ? 'Or type a manufacturer part number (searched at every configured supplier)'
              : 'Or type a supplier part number'
          }
          value={manualSku}
          description={
            manualEntryCarriedQuantity !== null
              ? `From the blocked scan; its quantity ${manualEntryCarriedQuantity} is kept. Edit the number if needed.`
              : undefined
          }
          onChange={(event) => setManualSku(event.currentTarget.value)}
          data-manual-sku-input='true'
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault();
              submitManualEntry();
            }
          }}
          autoComplete='off'
          spellCheck={false}
          style={{ flexGrow: 1 }}
        />
        <Button onClick={submitManualEntry} disabled={!manualSku.trim()}>
          Look up
        </Button>
      </Group>
      {attempts.length > 0 && (
        <Stack gap='xs'>
          <Group justify='space-between' align='baseline'>
            {attempts.length > 1 ? <Title order={5}>Scans this session ({attempts.length})</Title> : <span />}
            <Text
              size='sm'
              c='dimmed'
              data-session-summary='true'
              data-session-received={summaryOfSession.received}
              data-session-checked={summaryOfSession.checked}
              data-session-waiting={summaryOfSession.waiting}
              data-session-blocked={summaryOfSession.blocked}
            >
              {sessionSummaryText(summaryOfSession)}
            </Text>
          </Group>
          {attempts.map((attempt, index) => {
            const isExpanded = expandedOverrides[attempt.attemptId] ?? isExpandedByDefault(attempt, index === 0);
            return (
              <ScanAttemptCard
                key={attempt.attemptId}
                attempt={attempt}
                isExpanded={isExpanded}
                toggleExpanded={() => toggleExpanded(attempt.attemptId, isExpanded)}
                actions={actionsForAttempt(attempt.attemptId)}
                receiveActions={receiveActionsForAttempt(attempt.attemptId)}
                checkActions={checkActionsForAttempt(attempt.attemptId)}
                receiveContext={receiveContext}
              />
            );
          })}
        </Stack>
      )}
    </Stack>
  );
}

function ReceivePage({ context }: { context: InvenTreePluginContext }) {
  const [pageTab, setPageTab] = useState<PageTab>(() => initialPageTab(window.location.hash, browserLocalStorage()));
  const showPageTab = useCallback((tab: PageTab) => {
    setPageTab(tab);
    try {
      window.history.replaceState(window.history.state, '', formatPageTabHash(tab));
    } catch {
      return;
    }
  }, []);
  useEffect(() => {
    const followHashLink = () => {
      const linkedTab = parsePageTab(window.location.hash);
      if (linkedTab) setPageTab(linkedTab);
    };
    window.addEventListener('hashchange', followHashLink);
    return () => window.removeEventListener('hashchange', followHashLink);
  }, []);
  const isSettingsSubTabActive = (subTab: SettingsSubTab) =>
    pageTab.top === 'settings' && pageTab.settingsSubTab === subTab;
  return (
    <Stack gap='md' p='md' maw={1000}>
      <Title order={2}>BinGoblin</Title>
      <Tabs
        value={pageTab.top}
        onChange={(value) => showPageTab(value === 'settings' ? settingsPageTab(pageTab.settingsSubTab) : SCAN_PAGE_TAB)}
      >
        <Tabs.List>
          <Tabs.Tab value='scan'>Scan</Tabs.Tab>
          <Tabs.Tab value='settings'>Settings</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value='scan'>
          <ReceiveTab context={context} isActive={pageTab.top === 'scan'} />
        </Tabs.Panel>
        <Tabs.Panel value='settings'>
          <Tabs
            value={pageTab.settingsSubTab}
            onChange={(value) => isSettingsSubTab(value) && showPageTab(settingsPageTab(value))}
            mt='sm'
          >
            <Tabs.List>
              {SETTINGS_SUB_TABS.map((subTab) => (
                <Tabs.Tab key={subTab.value} value={subTab.value}>
                  {subTab.title}
                </Tabs.Tab>
              ))}
            </Tabs.List>
            <Tabs.Panel value='scanner-setup'>
              <ScannerSetupTab
                context={context}
                profile={NETUM_C750_SETUP_PROFILE}
                isActive={isSettingsSubTabActive('scanner-setup')}
              />
            </Tabs.Panel>
            <Tabs.Panel value='remembered-manufacturers'>
              <RememberedManufacturersTab context={context} isActive={isSettingsSubTabActive('remembered-manufacturers')} />
            </Tabs.Panel>
            <Tabs.Panel value='remembered-categories'>
              <RememberedCategoriesTab context={context} isActive={isSettingsSubTabActive('remembered-categories')} />
            </Tabs.Panel>
            <Tabs.Panel value='parameter-mapping'>
              <ParameterMappingTab context={context} isActive={isSettingsSubTabActive('parameter-mapping')} />
            </Tabs.Panel>
            <Tabs.Panel value='starter-categories'>
              <StarterCategoriesTab context={context} isActive={isSettingsSubTabActive('starter-categories')} />
            </Tabs.Panel>
            <Tabs.Panel value='duplicate-parameters'>
              <DuplicateParametersTab context={context} isActive={isSettingsSubTabActive('duplicate-parameters')} />
            </Tabs.Panel>
            <Tabs.Panel value='pricing'>
              <PricingTab context={context} isActive={isSettingsSubTabActive('pricing')} />
            </Tabs.Panel>
          </Tabs>
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

export function renderReceivePage(context: InvenTreePluginContext) {
  return <ReceivePage context={context} />;
}
