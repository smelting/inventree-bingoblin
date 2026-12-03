"""The milestone 3 receive on the real BinGoblin page: a verified DigiKey bag is written into InvenTree (part,
manufacturer part, DigiKey supplier part, stock item) and every write is checked back through the REST API.

DigiKey is the recorded fake (e2e/fake_digikey_api.py); the fake_digikey_credentials fixture refuses to run against
any other server. Each test starts from a catalog with no part, company or remembered choice it could collide with,
and its own part category and stock location; whatever the plugin wrote is deleted afterwards. Most tests have a
DigiKey supplier company in the database (and the plugin setting pointing at it); one proves the receive creates it.
The catalog fixture comes before the page in every test, because the page lists locations and categories once on load.
"""

import dataclasses
import os
import re

import pytest
from playwright.sync_api import expect
from keystroke_scripts import SeparatorMode, keystrokes_typing_barcode
from playwright.sync_api import expect
from receive_page_driver import ReceivePageDriver, log_in_through_web_ui

from bingoblin.tests import barcode_payloads

RECEIVE_ENDPOINT_PATH = '/plugin/bingoblin/receive/'
DIGIKEY_MANUFACTURER_NAME = 'Stackpole Electronics Inc'
DIGIKEY_SUPPLIER_NAME = 'DigiKey'
DIGIKEY_SUPPLIER_SETTING_KEY = 'DIGIKEY_SUPPLIER_COMPANY'
RMCF_33R0_SCAN = barcode_payloads.SITE_DIGIKEY_RMCF_33R0
RMCF_33R0_MANUFACTURER_PART_NUMBER = 'RMCF0805FT33R0'
RMCF_33R0_DIGIKEY_PART_NUMBER = 'RMCF0805FT33R0CT-ND'
RMCF_33R0_LOT = 'E2243101460'
RMCF_33R0_LABEL_QUANTITY = 100
RMCF_51R0_SCAN = barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS
RMCF_51R0_MANUFACTURER_PART_NUMBER = 'RMCF0805FT51R0'
OBSOLETE_CUT_TAPE_SCAN = barcode_payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT
OBSOLETE_CUT_TAPE_MANUFACTURER_PART_NUMBER = 'TPS72325DBVT'
OBSOLETE_CUT_TAPE_LABEL_DIGIKEY_PART_NUMBER = '296-15799-1-ND'
OBSOLETE_CUT_TAPE_LISTED_DIGIKEY_PART_NUMBER = '296-15799-2-ND'
OBSOLETE_CUT_TAPE_MANUFACTURER_NAME = 'Texas Instruments'
MANUFACTURER_PART_NUMBERS_RECEIVED = (
    RMCF_33R0_MANUFACTURER_PART_NUMBER,
    RMCF_51R0_MANUFACTURER_PART_NUMBER,
    OBSOLETE_CUT_TAPE_MANUFACTURER_PART_NUMBER,
)
E2E_CATEGORY_NAME = 'E2E Chip resistors'
E2E_LOCATION_NAME = 'E2E Receiving shelf'
E2E_OTHER_LOCATION_NAME = 'E2E Overflow shelf'
E2E_PARAMETER_TEMPLATE_NAMES = ('Resistance', 'Tolerance', 'Package')
DIGIKEY_PACKAGE_CASE_PARAMETER_ID = 16
SCANNER_INTER_KEY_DELAY_MS = 1.0
SCROLL_TOLERANCE_PIXELS = 2
VERSION_4_UUID_PATTERN = r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'

pytestmark = pytest.mark.usefixtures('inventree_test_data', 'fake_digikey_credentials')


@dataclasses.dataclass
class ReceivingCatalog:
    """The REST client and the records a receive test arranged: its category and locations, and DigiKey if any."""

    rest_api: object
    category: dict
    location: dict
    other_location: dict
    digikey_supplier: dict | None

    def only_part_with_manufacturer_part_number(self, manufacturer_part_number: str) -> dict:
        parts = self.rest_api.parts_with_manufacturer_part_number(manufacturer_part_number)
        assert len(parts) == 1, f'expected one part with MPN {manufacturer_part_number}, found {parts}'
        return parts[0]


def delete_everything_a_receive_may_have_written(rest_api) -> None:
    for manufacturer_part_number in MANUFACTURER_PART_NUMBERS_RECEIVED:
        rest_api.delete_parts_with_manufacturer_part_number(manufacturer_part_number)
    rest_api.delete_companies_named(DIGIKEY_MANUFACTURER_NAME, DIGIKEY_SUPPLIER_NAME, OBSOLETE_CUT_TAPE_MANUFACTURER_NAME)
    rest_api.delete_part_categories_named(E2E_CATEGORY_NAME)
    rest_api.delete_stock_locations_named(E2E_LOCATION_NAME, E2E_OTHER_LOCATION_NAME)
    rest_api.set_plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_manufacturer_choice()
    rest_api.delete_parameter_templates_named(*E2E_PARAMETER_TEMPLATE_NAMES)
    rest_api.forget_every_remembered_parameter_mapping()


def arranged_receiving_catalog(rest_api, with_digikey_supplier: bool) -> ReceivingCatalog:
    delete_everything_a_receive_may_have_written(rest_api)
    digikey_supplier = None
    if with_digikey_supplier:
        digikey_supplier = rest_api.create_company(DIGIKEY_SUPPLIER_NAME, is_manufacturer=False, is_supplier=True)
        rest_api.set_plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY, str(digikey_supplier['pk']))
    return ReceivingCatalog(
        rest_api=rest_api,
        category=rest_api.create_part_category(E2E_CATEGORY_NAME),
        location=rest_api.create_stock_location(E2E_LOCATION_NAME),
        other_location=rest_api.create_stock_location(E2E_OTHER_LOCATION_NAME),
        digikey_supplier=digikey_supplier,
    )


@pytest.fixture
def receiving_catalog(inventree_test_data) -> ReceivingCatalog:
    yield arranged_receiving_catalog(inventree_test_data, with_digikey_supplier=True)
    delete_everything_a_receive_may_have_written(inventree_test_data)


@pytest.fixture
def receiving_catalog_without_digikey_supplier(inventree_test_data) -> ReceivingCatalog:
    yield arranged_receiving_catalog(inventree_test_data, with_digikey_supplier=False)
    delete_everything_a_receive_may_have_written(inventree_test_data)


@pytest.fixture
def receive_page_of_user_without_part_add(browser, inventree_server_url) -> ReceivePageDriver:
    """The page as the non-staff clerk whose group may add stock and companies but not parts (created by
    scripts/configure_inventree_for_browser_tests.py)."""
    context = browser.new_context(viewport={'width': 1400, 'height': 1000})
    log_in_through_web_ui(
        context.new_page(),
        inventree_server_url,
        os.environ.get('BROWSER_TEST_USER_WITHOUT_PART_ADD_USERNAME', 'clerk-without-part-add'),
        os.environ.get('BROWSER_TEST_USER_WITHOUT_PART_ADD_PASSWORD', 'bingoblin-e2e-clerk-throwaway'),
    )
    driver = ReceivePageDriver.open(context.pages[0], inventree_server_url)
    yield driver
    context.close()


def scan(receive_page, barcode: str) -> None:
    receive_page.type_keystrokes(
        keystrokes_typing_barcode(barcode, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, SCANNER_INTER_KEY_DELAY_MS)
    )


def pick_from_select(page, select_input, option_text: str) -> None:
    select_input.click()
    select_input.fill(option_text)
    page.get_by_role('option', name=option_text, exact=True).click()


def choose_page_location(receive_page, location: dict) -> None:
    page_location_input = receive_page.page.locator('input[data-page-location-input]')
    page_location_input.wait_for(state='visible')
    pick_from_select(receive_page.page, page_location_input, location['pathstring'])
    receive_page.page.locator(f'[data-page-location-bar][data-page-location-id="{location["pk"]}"]').wait_for()


def pick_category(receive_page, attempt_number: int, category: dict) -> None:
    """Picks category on the card and waits for the card to look the bag up again with it, which brings the
    parameter templates of that category."""
    card = receive_page.scan_card(attempt_number)
    category_input = card.locator('input[data-receive-category-input]')
    pick_from_select(receive_page.page, category_input, category['pathstring'])
    expect(category_input).to_have_value(category['pathstring'])
    expect(card).to_have_attribute('data-lookup-busy', 'false', timeout=20_000)


def receive_panel(receive_page, attempt_number: int):
    return receive_page.scan_card(attempt_number).locator('[data-receive-panel]')


def press_receive(receive_page, attempt_number: int, button_hook: str = 'data-receive-submit') -> None:
    button = receive_page.scan_card(attempt_number).locator(f'button[{button_hook}]')
    button.wait_for(state='visible')
    assert button.is_enabled(), receive_panel(receive_page, attempt_number).inner_text()
    button.click()


def wait_for_receive_answer(
    receive_page, attempt_number: int, outcome: str, timeout_ms: float = 20_000, unfold: bool = True
):
    """The card once the receive answered outcome; a received card folds, so unfold unfolds it to show the details."""
    status = 'received' if outcome == 'received' else 'editing'
    card = receive_page.scan_card(attempt_number)
    settled = receive_page.page.locator(
        f'[data-scan-attempt="{attempt_number}"][data-receive-outcome="{outcome}"][data-receive-status="{status}"]'
    )
    try:
        settled.wait_for(state='visible', timeout=timeout_ms)
    except Exception as error:
        raise AssertionError(
            f'scan {attempt_number} never received with {outcome}; the card shows:\n{card.inner_text()}'
        ) from error
    if unfold and card.get_attribute('data-scan-expanded') != 'true':
        card.locator('[data-scan-summary-line]').click()
    return card


def received_stock_item_id(receive_page, attempt_number: int) -> int:
    return int(receive_page.scan_card(attempt_number).get_attribute('data-received-stock-item'))


def record_receive_request_bodies(receive_page) -> list[dict]:
    """Every receive request body the page sends from now on, in order."""
    bodies: list[dict] = []
    receive_page.page.on(
        'request',
        lambda request: bodies.append(request.post_data_json)
        if request.method == 'POST' and request.url.split('?')[0].endswith(RECEIVE_ENDPOINT_PATH)
        else None,
    )
    return bodies


def test_new_part_is_received_into_the_chosen_location_and_category(receiving_catalog, receive_page):
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'choose_manufacturer').locator('button[data-new-manufacturer]').click()
    receive_page.wait_for_outcome(1, 'new_part')
    assert receive_page.scan_card(1).get_attribute('data-scan-expanded') == 'true'
    assert receive_panel(receive_page, 1).locator('[data-receive-plan-photo]').is_visible()
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'received')
    for created_record in ('manufacturer', 'part', 'manufacturer_part', 'supplier_part'):
        assert card.locator(f'[data-created-record="{created_record}"]').is_visible(), created_record
    assert card.locator('[data-created-record="digikey_supplier"]').count() == 0

    part = receiving_catalog.only_part_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER)
    assert part['name'] == RMCF_33R0_MANUFACTURER_PART_NUMBER
    assert part['category'] == receiving_catalog.category['pk']
    stock_items = receiving_catalog.rest_api.stock_items_of_part(part['pk'])
    assert len(stock_items) == 1
    stock_item = stock_items[0]
    assert stock_item['pk'] == received_stock_item_id(receive_page, 1)
    assert stock_item['batch'] == RMCF_33R0_LOT
    assert float(stock_item['quantity']) == RMCF_33R0_LABEL_QUANTITY
    assert stock_item['location'] == receiving_catalog.location['pk']
    supplier_parts = receiving_catalog.rest_api.supplier_parts_with_sku(RMCF_33R0_DIGIKEY_PART_NUMBER)
    assert [(each['supplier'], each['part']) for each in supplier_parts] == [
        (receiving_catalog.digikey_supplier['pk'], part['pk'])
    ]
    assert stock_item['supplier_part'] == supplier_parts[0]['pk']

    assert card.locator('[data-received-part-photo="attached"]').is_visible()
    assert card.locator('[data-received-notice]').count() == 0
    assert re.search(r'/media/part_images/RMCF0805FT33R0\w*\.jpg$', part['image']), part['image']
    assert part['thumbnail'], part


@pytest.fixture
def part_parameter_templates(receiving_catalog) -> dict[str, dict]:
    """Resistance (ohm), Tolerance and Package (no units) for parts, by name; before the page, which lists them on load."""
    rest_api = receiving_catalog.rest_api
    return {
        'Resistance': rest_api.create_part_parameter_template('Resistance', units='ohm'),
        'Tolerance': rest_api.create_part_parameter_template('Tolerance'),
        'Package': rest_api.create_part_parameter_template('Package'),
    }


def test_new_part_gets_its_parameters_and_a_parameter_mapped_on_the_card_is_remembered(
    receiving_catalog, part_parameter_templates, receive_page
):
    """Resistance and Tolerance match DigiKey's parameter names; DigiKey's "Package / Case" matches no template, so it
    is mapped to Package on the card, filled on the new part and remembered by its ParameterId when received."""
    rest_api = receiving_catalog.rest_api
    rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    package_template = part_parameter_templates['Package']
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')

    panel = receive_panel(receive_page, 1)
    resistance_row = panel.locator('[data-plan-parameter="Resistance"]')
    assert resistance_row.get_attribute('data-plan-parameter-value') == '33'
    assert resistance_row.get_attribute('data-plan-parameter-shown-as') == '33 ohm'
    assert '33 ohm' in resistance_row.inner_text()
    assert panel.locator('[data-plan-parameter="Tolerance"]').get_attribute('data-plan-parameter-value') == '±1%'
    assert panel.locator('[data-plan-parameter="Package"]').count() == 0
    panel.locator('button[data-plan-parameters-not-filled-toggle]').click()
    package_case_row = panel.locator(f'[data-plan-parameter-not-filled="{DIGIKEY_PACKAGE_CASE_PARAMETER_ID}"]')
    assert package_case_row.get_attribute('data-plan-parameter-resolution') == 'unmatched'
    assert 'Package / Case' in package_case_row.inner_text()
    pick_from_select(
        receive_page.page,
        package_case_row.locator(f'input[data-plan-parameter-picker="{DIGIKEY_PACKAGE_CASE_PARAMETER_ID}"]'),
        'Map to Package',
    )
    mapped_package = panel.locator('[data-plan-parameter="Package"][data-plan-parameter-resolution="chosen"]')
    mapped_package.wait_for(state='visible', timeout=20_000)
    assert mapped_package.get_attribute('data-plan-parameter-value') == '0805 (2012 Metric)'
    assert rest_api.remembered_parameter_mappings() == []

    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)
    card = wait_for_receive_answer(receive_page, 1, 'received')
    assert card.locator('[data-received-parameters-filled="3"]').is_visible()

    part = receiving_catalog.only_part_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER)
    assert rest_api.part_parameter_values_by_template_name(part['pk']) == {
        'Resistance': '33',
        'Tolerance': '±1%',
        'Package': '0805 (2012 Metric)',
    }
    assert [
        (each['digikey_parameter_id'], each['digikey_parameter_name'], each['template']['parameter_template_id'])
        for each in rest_api.remembered_parameter_mappings()
    ] == [(DIGIKEY_PACKAGE_CASE_PARAMETER_ID, 'Package / Case', package_template['pk'])]

    receive_page.open_tab('Parameter mapping', tab_focuses_an_input=False)
    mapping_row = receive_page.page.locator(
        f'[data-remembered-parameter-mapping="{DIGIKEY_PACKAGE_CASE_PARAMETER_ID}"][data-mapped-template="Package"]'
    )
    mapping_row.wait_for(state='visible')
    assert 'Package / Case' in mapping_row.inner_text()


def test_rescanned_bag_points_to_its_stock_item_and_receiving_again_anyway_makes_a_second_one(
    receiving_catalog, receive_page
):
    receiving_catalog.rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)
    first_card = wait_for_receive_answer(receive_page, 1, 'received', unfold=False)
    assert first_card.get_attribute('data-scan-expanded') == 'false'
    assert first_card.get_attribute('data-scan-summary-badge') == 'Received'
    first_stock_item_id = received_stock_item_id(receive_page, 1)

    receive_page.scan_input.click()
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    panel = receive_panel(receive_page, 2)
    assert panel.get_attribute('data-already-received') == 'true'
    open_stock_item = panel.locator(f'[data-open-previous-stock-item="{first_stock_item_id}"]')
    assert open_stock_item.inner_text().strip() == 'Open stock item to adjust or check out'
    assert open_stock_item.get_attribute('href').rstrip('/').endswith(f'/stock/item/{first_stock_item_id}')
    assert panel.locator('button[data-receive-submit]').count() == 0

    press_receive(receive_page, 2, button_hook='data-receive-again-anyway')
    wait_for_receive_answer(receive_page, 2, 'received')
    second_stock_item_id = received_stock_item_id(receive_page, 2)
    assert second_stock_item_id != first_stock_item_id

    part = receiving_catalog.only_part_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER)
    stock_items = receiving_catalog.rest_api.stock_items_of_part(part['pk'])
    assert [each['pk'] for each in stock_items] == [first_stock_item_id, second_stock_item_id]
    assert all(each['batch'] == RMCF_33R0_LOT for each in stock_items)
    assert len(receiving_catalog.rest_api.supplier_parts_with_sku(RMCF_33R0_DIGIKEY_PART_NUMBER)) == 1


def test_existing_part_gets_only_a_stock_item_in_the_bags_own_location(receiving_catalog, receive_page):
    rest_api = receiving_catalog.rest_api
    manufacturer = rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    part = rest_api.create_part('E2E 33R 0805 resistor', ipn='E2E-R-33R')
    manufacturer_part = rest_api.create_manufacturer_part(
        part['pk'], manufacturer['pk'], RMCF_33R0_MANUFACTURER_PART_NUMBER
    )
    supplier_part = rest_api.create_supplier_part(
        part['pk'], receiving_catalog.digikey_supplier['pk'], RMCF_33R0_DIGIKEY_PART_NUMBER, manufacturer_part['pk']
    )
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    card = receive_page.scan_card(1)
    assert card.locator('input[data-receive-category-input]').count() == 0
    pick_from_select(
        receive_page.page,
        card.locator('input[data-receive-location-override-input]'),
        receiving_catalog.other_location['pathstring'],
    )
    quantity_input = card.locator('input[data-receive-quantity-input]')
    quantity_input.fill('40')
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'received')
    assert card.locator('[data-created-record]').count() == 0
    assert 'Only the stock item was created' in card.inner_text()
    stock_items = rest_api.stock_items_of_part(part['pk'])
    assert [(each['quantity'], each['batch'], each['location'], each['supplier_part']) for each in stock_items] == [
        (40, RMCF_33R0_LOT, receiving_catalog.other_location['pk'], supplier_part['pk'])
    ]
    assert rest_api.parts_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER) == [
        rest_api.request('GET', f'/api/part/{part["pk"]}/')
    ]


def test_second_bag_of_a_stocked_part_shows_where_it_is_and_receives_into_that_location_on_request(
    receiving_catalog, receive_page
):
    rest_api = receiving_catalog.rest_api
    manufacturer = rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    part = rest_api.create_part('E2E 33R 0805 resistor', ipn='E2E-R-33R')
    manufacturer_part = rest_api.create_manufacturer_part(
        part['pk'], manufacturer['pk'], RMCF_33R0_MANUFACTURER_PART_NUMBER
    )
    rest_api.create_supplier_part(
        part['pk'], receiving_catalog.digikey_supplier['pk'], RMCF_33R0_DIGIKEY_PART_NUMBER, manufacturer_part['pk']
    )
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    assert receive_page.scan_card(1).locator('[data-existing-stock]').count() == 0
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')

    choose_page_location(receive_page, receiving_catalog.other_location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    card = receive_page.scan_card(2)
    hint = card.locator('[data-existing-stock]')
    hint.wait_for(state='visible')
    first_location = receiving_catalog.location
    assert 'Already in stock' in hint.inner_text()
    assert f'{RMCF_33R0_LABEL_QUANTITY} in {first_location["pathstring"]}' in hint.inner_text()
    link = hint.locator(f'[data-existing-stock-location="{first_location["pk"]}"] a')
    assert link.get_attribute('target') == '_blank'
    assert link.get_attribute('href').endswith(f'/stock/location/{first_location["pk"]}')
    notice = hint.locator('[data-existing-stock-differs]')
    assert receiving_catalog.other_location['pathstring'] in notice.inner_text()
    assert first_location['pathstring'] in notice.inner_text()
    assert rest_api.stock_items_of_part(part['pk'])[0]['location'] == first_location['pk']

    hint.locator(f'button[data-existing-stock-receive-into="{first_location["pk"]}"]').click()
    expect(card.locator('input[data-receive-location-override-input]')).to_have_value(first_location['pathstring'])
    expect(hint.locator('[data-existing-stock-differs]')).to_have_count(0)
    expect(hint.locator('button[data-existing-stock-receive-into]')).to_have_count(0)
    assert receive_page.page.locator('[data-page-location-bar]').get_attribute('data-page-location-id') == str(
        receiving_catalog.other_location['pk']
    )
    press_receive(receive_page, 2, button_hook='data-receive-again-anyway')
    wait_for_receive_answer(receive_page, 2, 'received')
    assert [each['location'] for each in rest_api.stock_items_of_part(part['pk'])] == [first_location['pk']] * 2


def test_category_picked_for_one_part_is_preselected_for_the_next_and_can_be_forgotten(receiving_catalog, receive_page):
    receiving_catalog.rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    digikey_category = receive_page.identify_exchanges[-1].response_body['receive_plan']['category']['digikey_category']
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    assert [
        (each['digikey_category_id'], each['category']['category_id'])
        for each in receiving_catalog.rest_api.remembered_category_choices()
    ] == [(digikey_category['digikey_category_id'], receiving_catalog.category['pk'])]

    receive_page.scan_input.click()
    scan(receive_page, RMCF_51R0_SCAN)
    receive_page.wait_for_outcome(2, 'new_part')
    second_plan = receive_page.identify_exchanges[-1].response_body['receive_plan']
    assert second_plan['category']['digikey_category'] == digikey_category
    assert second_plan['category']['resolution'] == 'remembered'
    picker = receive_page.scan_card(2).locator('[data-category-picker]')
    assert picker.get_attribute('data-category-is-earlier-choice') == 'true'
    assert picker.locator('[data-category-earlier-choice-badge]').is_visible()
    preselected_category = picker.locator('input[data-receive-category-input]').input_value()
    assert preselected_category == receiving_catalog.category['pathstring']

    receive_page.open_tab('Remembered categories', tab_focuses_an_input=False)
    remembered_row = receive_page.page.locator(
        f'[data-remembered-category="{digikey_category["digikey_category_id"]}"]'
    )
    remembered_row.wait_for(state='visible')
    assert digikey_category['name'] in remembered_row.inner_text()
    assert receiving_catalog.category['pathstring'] in remembered_row.inner_text()
    remembered_row.locator('[data-forget-remembered-category]').click()
    receive_page.page.get_by_text('No category choices are remembered.').wait_for(state='visible')
    assert receiving_catalog.rest_api.remembered_category_choices() == []


def test_chosen_stock_location_is_kept_across_reloads(receiving_catalog, receive_page):
    page_location_bar = receive_page.page.locator('[data-page-location-bar]')
    assert page_location_bar.get_attribute('data-page-location-id') == ''
    choose_page_location(receive_page, receiving_catalog.location)

    receive_page.page.reload()
    receive_page.scan_input.wait_for(state='visible', timeout=30_000)
    receive_page.page.locator(
        f'[data-page-location-bar][data-page-location-id="{receiving_catalog.location["pk"]}"]'
    ).wait_for(timeout=15_000)
    assert (
        receive_page.page.locator('input[data-page-location-input]').input_value()
        == receiving_catalog.location['pathstring']
    )
    assert receive_page.page.locator('[data-page-location-missing]').count() == 0


def test_user_without_part_add_is_refused_and_nothing_is_written(
    receiving_catalog, receive_page_of_user_without_part_add
):
    receive_page = receive_page_of_user_without_part_add
    receiving_catalog.rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'permission_denied')
    assert card.locator('[data-missing-permissions]').get_attribute('data-missing-permissions') == 'part.add'
    assert receiving_catalog.rest_api.parts_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER) == []
    assert receiving_catalog.rest_api.supplier_parts_with_sku(RMCF_33R0_DIGIKEY_PART_NUMBER) == []
    assert receiving_catalog.rest_api.request('GET', '/api/stock/', params={'batch': RMCF_33R0_LOT}) == []
    assert receiving_catalog.rest_api.remembered_category_choices() == []


def test_missing_digikey_supplier_company_is_created_and_remembered_in_the_plugin_setting(
    receiving_catalog_without_digikey_supplier, receive_page
):
    catalog = receiving_catalog_without_digikey_supplier
    catalog.rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    assert catalog.rest_api.companies_named(DIGIKEY_SUPPLIER_NAME) == []
    choose_page_location(receive_page, catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    assert receive_page.identify_exchanges[-1].response_body['receive_plan']['digikey_supplier']['will_create'] is True
    pick_category(receive_page, 1, catalog.category)
    press_receive(receive_page, 1)

    card = wait_for_receive_answer(receive_page, 1, 'received')
    assert card.locator('[data-created-record="digikey_supplier"]').is_visible()
    digikey_companies = catalog.rest_api.companies_named(DIGIKEY_SUPPLIER_NAME)
    assert [(each['is_supplier'], each['is_manufacturer']) for each in digikey_companies] == [(True, False)]
    assert catalog.rest_api.plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY) == str(digikey_companies[0]['pk'])
    supplier_parts = catalog.rest_api.supplier_parts_with_sku(RMCF_33R0_DIGIKEY_PART_NUMBER)
    assert [each['supplier'] for each in supplier_parts] == [digikey_companies[0]['pk']]


def test_digikey_supplier_part_of_another_part_blocks_the_receive(receiving_catalog, receive_page):
    rest_api = receiving_catalog.rest_api
    manufacturer = rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    part_with_the_supplier_part = rest_api.create_part('E2E 33R resistor reel')
    other_part = rest_api.create_part('E2E 33R resistor cut tape')
    manufacturer_part_with_the_supplier_part = rest_api.create_manufacturer_part(
        part_with_the_supplier_part['pk'], manufacturer['pk'], RMCF_33R0_MANUFACTURER_PART_NUMBER
    )
    other_manufacturer_part = rest_api.create_manufacturer_part(
        other_part['pk'], manufacturer['pk'], RMCF_33R0_MANUFACTURER_PART_NUMBER
    )
    rest_api.create_supplier_part(
        part_with_the_supplier_part['pk'],
        receiving_catalog.digikey_supplier['pk'],
        RMCF_33R0_DIGIKEY_PART_NUMBER,
        manufacturer_part_with_the_supplier_part['pk'],
    )
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    result = receive_page.wait_for_outcome(1, 'choose_existing_part')
    result.locator(f'[data-existing-part-option="{other_manufacturer_part["pk"]}"]').get_by_role('button').click()
    receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')

    panel = receive_panel(receive_page, 1)
    blocked_reason = panel.locator('[data-receive-blocked-reason]').inner_text()
    assert RMCF_33R0_DIGIKEY_PART_NUMBER in blocked_reason and 'E2E 33R resistor reel' in blocked_reason
    assert 'blocked' in panel.get_attribute('data-receive-blockers').split()
    assert panel.locator('button[data-receive-submit]').is_disabled()
    for part in (part_with_the_supplier_part, other_part):
        assert rest_api.stock_items_of_part(part['pk']) == []


def test_receive_retried_after_a_lost_answer_reuses_its_receive_id_and_writes_once(receiving_catalog, receive_page):
    receiving_catalog.rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    sent_bodies = record_receive_request_bodies(receive_page)
    answers_to_lose = [1]

    def lose_the_first_answer(route):
        response = route.fetch()
        if answers_to_lose:
            answers_to_lose.pop()
            route.abort('connectionreset')
            return
        route.fulfill(response=response)

    receive_page.page.route(re.compile(re.escape(RECEIVE_ENDPOINT_PATH)), lose_the_first_answer)
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)
    receive_page.scan_card(1).locator('[data-receive-request-error]').wait_for(state='visible', timeout=20_000)
    part = receiving_catalog.only_part_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER)
    assert len(receiving_catalog.rest_api.stock_items_of_part(part['pk'])) == 1

    press_receive(receive_page, 1)
    card = wait_for_receive_answer(receive_page, 1, 'received')
    assert card.locator('[data-received-notice]').is_visible()
    stock_items = receiving_catalog.rest_api.stock_items_of_part(part['pk'])
    assert [each['pk'] for each in stock_items] == [received_stock_item_id(receive_page, 1)]
    assert len(sent_bodies) == 2
    assert re.fullmatch(VERSION_4_UUID_PATTERN, sent_bodies[0]['receive_id'])
    assert sent_bodies[1]['receive_id'] == sent_bodies[0]['receive_id']
    assert sent_bodies[0]['expected_receive_plan_kind'] == 'new_part'


def test_obsolete_cut_tape_bag_is_received_under_the_labels_digikey_part_number(receiving_catalog, receive_page):
    """DigiKey lists only the Tape & Reel variation of the label's Cut Tape number; choosing the label's number
    links a supplier part with that number to the part, and the receipt records the choice."""
    rest_api = receiving_catalog.rest_api
    rest_api.create_company(OBSOLETE_CUT_TAPE_MANUFACTURER_NAME)
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, OBSOLETE_CUT_TAPE_SCAN)

    result = receive_page.wait_for_outcome(1, 'identity_conflict')
    row = result.locator('[data-conflict-row="sku_not_among_product_variations"]')
    assert row.locator('[data-packaging-variant]').inner_text().startswith(
        'Same part in a different packaging (Cut Tape vs Tape & Reel).'
    )
    assert receive_panel(receive_page, 1).count() == 0
    submit = result.locator('button[data-conflict-resolution-submit]')
    assert submit.is_disabled()
    row.locator('input[data-conflict-choice="label"]').check()
    submit.click()

    card = receive_page.wait_for_outcome(1, 'new_part')
    assert OBSOLETE_CUT_TAPE_LABEL_DIGIKEY_PART_NUMBER in card.locator('[data-resolved-conflicts]').inner_text()
    pick_category(receive_page, 1, receiving_catalog.category)
    press_receive(receive_page, 1)

    wait_for_receive_answer(receive_page, 1, 'received')
    part = receiving_catalog.only_part_with_manufacturer_part_number(OBSOLETE_CUT_TAPE_MANUFACTURER_PART_NUMBER)
    supplier_parts = rest_api.supplier_parts_with_sku(OBSOLETE_CUT_TAPE_LABEL_DIGIKEY_PART_NUMBER)
    assert [(each['supplier'], each['part']) for each in supplier_parts] == [
        (receiving_catalog.digikey_supplier['pk'], part['pk'])
    ]
    assert rest_api.supplier_parts_with_sku(OBSOLETE_CUT_TAPE_LISTED_DIGIKEY_PART_NUMBER) == []
    stock_item = rest_api.stock_item(received_stock_item_id(receive_page, 1))
    assert stock_item['supplier_part'] == supplier_parts[0]['pk']
    assert float(stock_item['quantity']) == 1


def scroll_position(page) -> float:
    return page.evaluate('window.scrollY')


def wait_until_the_card_settles(receive_page, attempt_number: int) -> None:
    """Waits for the card's lookup to settle and for the page's deferred focus return after a click."""
    expect(receive_page.scan_card(attempt_number)).to_have_attribute('data-lookup-busy', 'false', timeout=20_000)
    receive_page.page.wait_for_timeout(300)


def scroll_position_with_control_in_view(page, control, least_scroll_y: float = 600) -> float:
    """Centres control in the viewport first, so neither it nor a dropdown it opens needs the scroll Playwright makes
    before acting on an element out of view, which would be blamed on the page."""
    control.evaluate("element => element.scrollIntoView({ block: 'center' })")
    scroll_before = scroll_position(page)
    assert scroll_before >= least_scroll_y, f'the page is not scrolled far enough down to test scrolling: scrollY {scroll_before}'
    return scroll_before


def assert_page_did_not_jump(page, scroll_before: float, interaction: str) -> None:
    scroll_after = scroll_position(page)
    assert abs(scroll_after - scroll_before) <= SCROLL_TOLERANCE_PIXELS, (
        f'{interaction} scrolled the page from {scroll_before} to {scroll_after}'
    )


def test_card_interactions_keep_the_scroll_position_and_only_receive_goes_back_to_the_scan_input(
    receiving_catalog, part_parameter_templates, receive_page
):
    """With two newer cards above it, the first bag's card sits far below the fold: showing the parameters not
    filled, mapping one, typing a quantity and picking a category leave the page where it is (the scan input takes
    focus back without scrolling); Receive brings the page to the top with the scan input focused. Scroll anchoring is
    off, so a row that grows or shrinks as the card looks the bag up again does not nudge scrollY."""
    rest_api = receiving_catalog.rest_api
    rest_api.create_company(DIGIKEY_MANUFACTURER_NAME)
    rest_api.create_company(OBSOLETE_CUT_TAPE_MANUFACTURER_NAME)
    page = receive_page.page
    page.set_viewport_size({'width': 1400, 'height': 800})
    page.add_style_tag(content='html, body { overflow-anchor: none; }')
    choose_page_location(receive_page, receiving_catalog.location)
    scan(receive_page, RMCF_33R0_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    scan(receive_page, RMCF_51R0_SCAN)
    receive_page.wait_for_outcome(2, 'new_part')
    scan(receive_page, OBSOLETE_CUT_TAPE_SCAN)
    receive_page.wait_for_outcome(3, 'identity_conflict')
    panel = receive_panel(receive_page, 1)

    not_filled_toggle = panel.locator('button[data-plan-parameters-not-filled-toggle]')
    scroll_before = scroll_position_with_control_in_view(page, not_filled_toggle)
    not_filled_toggle.click()
    wait_until_the_card_settles(receive_page, 1)
    assert_page_did_not_jump(page, scroll_before, 'showing the parameters not filled')

    parameter_picker = panel.locator(f'input[data-plan-parameter-picker="{DIGIKEY_PACKAGE_CASE_PARAMETER_ID}"]')
    scroll_before = scroll_position_with_control_in_view(page, parameter_picker)
    pick_from_select(page, parameter_picker, 'Map to Package')
    panel.locator('[data-plan-parameter="Package"][data-plan-parameter-resolution="chosen"]').wait_for(timeout=20_000)
    wait_until_the_card_settles(receive_page, 1)
    assert_page_did_not_jump(page, scroll_before, 'mapping a parameter')

    quantity_input = panel.locator('input[data-receive-quantity-input]')
    scroll_before = scroll_position_with_control_in_view(page, quantity_input)
    quantity_input.fill('40')
    panel.get_by_text(f'label says {RMCF_33R0_LABEL_QUANTITY}', exact=True).click()
    wait_until_the_card_settles(receive_page, 1)
    assert_page_did_not_jump(page, scroll_before, 'typing a quantity and clicking beside it')
    expect(receive_page.scan_input).to_be_focused()

    category_input = panel.locator('input[data-receive-category-input]')
    scroll_before = scroll_position_with_control_in_view(page, category_input)
    pick_category(receive_page, 1, receiving_catalog.category)
    wait_until_the_card_settles(receive_page, 1)
    assert_page_did_not_jump(page, scroll_before, 'picking a category')
    expect(receive_page.scan_input).to_be_focused()

    scroll_position_with_control_in_view(page, panel.locator('button[data-receive-submit]'))
    press_receive(receive_page, 1)
    page.wait_for_function('window.scrollY === 0', timeout=5_000)
    expect(receive_page.scan_input).to_be_focused()
    wait_for_receive_answer(receive_page, 1, 'received', unfold=False)
    part = receiving_catalog.only_part_with_manufacturer_part_number(RMCF_33R0_MANUFACTURER_PART_NUMBER)
    assert float(rest_api.stock_items_of_part(part['pk'])[0]['quantity']) == 40
