import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  type KeyValueStorage,
  REMEMBERED_STOCK_LOCATION_STORAGE_KEY,
  readRememberedStockLocationId,
  usableStockLocationId,
  writeRememberedStockLocationId,
} from '../src/stockLocationMemory.ts';
import { ROOM_LOCATION, SHELF_LOCATION } from './identifyTestSupport.ts';

function memoryStorage(initial: Record<string, string> = {}): KeyValueStorage & { values: Record<string, string> } {
  const values = { ...initial };
  return {
    values,
    getItem: (key) => (key in values ? values[key] : null),
    setItem: (key, value) => {
      values[key] = value;
    },
    removeItem: (key) => {
      delete values[key];
    },
  };
}

const THROWING_STORAGE: KeyValueStorage = {
  getItem: () => {
    throw new Error('SecurityError');
  },
  setItem: () => {
    throw new Error('QuotaExceededError');
  },
  removeItem: () => {
    throw new Error('SecurityError');
  },
};

describe('the remembered stock location', () => {
  it('is written, read back and cleared', () => {
    const storage = memoryStorage();
    assert.equal(readRememberedStockLocationId(storage), null);
    writeRememberedStockLocationId(storage, 11);
    assert.equal(storage.values[REMEMBERED_STOCK_LOCATION_STORAGE_KEY], '11');
    assert.equal(readRememberedStockLocationId(storage), 11);
    writeRememberedStockLocationId(storage, null);
    assert.equal(readRememberedStockLocationId(storage), null);
  });

  it('ignores anything stored that is not a location id', () => {
    for (const stored of ['', 'abc', '-3', '0', '1.5', '{"id":3}']) {
      assert.equal(readRememberedStockLocationId(memoryStorage({ [REMEMBERED_STOCK_LOCATION_STORAGE_KEY]: stored })), null, stored);
    }
  });

  it('missing or throwing storage remembers nothing and fails nothing', () => {
    assert.equal(readRememberedStockLocationId(null), null);
    assert.equal(readRememberedStockLocationId(THROWING_STORAGE), null);
    assert.doesNotThrow(() => writeRememberedStockLocationId(THROWING_STORAGE, 11));
    assert.doesNotThrow(() => writeRememberedStockLocationId(null, 11));
  });

  it('stands until the locations load, then must be listed and not structural', () => {
    assert.equal(usableStockLocationId(11, null), 11);
    assert.equal(usableStockLocationId(11, [SHELF_LOCATION, ROOM_LOCATION]), 11);
    assert.equal(usableStockLocationId(10, [SHELF_LOCATION, ROOM_LOCATION]), null);
    assert.equal(usableStockLocationId(99, [SHELF_LOCATION, ROOM_LOCATION]), null);
    assert.equal(usableStockLocationId(null, [SHELF_LOCATION]), null);
  });
});
