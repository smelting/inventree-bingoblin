"""TI 2D labels on the real BinGoblin page: the label is typed by the scanner with backticks for its separators, looked
up at the fake DigiKey by its TI part number (the synthetic keyword_search_TL082IDR answer) and received as a DigiKey
part after the packaging pick; a TI part number DigiKey does not list blocks the card and receives nothing.

Ship trace code, lot, seal date and L code are dummies (barcode_payloads.ti_label_fields).
"""

import json

import pytest
from test_receive_page_receive import (
    DIGIKEY_SUPPLIER_NAME,
    DIGIKEY_SUPPLIER_SETTING_KEY,
    choose_page_location,
    pick_category,
    press_receive,
    scan,
    wait_for_receive_answer,
)

from bingoblin.tests import barcode_payloads

TI_PART_NUMBER = 'TL082IDR'
TI_CUT_TAPE_DIGIKEY_PART_NUMBER = '296-00000-1-ND'
TEXAS_INSTRUMENTS = 'Texas Instruments'
E2E_CATEGORY_NAME = 'E2E TI amplifiers'
E2E_LOCATION_NAME = 'E2E TI shelf'

pytestmark = pytest.mark.usefixtures('inventree_test_data', 'fake_digikey_credentials')


def delete_everything_a_ti_receive_may_have_written(rest_api) -> None:
    rest_api.delete_parts_with_manufacturer_part_number(TI_PART_NUMBER)
    rest_api.delete_companies_named(TEXAS_INSTRUMENTS, DIGIKEY_SUPPLIER_NAME)
    rest_api.delete_part_categories_named(E2E_CATEGORY_NAME)
    rest_api.delete_stock_locations_named(E2E_LOCATION_NAME)
    rest_api.set_plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_manufacturer_choice()


@pytest.fixture
def ti_catalog(inventree_test_data) -> dict:
    rest_api = inventree_test_data
    delete_everything_a_ti_receive_may_have_written(rest_api)
    rest_api.create_company(TEXAS_INSTRUMENTS)
    yield {
        'rest_api': rest_api,
        'category': rest_api.create_part_category(E2E_CATEGORY_NAME),
        'location': rest_api.create_stock_location(E2E_LOCATION_NAME),
    }
    delete_everything_a_ti_receive_may_have_written(rest_api)


def test_a_ti_bag_is_received_as_a_digikey_part_after_the_packaging_pick(ti_catalog, receive_page):
    rest_api = ti_catalog['rest_api']
    choose_page_location(receive_page, ti_catalog['location'])
    scan(receive_page, barcode_payloads.TI_TL082IDR_BACKTICK_SEPARATED)
    card = receive_page.wait_for_outcome(1, 'new_part')
    whole_card = receive_page.scan_card(1)
    card_text = whole_card.inner_text()
    assert whole_card.locator('[data-barcode-format="ti_2d_label"]').is_visible()
    assert whole_card.locator('[data-ti-label-explanation]').is_visible()
    assert 'TI label, matched to DigiKey by the TI part number (1P)' in card_text
    assert barcode_payloads.DUMMY_TI_SHIP_TRACE_CODE in card_text
    assert 'A TI label names no DigiKey part number' in card_text

    card.locator(f'[data-variant-option="{TI_CUT_TAPE_DIGIKEY_PART_NUMBER}"]').click()
    pick_category(receive_page, 1, ti_catalog['category'])
    press_receive(receive_page, 1)

    wait_for_receive_answer(receive_page, 1, 'received')
    (supplier_part,) = rest_api.supplier_parts_with_sku(TI_CUT_TAPE_DIGIKEY_PART_NUMBER)
    assert rest_api.companies_named(DIGIKEY_SUPPLIER_NAME)[0]['pk'] == supplier_part['supplier']
    (stock_item,) = rest_api.stock_items_of_part(supplier_part['part'])
    assert stock_item['batch'] == barcode_payloads.DUMMY_TI_LOT
    receipt = rest_api.request('GET', f'/api/stock/{stock_item["pk"]}/metadata/')['metadata']['bingoblin']
    assert receipt['ti_ship_trace_code'] == barcode_payloads.DUMMY_TI_SHIP_TRACE_CODE
    assert receipt['digikey_product_number'] == TI_CUT_TAPE_DIGIKEY_PART_NUMBER
    assert receipt['country_of_origin'] == 'MX'
    notes = json.dumps(rest_api.stock_tracking_entries_of(stock_item['pk']))
    assert 'TI label, ship trace code' in notes

    scan(receive_page, barcode_payloads.TI_TL082IDR_BACKTICK_SEPARATED)
    card = receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    assert card.locator('[data-previous-receipts]').is_visible()


def test_a_ti_part_number_digikey_does_not_list_is_refused_and_nothing_is_received(ti_catalog, receive_page):
    scan(receive_page, barcode_payloads.TI_NO_DIGIKEY_MATCH)
    receive_page.wait_for_outcome(1, 'ti_no_digikey_match')
    card = receive_page.scan_card(1)
    card_text = card.inner_text()
    assert 'DigiKey has no exact match for TI part number "TI0000NOMATCH"' in card_text
    assert barcode_payloads.DUMMY_TI_LOT in card_text
    assert barcode_payloads.DUMMY_TI_SHIP_TRACE_CODE in card_text
    assert card.locator('[data-receive-panel]').count() == 0
    assert ti_catalog['rest_api'].parts_with_manufacturer_part_number('TI0000NOMATCH') == []
