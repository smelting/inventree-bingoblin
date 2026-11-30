"""Check mode on the real Scan & Receive page: the mode toggle, a stock check whose count lands on the bag's stock item
(with InvenTree's stock count tracking entry), and a part check where only the ticked parameter is overwritten.

DigiKey is the recorded fake (e2e/fake_digikey_api.py). The receive test module's catalog fixtures arrange and clean
up the companies, category, location and parameter templates; whatever the plugin wrote is deleted afterwards.
"""

import pytest
from test_receive_page_receive import (
    DIGIKEY_MANUFACTURER_NAME,
    RMCF_33R0_DIGIKEY_PART_NUMBER,
    RMCF_33R0_LABEL_QUANTITY,
    RMCF_33R0_MANUFACTURER_PART_NUMBER,
    RMCF_33R0_SCAN,
    choose_page_location,
    part_parameter_templates,
    pick_category,
    press_receive,
    received_stock_item_id,
    receiving_catalog,
    scan,
    wait_for_receive_answer,
)

COUNTED_QUANTITY = 87
INVENTREE_STOCK_COUNT_EVENT_TYPE = 10
OLD_RESISTANCE_VALUE = '47'
OLD_TOLERANCE_VALUE = '±5%'
RECEIVE_ONLY_WORDING = ('Add stock to an existing part', 'the stock is added to it')

pytestmark = pytest.mark.usefixtures('inventree_test_data', 'fake_digikey_credentials')

__all__ = ['part_parameter_templates', 'receiving_catalog']


def choose_scan_mode(receive_page, mode_title: str, mode: str) -> None:
    receive_page.page.locator('[data-scan-mode-toggle]').get_by_text(mode_title, exact=True).click()
    receive_page.page.locator(f'[data-scan-mode-toggle="{mode}"]').wait_for()
    receive_page.scan_input.click()


def check_panel(receive_page, attempt_number: int, mode: str):
    panel = receive_page.scan_card(attempt_number).locator(f'[data-check-panel="{mode}"]')
    panel.wait_for(state='visible', timeout=20_000)
    return panel


def press_check_apply(receive_page, attempt_number: int, mode: str) -> None:
    button = check_panel(receive_page, attempt_number, mode).locator(f'button[data-check-apply="{mode}"]')
    assert button.is_enabled(), check_panel(receive_page, attempt_number, mode).inner_text()
    button.click()


def assert_card_words_the_check_not_a_receive(receive_page, attempt_number: int, expected_title: str) -> None:
    card_text = receive_page.scan_card(attempt_number).locator('[data-identify-outcome]').inner_text()
    assert expected_title in card_text, card_text
    for receive_wording in RECEIVE_ONLY_WORDING:
        assert receive_wording not in card_text, card_text


def wait_for_check_answer(receive_page, attempt_number: int, outcome: str, timeout_ms: float = 20_000):
    """The card once its check was written with outcome, unfolded to show the result."""
    card = receive_page.scan_card(attempt_number)
    settled = receive_page.page.locator(
        f'[data-scan-attempt="{attempt_number}"][data-check-outcome="{outcome}"][data-check-status="done"]'
    )
    try:
        settled.wait_for(state='visible', timeout=timeout_ms)
    except Exception as error:
        raise AssertionError(f'scan {attempt_number} never checked with {outcome}; the card shows:\n{card.inner_text()}') from error
    if card.get_attribute('data-scan-expanded') != 'true':
        card.locator('[data-scan-summary-line]').click()
    card.locator(f'[data-check-result="{outcome}"]').wait_for(state='visible', timeout=5_000)
    return card


def arranged_existing_part_with_digikey_supplier_part(receiving_catalog) -> dict:
    rest_api = receiving_catalog.rest_api
    manufacturer = rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    part = rest_api.create_part('E2E 33R 0805 resistor', ipn='E2E-R-33R')
    manufacturer_part = rest_api.create_manufacturer_part(
        part['pk'], manufacturer['pk'], RMCF_33R0_MANUFACTURER_PART_NUMBER
    )
    rest_api.create_supplier_part(
        part['pk'], receiving_catalog.digikey_supplier['pk'], RMCF_33R0_DIGIKEY_PART_NUMBER, manufacturer_part['pk']
    )
    return part


def test_stock_check_counts_the_bags_own_stock_item_and_the_mode_is_kept_across_reloads(
    receiving_catalog, receive_page
):
    rest_api = receiving_catalog.rest_api
    rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    assert receive_page.page.locator('[data-scan-mode-toggle="receive"]').is_visible()
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received', unfold=False)
    stock_item_id = received_stock_item_id(receive_page, 1)

    choose_scan_mode(receive_page, 'Stock check', 'stock_check')
    assert receive_page.page.locator('[data-page-location-bar]').count() == 0
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    assert receive_page.scan_card(1).get_attribute('data-scan-mode') == 'receive'
    assert receive_page.scan_card(2).get_attribute('data-scan-mode') == 'stock_check'
    panel = check_panel(receive_page, 2, 'stock_check')
    assert_card_words_the_check_not_a_receive(receive_page, 2, 'Count stock of an existing part')
    bag_stock_item = panel.locator(f'input[data-stock-check-candidate="{stock_item_id}"]')
    assert bag_stock_item.get_attribute('data-stock-check-candidate-from-this-bag') == 'true'
    assert bag_stock_item.is_checked()
    count_input = panel.locator('input[data-stock-check-count-input]')
    assert count_input.input_value() == ''
    assert panel.locator(f'[data-stock-check-use-label-quantity="{RMCF_33R0_LABEL_QUANTITY}"]').is_visible()
    assert panel.locator('button[data-check-apply="stock_check"]').is_disabled()
    count_input.fill(str(COUNTED_QUANTITY))
    press_check_apply(receive_page, 2, 'stock_check')

    card = wait_for_check_answer(receive_page, 2, 'counted')
    result = card.locator('[data-check-result="counted"] [data-check-quantity-before]')
    assert float(result.get_attribute('data-check-quantity-before')) == RMCF_33R0_LABEL_QUANTITY
    assert float(result.get_attribute('data-check-quantity-after')) == COUNTED_QUANTITY
    assert float(rest_api.stock_item(stock_item_id)['quantity']) == COUNTED_QUANTITY
    count_entries = [
        each
        for each in rest_api.stock_tracking_entries_of(stock_item_id)
        if each['event_type'] == INVENTREE_STOCK_COUNT_EVENT_TYPE
    ]
    assert len(count_entries) == 1, rest_api.stock_tracking_entries_of(stock_item_id)
    assert 'Counted by the BinGoblin plugin' in count_entries[0]['notes']

    receive_page.page.reload()
    receive_page.scan_input.wait_for(state='visible', timeout=30_000)
    receive_page.page.locator('[data-scan-mode-toggle="stock_check"]').wait_for(timeout=15_000)
    assert receive_page.page.locator('[data-page-location-bar]').count() == 0
    choose_scan_mode(receive_page, 'Receive', 'receive')
    receive_page.page.locator('[data-page-location-bar]').wait_for(state='visible')


def test_part_check_writes_the_ticked_overwrite_and_leaves_the_unticked_one(
    receiving_catalog, part_parameter_templates, receive_page
):
    """Resistance and Tolerance both differ from DigiKey, so neither is ticked by default; only Resistance is ticked."""
    rest_api = receiving_catalog.rest_api
    part = arranged_existing_part_with_digikey_supplier_part(receiving_catalog)
    rest_api.create_part_parameter(part['pk'], part_parameter_templates['Resistance']['pk'], OLD_RESISTANCE_VALUE)
    rest_api.create_part_parameter(part['pk'], part_parameter_templates['Tolerance']['pk'], OLD_TOLERANCE_VALUE)
    choose_scan_mode(receive_page, 'Part check', 'part_check')
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    panel = check_panel(receive_page, 1, 'part_check')
    assert_card_words_the_check_not_a_receive(receive_page, 1, 'Check an existing part')

    resistance_row = panel.locator('[data-check-parameter="Resistance"]')
    tolerance_row = panel.locator('[data-check-parameter="Tolerance"]')
    for row in (resistance_row, tolerance_row):
        assert row.get_attribute('data-check-parameter-status') == 'different'
        assert row.get_attribute('data-check-parameter-ticked') == 'false'
    assert '47 ohm' in resistance_row.locator('[data-check-parameter-current]').inner_text()
    assert '33 ohm' in resistance_row.locator('[data-check-parameter-digikey]').inner_text()
    assert panel.locator('[data-check-photo="add"]').get_attribute('data-check-photo-ticked') == 'true'
    panel.locator('[data-check-photo-tick]').click()
    resistance_row.locator('[data-check-parameter-tick]').click()
    panel.locator('[data-check-parameter="Resistance"][data-check-parameter-ticked="true"]').wait_for()
    assert rest_api.part_parameter_values_by_template_name(part['pk']) == {
        'Resistance': OLD_RESISTANCE_VALUE,
        'Tolerance': OLD_TOLERANCE_VALUE,
    }
    press_check_apply(receive_page, 1, 'part_check')

    card = wait_for_check_answer(receive_page, 1, 'checked')
    assert card.locator('[data-check-changed="Resistance"]').is_visible()
    assert card.locator('[data-check-changed="Tolerance"]').count() == 0
    assert card.locator('[data-check-photo-attached]').count() == 0
    assert rest_api.part_parameter_values_by_template_name(part['pk']) == {
        'Resistance': '33',
        'Tolerance': OLD_TOLERANCE_VALUE,
    }
    assert not rest_api.request('GET', f'/api/part/{part["pk"]}/')['image']
