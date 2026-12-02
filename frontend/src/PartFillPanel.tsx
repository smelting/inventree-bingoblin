/**
 * The "Fill from supplier" panel on InvenTree's own part page (get_ui_panels in plugin.py; docs/api/part-fill.md).
 *
 * It lists the part's sources (its DigiKey, Mouser and LCSC supplier parts and its manufacturer parts), preselects the
 * server's default only when there is one, and says why. Preview runs Part check for the page's part from that source
 * and shows which product it matched and why, then the same check panel a scan card shows: empty values ticked,
 * differing ones unticked, the photo offered when the part has none, the category's missing templates to fill or leave.
 * Apply writes only what is ticked, through the part check endpoint, and shows what changed; reloading the page's part
 * starts the panel afresh, so that waits for the user's click. A template pick or a data source pick previews again at
 * once. Nothing is written before Apply.
 */
import type { InvenTreePluginContext } from '@inventreedb/ui';
import { Alert, Anchor, Badge, Button, Group, Loader, Select, Stack, Text } from '@mantine/core';
import React, { useCallback, useEffect, useState } from 'react';

import { CheckedDetails, CheckPlanPanel, type CheckPlanActions } from './CheckPlanPanel';
import type { CheckResponse } from './checkEndpoint.ts';
import { type CheckForm, NOTHING_CHECKED_YET, UNTOUCHED_CHECK_FORM } from './checkQueue.ts';
import { parameterTemplateChoicesWithPick } from './identifyAnswers.ts';
import type { ParameterTemplateChoice } from './identifyEndpoint.ts';
import {
  PART_FILL_REFUSAL_TITLES,
  type PartFillApplyResponse,
  type PartFillPreviewRequest,
  type PartFillPreviewResponse,
  type PartFillSourcesResponse,
  checkPlanOfPreview,
  matchedProductLines,
  mpnDataSourceOptions,
  partFillApplyDecision,
  partFillApplyEndpoint,
  partFillPreviewEndpoint,
  partFillSourcesEndpoint,
  previewRequestBody,
  sourceKeyShown,
  sourceOptionLabel,
} from './partFillPanel.ts';
import { PARAMETER_TEMPLATES_ENDPOINT, type ParameterTemplate } from './receiveEndpoint.ts';
import { newReceiveId } from './receiveId.ts';
import { errorMessageFromFailedRequest } from './scanEndpoint.ts';
import { SupplierNameContext } from './supplierWording.ts';

type ApplyState = { status: 'idle' | 'applying'; unansweredCheckId: string | null };

function RefusalNotice({ outcome, message }: { outcome: string; message: string }) {
  const title = PART_FILL_REFUSAL_TITLES[outcome as keyof typeof PART_FILL_REFUSAL_TITLES] ?? 'Nothing was offered';
  return (
    <Alert color='orange' variant='light' title={title} data-part-fill-refusal={outcome}>
      <Stack gap={4}>
        <Text size='sm'>{message}</Text>
        <Text size='sm'>Nothing was written.</Text>
      </Stack>
    </Alert>
  );
}

function MatchedProduct({ preview }: { preview: PartFillPreviewResponse }) {
  const lines = matchedProductLines(preview);
  return (
    <Alert color='blue' variant='light' title='Matched product' data-part-fill-matched='true'>
      <Stack gap={2}>
        {lines.product && (
          <Group gap='xs'>
            <Text size='sm' fw={600} data-part-fill-matched-product={lines.product}>
              {lines.productUrl ? (
                <Anchor href={lines.productUrl} target='_blank' rel='noreferrer' size='sm' fw={600}>
                  {lines.product}
                </Anchor>
              ) : (
                lines.product
              )}
            </Text>
            {lines.supplierNumber && (
              <Badge size='sm' variant='outline'>
                {lines.supplierNumber}
              </Badge>
            )}
          </Group>
        )}
        {lines.why.map((line) => (
          <Text key={line} size='sm'>
            {line}
          </Text>
        ))}
      </Stack>
    </Alert>
  );
}

function PartFillPanel({ context }: { context: InvenTreePluginContext }) {
  const partId = Number(context.id);
  const [sources, setSources] = useState<PartFillSourcesResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pickedSourceKey, setPickedSourceKey] = useState<string | null>(null);
  const [templateChoices, setTemplateChoices] = useState<ParameterTemplateChoice[]>([]);
  const [dataSourceKey, setDataSourceKey] = useState<string | null>(null);
  const [parameterTemplates, setParameterTemplates] = useState<ParameterTemplate[] | null>(null);
  const [preview, setPreview] = useState<PartFillPreviewResponse | null>(null);
  const [previewedWith, setPreviewedWith] = useState<PartFillPreviewRequest | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [form, setForm] = useState<CheckForm>(UNTOUCHED_CHECK_FORM);
  const [applyState, setApplyState] = useState<ApplyState>({ status: 'idle', unansweredCheckId: null });
  const [applyAnswer, setApplyAnswer] = useState<PartFillApplyResponse | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);

  useEffect(() => {
    if (!Number.isSafeInteger(partId)) return;
    context.api
      .get(partFillSourcesEndpoint(partId))
      .then((response: any) => setSources(response.data))
      .catch((error: any) => setLoadError(errorMessageFromFailedRequest(error)));
    context.api
      .get(PARAMETER_TEMPLATES_ENDPOINT)
      .then((response: any) => setParameterTemplates(response.data.parameter_templates))
      .catch(() => setParameterTemplates(null));
  }, [context.api, partId]);

  const sourceKey = sources ? sourceKeyShown(sources, pickedSourceKey) : null;
  const currentRequest: PartFillPreviewRequest = {
    source_key: sourceKey,
    parameter_template_choices: templateChoices,
    mpn_data_source_key: dataSourceKey,
  };

  const runPreview = useCallback(
    (request: PartFillPreviewRequest, keepTicks: boolean) => {
      setPreviewing(true);
      setRequestError(null);
      setApplyAnswer(null);
      if (!keepTicks) setForm(UNTOUCHED_CHECK_FORM);
      context.api
        .post(partFillPreviewEndpoint(partId), previewRequestBody(request))
        .then((response: any) => {
          setPreview(response.data);
          setPreviewedWith(request);
        })
        .catch((error: any) => setRequestError(errorMessageFromFailedRequest(error)))
        .finally(() => setPreviewing(false));
    },
    [context.api, partId],
  );

  const plan = checkPlanOfPreview(preview);
  const decision = partFillApplyDecision(preview, previewedWith, currentRequest, form, sources?.missing_permissions ?? []);

  const apply = () => {
    if (!decision.body) return;
    const checkId = applyState.unansweredCheckId ?? newReceiveId();
    setApplyState({ status: 'applying', unansweredCheckId: checkId });
    setRequestError(null);
    context.api
      .post(partFillApplyEndpoint(partId), { ...decision.body, check_id: checkId })
      .then((response: any) => {
        setApplyState({ status: 'idle', unansweredCheckId: null });
        setApplyAnswer(response.data);
      })
      .catch((error: any) => {
        setApplyState({ status: 'idle', unansweredCheckId: checkId });
        setRequestError(errorMessageFromFailedRequest(error));
      });
  };

  const actions: CheckPlanActions = {
    changeForm: (formChange) => setForm((previous) => ({ ...previous, ...formChange })),
    tickParameter: (parameterTemplateId, ticked) =>
      setForm((previous) => ({ ...previous, parameterTicks: { ...previous.parameterTicks, [parameterTemplateId]: ticked } })),
    pickParameterTemplate: (digikeyParameterId, templateId) => {
      const picks = parameterTemplateChoicesWithPick(templateChoices, digikeyParameterId, templateId);
      setTemplateChoices(picks);
      runPreview({ ...currentRequest, parameter_template_choices: picks }, true);
    },
    apply,
    switchToReceive: () => undefined,
  };

  if (loadError) {
    return (
      <Alert color='red' title='The panel could not load' data-part-fill-load-error='true'>
        <Text size='sm'>{loadError}</Text>
      </Alert>
    );
  }
  if (!sources) return <Loader size='sm' />;

  const checked = applyAnswer?.outcome === 'checked' ? (applyAnswer as CheckResponse) : null;
  const refusedApply = applyAnswer && !checked ? applyAnswer : null;
  const dataSourceOptions = mpnDataSourceOptions(preview);
  const supplierName = preview?.identify?.mpn_search?.data_source_supplier ?? preview?.source?.supplier ?? 'DigiKey';

  return (
    <SupplierNameContext.Provider value={supplierName}>
      <Stack gap='sm' data-part-fill-panel={partId}>
        <Text size='sm' c='dimmed'>
          Compare this part with its supplier's data and fill what is missing. Nothing is written until you apply.
        </Text>
        {sources.notices.map((notice) => (
          <Text key={notice} size='xs' c='dimmed' data-part-fill-notice='true'>
            {notice}
          </Text>
        ))}
        {sources.sources.length > 0 && (
          <Group align='end' gap='sm'>
            <Select
              label='Fill from'
              placeholder='Pick a supplier part or manufacturer part'
              data={sources.sources.map((source) => ({
                value: source.key,
                label: sourceOptionLabel(source, sources.default_source_key),
              }))}
              value={sourceKey}
              onChange={(value) => {
                setPickedSourceKey(value);
                setTemplateChoices([]);
                setDataSourceKey(null);
                setPreview(null);
                setPreviewedWith(null);
                setApplyAnswer(null);
              }}
              allowDeselect={false}
              style={{ flex: 1, minWidth: 240 }}
              data-part-fill-source-picker='true'
            />
            <Button
              onClick={() => runPreview(currentRequest, false)}
              loading={previewing}
              disabled={!sourceKey || applyState.status === 'applying'}
              data-part-fill-preview='true'
            >
              Preview
            </Button>
          </Group>
        )}
        <Text size='xs' c='dimmed' data-part-fill-default-reason='true'>
          {pickedSourceKey && pickedSourceKey !== sources.default_source_key
            ? 'You picked this source.'
            : sources.default_reason}
        </Text>
        {requestError && (
          <Alert color='red' title='The request failed' data-part-fill-request-error='true'>
            <Text size='sm'>{requestError}</Text>
            <Text size='sm'>Press the button again to retry; a retried Apply never writes twice.</Text>
          </Alert>
        )}
        {preview && preview.outcome !== 'previewed' && <RefusalNotice outcome={preview.outcome} message={preview.message} />}
        {refusedApply && <RefusalNotice outcome={refusedApply.outcome} message={refusedApply.message} />}
        {checked && (
          <>
            <CheckedDetails response={checked} />
            {context.reloadInstance && (
              <Group>
                <Button variant='light' size='xs' onClick={() => context.reloadInstance?.()} data-part-fill-reload='true'>
                  Show the changes on this page
                </Button>
              </Group>
            )}
          </>
        )}
        {preview && plan && !checked && (
          <>
            <MatchedProduct preview={preview} />
            {dataSourceOptions.length > 1 && (
              <Select
                label='Take the data from'
                data={dataSourceOptions}
                value={dataSourceKey ?? preview.identify?.mpn_search?.data_source_key ?? null}
                onChange={(value) => {
                  setDataSourceKey(value);
                  runPreview({ ...currentRequest, mpn_data_source_key: value }, false);
                }}
                allowDeselect={false}
                data-part-fill-data-source='true'
              />
            )}
            <CheckPlanPanel
              plan={plan}
              check={{ ...NOTHING_CHECKED_YET, status: applyState.status === 'applying' ? 'checking' : 'editing', form }}
              blockingReason={decision.reason}
              parameterTemplates={parameterTemplates}
              lookupInProgress={previewing}
              actions={actions}
            />
          </>
        )}
      </Stack>
    </SupplierNameContext.Provider>
  );
}

export function renderPartFillPanel(context: InvenTreePluginContext) {
  return <PartFillPanel context={context} />;
}
