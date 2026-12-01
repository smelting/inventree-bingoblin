/**
 * The manufacturer picks the plugin remembered under each supplier's manufacturer IDs (decision 12): DigiKey's,
 * LCSC's and Mouser's (keyed by Mouser's manufacturer name) are kept apart, because their ids are their own. Reloaded each time the tab opens; forgetting one makes the
 * next scan of that manufacturer ask again.
 */
import { Alert, Anchor, Badge, Button, Stack, Table, Text } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useState } from 'react';

import {
  REMEMBERED_MANUFACTURERS_ENDPOINT,
  type RememberedManufacturerChoiceListing,
  rememberedManufacturerEndpoint,
} from './identifyEndpoint.ts';
import { errorMessageFromFailedRequest } from './scanEndpoint.ts';

export function RememberedManufacturersTab({
  context,
  isActive,
}: {
  context: InvenTreePluginContext;
  isActive: boolean;
}) {
  const [choices, setChoices] = useState<RememberedManufacturerChoiceListing[] | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const reload = useCallback(() => {
    context.api
      .get(REMEMBERED_MANUFACTURERS_ENDPOINT)
      .then((response: any) => {
        setChoices(response.data.remembered_manufacturer_choices);
        setErrorMessage(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api]);

  useEffect(() => {
    if (isActive) reload();
  }, [isActive, reload]);

  const forget = (digikeyManufacturerId: number, supplierName: string) => {
    context.api
      .delete(rememberedManufacturerEndpoint(digikeyManufacturerId, supplierName))
      .catch((error: any) => {
        if (error?.response?.status !== 404) setErrorMessage(errorMessageFromFailedRequest(error));
      })
      .finally(reload);
  };

  return (
    <Stack gap='sm' pt='md' data-remembered-manufacturers='true'>
      <Text size='sm' c='dimmed'>
        When you pick an InvenTree manufacturer for a supplier's (DigiKey's, LCSC's or Mouser's) manufacturer whose name differs, the pick is remembered
        here and later scans use it without asking. Forget one to be asked again.
      </Text>
      {errorMessage && (
        <Alert color='red' title='Could not load or change the remembered manufacturers'>
          {errorMessage}
        </Alert>
      )}
      {choices !== null && choices.length === 0 && <Text>No manufacturer choices are remembered.</Text>}
      {choices !== null && choices.length > 0 && (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Supplier's manufacturer</Table.Th>
              <Table.Th>InvenTree manufacturer</Table.Th>
              <Table.Th>Picked</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {choices.map((choice) => (
              <Table.Tr
                key={`${choice.supplier}:${choice.digikey_manufacturer_id}`}
                data-remembered-choice={choice.digikey_manufacturer_id}
                data-remembered-supplier={choice.supplier}
              >
                <Table.Td>
                  <Text>{choice.digikey_manufacturer_name}</Text>
                  <Text size='xs' c='dimmed'>
                    {choice.supplier === 'Mouser' ? 'Mouser name' : `${choice.supplier} id ${choice.digikey_manufacturer_id}`}
                  </Text>
                </Table.Td>
                <Table.Td>
                  {choice.company ? (
                    choice.company.web_url ? (
                      <Anchor href={choice.company.web_url} target='_blank' rel='noreferrer'>
                        {choice.company.name}
                      </Anchor>
                    ) : (
                      <Text>{choice.company.name}</Text>
                    )
                  ) : (
                    <Text c='dimmed'>company {choice.company_id} was deleted</Text>
                  )}
                  {!choice.company_is_usable_manufacturer && (
                    <Badge color='orange' variant='light' size='sm'>
                      dropped at the next scan
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size='sm'>
                    {[choice.chosen_by_username, choice.chosen_at?.slice(0, 10)].filter(Boolean).join(', ')}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Button size='xs' variant='subtle' color='red' onClick={() => forget(choice.digikey_manufacturer_id, choice.supplier)}>
                    Forget
                  </Button>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  );
}
