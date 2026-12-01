/**
 * The InvenTree parameter template the plugin remembered per DigiKey parameter: a DigiKey parameter whose name matches
 * no template is mapped once on a new-part card (to a template, or "skip always"), and the pick is remembered by
 * DigiKey's ParameterId when that bag is received. Reloaded each time the tab opens; forgetting one leaves that DigiKey
 * parameter unmapped on the next new part. A mapping whose template was deleted, disabled or moved off parts is
 * dropped the next time it would be used.
 */
import { Alert, Badge, Button, Stack, Table, Text } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useState } from 'react';

import { parameterTemplateLabel } from './partParameterPresentation.ts';
import {
  REMEMBERED_PARAMETER_MAPPINGS_ENDPOINT,
  type RememberedParameterMapping,
  rememberedParameterMappingEndpoint,
} from './receiveEndpoint.ts';
import { errorMessageFromFailedRequest } from './scanEndpoint.ts';

function MappedTo({ mapping }: { mapping: RememberedParameterMapping }) {
  if (mapping.skip) return <Text c='dimmed'>skipped always</Text>;
  if (mapping.template) return <Text>{parameterTemplateLabel(mapping.template)}</Text>;
  return (
    <>
      <Text c='dimmed'>the template was deleted, disabled or is not for parts</Text>
      <Badge color='orange' variant='light' size='sm'>
        dropped at the next scan
      </Badge>
    </>
  );
}

export function ParameterMappingTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const [mappings, setMappings] = useState<RememberedParameterMapping[] | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const reload = useCallback(() => {
    context.api
      .get(REMEMBERED_PARAMETER_MAPPINGS_ENDPOINT)
      .then((response: any) => {
        setMappings(response.data.remembered_parameter_mappings);
        setErrorMessage(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api]);

  useEffect(() => {
    if (isActive) reload();
  }, [isActive, reload]);

  const forget = (digikeyParameterId: number, supplierName?: string) => {
    context.api
      .delete(rememberedParameterMappingEndpoint(digikeyParameterId, supplierName))
      .catch((error: any) => {
        if (error?.response?.status !== 404) setErrorMessage(errorMessageFromFailedRequest(error));
      })
      .finally(reload);
  };

  return (
    <Stack gap='sm' pt='md' data-remembered-parameter-mappings='true'>
      <Text size='sm' c='dimmed'>
        A supplier's (DigiKey's, LCSC's or Mouser's) parameter fills the InvenTree parameter template of the same name. One with no such template can be
        mapped on a new part's card, under "not filled"; the pick is remembered here when the bag is received. Forget
        one to leave that parameter unmapped again.
      </Text>
      {errorMessage && (
        <Alert color='red' title='Could not load or change the parameter mappings'>
          {errorMessage}
        </Alert>
      )}
      {mappings !== null && mappings.length === 0 && <Text>No parameter mappings are remembered.</Text>}
      {mappings !== null && mappings.length > 0 && (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Supplier's parameter</Table.Th>
              <Table.Th>InvenTree parameter</Table.Th>
              <Table.Th>Picked</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {mappings.map((mapping) => (
              <Table.Tr
                key={`${mapping.supplier}:${mapping.digikey_parameter_id}`}
                data-remembered-parameter-mapping={mapping.digikey_parameter_id}
                data-remembered-supplier={mapping.supplier}
                data-mapped-template={mapping.template?.name ?? ''}
                data-mapping-skips={mapping.skip ? 'true' : 'false'}
              >
                <Table.Td>
                  <Text>{mapping.digikey_parameter_name}</Text>
                  <Text size='xs' c='dimmed'>
                    {mapping.supplier ?? 'DigiKey'} id {mapping.digikey_parameter_id}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <MappedTo mapping={mapping} />
                </Table.Td>
                <Table.Td>
                  <Text size='sm'>
                    {[mapping.chosen_by_username, mapping.chosen_at?.slice(0, 10)].filter(Boolean).join(', ')}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Button
                    size='xs'
                    variant='subtle'
                    color='red'
                    onClick={() => forget(mapping.digikey_parameter_id, mapping.supplier)}
                    data-forget-remembered-parameter-mapping={mapping.digikey_parameter_id}
                  >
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
