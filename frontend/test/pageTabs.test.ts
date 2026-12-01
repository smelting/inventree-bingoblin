import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { SETTINGS_SUB_TABS, formatPageTabHash, initialPageTab, parsePageTab } from '../src/pageTabs.ts';

const storageHolding = (value: string | null) => ({
  getItem: () => value,
  setItem: () => {},
  removeItem: () => {},
});

describe('the BinGoblin page tabs', () => {
  it('opens Scan by default and for anything unreadable', () => {
    assert.equal(initialPageTab('', null).top, 'scan');
    assert.equal(initialPageTab('#nonsense', storageHolding('also-nonsense')).top, 'scan');
    assert.equal(
      initialPageTab('', { getItem: () => { throw new Error('blocked'); }, setItem: () => {}, removeItem: () => {} }).top,
      'scan',
    );
  });

  it('maps the old top-level receive tab to Scan', () => {
    assert.equal(parsePageTab('#receive')?.top, 'scan');
  });

  it('opens every old top-level settings tab value under Settings, from the hash and from storage', () => {
    for (const { value } of SETTINGS_SUB_TABS) {
      assert.deepEqual(initialPageTab(`#${value}`, null), { top: 'settings', settingsSubTab: value });
      assert.deepEqual(initialPageTab('', storageHolding(value)), { top: 'settings', settingsSubTab: value });
    }
  });

  it('round-trips the hash of every tab and lets the hash win over storage', () => {
    for (const { value } of SETTINGS_SUB_TABS) {
      const tab = { top: 'settings' as const, settingsSubTab: value };
      assert.deepEqual(parsePageTab(formatPageTabHash(tab)), tab);
    }
    assert.equal(formatPageTabHash(parsePageTab('scan')!), '#scan');
    assert.equal(initialPageTab('#scan', storageHolding('starter-categories')).top, 'scan');
  });

  it('opens bare #settings on the first settings sub-tab', () => {
    assert.deepEqual(parsePageTab('#settings'), { top: 'settings', settingsSubTab: 'scanner-setup' });
  });
});
