/**
 * The BinGoblin page's two-level tabs: Scan (the primary path, with its Receive / Stock check / Part check mode toggle)
 * and Settings, which holds the seven settings sub-tabs. The URL hash and the localStorage key `bingoblin:tab` may name
 * a tab: `scan`, `settings`, `settings/<sub-tab>`, or an old value from when every tab was top level, where `receive`
 * opens Scan and `scanner-setup` and the other sub-tabs open that sub-tab under Settings. Anything unreadable opens Scan.
 * InvenTree drops the hash on a fresh load, so the hash serves links within the page; the page writes the hash only,
 * never the storage key, so it always starts on Scan.
 */
import type { KeyValueStorage } from './stockLocationMemory.ts';

export type TopLevelTab = 'scan' | 'settings';

export const SETTINGS_SUB_TABS = [
  { value: 'scanner-setup', title: 'Scanner setup' },
  { value: 'remembered-manufacturers', title: 'Remembered manufacturers' },
  { value: 'remembered-categories', title: 'Remembered categories' },
  { value: 'parameter-mapping', title: 'Parameter mapping' },
  { value: 'starter-categories', title: 'Starter categories' },
  { value: 'duplicate-parameters', title: 'Duplicate parameters' },
  { value: 'pricing', title: 'Pricing' },
] as const;

export type SettingsSubTab = (typeof SETTINGS_SUB_TABS)[number]['value'];

export interface PageTab {
  top: TopLevelTab;
  settingsSubTab: SettingsSubTab;
}

export const REMEMBERED_TAB_STORAGE_KEY = 'bingoblin:tab';
export const SCAN_PAGE_TAB: PageTab = { top: 'scan', settingsSubTab: 'scanner-setup' };

export function isSettingsSubTab(value: unknown): value is SettingsSubTab {
  return SETTINGS_SUB_TABS.some((subTab) => subTab.value === value);
}

export function settingsPageTab(settingsSubTab: SettingsSubTab): PageTab {
  return { top: 'settings', settingsSubTab };
}

export function parsePageTab(raw: string | null | undefined): PageTab | null {
  const value = (raw ?? '').replace(/^#/, '').trim().toLowerCase();
  if (value === 'scan' || value === 'receive') return SCAN_PAGE_TAB;
  if (value === 'settings') return settingsPageTab(SCAN_PAGE_TAB.settingsSubTab);
  const subTabValue = value.startsWith('settings/') ? value.slice('settings/'.length) : value;
  return isSettingsSubTab(subTabValue) ? settingsPageTab(subTabValue) : null;
}

export function formatPageTabHash(tab: PageTab): string {
  return tab.top === 'scan' ? '#scan' : `#settings/${tab.settingsSubTab}`;
}

export function initialPageTab(hash: string | null, storage: KeyValueStorage | null): PageTab {
  const fromHash = parsePageTab(hash);
  if (fromHash) return fromHash;
  try {
    return parsePageTab(storage?.getItem(REMEMBERED_TAB_STORAGE_KEY)) ?? SCAN_PAGE_TAB;
  } catch {
    return SCAN_PAGE_TAB;
  }
}
