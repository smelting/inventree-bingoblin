import {
  Alert,
  Badge,
  Button,
  Code,
  Group,
  Paper,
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
import React, { useCallback, useEffect, useRef, useState } from 'react';

import { IdentifyResultView, type IdentifyResultActions } from './IdentifyResultView';
import { RememberedManufacturersTab } from './RememberedManufacturersTab';
import { ScannerSetupTab } from './ScannerSetupTab';
import { identifyRequestBody } from './identifyAnswers';
import { IDENTIFY_ENDPOINT, type IdentifyAnswers, rememberedManufacturerEndpoint } from './identifyEndpoint';
import { isOutcomeAQuestion, scanAttemptSummary } from './identifyOutcomePresentation';
import { attachKeyboardWedgeCapture, isEditableElement, withControlCharactersVisible } from './keyboardWedgeCapture';
import {
  SCAN_ENDPOINT,
  type ScanRequestBody,
  type ScannedLabel,
  errorMessageFromFailedRequest,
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
import { NETUM_C750_SETUP_PROFILE } from './scannerSetupProfiles';

const SUPPLIER_CHOICES = ['DigiKey', 'Mouser', 'LCSC'];
const RECEIVE_TAB = 'receive';
const SCANNER_SETUP_TAB = 'scanner-setup';
const REMEMBERED_MANUFACTURERS_TAB = 'remembered-manufacturers';

const BARCODE_FORMAT_DESCRIPTIONS: Record<string, string> = {
  iso15434: '2D label',
  iso15434_separators_lost: '2D label, separators lost',
  supplier_sku_only: 'Part number barcode',
  manual_entry: 'Typed by hand',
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
  ];
}

function LabelBadges({ label }: { label: ScannedLabel }) {
  return (
    <Group gap='sm'>
      <Badge size='lg'>{label.supplier}</Badge>
      <Badge size='lg' variant='light'>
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

function ScanDecodeView({ attempt }: { attempt: ScanAttempt }) {
  if (attempt.state === 'waiting') {
    return <Text c='dimmed'>Decoding {withControlCharactersVisible(attempt.typedText)}</Text>;
  }
  if (attempt.state === 'failed') {
    return (
      <Alert color='red' title='Scan not recognized'>
        <Stack gap='xs'>
          <Text>{attempt.errorMessage}</Text>
          <Code block>{withControlCharactersVisible(attempt.typedText)}</Code>
        </Stack>
      </Alert>
    );
  }
  return <DecodedLabelCard label={attempt.label!} typedText={attempt.typedText} />;
}

/** Expanded unless the user folded it: the newest scan, and any scan whose lookup waits for an answer. */
function isExpandedByDefault(attempt: ScanAttempt, isNewest: boolean): boolean {
  if (isNewest) return true;
  const response = attempt.lookup?.response;
  return response ? isOutcomeAQuestion(response.outcome) : false;
}

function ScanAttemptCard({
  attempt,
  isExpanded,
  toggleExpanded,
  actions,
}: {
  attempt: ScanAttempt;
  isExpanded: boolean;
  toggleExpanded: () => void;
  actions: IdentifyResultActions;
}) {
  const summary = scanAttemptSummary(attempt);
  const lookup = attempt.lookup;
  return (
    <Paper
      withBorder
      p='xs'
      data-scan-attempt={attempt.attemptId}
      data-scan-summary-badge={summary.badge}
      data-scan-expanded={isExpanded ? 'true' : 'false'}
      data-lookup-outcome={lookup?.response?.outcome ?? ''}
      data-lookup-busy={lookup && lookup.status !== 'settled' ? 'true' : 'false'}
    >
      <UnstyledButton
        onClick={toggleExpanded}
        onMouseDown={(event) => event.preventDefault()}
        tabIndex={-1}
        w='100%'
        data-scan-summary-line='true'
      >
        <Group gap='sm' wrap='nowrap'>
          <Text size='sm' c='dimmed' w={28}>
            #{attempt.attemptId}
          </Text>
          <Badge color={summary.color} variant='light' miw={110}>
            {summary.badge}
          </Badge>
          <Text size='sm' truncate='end' style={{ flex: 1 }}>
            {withControlCharactersVisible(summary.text)}
          </Text>
          <Text size='xs' c='dimmed'>
            {isExpanded ? 'hide' : 'show'}
          </Text>
        </Group>
      </UnstyledButton>
      {isExpanded && (
        <Stack gap='sm' mt='sm'>
          {lookup && (
            <IdentifyResultView
              response={lookup.response}
              lookupInProgress={lookup.status !== 'settled'}
              requestErrorMessage={lookup.requestErrorMessage}
              actions={actions}
            />
          )}
          <ScanDecodeView attempt={attempt} />
        </Stack>
      )}
    </Paper>
  );
}

function ReceiveTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const scanInputRef = useRef<HTMLInputElement>(null);
  const nextAttemptId = useRef(1);
  const [attempts, setAttempts] = useState<ScanAttempt[]>([]);
  const [expandedOverrides, setExpandedOverrides] = useState<Record<number, boolean>>({});
  const [manualSupplier, setManualSupplier] = useState<string | null>('DigiKey');
  const [manualSku, setManualSku] = useState('');
  const decodeRequestInFlight = useRef(false);
  const identifyRequestInFlight = useRef(false);

  const focusScanInput = useCallback(() => scanInputRef.current?.focus(), []);

  const enqueueScan = useCallback((typedText: string, requestBody: ScanRequestBody) => {
    const attemptId = nextAttemptId.current++;
    setAttempts((previous) => [newScanAttempt(attemptId, typedText, requestBody), ...previous]);
  }, []);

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
          attemptsWithDecodeFailed(previous, oldestWaiting.attemptId, errorMessageFromFailedRequest(error)),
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
      .post(IDENTIFY_ENDPOINT, identifyRequestBody(oldestQueued.requestBody, answersToSend))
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
      if (event.key.length === 1 && !event.ctrlKey && !event.metaKey) focusScanInput();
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
    enqueueScan(manualSku, { supplier: manualSupplier, supplier_sku: manualSku });
    setManualSku('');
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
    forgetRememberedManufacturer: (digikeyManufacturerId: number) => {
      const lookUpAgainEveryScanThatUsedIt = () =>
        setAttempts((previous) =>
          previous.reduce(
            (updated, attempt) =>
              attempt.lookup?.response?.manufacturer?.remembered_choice?.digikey_manufacturer_id ===
              digikeyManufacturerId
                ? attemptsWithLookupRequeued(updated, attempt.attemptId)
                : updated,
            previous,
          ),
        );
      context.api
        .delete(rememberedManufacturerEndpoint(digikeyManufacturerId))
        .catch(() => undefined)
        .finally(lookUpAgainEveryScanThatUsedIt);
      focusScanInput();
    },
  });

  const toggleExpanded = (attemptId: number, currentlyExpanded: boolean) => {
    setExpandedOverrides((previous) => ({ ...previous, [attemptId]: !currentlyExpanded }));
    focusScanInput();
  };

  return (
    <Stack gap='md' pt='md'>
      <TextInput
        ref={scanInputRef}
        size='xl'
        label='Scan a component bag'
        placeholder='Scanner input lands here'
        onBlur={() =>
          window.setTimeout(() => {
            if (isActive && document.activeElement === document.body) focusScanInput();
          }, 0)
        }
        autoComplete='off'
        spellCheck={false}
        data-scan-input='true'
      />
      <Group align='end' gap='sm'>
        <Select
          label='Supplier'
          data={SUPPLIER_CHOICES}
          value={manualSupplier}
          onChange={setManualSupplier}
          allowDeselect={false}
          w={140}
        />
        <TextInput
          label='Or type a supplier part number'
          value={manualSku}
          onChange={(event) => setManualSku(event.currentTarget.value)}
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
          {attempts.length > 1 && (
            <Title order={5}>
              Scans this session ({attempts.length})
            </Title>
          )}
          {attempts.map((attempt, index) => {
            const isExpanded = expandedOverrides[attempt.attemptId] ?? isExpandedByDefault(attempt, index === 0);
            return (
              <ScanAttemptCard
                key={attempt.attemptId}
                attempt={attempt}
                isExpanded={isExpanded}
                toggleExpanded={() => toggleExpanded(attempt.attemptId, isExpanded)}
                actions={actionsForAttempt(attempt.attemptId)}
              />
            );
          })}
        </Stack>
      )}
    </Stack>
  );
}

function ReceivePage({ context }: { context: InvenTreePluginContext }) {
  const [activeTab, setActiveTab] = useState<string | null>(RECEIVE_TAB);
  return (
    <Stack gap='md' p='md' maw={1000}>
      <Title order={2}>Scan &amp; Receive</Title>
      <Tabs value={activeTab} onChange={setActiveTab}>
        <Tabs.List>
          <Tabs.Tab value={RECEIVE_TAB}>Receive</Tabs.Tab>
          <Tabs.Tab value={SCANNER_SETUP_TAB}>Scanner setup</Tabs.Tab>
          <Tabs.Tab value={REMEMBERED_MANUFACTURERS_TAB}>Remembered manufacturers</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value={RECEIVE_TAB}>
          <ReceiveTab context={context} isActive={activeTab === RECEIVE_TAB} />
        </Tabs.Panel>
        <Tabs.Panel value={SCANNER_SETUP_TAB}>
          <ScannerSetupTab
            context={context}
            profile={NETUM_C750_SETUP_PROFILE}
            isActive={activeTab === SCANNER_SETUP_TAB}
          />
        </Tabs.Panel>
        <Tabs.Panel value={REMEMBERED_MANUFACTURERS_TAB}>
          <RememberedManufacturersTab context={context} isActive={activeTab === REMEMBERED_MANUFACTURERS_TAB} />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

export function renderReceivePage(context: InvenTreePluginContext) {
  return <ReceivePage context={context} />;
}
