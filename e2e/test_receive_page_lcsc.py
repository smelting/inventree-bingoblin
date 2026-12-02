"""LCSC bags on the real BinGoblin page: the QR label is typed by the scanner, looked up on the recorded fake LCSC
(e2e/fake_lcsc_api.py) and received into InvenTree, and the label/LCSC mismatch and a dead LCSC block the card.

LCSC needs no credentials, so the lcsc_is_the_recorded_fake fixture refuses any server whose LCSC could be the live
one. Each test starts with no LCSC supplier company, no UNI-ROYAL company and no part of the bag's MPN; whatever the
plugin wrote is deleted afterwards.
"""

import json

import pytest
from inventree_rest_api import server_process_answers_digikey_from_recordings
from playwright.sync_api import expect
from test_receive_page_check_mode import check_panel, choose_scan_mode
from test_receive_page_receive import (
    DIGIKEY_MANUFACTURER_NAME,
    RMCF_33R0_SCAN,
    choose_page_location,
    pick_category,
    press_receive,
    receiving_catalog,  # noqa: F401  (fixture)
    scan,
    wait_for_receive_answer,
)

from bingoblin.tests import barcode_payloads

LCSC_SCAN = barcode_payloads.SITE_LCSC
LCSC_PART_NUMBER = 'C17168'
LCSC_MANUFACTURER_PART_NUMBER = '0402WGF0000TCE'
LCSC_MANUFACTURER_NAME = 'UNI-ROYAL'
LCSC_SUPPLIER_NAME = 'LCSC'
LCSC_SUPPLIER_SETTING_KEY = 'LCSC_SUPPLIER_COMPANY'
LCSC_LABEL_QUANTITY = 10000
LCSC_SCAN_WITH_ANOTHER_MPN = LCSC_SCAN.replace(f'pm:{LCSC_MANUFACTURER_PART_NUMBER}', 'pm:0402WGF1000TCE')
LCSC_SCAN_OF_A_DEAD_LCSC = LCSC_SCAN.replace(f'pc:{LCSC_PART_NUMBER}', 'pc:C900000002')
E2E_CATEGORY_NAME = 'E2E LCSC resistors'
E2E_LOCATION_NAME = 'E2E LCSC shelf'


@pytest.fixture
def lcsc_is_the_recorded_fake() -> None:
    is_faked, explanation = server_process_answers_digikey_from_recordings()
    if not is_faked:
        raise AssertionError(
            f'Refusing to scan LCSC bags: {explanation}. The server could ask the live LCSC; run '
            'scripts/run_browser_tests.sh, whose server answers LCSC from recordings.'
        )


def delete_everything_an_lcsc_receive_may_have_written(rest_api) -> None:
    rest_api.delete_parts_with_manufacturer_part_number(LCSC_MANUFACTURER_PART_NUMBER)
    rest_api.delete_companies_named(LCSC_MANUFACTURER_NAME, LCSC_SUPPLIER_NAME)
    rest_api.delete_part_categories_named(E2E_CATEGORY_NAME)
    rest_api.delete_stock_locations_named(E2E_LOCATION_NAME)
    rest_api.set_plugin_setting(LCSC_SUPPLIER_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_manufacturer_choice()


@pytest.fixture
def lcsc_catalog(inventree_test_data, lcsc_is_the_recorded_fake) -> dict:
    rest_api = inventree_test_data
    delete_everything_an_lcsc_receive_may_have_written(rest_api)
    yield {
        'rest_api': rest_api,
        'category': rest_api.create_part_category(E2E_CATEGORY_NAME),
        'location': rest_api.create_stock_location(E2E_LOCATION_NAME),
    }
    delete_everything_an_lcsc_receive_may_have_written(rest_api)


def test_an_lcsc_bag_is_received_with_lcsc_as_its_supplier(lcsc_catalog, receive_page):
    rest_api = lcsc_catalog['rest_api']
    choose_page_location(receive_page, lcsc_catalog['location'])
    scan(receive_page, LCSC_SCAN)
    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    assert card.locator('[data-digikey-identity="verified"]').is_visible()
    assert 'verified by lcsc' in card.inner_text().lower()
    card.locator('button[data-new-manufacturer]').click()
    card = receive_page.wait_for_outcome(1, 'new_part')
    assert 'lcsc supplier part' in card.inner_text().lower()
    pick_category(receive_page, 1, lcsc_catalog['category'])
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'received')
    for created_record in ('manufacturer', 'part', 'manufacturer_part', 'supplier_part', 'digikey_supplier'):
        assert card.locator(f'[data-created-record="{created_record}"]').is_visible(), created_record
    assert card.locator('[data-received-part-photo="attached"]').is_visible()

    lcsc_suppliers = rest_api.companies_named(LCSC_SUPPLIER_NAME)
    assert len(lcsc_suppliers) == 1
    assert rest_api.plugin_setting(LCSC_SUPPLIER_SETTING_KEY) == str(lcsc_suppliers[0]['pk'])
    parts = rest_api.parts_with_manufacturer_part_number(LCSC_MANUFACTURER_PART_NUMBER)
    assert len(parts) == 1
    part = parts[0]
    assert part['category'] == lcsc_catalog['category']['pk']
    supplier_parts = rest_api.supplier_parts_with_sku(LCSC_PART_NUMBER)
    assert [(each['supplier'], each['part']) for each in supplier_parts] == [(lcsc_suppliers[0]['pk'], part['pk'])]
    stock_items = rest_api.stock_items_of_part(part['pk'])
    assert len(stock_items) == 1
    assert float(stock_items[0]['quantity']) == LCSC_LABEL_QUANTITY
    assert stock_items[0]['supplier_part'] == supplier_parts[0]['pk']
    assert stock_items[0]['location'] == lcsc_catalog['location']['pk']


def test_an_lcsc_label_whose_mpn_lcsc_does_not_confirm_waits_for_a_confirmed_choice(lcsc_catalog, receive_page):
    scan(receive_page, LCSC_SCAN_WITH_ANOTHER_MPN)
    result = receive_page.wait_for_outcome(1, 'identity_conflict')
    assert receive_page.summary_badge(1).lower() == 'blocked: label vs lcsc'
    assert result.locator('[data-receive-panel]').count() == 0
    row = result.locator('[data-conflict-row="manufacturer_part_number_differs"]')
    row_text = row.inner_text()
    assert '0402WGF1000TCE' in row_text and LCSC_MANUFACTURER_PART_NUMBER in row_text
    assert 'but LCSC has' in row_text
    assert 'may be a different component' in row_text.lower()
    assert "Use LCSC's value" in row_text
    assert row.locator('[data-packaging-variant]').count() == 0
    submit = result.locator('button[data-conflict-resolution-submit]')
    assert submit.is_disabled()

    row.locator(f'input[data-conflict-choice="digikey:{LCSC_MANUFACTURER_PART_NUMBER}"]').check()
    assert submit.is_disabled()
    row.locator('input[data-conflict-bag-checked]').check()
    assert f'I checked the bag and the part is {LCSC_MANUFACTURER_PART_NUMBER}' in row.inner_text()
    submit.click()

    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    resolved = card.page.locator('[data-scan-attempt="1"] [data-resolved-conflicts]').inner_text()
    assert 'The label and LCSC disagreed' in resolved
    assert f"LCSC's {LCSC_MANUFACTURER_PART_NUMBER}" in resolved
    assert lcsc_catalog['rest_api'].supplier_parts_with_sku(LCSC_PART_NUMBER) == []


def test_an_lcsc_that_does_not_answer_blocks_the_card_with_a_retry(lcsc_catalog, receive_page):
    scan(receive_page, LCSC_SCAN_OF_A_DEAD_LCSC)
    card = receive_page.wait_for_outcome(1, 'lcsc_unreachable')
    assert 'lcsc did not answer' in card.inner_text().lower()
    assert card.get_by_role('button', name='Retry').is_visible()
    assert card.locator('[data-receive-panel]').count() == 0


def test_an_lcsc_reel_code_offers_typing_the_lcsc_part_number_instead(receive_page):
    page = receive_page.page
    supplier_select = page.get_by_role('combobox', name='Supplier', exact=True)
    assert supplier_select.input_value() == 'DigiKey'
    scan(receive_page, barcode_payloads.LCSC_REEL_X_CODE)
    card = receive_page.scan_card(1)
    type_part_number_button = card.locator('button[data-type-part-number="LCSC"]')
    type_part_number_button.wait_for(state='visible', timeout=15_000)
    card_text = card.inner_text()
    assert 'Not a supplier label' in card_text
    assert 'type the part number (e.g. LCSC C-number) instead' in card_text
    assert receive_page.identify_exchanges == []

    type_part_number_button.click()
    expect(supplier_select).to_have_value('LCSC')
    expect(page.get_by_label('Or type a supplier part number')).to_be_focused()


@pytest.fixture
def lcsc_parameter_templates(lcsc_catalog) -> None:
    """Resistance and Tolerance, whose names LCSC's parameters share; before the page, which lists templates on load."""
    lcsc_catalog['rest_api'].create_part_parameter_template('Resistance', units='ohm')
    lcsc_catalog['rest_api'].create_part_parameter_template('Tolerance')


def test_an_lcsc_card_never_says_digikey_before_or_after_the_receive(lcsc_catalog, lcsc_parameter_templates, receive_page):
    rest_api = lcsc_catalog['rest_api']
    choose_page_location(receive_page, lcsc_catalog['location'])
    scan(receive_page, LCSC_SCAN)
    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    assert 'digikey' not in card.inner_text().lower()
    card.locator('button[data-new-manufacturer]').click()
    card = receive_page.wait_for_outcome(1, 'new_part')
    card.locator('button[data-plan-parameters-not-filled-toggle]').click()
    pick_category(receive_page, 1, lcsc_catalog['category'])
    new_part_text = card.inner_text()
    assert 'LCSC supplier part' in new_part_text
    assert 'Part parameters from LCSC' in new_part_text
    assert "from LCSC's Tolerance (same name, outside the category)" in new_part_text
    assert 'Verified by LCSC'.lower() in new_part_text.lower()
    assert 'LCSC category: Chip Resistor - Surface Mount.' in new_part_text
    assert 'digikey' not in new_part_text.lower(), new_part_text
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'received')
    received_text = card.inner_text()
    assert 'LCSC' in received_text
    assert 'digikey' not in received_text.lower(), received_text

    lcsc_supplier = rest_api.companies_named(LCSC_SUPPLIER_NAME)[0]
    supplier_part = rest_api.supplier_parts_with_sku(LCSC_PART_NUMBER)[0]
    assert supplier_part['supplier'] == lcsc_supplier['pk']
    stock_item = rest_api.stock_item(supplier_part_stock_item_id(rest_api, supplier_part))
    receipt_and_notes = json.dumps([stock_item.get('metadata'), rest_api.stock_tracking_entries_of(stock_item['pk'])])
    assert 'lcsc' in receipt_and_notes.lower()
    assert 'digikey' not in receipt_and_notes.lower(), receipt_and_notes
    assert rest_api.remembered_category_choices() != []
    assert {each['supplier'] for each in rest_api.remembered_category_choices()} == {'LCSC'}


def supplier_part_stock_item_id(rest_api, supplier_part: dict) -> int:
    return rest_api.stock_items_of_part(supplier_part['part'])[0]['pk']


def test_a_digikey_card_still_says_digikey(receiving_catalog, fake_digikey_credentials, receive_page):
    receiving_catalog.rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    card = receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, receiving_catalog.category)
    new_part_text = card.inner_text()
    assert 'DigiKey supplier part' in new_part_text
    assert 'Part parameters from DigiKey' in new_part_text
    assert 'Verified by DigiKey'.lower() in new_part_text.lower()
    assert 'DigiKey category:' in new_part_text
    assert 'lcsc' not in new_part_text.lower()


def every_visible_wording_of(card) -> str:
    """The card's text plus every tooltip (title attribute) under it, which is where the check rows explain themselves."""
    tooltips = card.evaluate("element => [...element.querySelectorAll('[title]')].map(each => each.title)")
    return '\n'.join([card.inner_text(), *tooltips])


def test_an_lcsc_receive_that_creates_the_supplier_part_and_a_part_check_never_say_digikey(
    lcsc_catalog, lcsc_parameter_templates, receive_page
):
    rest_api = lcsc_catalog['rest_api']
    choose_page_location(receive_page, lcsc_catalog['location'])
    scan(receive_page, LCSC_SCAN)
    receive_page.wait_for_outcome(1, 'choose_manufacturer').locator('button[data-new-manufacturer]').click()
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, lcsc_catalog['category'])
    press_receive(receive_page, 1)
    received_card = wait_for_receive_answer(receive_page, 1, 'received')
    assert received_card.locator('[data-created-record="supplier_part"]').is_visible()
    assert 'LCSC supplier part' in received_card.inner_text()
    assert 'digikey' not in every_visible_wording_of(received_card).lower(), every_visible_wording_of(received_card)

    part = rest_api.parts_with_manufacturer_part_number(LCSC_MANUFACTURER_PART_NUMBER)[0]
    resistance_parameter = next(
        each
        for each in rest_api.request(
            'GET',
            '/api/parameter/',
            params={'model_type': 'part', 'model_id': part['pk'], 'template_detail': True},
        )
        if each['template_detail']['name'] == 'Resistance'
    )
    rest_api.request('PATCH', f'/api/parameter/{resistance_parameter["pk"]}/', json={'data': '47'})

    choose_scan_mode(receive_page, 'Part check', 'part_check')
    scan(receive_page, LCSC_SCAN)
    receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    panel = check_panel(receive_page, 2, 'part_check')
    assert panel.locator('[data-check-parameter-status="different"]').count() >= 1
    check_card = receive_page.scan_card(2)
    check_wording = every_visible_wording_of(check_card)
    assert 'LCSC' in check_wording
    assert 'digikey' not in check_wording.lower(), check_wording
