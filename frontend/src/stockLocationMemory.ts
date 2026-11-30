/**
 * The Receive page's stock location (decision 3): chosen once, kept in this browser's localStorage until changed.
 * Storage may be missing or throw (private windows, blocked site data); then nothing is remembered and nothing fails.
 * A remembered location that no longer exists or became structural is not used, so the page asks again.
 */
import type { StockLocation } from './receiveEndpoint.ts';

export const REMEMBERED_STOCK_LOCATION_STORAGE_KEY = 'bingoblin:receive-stock-location-id';

export type KeyValueStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

export function browserLocalStorage(): KeyValueStorage | null {
  try {
    return typeof window !== 'undefined' ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function readRememberedStockLocationId(storage: KeyValueStorage | null): number | null {
  try {
    const stored = storage?.getItem(REMEMBERED_STOCK_LOCATION_STORAGE_KEY) ?? null;
    if (stored === null || !/^[0-9]+$/.test(stored)) return null;
    const locationId = Number(stored);
    return Number.isSafeInteger(locationId) && locationId > 0 ? locationId : null;
  } catch {
    return null;
  }
}

export function writeRememberedStockLocationId(storage: KeyValueStorage | null, locationId: number | null): void {
  try {
    if (locationId === null) storage?.removeItem(REMEMBERED_STOCK_LOCATION_STORAGE_KEY);
    else storage?.setItem(REMEMBERED_STOCK_LOCATION_STORAGE_KEY, String(locationId));
  } catch {
    return;
  }
}

/** Until the locations are loaded the remembered id stands; once loaded it must be listed and not structural. */
export function usableStockLocationId(
  locationId: number | null,
  locations: readonly StockLocation[] | null,
): number | null {
  if (locationId === null || locations === null) return locationId;
  const location = locations.find((each) => each.location_id === locationId);
  return location && !location.structural ? locationId : null;
}
