/**
 * The scan page's mode (Receive, Stock check, Part check): chosen with the toggle at the top of the page and kept in
 * this browser's localStorage until changed. Receive is the default, also for anything unreadable. Storage may be
 * missing or throw; then the page starts in Receive and nothing fails. Each card keeps the mode it was scanned in, so
 * changing the toggle never changes a card already on the page.
 */
import type { ScanMode } from './checkEndpoint.ts';
import type { KeyValueStorage } from './stockLocationMemory.ts';

export const REMEMBERED_SCAN_MODE_STORAGE_KEY = 'bingoblin:scan-mode';

export const SCAN_MODES: readonly ScanMode[] = ['receive', 'stock_check', 'part_check'];

export const SCAN_MODE_TITLES: Record<ScanMode, string> = {
  receive: 'Receive',
  stock_check: 'Stock check',
  part_check: 'Part check',
};

export function isScanMode(value: unknown): value is ScanMode {
  return typeof value === 'string' && (SCAN_MODES as readonly string[]).includes(value);
}

export function readRememberedScanMode(storage: KeyValueStorage | null): ScanMode {
  try {
    const stored = storage?.getItem(REMEMBERED_SCAN_MODE_STORAGE_KEY) ?? null;
    return isScanMode(stored) ? stored : 'receive';
  } catch {
    return 'receive';
  }
}

export function writeRememberedScanMode(storage: KeyValueStorage | null, mode: ScanMode): void {
  try {
    storage?.setItem(REMEMBERED_SCAN_MODE_STORAGE_KEY, mode);
  } catch {
    return;
  }
}
