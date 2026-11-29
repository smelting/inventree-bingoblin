import { Accordion, Alert, Badge, Code, Paper, Stack, Table, Text, TextInput, Title } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useRef, useState } from 'react';

import { Code128Barcode } from './Code128Barcode';
import {
  type CompletedKeyboardWedgeScan,
  attachKeyboardWedgeCapture,
  isEditableElement,
  withControlCharactersVisible,
} from './keyboardWedgeCapture';
import { SCAN_ENDPOINT, type ScannedLabel, errorMessageFromFailedRequest } from './scanEndpoint';
import type { ScannerReplyVerdict, ScannerSetupCode, ScannerSetupProfile } from './scannerSetupProfiles';
import { type TestScanObservation, type TestScanVerdict, judgeTestScan } from './testScanDiagnosis';

const TRAILING_LINE_TERMINATORS = /[\r\n]+$/;

type JudgedScannerReply = { replyId: number; reply: string; verdict: ScannerReplyVerdict | null };

type TestScanResult = { observation: TestScanObservation; verdict: TestScanVerdict };

function SetupCodeCard({ code, heading }: { code: ScannerSetupCode; heading: string }) {
  return (
    <Paper withBorder p='md'>
      <Stack gap={6}>
        <Text fw={600}>{heading}</Text>
        <Text size='sm' c='dimmed'>
          {code.explanation}
        </Text>
        <Code128Barcode content={code.content} />
        <Text size='xs' ff='monospace'>
          {code.content}
        </Text>
      </Stack>
    </Paper>
  );
}

function ReplyVerdictBadge({ verdict }: { verdict: ScannerReplyVerdict | null }) {
  if (verdict === null) return <Badge color='gray' variant='light'>not checked</Badge>;
  return <Badge color={verdict.outcome === 'pass' ? 'green' : 'red'}>{verdict.outcome}</Badge>;
}

function useInputCapture(
  inputRef: React.RefObject<HTMLInputElement | null>,
  onScanCompleted: (scan: CompletedKeyboardWedgeScan) => void,
) {
  useEffect(() => {
    const input = inputRef.current;
    if (!input) return;
    return attachKeyboardWedgeCapture(input, onScanCompleted);
  }, [inputRef, onScanCompleted]);
}

function TestScanResultCard({ result, profile }: { result: TestScanResult; profile: ScannerSetupProfile }) {
  const { observation, verdict } = result;
  const details = (
    <Stack gap={4}>
      <Code block>{withControlCharactersVisible(observation.typedText)}</Code>
      <Text size='xs' c='dimmed'>
        Largest pause inside the scan: {Math.round(observation.largestGapBetweenArrivingCharactersMilliseconds)} ms ·
        Alt key presses: {observation.altKeyPressCount}
      </Text>
    </Stack>
  );
  if (verdict.scanIsUsable) {
    return (
      <Alert color='green' title='Scanner set up correctly'>
        {details}
      </Alert>
    );
  }
  const decodeErrorMessage =
    'decodeErrorMessage' in observation.decodeOutcome ? observation.decodeOutcome.decodeErrorMessage : null;
  return (
    <Alert color='red' title='Scanner not set up yet'>
      <Stack gap='xs'>
        <Text>{profile.adviceByTestScanProblem[verdict.problem]}</Text>
        {verdict.problem === 'decode-failed' && decodeErrorMessage && <Text size='sm'>{decodeErrorMessage}</Text>}
        {details}
      </Stack>
    </Alert>
  );
}

/** Configuration codes to scan off the screen, read-back checks, and a test scan judged against the profile. */
export function ScannerSetupTab({
  context,
  profile,
  isActive,
}: {
  context: InvenTreePluginContext;
  profile: ScannerSetupProfile;
  isActive: boolean;
}) {
  const replyInputRef = useRef<HTMLInputElement>(null);
  const testScanInputRef = useRef<HTMLInputElement>(null);
  const nextReplyId = useRef(1);
  const [judgedReplies, setJudgedReplies] = useState<JudgedScannerReply[]>([]);
  const [testScanResult, setTestScanResult] = useState<TestScanResult | null>(null);
  const [testScanInFlight, setTestScanInFlight] = useState(false);

  const judgeReply = useCallback(
    (scan: CompletedKeyboardWedgeScan) => {
      const reply = scan.typedText.replace(TRAILING_LINE_TERMINATORS, '');
      const verdict = profile.readChecks.map((check) => check.judgeReply(reply)).find((each) => each !== null) ?? null;
      setJudgedReplies((previous) => [{ replyId: nextReplyId.current++, reply, verdict }, ...previous]);
    },
    [profile],
  );

  const judgeTestScanAfterDecoding = useCallback(
    (scan: CompletedKeyboardWedgeScan) => {
      setTestScanInFlight(true);
      const settle = (decodeOutcome: TestScanObservation['decodeOutcome']) => {
        const observation: TestScanObservation = { ...scan, decodeOutcome };
        setTestScanResult({ observation, verdict: judgeTestScan(observation) });
        setTestScanInFlight(false);
      };
      context.api
        .post(SCAN_ENDPOINT, { barcode: scan.typedText })
        .then((response: any) => settle({ scanIsGarbled: Boolean((response.data.label as ScannedLabel).scan_is_garbled) }))
        .catch((error: any) => settle({ decodeErrorMessage: errorMessageFromFailedRequest(error) }));
    },
    [context.api],
  );

  useInputCapture(replyInputRef, judgeReply);
  useInputCapture(testScanInputRef, judgeTestScanAfterDecoding);

  useEffect(() => {
    if (!isActive) return;
    replyInputRef.current?.focus({ preventScroll: true });
    const redirectStrayTypingToReplyInput = (event: KeyboardEvent) => {
      if (isEditableElement(document.activeElement)) return;
      if (event.key.length === 1 && !event.ctrlKey && !event.metaKey) replyInputRef.current?.focus({ preventScroll: true });
    };
    window.addEventListener('keydown', redirectStrayTypingToReplyInput, true);
    return () => window.removeEventListener('keydown', redirectStrayTypingToReplyInput, true);
  }, [isActive]);

  return (
    <Stack gap='md' pt='md'>
      <Title order={3}>{profile.scannerModel}</Title>
      <Text>{profile.introduction}</Text>
      <Alert color='blue' title='Keyboard layout'>
        {profile.keyboardLayoutNote}
      </Alert>

      <Title order={4}>Configuration</Title>
      {profile.configurationSteps.map((code, index) => (
        <SetupCodeCard key={code.content} code={code} heading={`Step ${index + 1}: ${code.title}`} />
      ))}
      <Title order={4}>Recommended</Title>
      <Text size='sm' c='dimmed'>
        From the manual, not yet tried on this scanner.
      </Text>
      {profile.recommendedSteps.map((code) => (
        <SetupCodeCard key={code.content} code={code} heading={code.title} />
      ))}

      <Title order={4}>Check</Title>
      <Text size='sm'>
        Keep the cursor in the reply field and scan the read codes below. The scanner types its reply; the page judges
        each one. Nothing typed here goes to the Receive tab.
      </Text>
      <TextInput
        ref={replyInputRef}
        size='lg'
        label='Reply from the scanner'
        placeholder='Scanner replies land here'
        autoComplete='off'
        spellCheck={false}
      />
      {judgedReplies.length > 0 && (
        <Table>
          <Table.Tbody>
            {judgedReplies.map(({ replyId, reply, verdict }) => (
              <Table.Tr key={replyId} data-scanner-reply-outcome={verdict?.outcome ?? 'unknown'}>
                <Table.Td w={110}>
                  <ReplyVerdictBadge verdict={verdict} />
                </Table.Td>
                <Table.Td>
                  <Text ff='monospace'>{withControlCharactersVisible(reply)}</Text>
                </Table.Td>
                <Table.Td>
                  <Text size='sm'>{verdict?.explanation ?? 'Unknown reply, shown as typed.'}</Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      {profile.readChecks.map((code) => (
        <SetupCodeCard key={code.content} code={code} heading={code.title} />
      ))}

      <Title order={4}>Test scan</Title>
      <Text size='sm'>Click the field below and scan the 2D DataMatrix code on a DigiKey bag.</Text>
      <TextInput
        ref={testScanInputRef}
        size='lg'
        label='Test scan of a DigiKey 2D label'
        placeholder='DigiKey 2D label scan lands here'
        autoComplete='off'
        spellCheck={false}
      />
      {testScanInFlight && <Text c='dimmed'>Decoding the test scan</Text>}
      {testScanResult && !testScanInFlight && (
        <div data-test-scan-verdict={testScanResult.verdict.scanIsUsable ? 'usable' : testScanResult.verdict.problem}>
          <TestScanResultCard result={testScanResult} profile={profile} />
        </div>
      )}

      <Accordion variant='contained'>
        <Accordion.Item value='undo'>
          <Accordion.Control>Undo: back to factory behaviour</Accordion.Control>
          <Accordion.Panel>
            <Stack gap='md'>
              {profile.undoCodes.map((code) => (
                <SetupCodeCard key={code.content} code={code} heading={code.title} />
              ))}
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>
    </Stack>
  );
}
