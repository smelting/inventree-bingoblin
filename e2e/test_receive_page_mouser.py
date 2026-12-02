"""Mouser bags on the real BinGoblin page: the DataMatrix label is typed by the scanner, looked up on the fake Mouser
Search API (e2e/fake_mouser_api.py) and received into InvenTree; a label manufacturer name Mouser spells otherwise is
confirmed before it is used, and a missing key or a dead Mouser blocks the card.

The mouser_key_on_the_fake fixture sets the fake's key only on a server whose Mouser is the fake, and clears it after.
Each test starts with no Mouser supplier company, no company of the bag's manufacturer and no part of its MPN; whatever
the plugin wrote is deleted afterwards. Every order, line, sales order and lot is a dummy.
"""

import json

import pytest
from fake_mouser_api import FAKE_MOUSER_SEARCH_API_KEY, MOUSER_PART_ANSWERED_WITH_NO_RESPONSE
from inventree_rest_api import server_process_answers_digikey_from_recordings
from test_receive_page_lcsc import every_visible_wording_of
from test_receive_page_receive import choose_page_location, pick_category, press_receive, scan, wait_for_receive_answer

from bingoblin.tests import barcode_payloads

NTC_SHAPE = barcode_payloads.MOUSER_LABEL_SHAPES[4]
MOUSER_NTC_SCAN = barcode_payloads.as_group_separated(barcode_payloads.mouser_label_fields(*NTC_SHAPE))
MOUSER_NTC_SCAN_WITH_LEGACY_HEADER_AND_BACKTICKS = '>' + barcode_payloads.as_backtick_separated(
    barcode_payloads.mouser_label_fields(*NTC_SHAPE)
)
NTC_MANUFACTURER_PART_NUMBER = 'NTCG103JF103JTDS'
NTC_MOUSER_PART_NUMBER = '810-NTCG103JF103JTDS'
NTC_MANUFACTURER_NAME = 'TDK'
NTC_LABEL_QUANTITY = 10
TCAN_MANUFACTURER_PART_NUMBER = 'TCAN332DR'
TEXAS_INSTRUMENTS = 'Texas Instruments'
MOUSER_SCAN_OF_A_DEAD_MOUSER = barcode_payloads.as_group_separated(
    barcode_payloads.mouser_label_fields(MOUSER_PART_ANSWERED_WITH_NO_RESPONSE, 1, 'TDK', 'JP')
)
MOUSER_SCAN_OF_AN_UNKNOWN_MPN = barcode_payloads.as_group_separated(
    barcode_payloads.mouser_label_fields('NTCG103JF103JTD', 10, 'TDK', 'JP')
)
MOUSER_SUPPLIER_NAME = 'Mouser'
MOUSER_SUPPLIER_SETTING_KEY = 'MOUSER_SUPPLIER_COMPANY'
MOUSER_KEY_SETTING_KEY = 'MOUSER_SEARCH_API_KEY'
E2E_CATEGORY_NAME = 'E2E Mouser thermistors'
E2E_LOCATION_NAME = 'E2E Mouser shelf'


@pytest.fixture
def mouser_key_on_the_fake(inventree_rest_api) -> None:
    is_faked, explanation = server_process_answers_digikey_from_recordings()
    if not is_faked:
        raise AssertionError(
            f'Refusing to set a Mouser key: {explanation}. The server could ask the live Mouser; run '
            'scripts/run_browser_tests.sh, whose server answers Mouser from hand-written answers.'
        )
    inventree_rest_api.set_plugin_setting(MOUSER_KEY_SETTING_KEY, FAKE_MOUSER_SEARCH_API_KEY)
    yield
    inventree_rest_api.set_plugin_setting(MOUSER_KEY_SETTING_KEY, '')


def delete_everything_a_mouser_receive_may_have_written(rest_api) -> None:
    for manufacturer_part_number in (NTC_MANUFACTURER_PART_NUMBER, TCAN_MANUFACTURER_PART_NUMBER):
        rest_api.delete_parts_with_manufacturer_part_number(manufacturer_part_number)
    rest_api.delete_companies_named(NTC_MANUFACTURER_NAME, TEXAS_INSTRUMENTS, 'TI', MOUSER_SUPPLIER_NAME)
    rest_api.delete_part_categories_named(E2E_CATEGORY_NAME)
    rest_api.delete_stock_locations_named(E2E_LOCATION_NAME)
    rest_api.set_plugin_setting(MOUSER_SUPPLIER_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_manufacturer_choice()


@pytest.fixture
def mouser_catalog(inventree_test_data, mouser_key_on_the_fake) -> dict:
    rest_api = inventree_test_data
    delete_everything_a_mouser_receive_may_have_written(rest_api)
    rest_api.create_part_parameter_template('Resistance', units='ohm')
    yield {
        'rest_api': rest_api,
        'category': rest_api.create_part_category(E2E_CATEGORY_NAME),
        'location': rest_api.create_stock_location(E2E_LOCATION_NAME),
    }
    delete_everything_a_mouser_receive_may_have_written(rest_api)


def test_a_mouser_bag_is_received_with_mouser_as_its_supplier_and_never_says_digikey(mouser_catalog, receive_page):
    rest_api = mouser_catalog['rest_api']
    choose_page_location(receive_page, mouser_catalog['location'])
    scan(receive_page, MOUSER_NTC_SCAN)
    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    assert 'verified by mouser' in card.inner_text().lower()
    assert 'digikey' not in every_visible_wording_of(card).lower()
    card.locator('button[data-new-manufacturer]').click()
    card = receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, mouser_catalog['category'])
    new_part_text = every_visible_wording_of(card)
    assert 'Mouser supplier part' in new_part_text
    assert NTC_MOUSER_PART_NUMBER in new_part_text
    assert 'Mouser category: NTC Thermistors.' in new_part_text
    assert 'digikey' not in new_part_text.lower(), new_part_text
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'received')
    assert card.locator('[data-received-part-photo="attached"]').is_visible()
    assert 'digikey' not in every_visible_wording_of(card).lower(), every_visible_wording_of(card)
    mouser_suppliers = rest_api.companies_named(MOUSER_SUPPLIER_NAME)
    assert len(mouser_suppliers) == 1
    assert rest_api.plugin_setting(MOUSER_SUPPLIER_SETTING_KEY) == str(mouser_suppliers[0]['pk'])
    (supplier_part,) = rest_api.supplier_parts_with_sku(NTC_MOUSER_PART_NUMBER)
    assert supplier_part['supplier'] == mouser_suppliers[0]['pk']
    (stock_item,) = rest_api.stock_items_of_part(supplier_part['part'])
    assert float(stock_item['quantity']) == NTC_LABEL_QUANTITY
    stock_item = rest_api.stock_item(stock_item['pk'])
    receipt_and_notes = json.dumps([stock_item.get('metadata'), rest_api.stock_tracking_entries_of(stock_item['pk'])])
    assert 'mouser' in receipt_and_notes.lower()
    assert 'digikey' not in receipt_and_notes.lower(), receipt_and_notes

    scan(receive_page, MOUSER_NTC_SCAN)
    card = receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    assert card.locator('[data-previous-receipts]').is_visible()


def test_a_legacy_header_mouser_label_typed_with_backticks_is_recognised(mouser_catalog, receive_page):
    scan(receive_page, MOUSER_NTC_SCAN_WITH_LEGACY_HEADER_AND_BACKTICKS)
    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    assert 'verified by mouser' in card.inner_text().lower()
    assert NTC_MANUFACTURER_PART_NUMBER in card.inner_text()


def test_a_label_manufacturer_name_mouser_spells_otherwise_is_confirmed_first(mouser_catalog, receive_page):
    rest_api = mouser_catalog['rest_api']
    rest_api.create_company(TEXAS_INSTRUMENTS)
    scan(receive_page, barcode_payloads.MOUSER_TCAN332DR)
    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    card_text = card.inner_text()
    assert '"TI"' in card_text and f'"{TEXAS_INSTRUMENTS}"' in card_text
    assert card.locator('button[data-new-manufacturer]').count() == 0
    assert card.locator('[data-label-manufacturer-confirmation]').is_visible()
    assert 'similar name' not in card_text.lower()
    card.locator(f'[data-manufacturer-option="{TEXAS_INSTRUMENTS}"]').get_by_role('button', name=TEXAS_INSTRUMENTS).click()
    receive_page.wait_for_outcome(1, 'new_part')
    assert {each['supplier'] for each in rest_api.remembered_manufacturer_choices()} == {'Mouser'}

    scan(receive_page, barcode_payloads.MOUSER_TCAN332DR)
    receive_page.wait_for_outcome(2, 'new_part')


def test_a_mouser_mpn_mouser_does_not_know_offers_typing_the_mpn(mouser_catalog, receive_page):
    scan(receive_page, MOUSER_SCAN_OF_AN_UNKNOWN_MPN)
    card = receive_page.wait_for_outcome(1, 'mouser_not_found')
    assert card.get_by_label('Type the manufacturer part number printed on the bag').is_visible()
    assert 'digikey' not in card.inner_text().lower()


def test_a_mouser_that_does_not_answer_blocks_the_card_with_a_retry(mouser_catalog, receive_page):
    scan(receive_page, MOUSER_SCAN_OF_A_DEAD_MOUSER)
    card = receive_page.wait_for_outcome(1, 'mouser_unreachable')
    assert card.get_by_role('button', name='Retry').is_visible()
    assert card.locator('[data-receive-panel]').count() == 0


def test_a_mouser_bag_without_a_key_says_where_to_enter_it(inventree_test_data, receive_page):
    inventree_test_data.set_plugin_setting(MOUSER_KEY_SETTING_KEY, '')
    scan(receive_page, MOUSER_NTC_SCAN)
    card = receive_page.wait_for_outcome(1, 'mouser_api_key_not_set')
    assert 'Mouser Search API key' in card.inner_text()
    assert card.locator('[data-receive-panel]').count() == 0
