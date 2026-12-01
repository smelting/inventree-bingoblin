/**
 * "Already in stock: 120 in Electronics Rack/Resistor Bin, 40 in Drawer 3" on a Receive card for an existing part,
 * each location a link opening in a new tab, with a small "Receive into" button per location that sets this card's
 * location only, and a notice when the bag's chosen location is none of them. Renders nothing for a new part, a user
 * who may not view stock, or a part with no stock.
 */
import { Alert, Anchor, Button, Group, Stack, Text } from '@mantine/core';
import React from 'react';

import {
  canReceiveIntoExistingLocation,
  chosenLocationDiffersFromExistingStock,
  differingLocationNotice,
  existingLocationName,
  existingStockToShow,
  moreLocationsText,
} from './existingStockPresentation.ts';
import type { ExistingStock, ExistingStockLocation } from './receiveEndpoint.ts';

export function ExistingStockHint({
  existingStock,
  chosenLocationId,
  chosenLocationName,
  disabled,
  receiveInto,
}: {
  existingStock: ExistingStock | null | undefined;
  chosenLocationId: number | null;
  chosenLocationName: string | null;
  disabled: boolean;
  receiveInto: (locationId: number) => void;
}) {
  const shown = existingStockToShow(existingStock);
  if (shown === null) return null;
  const more = moreLocationsText(shown);
  const differs = chosenLocationDiffersFromExistingStock(shown, chosenLocationId);
  return (
    <Alert color='blue' variant='light' p='xs' title='Already in stock' data-existing-stock='true'>
      <Stack gap={4}>
        {shown.locations.map((location) => (
          <ExistingStockLocationRow
            key={location.location_id ?? 'no-location'}
            location={location}
            canReceiveInto={canReceiveIntoExistingLocation(location, chosenLocationId)}
            disabled={disabled}
            receiveInto={receiveInto}
          />
        ))}
        {more && (
          <Text size='xs' c='dimmed' data-existing-stock-more='true'>
            {more}
          </Text>
        )}
        {differs && (
          <Text size='sm' c='orange' data-existing-stock-differs='true'>
            {differingLocationNotice(shown, chosenLocationName)}
          </Text>
        )}
      </Stack>
    </Alert>
  );
}

function ExistingStockLocationRow({
  location,
  canReceiveInto,
  disabled,
  receiveInto,
}: {
  location: ExistingStockLocation;
  canReceiveInto: boolean;
  disabled: boolean;
  receiveInto: (locationId: number) => void;
}) {
  const name = existingLocationName(location);
  const items = location.stock_item_count;
  return (
    <Group gap='xs' wrap='wrap' data-existing-stock-location={location.location_id ?? 'none'}>
      <Text size='sm'>
        <b>{location.quantity}</b> in{' '}
        {location.web_url ? (
          <Anchor href={location.web_url} target='_blank' rel='noreferrer'>
            {name}
          </Anchor>
        ) : (
          name
        )}
        {items > 1 ? ` (${items} stock items)` : ''}
      </Text>
      {canReceiveInto && location.location_id !== null && (
        <Button
          size='compact-xs'
          variant='default'
          disabled={disabled}
          onClick={() => receiveInto(location.location_id as number)}
          data-existing-stock-receive-into={location.location_id}
        >
          Receive into {name}
        </Button>
      )}
    </Group>
  );
}
