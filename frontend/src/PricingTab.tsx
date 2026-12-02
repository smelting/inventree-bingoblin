/**
 * Settings › Pricing: the periodic supplier price refresh at a glance (pricing.ts). The state line says whether it runs
 * by itself and why not; the run cards show the last run and the next one; the counts are the last run's, per supplier;
 * staff get "Refresh now", which runs one budgeted batch and answers when it is done; the flagged list names every
 * supplier part its supplier last reported obsolete, discontinued or no longer listed. Reloaded each time the tab opens.
 */
import { Alert, Anchor, Badge, Button, Card, Group, SimpleGrid, Stack, Table, Text } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useState } from 'react';

import {
  FLAG_REASON_WORDING,
  PRICING_REFRESH_ENDPOINT,
  PRICING_STATUS_ENDPOINT,
  type PricingStatus,
  REFRESH_COUNT_LABELS,
  type RefreshNowAnswer,
  intervalText,
  nextRunText,
  refreshIdleReason,
  refreshNowLine,
  relativeTimeText,
} from './pricing.ts';
import { LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS, errorMessageFromFailedRequest } from './scanEndpoint.ts';

function localTimeText(iso: string | null | undefined): string {
  if (!iso) return '';
  const time = new Date(iso);
  return Number.isNaN(time.getTime()) ? '' : time.toLocaleString();
}

function RunCard({ title, iso, empty, now }: { title: string; iso: string | null | undefined; empty: string; now: Date }) {
  return (
    <Card withBorder padding='sm' data-pricing-run-card={title}>
      <Text size='xs' c='dimmed' tt='uppercase' fw={600}>
        {title}
      </Text>
      <Text fw={600} size='lg'>
        {relativeTimeText(iso, now) ?? empty}
      </Text>
      <Text size='xs' c='dimmed'>
        {localTimeText(iso)}
      </Text>
    </Card>
  );
}

function NextRunCard({ iso, now }: { iso: string | null | undefined; now: Date }) {
  const next = nextRunText(iso, now);
  return (
    <Card withBorder padding='sm' data-pricing-run-card='Next run'>
      <Text size='xs' c='dimmed' tt='uppercase' fw={600}>
        Next run
      </Text>
      <Text fw={600} size='lg' c={next?.hint ? 'orange' : undefined}>
        {next?.text ?? 'Not scheduled'}
      </Text>
      <Text size='xs' c='dimmed'>
        {next?.hint ?? localTimeText(iso)}
      </Text>
    </Card>
  );
}

function LastRunCounts({ status }: { status: PricingStatus }) {
  const run = status.last_run;
  if (!run) return null;
  const suppliers = Object.entries(run.per_supplier).filter(([name]) => name !== 'run');
  return (
    <Table withTableBorder verticalSpacing={4} data-pricing-counts='true'>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Supplier</Table.Th>
          {REFRESH_COUNT_LABELS.map((count) => (
            <Table.Th key={count.key} ta='right'>
              {count.label}
            </Table.Th>
          ))}
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {suppliers.map(([name, summary]) => (
          <Table.Tr key={name} data-pricing-supplier-row={name}>
            <Table.Td>
              <Text size='sm' fw={500}>
                {name}
              </Text>
              {summary.stopped_because && (
                <Text size='xs' c='dimmed'>
                  Stopped: {summary.stopped_because}
                </Text>
              )}
            </Table.Td>
            {REFRESH_COUNT_LABELS.map((count) => (
              <Table.Td key={count.key} ta='right'>
                {summary[count.key] > 0 ? (
                  <Badge color={count.color} variant='light'>
                    {summary[count.key]}
                  </Badge>
                ) : (
                  <Text size='sm' c='dimmed'>
                    0
                  </Text>
                )}
              </Table.Td>
            ))}
          </Table.Tr>
        ))}
        <Table.Tr data-pricing-supplier-row='total'>
          <Table.Td>
            <Text size='sm' fw={700}>
              Total
            </Text>
          </Table.Td>
          {REFRESH_COUNT_LABELS.map((count) => (
            <Table.Td key={count.key} ta='right' data-pricing-count={count.key}>
              <Text size='sm' fw={700}>
                {run.counts[count.key]}
              </Text>
            </Table.Td>
          ))}
        </Table.Tr>
      </Table.Tbody>
    </Table>
  );
}

function FlaggedList({ status }: { status: PricingStatus }) {
  if (status.flagged.length === 0) {
    return (
      <Text size='sm' c='dimmed' data-pricing-flagged='none'>
        No supplier part is flagged.
      </Text>
    );
  }
  return (
    <Table withTableBorder verticalSpacing={4} data-pricing-flagged={status.flagged.length}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Supplier part</Table.Th>
          <Table.Th>Part</Table.Th>
          <Table.Th>Flag</Table.Th>
          <Table.Th>Since</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {status.flagged.map((each) => (
          <Table.Tr key={each.supplier_part_id} data-pricing-flagged-row={each.sku}>
            <Table.Td>
              {each.web_url ? (
                <Anchor href={each.web_url} target='_blank' rel='noreferrer' size='sm'>
                  {each.supplier} {each.sku}
                </Anchor>
              ) : (
                <Text size='sm'>
                  {each.supplier} {each.sku}
                </Text>
              )}
            </Table.Td>
            <Table.Td>
              <Text size='sm'>{each.part_name}</Text>
            </Table.Td>
            <Table.Td>
              <Group gap={6} wrap='nowrap' align='flex-start'>
                <Badge color={each.reason === 'obsolete' ? 'orange' : 'red'} variant='light' style={{ flexShrink: 0 }}>
                  {FLAG_REASON_WORDING[each.reason]}
                </Badge>
                <Text size='sm'>{each.text}</Text>
              </Group>
            </Table.Td>
            <Table.Td>
              <Text size='sm' c='dimmed'>
                {localTimeText(each.flagged_at)}
              </Text>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

export function PricingTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const [status, setStatus] = useState<PricingStatus | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState<{ color: string; text: string } | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const reload = useCallback(() => {
    context.api
      .get(PRICING_STATUS_ENDPOINT)
      .then((response: any) => {
        setStatus(response.data);
        setErrorMessage(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api]);

  useEffect(() => {
    if (isActive) reload();
  }, [isActive, reload]);

  const refreshNow = () => {
    setRefreshing(true);
    setNotice(null);
    context.api
      .post(PRICING_REFRESH_ENDPOINT, {}, { timeout: LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS })
      .then((response: any) => {
        const answer: RefreshNowAnswer = response.data;
        setNotice({ color: answer.outcome === 'refreshed' ? 'green' : 'orange', text: refreshNowLine(answer) });
        if (answer.status) setStatus(answer.status);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)))
      .finally(() => setRefreshing(false));
  };

  if (errorMessage) return <Alert color='red'>{errorMessage}</Alert>;
  if (!status) return <Text c='dimmed'>Loading…</Text>;
  const now = new Date();
  const idleReason = refreshIdleReason(status);
  return (
    <Stack gap='md' mt='sm' data-pricing-tab='true'>
      <Text size='sm' c='dimmed'>
        BinGoblin keeps the quantity price breaks of your supplier parts up to date, {intervalText(status.interval_days)}
        , a small batch every half hour inside each supplier’s request quota. Prices are InvenTree’s own supplier price
        breaks, in the supplier’s currency.
      </Text>
      {idleReason ? (
        <Alert color='yellow' data-pricing-idle='true'>
          {idleReason}
        </Alert>
      ) : (
        <Group gap='xs'>
          <Badge color='green' variant='light' data-pricing-state='on'>
            Refreshing {intervalText(status.interval_days)}
          </Badge>
          {status.running_since && (
            <Badge color='blue' variant='light'>
              Running now
            </Badge>
          )}
        </Group>
      )}
      <SimpleGrid cols={{ base: 1, sm: 3 }}>
        <RunCard title='Last run' iso={status.last_run?.finished_at} empty='Never' now={now} />
        <NextRunCard iso={status.enabled && status.scheduler_enabled ? status.next_run : null} now={now} />
        <Card withBorder padding='sm' data-pricing-run-card='Due'>
          <Text size='xs' c='dimmed' tt='uppercase' fw={600}>
            Due for a refresh
          </Text>
          <Text fw={600} size='lg'>
            {status.suppliers.filter((each) => each.included).reduce((sum, each) => sum + each.due, 0)} supplier parts
          </Text>
          <Text size='xs' c='dimmed'>
            {status.suppliers
              .map((each) => `${each.supplier} ${each.included ? each.due : 'off'}`)
              .join(' · ')}
          </Text>
        </Card>
      </SimpleGrid>
      {status.suppliers
        .filter((each) => each.included && each.problem)
        .map((each) => (
          <Alert key={each.supplier} color='orange' data-pricing-supplier-problem={each.supplier}>
            {each.supplier}: {each.problem}
          </Alert>
        ))}
      <Group justify='space-between' align='flex-end'>
        <Text fw={600}>What the last run did</Text>
        {status.may_refresh_now && (
          <Button size='xs' loading={refreshing} onClick={refreshNow} data-pricing-refresh-now='true'>
            Refresh now
          </Button>
        )}
      </Group>
      {notice && (
        <Alert color={notice.color} data-pricing-notice='true'>
          {notice.text}
        </Alert>
      )}
      {status.last_run ? (
        <LastRunCounts status={status} />
      ) : (
        <Text size='sm' c='dimmed'>
          No refresh has run yet.
        </Text>
      )}
      <Text fw={600}>Flagged supplier parts</Text>
      <Text size='sm' c='dimmed'>
        The supplier reports these obsolete, discontinued or no longer listed. Their old prices stay; the flag clears
        when the supplier lists them as active again.
      </Text>
      <FlaggedList status={status} />
    </Stack>
  );
}
