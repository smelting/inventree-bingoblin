import { Accordion, Alert, Button, Code, Group, Paper, Stack, Stepper, Text, TextInput, Title } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useRef, useState } from 'react';

import { Code128Barcode } from './Code128Barcode';
import {
  type CompletedKeyboardWedgeScan,
  attachKeyboardWedgeCapture,
  isEditableElement,
  keydownIsStrayTypingForTheScanInput,
  withControlCharactersVisible,
} from './keyboardWedgeCapture';
import { SCAN_ENDPOINT, type ScannedLabel, errorMessageFromFailedRequest } from './scanEndpoint';
import type { ScannerReplyCapture, ScannerReplyVerdict, ScannerSetupCode, ScannerSetupProfile } from './scannerSetupProfiles';
import { type TestScanObservation, type TestScanVerdict, judgeTestScan } from './testScanDiagnosis';

const TRAILING_LINE_TERMINATORS = /[\r\n]+$/;
const AUTO_ADVANCE_AFTER_PASSED_CHECK_MILLISECONDS = 1000;
const NOTHING_ARRIVED_HINT_AFTER_MILLISECONDS = 6000;

type WizardMode = 'configure' | 'check-only';

type WizardPhase =
  | { kind: 'start' }
  | { kind: 'set'; stepIndex: number }
  | { kind: 'check'; stepIndex: number }
  | { kind: 'test-scan' }
  | { kind: 'configured' };

type JudgedReply = { capture: ScannerReplyCapture; verdict: ScannerReplyVerdict };

type TestScanResult = { observation: TestScanObservation; verdict: TestScanVerdict };

const CAPTURE_LABEL_BY_PHASE_KIND: Record<WizardPhase['kind'], string> = {
  start: 'Scanner input',
  set: 'Scanner input',
  check: 'Reply from the scanner',
  'test-scan': 'Test scan of a DigiKey 2D label',
  configured: 'Test scan of a DigiKey 2D label',
};

const VISUALLY_HIDDEN_BUT_FOCUSABLE: React.CSSProperties = {
  position: 'absolute',
  width: 1,
  height: 1,
  overflow: 'hidden',
  clipPath: 'inset(50%)',
  whiteSpace: 'nowrap',
};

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

function backtickCount(typedText: string): number {
  return Array.from(typedText).filter((character) => character === '`').length;
}

function TestScanResultCard({
  result,
  profile,
  onRedoStep,
}: {
  result: TestScanResult;
  profile: ScannerSetupProfile;
  onRedoStep: (stepIndex: number) => void;
}) {
  const { observation, verdict } = result;
  const details = (
    <Stack gap={4}>
      <Code block>{withControlCharactersVisible(observation.typedText)}</Code>
      <Text size='xs' c='dimmed'>
        Largest pause inside the scan: {Math.round(observation.largestGapBetweenArrivingCharactersMilliseconds)} ms ·
        Backticks: {backtickCount(observation.typedText)} · Alt key presses: {observation.altKeyPressCount}
      </Text>
    </Stack>
  );
  if (verdict.scanIsUsable) {
    return (
      <Alert color='green' title='Scanner is configured'>
        {details}
      </Alert>
    );
  }
  const decodeErrorMessage =
    'decodeErrorMessage' in observation.decodeOutcome ? observation.decodeOutcome.decodeErrorMessage : null;
  const stepIdToRedo = profile.stepIdToRedoByTestScanProblem[verdict.problem];
  const stepIndexToRedo = profile.steps.findIndex((step) => step.stepId === stepIdToRedo);
  return (
    <Alert color='red' title='Scanner not set up yet'>
      <Stack gap='xs'>
        <Text>{profile.adviceByTestScanProblem[verdict.problem]}</Text>
        {verdict.problem === 'decode-failed' && decodeErrorMessage && <Text size='sm'>{decodeErrorMessage}</Text>}
        {details}
        <Text size='sm' data-wired-connection-advice>{profile.wiredConnectionAdvice}</Text>
        {stepIndexToRedo >= 0 && (
          <Group>
            <Button variant='light' onClick={() => onRedoStep(stepIndexToRedo)}>
              Redo step {stepIndexToRedo + 1}: {profile.steps[stepIndexToRedo].title}
            </Button>
          </Group>
        )}
      </Stack>
    </Alert>
  );
}

function UndoCodes({
  profile,
  chosenUndoCodeIndex,
  onChooseUndoCodeIndex,
}: {
  profile: ScannerSetupProfile;
  chosenUndoCodeIndex: number | null;
  onChooseUndoCodeIndex: (index: number | null) => void;
}) {
  if (chosenUndoCodeIndex === null) {
    return (
      <Stack gap='xs' align='flex-start'>
        <Text size='sm'>Scan these codes one at a time to return the scanner to factory behaviour.</Text>
        <Button variant='light' onClick={() => onChooseUndoCodeIndex(0)}>
          Show the first undo code
        </Button>
      </Stack>
    );
  }
  const code = profile.undoCodes[chosenUndoCodeIndex];
  const isLastUndoCode = chosenUndoCodeIndex === profile.undoCodes.length - 1;
  return (
    <Stack gap='xs'>
      <SetupCodeCard code={code} heading={`Undo ${chosenUndoCodeIndex + 1} of ${profile.undoCodes.length}: ${code.title}`} />
      <Group>
        <Button onClick={() => onChooseUndoCodeIndex(isLastUndoCode ? null : chosenUndoCodeIndex + 1)}>
          {isLastUndoCode ? 'Done' : 'Next'}
        </Button>
      </Group>
    </Stack>
  );
}

/**
 * One code on screen at a time: each step shows its set code, then its read code, and judges the scanner's reply
 * the moment its Enter arrives. Every keystroke on this tab lands in the wizard's one capture, never in the Receive queue.
 */
export function ScannerSetupTab({
  context,
  profile,
  isActive,
}: {
  context: InvenTreePluginContext;
  profile: ScannerSetupProfile;
  isActive: boolean;
}) {
  const captureInputRef = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<WizardMode>('configure');
  const [phase, setPhase] = useState<WizardPhase>({ kind: 'start' });
  const [phaseEntryCount, setPhaseEntryCount] = useState(0);
  const [judgedReply, setJudgedReply] = useState<JudgedReply | null>(null);
  const [strayArrival, setStrayArrival] = useState<string | null>(null);
  const [nothingArrivedHintIsShown, setNothingArrivedHintIsShown] = useState(false);
  const [testScanResult, setTestScanResult] = useState<TestScanResult | null>(null);
  const [testScanInFlight, setTestScanInFlight] = useState(false);
  const [passedStepIds, setPassedStepIds] = useState<ReadonlySet<string>>(new Set());
  const [undoIsExpanded, setUndoIsExpanded] = useState(false);
  const [chosenUndoCodeIndex, setChosenUndoCodeIndex] = useState<number | null>(null);
  const autoAdvanceTimer = useRef<number | null>(null);

  const cancelAutoAdvance = useCallback(() => {
    if (autoAdvanceTimer.current !== null) window.clearTimeout(autoAdvanceTimer.current);
    autoAdvanceTimer.current = null;
  }, []);

  const enterPhase = useCallback(
    (nextPhase: WizardPhase) => {
      cancelAutoAdvance();
      setPhase(nextPhase);
      setPhaseEntryCount((count) => count + 1);
      setJudgedReply(null);
      setStrayArrival(null);
      setNothingArrivedHintIsShown(false);
      setTestScanResult(null);
    },
    [cancelAutoAdvance],
  );

  const stepIndexOf = (stepId: string) => profile.steps.findIndex((step) => step.stepId === stepId);

  const phaseAfterPassedCheck = (stepIndex: number): WizardPhase => {
    if (mode === 'configure') {
      return stepIndex + 1 < profile.steps.length ? { kind: 'set', stepIndex: stepIndex + 1 } : { kind: 'test-scan' };
    }
    const nextCheckedStepIndex = profile.stepIdsReadByCheckMyScanner.map(stepIndexOf).find((index) => index > stepIndex);
    return nextCheckedStepIndex === undefined ? { kind: 'test-scan' } : { kind: 'check', stepIndex: nextCheckedStepIndex };
  };

  const configureStep = (stepIndex: number) => {
    setMode('configure');
    enterPhase({ kind: 'set', stepIndex });
  };

  const judgeTestScanAfterDecoding = (scan: CompletedKeyboardWedgeScan) => {
    setTestScanInFlight(true);
    const settle = (decodeOutcome: TestScanObservation['decodeOutcome']) => {
      const observation: TestScanObservation = { ...scan, decodeOutcome };
      const verdict = judgeTestScan(observation);
      enterPhase({ kind: verdict.scanIsUsable ? 'configured' : 'test-scan' });
      setTestScanResult({ observation, verdict });
      setTestScanInFlight(false);
    };
    context.api
      .post(SCAN_ENDPOINT, { barcode: scan.typedText })
      .then((response: any) => settle({ scanIsGarbled: Boolean((response.data.label as ScannedLabel).scan_is_garbled) }))
      .catch((error: any) => settle({ decodeErrorMessage: errorMessageFromFailedRequest(error) }));
  };

  const onScannerTypedSomething = (scan: CompletedKeyboardWedgeScan) => {
    const reply = scan.typedText.replace(TRAILING_LINE_TERMINATORS, '');
    if (phase.kind === 'check') {
      const step = profile.steps[phase.stepIndex];
      const capture = { reply, altKeyPressCount: scan.altKeyPressCount };
      const verdict = step.judgeReply(capture);
      cancelAutoAdvance();
      setJudgedReply({ capture, verdict });
      if (verdict.outcome === 'pass') {
        setPassedStepIds((previous) => new Set(previous).add(step.stepId));
        const nextPhase = phaseAfterPassedCheck(phase.stepIndex);
        autoAdvanceTimer.current = window.setTimeout(() => enterPhase(nextPhase), AUTO_ADVANCE_AFTER_PASSED_CHECK_MILLISECONDS);
      }
      return;
    }
    if (phase.kind === 'test-scan' || phase.kind === 'configured') {
      judgeTestScanAfterDecoding(scan);
      return;
    }
    setStrayArrival(reply);
  };

  const onScannerTypedSomethingRef = useRef(onScannerTypedSomething);
  onScannerTypedSomethingRef.current = onScannerTypedSomething;

  useEffect(() => {
    const input = captureInputRef.current;
    if (!input) return;
    return attachKeyboardWedgeCapture(input, (scan) => onScannerTypedSomethingRef.current(scan));
  }, []);

  useEffect(() => cancelAutoAdvance, [cancelAutoAdvance]);

  useEffect(() => {
    if (!isActive) return;
    const redirectStrayTypingToCapture = (event: KeyboardEvent) => {
      if (isEditableElement(document.activeElement)) return;
      if (keydownIsStrayTypingForTheScanInput(event)) captureInputRef.current?.focus({ preventScroll: true });
    };
    window.addEventListener('keydown', redirectStrayTypingToCapture, true);
    return () => window.removeEventListener('keydown', redirectStrayTypingToCapture, true);
  }, [isActive]);

  useEffect(() => {
    if (isActive) captureInputRef.current?.focus({ preventScroll: true });
  }, [isActive, phaseEntryCount]);

  const phaseAwaitsTheScanner = phase.kind === 'check' || phase.kind === 'test-scan';
  useEffect(() => {
    if (!phaseAwaitsTheScanner) return;
    const hintTimer = window.setTimeout(() => setNothingArrivedHintIsShown(true), NOTHING_ARRIVED_HINT_AFTER_MILLISECONDS);
    return () => window.clearTimeout(hintTimer);
  }, [phaseAwaitsTheScanner, phaseEntryCount]);

  const undoCodeIsShown = undoIsExpanded && chosenUndoCodeIndex !== null;
  const stepperActiveIndex = {
    start: -1,
    set: 'stepIndex' in phase ? phase.stepIndex : -1,
    check: 'stepIndex' in phase ? phase.stepIndex : -1,
    'test-scan': profile.steps.length,
    configured: profile.steps.length + 1,
  }[phase.kind];
  const currentStep = phase.kind === 'set' || phase.kind === 'check' ? profile.steps[phase.stepIndex] : null;
  const stepHeading = currentStep ? `Step ${stepperActiveIndex + 1} of ${profile.steps.length}: ${currentStep.title}` : '';
  const somethingArrivedInThisPhase = judgedReply !== null || testScanResult !== null || testScanInFlight;
  const captureIsVisible = phase.kind !== 'start' && phase.kind !== 'set';

  const codeCardUnlessAnUndoCodeIsShown = (code: ScannerSetupCode, heading: string) =>
    undoCodeIsShown ? (
      <Text c='dimmed'>An undo code is shown below; close Undo to continue here.</Text>
    ) : (
      <SetupCodeCard code={code} heading={heading} />
    );

  const backToTheSetCode = (verdict: ScannerReplyVerdict, checkedStepIndex: number) =>
    configureStep(verdict.outcome === 'fail' && verdict.stepIdToRescan !== null ? stepIndexOf(verdict.stepIdToRescan) : checkedStepIndex);

  return (
    <Stack gap='md' pt='md'>
      <Title order={3}>{profile.scannerModel}</Title>

      {phase.kind !== 'start' && (
        <Stepper
          active={stepperActiveIndex}
          onStepClick={(stepIndex) => (stepIndex < profile.steps.length ? configureStep(stepIndex) : enterPhase({ kind: 'test-scan' }))}
          allowNextStepsSelect
          size='sm'
        >
          {profile.steps.map((step, stepIndex) => {
            const stepPassed = passedStepIds.has(step.stepId);
            return (
              <Stepper.Step
                key={step.stepId}
                label={`Step ${stepIndex + 1}`}
                description={step.title}
                data-step-passed={stepPassed ? 'true' : 'false'}
                color={stepPassed ? 'green' : undefined}
                icon={stepPassed && stepIndex >= stepperActiveIndex ? '✓' : undefined}
              />
            );
          })}
          <Stepper.Step label='Test scan' description='DigiKey 2D label' />
        </Stepper>
      )}

      <div data-wizard-phase={phase.kind} data-wizard-mode={mode} data-wizard-step-id={currentStep?.stepId ?? ''}>
        <Stack gap='md'>
          {phase.kind === 'start' && (
            <>
              <Text>{profile.introduction}</Text>
              <Alert color='blue' title='Keyboard layout'>
                {profile.keyboardLayoutNote}
              </Alert>
              <Group>
                <Button
                  size='md'
                  onClick={() => {
                    setMode('check-only');
                    enterPhase({ kind: 'check', stepIndex: stepIndexOf(profile.stepIdsReadByCheckMyScanner[0]) });
                  }}
                >
                  Check my scanner
                </Button>
                <Button size='md' variant='light' onClick={() => configureStep(0)}>
                  Configure step by step
                </Button>
              </Group>
              <Text size='sm' c='dimmed'>
                Checking only reads the scanner's settings and judges a test scan; it changes nothing.
              </Text>
            </>
          )}

          {phase.kind === 'set' && currentStep && (
            <>
              {codeCardUnlessAnUndoCodeIsShown(currentStep.setCode, `${stepHeading} · scan this code`)}
              <Group>
                <Button size='md' onClick={() => enterPhase({ kind: 'check', stepIndex: phase.stepIndex })}>
                  I scanned it (it beeped)
                </Button>
              </Group>
            </>
          )}

          {phase.kind === 'check' && currentStep && (
            <>
              {codeCardUnlessAnUndoCodeIsShown(currentStep.checkCode, `${stepHeading} · check: scan this read code`)}
              <Text size='sm'>The scanner types its reply into the field below; it is judged as soon as the reply ends.</Text>
            </>
          )}

          {phase.kind === 'test-scan' && <Text>Scan the 2D DataMatrix code on a DigiKey bag.</Text>}

          <div style={captureIsVisible ? undefined : VISUALLY_HIDDEN_BUT_FOCUSABLE}>
            <TextInput
              ref={captureInputRef}
              data-scanner-wizard-capture=''
              size='lg'
              label={CAPTURE_LABEL_BY_PHASE_KIND[phase.kind]}
              placeholder='The scanner types here'
              autoComplete='off'
              spellCheck={false}
              tabIndex={captureIsVisible ? 0 : -1}
            />
          </div>

          {strayArrival !== null && (
            <Alert color='yellow' data-stray-arrival=''>
              "{withControlCharactersVisible(strayArrival)}" arrived.{' '}
              {phase.kind === 'set'
                ? 'A set code types nothing: scan the code shown, then press "I scanned it".'
                : 'Choose what to do first.'}
            </Alert>
          )}

          {nothingArrivedHintIsShown && !somethingArrivedInThisPhase && (
            <Text c='dimmed' data-nothing-arrived-hint=''>
              Nothing arrived yet — scan the code shown.
            </Text>
          )}

          {phase.kind === 'check' && judgedReply && (
            <div data-scanner-reply-verdict={judgedReply.verdict.outcome}>
              <Alert
                color={judgedReply.verdict.outcome === 'pass' ? 'green' : 'red'}
                title={judgedReply.verdict.outcome === 'pass' ? '✓ Correct' : 'Not set yet'}
              >
                <Stack gap='xs'>
                  <Text ff='monospace'>{withControlCharactersVisible(judgedReply.capture.reply)}</Text>
                  <Text size='sm'>{judgedReply.verdict.explanation}</Text>
                  {judgedReply.verdict.outcome === 'fail' && (
                    <Text size='sm' data-wired-connection-advice>{profile.wiredConnectionAdvice}</Text>
                  )}
                  {judgedReply.verdict.outcome === 'fail' && (
                    <Group>
                      <Button onClick={() => backToTheSetCode(judgedReply.verdict, phase.stepIndex)}>Back to the set code</Button>
                    </Group>
                  )}
                </Stack>
              </Alert>
            </div>
          )}

          {testScanInFlight && <Text c='dimmed'>Decoding the test scan</Text>}
          {testScanResult && !testScanInFlight && (
            <div data-test-scan-verdict={testScanResult.verdict.scanIsUsable ? 'usable' : testScanResult.verdict.problem}>
              <TestScanResultCard result={testScanResult} profile={profile} onRedoStep={configureStep} />
            </div>
          )}

          {phase.kind !== 'start' && (
            <Group>
              <Button variant='subtle' onClick={() => enterPhase({ kind: 'start' })}>
                Start over
              </Button>
            </Group>
          )}
        </Stack>
      </div>

      <Accordion
        variant='contained'
        value={undoIsExpanded ? 'undo' : null}
        onChange={(value) => {
          setUndoIsExpanded(value === 'undo');
          setChosenUndoCodeIndex(null);
        }}
      >
        <Accordion.Item value='undo'>
          <Accordion.Control>Undo: back to factory behaviour</Accordion.Control>
          <Accordion.Panel>
            {undoIsExpanded && (
              <UndoCodes profile={profile} chosenUndoCodeIndex={chosenUndoCodeIndex} onChooseUndoCodeIndex={setChosenUndoCodeIndex} />
            )}
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>
    </Stack>
  );
}
