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
} from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useRef, useState } from 'react';

import { ScannerSetupTab } from './ScannerSetupTab';
import { attachKeyboardWedgeCapture, isEditableElement, withControlCharactersVisible } from './keyboardWedgeCapture';
import { SCAN_ENDPOINT, type ScannedLabel, errorMessageFromFailedRequest } from './scanEndpoint';
import { NETUM_C750_SETUP_PROFILE } from './scannerSetupProfiles';

const SUPPLIER_CHOICES = ['DigiKey', 'Mouser', 'LCSC'];
const RECEIVE_TAB = 'receive';
const SCANNER_SETUP_TAB = 'scanner-setup';

type ScanRequestBody = { barcode: string } | { supplier: string; supplier_sku: string };

type ScanAttempt = {
  attemptId: number;
  typedText: string;
  requestBody: ScanRequestBody;
  state: 'waiting' | 'decoded' | 'failed';
  label?: ScannedLabel;
  errorMessage?: string;
};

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

function ScanAttemptCard({ attempt }: { attempt: ScanAttempt }) {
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

function attemptSummary(attempt: ScanAttempt): string {
  if (attempt.state === 'waiting') return 'decoding';
  if (attempt.state === 'failed') return attempt.errorMessage ?? 'failed';
  const label = attempt.label!;
  if (label.scan_is_garbled) return 'Garbled scan, rescan this label';
  return [label.supplier, label.supplier_sku, label.manufacturer_part_number, label.quantity]
    .filter((part) => part !== null && part !== undefined)
    .join(' · ');
}

function ReceiveTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const scanInputRef = useRef<HTMLInputElement>(null);
  const nextAttemptId = useRef(1);
  const [attempts, setAttempts] = useState<ScanAttempt[]>([]);
  const [manualSupplier, setManualSupplier] = useState<string | null>('DigiKey');
  const [manualSku, setManualSku] = useState('');
  const requestInFlight = useRef(false);

  const focusScanInput = useCallback(() => scanInputRef.current?.focus(), []);

  const enqueueScan = useCallback((typedText: string, requestBody: ScanRequestBody) => {
    const attemptId = nextAttemptId.current++;
    setAttempts((previous) => [
      { attemptId, typedText, requestBody, state: 'waiting' },
      ...previous,
    ]);
  }, []);

  useEffect(() => {
    if (requestInFlight.current) return;
    const oldestWaiting = [...attempts].reverse().find((attempt) => attempt.state === 'waiting');
    if (!oldestWaiting) return;
    requestInFlight.current = true;
    const settle = (update: Partial<ScanAttempt>) => {
      requestInFlight.current = false;
      setAttempts((previous) =>
        previous.map((attempt) =>
          attempt.attemptId === oldestWaiting.attemptId ? { ...attempt, ...update } : attempt,
        ),
      );
    };
    context.api
      .post(SCAN_ENDPOINT, oldestWaiting.requestBody)
      .then((response: any) => settle({ state: 'decoded', label: response.data.label }))
      .catch((error: any) =>
        settle({ state: 'failed', errorMessage: errorMessageFromFailedRequest(error) }),
      );
  }, [attempts, context.api]);

  useEffect(() => {
    if (!isActive) return;
    focusScanInput();
    const redirectStrayTypingToScanInput = (event: KeyboardEvent) => {
      if (isEditableElement(document.activeElement)) return;
      if (event.key.length === 1 && !event.ctrlKey && !event.metaKey) focusScanInput();
    };
    window.addEventListener('keydown', redirectStrayTypingToScanInput, true);
    return () => window.removeEventListener('keydown', redirectStrayTypingToScanInput, true);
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

  const [latestAttempt, ...earlierAttempts] = attempts;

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
          style={{ flexGrow: 1 }}
        />
        <Button onClick={submitManualEntry} disabled={!manualSku.trim()}>
          Look up
        </Button>
      </Group>
      {latestAttempt && (
        <Paper withBorder p='md'>
          <ScanAttemptCard attempt={latestAttempt} />
        </Paper>
      )}
      {earlierAttempts.length > 0 && (
        <Paper withBorder p='md'>
          <Title order={5} mb='xs'>
            Earlier scans this session
          </Title>
          <Table>
            <Table.Tbody>
              {earlierAttempts.map((attempt) => (
                <Table.Tr key={attempt.attemptId}>
                  <Table.Td w={40}>{attempt.attemptId}</Table.Td>
                  <Table.Td c={attempt.state === 'failed' || attempt.label?.scan_is_garbled ? 'red' : undefined}>
                    {attemptSummary(attempt)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Paper>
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
      </Tabs>
    </Stack>
  );
}

export function renderReceivePage(context: InvenTreePluginContext) {
  return <ReceivePage context={context} />;
}
