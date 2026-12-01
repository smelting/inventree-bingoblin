import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  canReceiveIntoExistingLocation,
  chosenLocationDiffersFromExistingStock,
  differingLocationNotice,
  existingLocationName,
  existingStockToShow,
  moreLocationsText,
} from '../src/existingStockPresentation.ts';
import type { ExistingStock, ExistingStockLocation } from '../src/receiveEndpoint.ts';

const RESISTOR_BIN: ExistingStockLocation = {
  location_id: 4,
  pathstring: 'Electronics Rack/Resistor Bin',
  web_url: '/web/stock/location/4',
  quantity: 120,
  stock_item_count: 2,
};
const DRAWER: ExistingStockLocation = {
  location_id: 5,
  pathstring: 'Drawer 3',
  web_url: '/web/stock/location/5',
  quantity: 40,
  stock_item_count: 1,
};
const UNPLACED: ExistingStockLocation = {
  location_id: null,
  pathstring: null,
  web_url: null,
  quantity: 3,
  stock_item_count: 1,
};

function stockIn(...locations: ExistingStockLocation[]): ExistingStock {
  return { locations, more_location_count: 0 };
}

describe('existing stock hint', () => {
  it('shows nothing without existing_stock or without any stock', () => {
    assert.equal(existingStockToShow(undefined), null);
    assert.equal(existingStockToShow(null), null);
    assert.equal(existingStockToShow(stockIn()), null);
    assert.deepEqual(existingStockToShow(stockIn(DRAWER)), stockIn(DRAWER));
  });

  it('names stock without a location "No location"', () => {
    assert.equal(existingLocationName(UNPLACED), 'No location');
    assert.equal(existingLocationName(DRAWER), 'Drawer 3');
  });

  it('counts the locations left off the list', () => {
    assert.equal(moreLocationsText(stockIn(DRAWER)), null);
    assert.equal(moreLocationsText({ locations: [DRAWER], more_location_count: 1 }), 'and 1 more location');
    assert.equal(moreLocationsText({ locations: [DRAWER], more_location_count: 4 }), 'and 4 more locations');
  });

  it('warns only when the chosen location is none of the existing ones', () => {
    const existing = stockIn(RESISTOR_BIN, DRAWER);
    assert.equal(chosenLocationDiffersFromExistingStock(existing, 99), true);
    assert.equal(chosenLocationDiffersFromExistingStock(existing, 5), false);
    assert.equal(chosenLocationDiffersFromExistingStock(existing, null), false);
  });

  it('does not warn when the list is cut off or the only stock has no location', () => {
    assert.equal(
      chosenLocationDiffersFromExistingStock({ locations: [DRAWER], more_location_count: 2 }, 99),
      false,
    );
    assert.equal(chosenLocationDiffersFromExistingStock(stockIn(UNPLACED), 99), false);
  });

  it('offers Receive into every named location but the chosen one', () => {
    assert.equal(canReceiveIntoExistingLocation(DRAWER, 99), true);
    assert.equal(canReceiveIntoExistingLocation(DRAWER, 5), false);
    assert.equal(canReceiveIntoExistingLocation(UNPLACED, 99), false);
  });

  it('words the notice with the chosen and the existing locations', () => {
    assert.equal(
      differingLocationNotice(stockIn(RESISTOR_BIN, DRAWER), 'Shelf A/Bin 3'),
      'This bag goes to Shelf A/Bin 3, but existing stock is in Electronics Rack/Resistor Bin and Drawer 3.',
    );
  });
});
