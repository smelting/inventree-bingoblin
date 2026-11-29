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
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useRef, useState } from 'react';

import { controlCharacterForKeydown, withControlCharactersVisible } from './keyboardWedgeCapture';

const SCAN_ENDPOINT = '/plugin/scan-import/scan/';
const SUPPLIER_CHOICES = ['DigiKey', 'Mouser', 'LCSC'];

type ScannedLabel = {
  raw_barcode: string;
  supplier: string;
  barcode_format: string;
  supplier_sku: string | null;
  manufacturer_part_number: string | null;
  manufacturer_name: string | null;
  quantity: number | null;
  lot_code: string | null;
  date_code: string | null;
  country_of_origin: string | null;
  customer_part_number: string | null;
  data_identifier_fields: { identifier: string; value: string }[];
  warnings: string[];
};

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

function errorMessageFromFailedRequest(error: any): string {
  const responseData = error?.response?.data;
  if (responseData?.error) return responseData.error;
  if (responseData && typeof responseData === 'object') return JSON.stringify(responseData);
  return error?.message ?? 'The scan request failed.';
}

function ValueOrAbsent({ value }: { value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === '') {
    return <Text c='dimmed'>not on label</Text>;
  }
  return <Text fw={500}>{value}</Text>;
}

function DecodedLabelCard({ label }: { label: ScannedLabel }) {
  const rows: [string, string | number | null][] = [
    ['Supplier SKU', label.supplier_sku],
    ['Manufacturer part number', label.manufacturer_part_number],
    ['Manufacturer', label.manufacturer_name],
    ['Quantity', label.quantity],
    ['Lot', label.lot_code],
    ['Date code', label.date_code],
    ['Country of origin', label.country_of_origin],
    ['Customer part number', label.customer_part_number],
  ];
  return (
    <Stack gap='sm'>
      <Group gap='sm'>
        <Badge size='lg'>{label.supplier}</Badge>
        <Badge size='lg' variant='light'>
          {BARCODE_FORMAT_DESCRIPTIONS[label.barcode_format] ?? label.barcode_format}
        </Badge>
      </Group>
      <Table withRowBorders={false} verticalSpacing={4}>
        <Table.Tbody>
          {rows.map(([fieldName, value]) => (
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
      <Code block>{withControlCharactersVisible(label.raw_barcode)}</Code>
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
  return <DecodedLabelCard label={attempt.label!} />;
}

function attemptSummary(attempt: ScanAttempt): string {
  if (attempt.state === 'waiting') return 'decoding';
  if (attempt.state === 'failed') return attempt.errorMessage ?? 'failed';
  const label = attempt.label!;
  return [label.supplier, label.supplier_sku, label.manufacturer_part_number, label.quantity]
    .filter((part) => part !== null && part !== undefined)
    .join(' · ');
}

function ReceivePage({ context }: { context: InvenTreePluginContext }) {
  const scanInputRef = useRef<HTMLInputElement>(null);
  const nextAttemptId = useRef(1);
  const [typedScan, setTypedScan] = useState('');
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
    focusScanInput();
    const redirectStrayTypingToScanInput = (event: KeyboardEvent) => {
      const focusedElement = document.activeElement;
      const nothingEditableFocused =
        !focusedElement || focusedElement === document.body || focusedElement.tagName === 'BUTTON';
      if (nothingEditableFocused && event.key.length === 1 && !event.ctrlKey && !event.metaKey) {
        focusScanInput();
      }
    };
    window.addEventListener('keydown', redirectStrayTypingToScanInput, true);
    return () => window.removeEventListener('keydown', redirectStrayTypingToScanInput, true);
  }, [focusScanInput]);

  const handleScanKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      if (typedScan.trim() === '') return;
      enqueueScan(typedScan, { barcode: typedScan });
      setTypedScan('');
      return;
    }
    const controlCharacter = controlCharacterForKeydown(event);
    if (controlCharacter !== null) {
      event.preventDefault();
      setTypedScan((previous) => previous + controlCharacter);
    }
  };

  const submitManualEntry = () => {
    if (!manualSupplier || manualSku.trim() === '') return;
    enqueueScan(manualSku, { supplier: manualSupplier, supplier_sku: manualSku });
    setManualSku('');
    focusScanInput();
  };

  const [latestAttempt, ...earlierAttempts] = attempts;

  return (
    <Stack gap='md' p='md' maw={1000}>
      <Title order={2}>Scan &amp; Receive</Title>
      <TextInput
        ref={scanInputRef}
        size='xl'
        label='Scan a component bag'
        placeholder='Scanner input lands here'
        value={typedScan}
        onChange={(event) => setTypedScan(event.currentTarget.value)}
        onKeyDown={handleScanKeyDown}
        onBlur={() =>
          window.setTimeout(() => {
            if (document.activeElement === document.body) focusScanInput();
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
                  <Table.Td c={attempt.state === 'failed' ? 'red' : undefined}>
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

export function renderReceivePage(context: InvenTreePluginContext) {
  return <ReceivePage context={context} />;
}
