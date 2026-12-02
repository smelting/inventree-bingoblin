"""Supplier prices on the real BinGoblin page: the receive card's price table and the saved price breaks, and
Settings › Pricing with its "Refresh now", counts and flagged supplier parts.

DigiKey is the recorded fake (e2e/fake_digikey_api.py): RMCF0805FT33R0CT-ND answers 1+ $0.10 and 10+ $0.027 in USD,
296-15799-1-ND answers the obsolete TPS72325DBVT that DigiKey now lists only as 296-15799-2-ND, and an unknown number
answers DigiKey's 404. Mouser and LCSC are left out of the refresh. Every test deletes what it wrote and puts the
refresh settings back to their defaults.
"""

import pytest
from playwright.sync_api import expect
from test_receive_page_receive import (
    RMCF_33R0_DIGIKEY_PART_NUMBER,
    RMCF_33R0_SCAN,
    choose_page_location,
    pick_category,
    press_receive,
    receiving_catalog,  # noqa: F401  (fixture)
    scan,
    wait_for_receive_answer,
)

pytestmark = pytest.mark.usefixtures('inventree_test_data', 'fake_digikey_credentials')

RMCF_33R0_PRICE_BREAKS = [(1, 0.1, 'USD'), (10, 0.027, 'USD')]
OBSOLETE_DIGIKEY_PART_NUMBER = '296-15799-1-ND'
UNLISTED_DIGIKEY_PART_NUMBER = 'E2E-NOT-LISTED-ND'
PRICING_PART_NAME = 'E2E pricing part'
PRICING_MANUFACTURER_PART_NUMBER = 'E2E-PRICING-MPN'
PRICE_REFRESH_SETTING_DEFAULTS = {
    'PRICE_REFRESH_ENABLED': 'False',
    'PRICE_REFRESH_INTERVAL_DAYS': '1',
    'PRICE_REFRESH_DIGIKEY': 'True',
    'PRICE_REFRESH_MOUSER': 'True',
    'PRICE_REFRESH_LCSC': 'True',
}


@pytest.fixture
def digikey_only_refresh(inventree_test_data):
    rest_api = inventree_test_data
    rest_api.set_plugin_setting('PRICE_REFRESH_MOUSER', 'False')
    rest_api.set_plugin_setting('PRICE_REFRESH_LCSC', 'False')
    yield rest_api
    for key, value in PRICE_REFRESH_SETTING_DEFAULTS.items():
        rest_api.set_plugin_setting(key, value)


@pytest.fixture
def digikey_supplier_parts(receiving_catalog, digikey_only_refresh) -> dict[str, dict]:  # noqa: F811
    """One part with three DigiKey supplier parts: one priced, one obsolete and moved, one DigiKey does not know; the
    obsolete one already has a price break, which must stay."""
    rest_api = receiving_catalog.rest_api
    rest_api.delete_parts_with_manufacturer_part_number(PRICING_MANUFACTURER_PART_NUMBER)
    manufacturer = rest_api.create_company('E2E pricing manufacturer')
    part = rest_api.create_part(PRICING_PART_NAME)
    manufacturer_part = rest_api.create_manufacturer_part(part['pk'], manufacturer['pk'], PRICING_MANUFACTURER_PART_NUMBER)
    supplier_parts = {
        sku: rest_api.create_supplier_part(part['pk'], receiving_catalog.digikey_supplier['pk'], sku, manufacturer_part['pk'])
        for sku in (RMCF_33R0_DIGIKEY_PART_NUMBER, OBSOLETE_DIGIKEY_PART_NUMBER, UNLISTED_DIGIKEY_PART_NUMBER)
    }
    rest_api.create_supplier_price_break(supplier_parts[OBSOLETE_DIGIKEY_PART_NUMBER]['pk'], 1, '0.50', 'USD')
    yield supplier_parts
    rest_api.delete_parts_with_manufacturer_part_number(PRICING_MANUFACTURER_PART_NUMBER)


def open_pricing_tab(receive_page):
    receive_page.open_tab('Pricing', tab_focuses_an_input=False)
    tab = receive_page.page.locator('[data-pricing-tab]')
    tab.wait_for(state='visible', timeout=15_000)
    return tab


def test_the_receive_card_shows_the_price_table_and_the_receive_saves_the_breaks(receiving_catalog, receive_page):  # noqa: F811
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'choose_manufacturer').locator('button[data-new-manufacturer]').click()
    card = receive_page.wait_for_outcome(1, 'new_part')
    table = card.locator('[data-price-table="USD"]')
    expect(table).to_be_visible()
    assert [each.inner_text() for each in table.locator('[data-price-break-quantity]').all()] == ['1+', '10+']
    assert [each.inner_text() for each in table.locator('[data-price-break-unit-price]').all()] == ['$0.10', '$0.027']

    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)
    card = wait_for_receive_answer(receive_page, 1, 'received')
    expect(card.locator('[data-received-prices]')).to_have_text(
        f'Saved 2 price breaks (USD) on {RMCF_33R0_DIGIKEY_PART_NUMBER}.'
    )
    rest_api = receiving_catalog.rest_api
    [supplier_part] = rest_api.supplier_parts_with_sku(RMCF_33R0_DIGIKEY_PART_NUMBER)
    assert rest_api.supplier_price_breaks_of(supplier_part['pk']) == RMCF_33R0_PRICE_BREAKS


def test_the_pricing_tab_says_the_refresh_is_off_by_default(digikey_supplier_parts, receive_page):
    tab = open_pricing_tab(receive_page)
    expect(tab.locator('[data-pricing-idle]')).to_contain_text('The price refresh is off')
    expect(tab.locator('[data-pricing-run-card="Last run"]')).to_be_visible()
    expect(tab.locator('[data-pricing-flagged="none"]')).to_be_visible()


def test_refresh_now_saves_prices_counts_the_run_and_lists_the_flagged_parts(
    digikey_supplier_parts, digikey_only_refresh, receive_page
):
    rest_api = digikey_only_refresh
    rest_api.set_plugin_setting('PRICE_REFRESH_ENABLED', 'True')
    tab = open_pricing_tab(receive_page)
    expect(tab.locator('[data-pricing-run-card="Due"]')).to_contain_text('3 supplier parts')

    tab.locator('[data-pricing-refresh-now]').click()
    expect(tab.locator('[data-pricing-notice]')).to_contain_text('Refresh done', timeout=60_000)
    counts = {key: tab.locator(f'[data-pricing-count="{key}"]').inner_text() for key in ('refreshed', 'flagged', 'failed')}
    assert counts == {'refreshed': '1', 'flagged': '2', 'failed': '0'}
    expect(tab.locator('[data-pricing-run-card="Due"]')).to_contain_text('0 supplier parts')

    flagged = tab.locator('[data-pricing-flagged-row]')
    expect(flagged).to_have_count(2)
    obsolete_row = tab.locator(f'[data-pricing-flagged-row="{OBSOLETE_DIGIKEY_PART_NUMBER}"]')
    expect(obsolete_row).to_contain_text('296-15799-2-ND')
    expect(obsolete_row).to_contain_text(PRICING_PART_NAME)
    expect(tab.locator(f'[data-pricing-flagged-row="{UNLISTED_DIGIKEY_PART_NUMBER}"]')).to_be_visible()

    priced, obsolete, unlisted = (
        digikey_supplier_parts[sku]['pk']
        for sku in (RMCF_33R0_DIGIKEY_PART_NUMBER, OBSOLETE_DIGIKEY_PART_NUMBER, UNLISTED_DIGIKEY_PART_NUMBER)
    )
    assert rest_api.supplier_price_breaks_of(priced) == RMCF_33R0_PRICE_BREAKS
    assert rest_api.supplier_price_breaks_of(obsolete) == [(1, 0.5, 'USD')]
    assert rest_api.supplier_part(obsolete)['note'].startswith('BinGoblin: DigiKey lists it as "Obsolete".')
    assert rest_api.supplier_part(unlisted)['note'].startswith('BinGoblin: ')
    assert rest_api.supplier_part(priced)['SKU'] == RMCF_33R0_DIGIKEY_PART_NUMBER
