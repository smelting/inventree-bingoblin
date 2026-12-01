/**
 * The InvenTree categories the plugin remembered per supplier category (decision 2 of milestone 3; DigiKey's,
 * LCSC's and Mouser's apart): a new part's picked category is remembered when the bag is received and preselected for the next new
 * part of that supplier category. Reloaded each time the tab opens; forgetting one makes the next new part of that
 * category ask again.
 */
import { Alert, Badge, Button, Stack, Table, Text } from '@mantine/core';
import type { InvenTreePluginContext } from '@inventreedb/ui';
import React, { useCallback, useEffect, useState } from 'react';

import {
  REMEMBERED_CATEGORIES_ENDPOINT,
  type RememberedCategoryListing,
  rememberedCategoryEndpoint,
} from './receiveEndpoint.ts';
import { errorMessageFromFailedRequest } from './scanEndpoint.ts';

export function RememberedCategoriesTab({ context, isActive }: { context: InvenTreePluginContext; isActive: boolean }) {
  const [rememberedCategories, setRememberedCategories] = useState<RememberedCategoryListing[] | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const reload = useCallback(() => {
    context.api
      .get(REMEMBERED_CATEGORIES_ENDPOINT)
      .then((response: any) => {
        setRememberedCategories(response.data.remembered_categories);
        setErrorMessage(null);
      })
      .catch((error: any) => setErrorMessage(errorMessageFromFailedRequest(error)));
  }, [context.api]);

  useEffect(() => {
    if (isActive) reload();
  }, [isActive, reload]);

  const forget = (digikeyCategoryId: number, supplierName?: string) => {
    context.api
      .delete(rememberedCategoryEndpoint(digikeyCategoryId, supplierName))
      .catch((error: any) => {
        if (error?.response?.status !== 404) setErrorMessage(errorMessageFromFailedRequest(error));
      })
      .finally(reload);
  };

  return (
    <Stack gap='sm' pt='md' data-remembered-categories='true'>
      <Text size='sm' c='dimmed'>
        When you receive a new part, the InvenTree category you picked is remembered for its supplier's category and
        preselected next time, labelled "your earlier choice". Forget one to be asked again.
      </Text>
      {errorMessage && (
        <Alert color='red' title='Could not load or change the remembered categories'>
          {errorMessage}
        </Alert>
      )}
      {rememberedCategories !== null && rememberedCategories.length === 0 && (
        <Text>No category choices are remembered.</Text>
      )}
      {rememberedCategories !== null && rememberedCategories.length > 0 && (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Supplier's category</Table.Th>
              <Table.Th>InvenTree category</Table.Th>
              <Table.Th>Picked</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rememberedCategories.map((remembered) => (
              <Table.Tr
                key={`${remembered.supplier}:${remembered.digikey_category_id}`}
                data-remembered-category={remembered.digikey_category_id}
                data-remembered-supplier={remembered.supplier}
              >
                <Table.Td>
                  <Text>{remembered.digikey_category_name}</Text>
                  <Text size='xs' c='dimmed'>
                    {remembered.supplier ?? 'DigiKey'} id {remembered.digikey_category_id}
                  </Text>
                </Table.Td>
                <Table.Td>
                  {remembered.category ? (
                    <Text>{remembered.category.pathstring}</Text>
                  ) : (
                    <Text c='dimmed'>the category was deleted</Text>
                  )}
                  {!remembered.category_is_usable && (
                    <Badge color='orange' variant='light' size='sm'>
                      dropped at the next scan
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size='sm'>
                    {[remembered.chosen_by_username, remembered.chosen_at?.slice(0, 10)].filter(Boolean).join(', ')}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Button
                    size='xs'
                    variant='subtle'
                    color='red'
                    onClick={() => forget(remembered.digikey_category_id, remembered.supplier)}
                    data-forget-remembered-category={remembered.digikey_category_id}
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
