"""Manufacturer part number search on the real BinGoblin page: "Manufacturer part number" picked in the manual entry,
the typed MPN searched at the fake DigiKey (e2e/fake_digikey_api.py) and the fake Mouser (e2e/fake_mouser_api.py),
both answering from the hand-written searches in e2e/mpn_search_responses/.

Only an exact MPN counts (the DigiKey answer for BGX7001-Q1 also lists BGX7001-Q1-TR, which never shows), several
manufacturers are picked by the user with nothing preselected, no supplier part is added unless ticked, and an MPN no
supplier lists is received with a manufacturer typed by hand. Every manufacturer, part number and supplier part number
is a dummy; whatever the plugin wrote is deleted afterwards.
"""

import json

import pytest
from playwright.sync_api import expect
from test_receive_page_mouser import MOUSER_SUPPLIER_NAME, MOUSER_SUPPLIER_SETTING_KEY, mouser_key_on_the_fake  # noqa: F401
from test_receive_page_receive import choose_page_location, pick_category, press_receive, wait_for_receive_answer

pytestmark = pytest.mark.usefixtures('inventree_test_data', 'fake_digikey_credentials')

ONE_MANUFACTURER_MPN = 'BGX7001-Q1'
NEAR_MISS_DIGIKEY_SKU = 'BGX7001-Q1TR-ND'
ONE_MANUFACTURER_MOUSER_SKU = '999-BGX7001-Q1'
TWO_MANUFACTURERS_MPN = 'BGX7002'
UNLISTED_MPN = 'BGX9999'
ACME = 'Acme Semiconductor'
GLOBEX = 'Globex Devices'
MANUFACTURER_PART_NUMBER_CHOICE = 'Manufacturer part number'
E2E_CATEGORY_NAME = 'E2E MPN search resistors'
E2E_LOCATION_NAME = 'E2E MPN search shelf'


def delete_everything_an_mpn_search_receive_may_have_written(rest_api) -> None:
    for manufacturer_part_number in (ONE_MANUFACTURER_MPN, TWO_MANUFACTURERS_MPN, UNLISTED_MPN):
        rest_api.delete_parts_with_manufacturer_part_number(manufacturer_part_number)
    rest_api.delete_companies_named(ACME, GLOBEX, MOUSER_SUPPLIER_NAME)
    rest_api.delete_part_categories_named(E2E_CATEGORY_NAME)
    rest_api.delete_stock_locations_named(E2E_LOCATION_NAME)
    rest_api.set_plugin_setting(MOUSER_SUPPLIER_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_manufacturer_choice()


@pytest.fixture
def mpn_search_catalog(inventree_test_data, mouser_key_on_the_fake) -> dict:  # noqa: F811
    rest_api = inventree_test_data
    delete_everything_an_mpn_search_receive_may_have_written(rest_api)
    yield {
        'rest_api': rest_api,
        'acme': rest_api.create_company(ACME),
        'category': rest_api.create_part_category(E2E_CATEGORY_NAME),
        'location': rest_api.create_stock_location(E2E_LOCATION_NAME),
    }
    delete_everything_an_mpn_search_receive_may_have_written(rest_api)


def search_manufacturer_part_number(receive_page, manufacturer_part_number: str) -> None:
    page = receive_page.page
    page.locator('input[data-manual-supplier-select]').click()
    page.get_by_role('option', name=MANUFACTURER_PART_NUMBER_CHOICE, exact=True).click()
    mpn_input = page.locator('input[data-manual-sku-input]')
    expect(page.get_by_label('Or type a manufacturer part number', exact=False)).to_be_visible()
    mpn_input.fill(manufacturer_part_number)
    mpn_input.press('Enter')


def type_quantity(receive_page, attempt_number: int, quantity: int) -> None:
    receive_page.scan_card(attempt_number).locator('input[data-receive-quantity-input]').fill(str(quantity))


def test_one_manufacturer_is_taken_and_a_ticked_mouser_part_is_the_only_supplier_part_added(
    mpn_search_catalog, receive_page
):
    rest_api = mpn_search_catalog['rest_api']
    choose_page_location(receive_page, mpn_search_catalog['location'])
    search_manufacturer_part_number(receive_page, ONE_MANUFACTURER_MPN)
    card = receive_page.wait_for_outcome(1, 'new_part')

    panel = card.locator('[data-mpn-search-panel]')
    expect(panel.locator('[data-mpn-search-badge]')).to_be_visible()
    statuses = {
        each.get_attribute('data-mpn-source'): each.get_attribute('data-mpn-source-status')
        for each in panel.locator('[data-mpn-source-status]').all()
    }
    assert statuses == {'DigiKey': 'matched', 'Mouser': 'matched', 'LCSC': 'not_searchable'}
    assert panel.locator('[data-mpn-source-message="LCSC"]').inner_text().startswith('LCSC is not searched')
    assert NEAR_MISS_DIGIKEY_SKU not in card.inner_text()
    (chosen,) = panel.locator('[data-mpn-manufacturer-chosen="true"]').all()
    assert ACME in chosen.inner_text()
    data_source_radios = panel.locator('[data-mpn-data-source-picker] input[type="radio"]')
    assert data_source_radios.count() == 2
    assert data_source_radios.nth(0).is_checked()

    options = card.locator('[data-mpn-supplier-part-option]')
    assert options.count() == 3
    assert not any(each.is_checked() for each in card.locator('[data-mpn-supplier-part-option] input').all())
    assert card.locator('[data-receive-plan-row="supplier_part"]').count() == 0
    mouser_option = card.locator(f'[data-mpn-supplier-part-option="Mouser|{ONE_MANUFACTURER_MOUSER_SKU}"] input')
    mouser_option.click()
    expect(card.locator('[data-receive-plan-row="mpn_supplier_part"]')).to_have_count(1, timeout=20_000)
    expect(mouser_option).to_be_checked()

    pick_category(receive_page, 1, mpn_search_catalog['category'])
    type_quantity(receive_page, 1, 25)
    press_receive(receive_page, 1)
    card = wait_for_receive_answer(receive_page, 1, 'received')
    assert card.locator('[data-created-record="mpn_supplier_part"]').is_visible()
    assert card.locator('[data-received-details]').inner_text().count(ONE_MANUFACTURER_MOUSER_SKU) == 1, card.locator('[data-received-details]').inner_text()

    (part,) = rest_api.parts_with_manufacturer_part_number(ONE_MANUFACTURER_MPN)
    (mouser_supplier_part,) = rest_api.supplier_parts_with_sku(ONE_MANUFACTURER_MOUSER_SKU)
    assert mouser_supplier_part['part'] == part['pk']
    assert rest_api.supplier_parts_with_sku('BGX7001-Q1-ND') == []
    (stock_item,) = rest_api.stock_items_of_part(part['pk'])
    assert float(stock_item['quantity']) == 25
    assert stock_item['supplier_part'] is None
    stock_item = rest_api.stock_item(stock_item['pk'])
    receipt_and_notes = json.dumps([stock_item.get('metadata'), rest_api.stock_tracking_entries_of(stock_item['pk'])])
    assert 'manufacturer part number search' in receipt_and_notes


def test_two_manufacturers_of_one_mpn_are_picked_by_the_user_with_nothing_preselected(
    mpn_search_catalog, receive_page
):
    globex = mpn_search_catalog['rest_api'].create_company(GLOBEX)
    search_manufacturer_part_number(receive_page, TWO_MANUFACTURERS_MPN)
    card = receive_page.wait_for_outcome(1, 'mpn_search_choose_manufacturer')
    picker = card.locator('[data-mpn-manufacturer-picker]')
    assert picker.locator('[data-mpn-manufacturer-option]').count() == 2
    assert card.locator('[data-mpn-manufacturer-chosen="true"]').count() == 0
    assert card.locator('[data-receive-panel]').count() == 0

    picker.locator(f'button[data-mpn-manufacturer-pick="company:{globex["pk"]}"]').click()
    card = receive_page.wait_for_outcome(1, 'new_part')
    (chosen,) = card.locator('[data-mpn-manufacturer-chosen="true"]').all()
    assert GLOBEX in chosen.inner_text()
    assert 'your pick' in card.locator('[data-mpn-search-panel]').inner_text().lower()
    (option,) = card.locator('[data-mpn-supplier-part-option]').all()
    assert option.get_attribute('data-mpn-supplier-part-option') == 'Mouser|998-BGX7002'
    expect(card.locator(f'button[data-mpn-manufacturer-pick="company:{mpn_search_catalog["acme"]["pk"]}"]')).to_be_visible()


def test_an_mpn_no_supplier_lists_is_received_with_the_manufacturer_typed_by_hand(mpn_search_catalog, receive_page):
    rest_api = mpn_search_catalog['rest_api']
    choose_page_location(receive_page, mpn_search_catalog['location'])
    search_manufacturer_part_number(receive_page, UNLISTED_MPN)
    card = receive_page.wait_for_outcome(1, 'mpn_search_no_match')
    assert card.locator('[data-receive-panel]').count() == 0
    card.locator('input[data-mpn-typed-manufacturer-input]').fill(ACME)
    card.locator('button[data-mpn-typed-manufacturer-submit]').click()

    card = receive_page.wait_for_outcome(1, 'new_part')
    expect(card.locator('[data-mpn-identified-by-hand]')).to_be_visible()
    assert card.locator('[data-mpn-supplier-part-option]').count() == 0
    pick_category(receive_page, 1, mpn_search_catalog['category'])
    type_quantity(receive_page, 1, 3)
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    (part,) = rest_api.parts_with_manufacturer_part_number(UNLISTED_MPN)
    (stock_item,) = rest_api.stock_items_of_part(part['pk'])
    assert float(stock_item['quantity']) == 3


def test_an_mpn_no_supplier_lists_offers_a_supplier_part_number_instead(mpn_search_catalog, receive_page):
    page = receive_page.page
    search_manufacturer_part_number(receive_page, UNLISTED_MPN)
    card = receive_page.wait_for_outcome(1, 'mpn_search_no_match')
    card.locator('button[data-mpn-retry-with-supplier-part-number]').click()
    expect(page.locator('input[data-manual-supplier-select]')).to_have_value('DigiKey')
    expect(page.get_by_label('Or type a supplier part number')).to_be_focused()
