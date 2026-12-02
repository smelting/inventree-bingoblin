"""Every parameter template of the new part's category, on the real BinGoblin page: an LCSC MLCC bag (C1525, Samsung
CL05B104KO5NNNC) received into a category of seven templates. LCSC fills Capacitance, Tolerance, Temperature
Coefficient, Voltage - Rated (by its alias "Voltage Rating") and Package / Case; the recorded fake DigiKey (a
synthetic keyword search) fills Mounting Type as a fallback; Operating Temperature is left for the user, and Receive waits until it is typed in or
"leave the rest empty" is ticked.

LCSC and DigiKey are the recorded fakes (lcsc_is_the_recorded_fake, fake_digikey_credentials). Each test starts without
the bag's part, the MLCC category, the templates or the Samsung and LCSC companies, and deletes what it wrote.
"""

import pytest
from test_receive_page_check_mode import check_panel, choose_scan_mode, press_check_apply, wait_for_check_answer
from test_receive_page_lcsc import lcsc_is_the_recorded_fake  # noqa: F401  (fixture)
from test_receive_page_receive import choose_page_location, pick_category, press_receive, scan, wait_for_receive_answer

MLCC_SCAN = '{pbn:PICK0000000002,on:SO00000000002,pc:C1525,pm:CL05B104KO5NNNC,qty:100,mc:,cc:1,pdi:10000002}'
MLCC_LCSC_PART_NUMBER = 'C1525'
MLCC_MANUFACTURER_PART_NUMBER = 'CL05B104KO5NNNC'
MLCC_MANUFACTURER_NAME = 'Samsung Electro-Mechanics'
LCSC_SUPPLIER_NAME = 'LCSC'
LCSC_SUPPLIER_SETTING_KEY = 'LCSC_SUPPLIER_COMPANY'
MLCC_CATEGORY_NAME = 'E2E MLCC'
MLCC_LOCATION_NAME = 'E2E MLCC drawer'
CATEGORY_PARAMETERS_PATH = '/api/part/category/parameters/'
MLCC_TEMPLATES = {
    'Capacitance': 'F',
    'Tolerance': '',
    'Voltage - Rated': 'V',
    'Temperature Coefficient': '',
    'Package / Case': '',
    'Mounting Type': '',
    'Operating Temperature': '',
}
OPERATING_TEMPERATURE = '-55°C ~ 125°C'
RIPPLE_CURRENT = 'E2E Ripple Current'


def delete_everything_an_mlcc_receive_may_have_written(rest_api) -> None:
    rest_api.delete_parts_with_manufacturer_part_number(MLCC_MANUFACTURER_PART_NUMBER)
    rest_api.delete_companies_named(MLCC_MANUFACTURER_NAME, LCSC_SUPPLIER_NAME)
    rest_api.delete_part_categories_named(MLCC_CATEGORY_NAME)
    rest_api.delete_stock_locations_named(MLCC_LOCATION_NAME)
    rest_api.delete_parameter_templates_named(*MLCC_TEMPLATES)
    rest_api.set_plugin_setting(LCSC_SUPPLIER_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_parameter_mapping()


@pytest.fixture
def mlcc_catalog(inventree_test_data, lcsc_is_the_recorded_fake) -> dict:  # noqa: F811
    """The MLCC category with its seven templates, a drawer and the Samsung manufacturer; made before the page loads,
    since the page lists templates and categories on load."""
    rest_api = inventree_test_data
    delete_everything_an_mlcc_receive_may_have_written(rest_api)
    category = rest_api.create_part_category(MLCC_CATEGORY_NAME)
    for name, units in MLCC_TEMPLATES.items():
        template = rest_api.create_part_parameter_template(name, units=units)
        rest_api.request(
            'POST', CATEGORY_PARAMETERS_PATH, json={'category': category['pk'], 'template': template['pk'], 'default_value': ''}
        )
    rest_api.create_company(MLCC_MANUFACTURER_NAME)
    yield {'rest_api': rest_api, 'category': category, 'location': rest_api.create_stock_location(MLCC_LOCATION_NAME)}
    delete_everything_an_mlcc_receive_may_have_written(rest_api)


def category_parameters_section(card, category: dict):
    section = card.locator(f'[data-category-parameters="{category["pk"]}"]')
    section.wait_for(state='visible', timeout=20_000)
    return section


def scan_the_mlcc_and_pick_its_category(receive_page, mlcc_catalog):
    choose_page_location(receive_page, mlcc_catalog['location'])
    scan(receive_page, MLCC_SCAN)
    receive_page.wait_for_outcome(1, 'new_part', timeout_ms=20_000)
    pick_category(receive_page, 1, mlcc_catalog['category'])
    card = receive_page.wait_for_outcome(1, 'new_part', timeout_ms=20_000)
    return card, category_parameters_section(card, mlcc_catalog['category'])


def asked_row(section, template_name: str):
    return section.locator(f'[data-category-parameter="{template_name}"]')


def receive_button(card):
    return card.locator('button[data-receive-submit]')


def mlcc_part(rest_api) -> dict:
    parts = rest_api.parts_with_manufacturer_part_number(MLCC_MANUFACTURER_PART_NUMBER)
    assert len(parts) == 1, parts
    return parts[0]


def test_an_lcsc_mlcc_fills_package_from_lcsc_a_gap_from_digikey_and_waits_for_the_typed_rest(
    mlcc_catalog, fake_digikey_credentials, receive_page
):
    rest_api = mlcc_catalog['rest_api']
    card, section = scan_the_mlcc_and_pick_its_category(receive_page, mlcc_catalog)

    assert card.locator('[data-plan-parameter="Package / Case"]').get_attribute('data-plan-parameter-value') == '0402'
    assert asked_row(section, 'Package / Case').count() == 0
    assert section.get_attribute('data-digikey-fallback-status') == 'filled'
    mounting = asked_row(section, 'Mounting Type')
    assert mounting.get_attribute('data-category-parameter-source') == 'digikey_fallback'
    assert mounting.locator('[data-category-parameter-badge="digikey_fallback"]').text_content() == 'from DigiKey'
    assert mounting.locator('input').input_value() == 'Surface Mount, MLCC'
    assert asked_row(section, 'Voltage - Rated').count() == 0
    assert card.locator('[data-plan-parameter="Voltage - Rated"]').get_attribute('data-plan-parameter-value') == '16'
    assert 'DigiKey filled 1 of 2' in section.locator('[data-digikey-fallback-line]').inner_text()

    assert receive_button(card).is_disabled()
    assert card.locator('[data-receive-blocker="category_parameters_missing"]').inner_text() == (
        'Fill in Operating Temperature, or tick "leave the rest empty".'
    )
    asked_row(section, 'Operating Temperature').locator('input').fill(OPERATING_TEMPERATURE)
    assert card.locator('[data-receive-blocker="category_parameters_missing"]').count() == 0
    press_receive(receive_page, 1)
    received_card = wait_for_receive_answer(receive_page, 1, 'received')
    assert received_card.locator('[data-received-category-parameter="Mounting Type"]').inner_text() == (
        'Mounting Type: Surface Mount, MLCC (from DigiKey)'
    )
    assert received_card.locator('[data-received-category-parameter="Operating Temperature"]').get_attribute(
        'data-received-category-parameter-source'
    ) == 'user'

    values = rest_api.part_parameter_values_by_template_name(mlcc_part(rest_api)['pk'])
    assert values['Package / Case'] == '0402'
    assert values['Mounting Type'] == 'Surface Mount, MLCC'
    assert values['Voltage - Rated'] == '16'
    assert values['Operating Temperature'] == OPERATING_TEMPERATURE
    stock_item = rest_api.stock_items_of_part(mlcc_part(rest_api)['pk'])[0]
    receipt = rest_api.request('GET', f'/api/stock/{stock_item["pk"]}/metadata/')['metadata']['bingoblin']
    recorded_sources = {each['name']: each['source'] for each in receipt['category_parameters']}
    assert recorded_sources['Package / Case'] == 'supplier'
    assert recorded_sources['Mounting Type'] == 'digikey_fallback'
    assert recorded_sources['Operating Temperature'] == 'user'
    notes = ' '.join(each.get('notes') or '' for each in rest_api.stock_tracking_entries_of(stock_item['pk']))
    assert 'from DigiKey: Mounting Type Surface Mount, MLCC' in notes
    assert 'Voltage - Rated 16' not in notes


@pytest.fixture
def mlcc_catalog_with_ripple_current(mlcc_catalog) -> dict:
    """The MLCC category plus a Ripple Current template (A) that no supplier fills, so a typed value can be refused."""
    rest_api = mlcc_catalog['rest_api']
    template = rest_api.create_part_parameter_template(RIPPLE_CURRENT, units='A')
    rest_api.request(
        'POST',
        CATEGORY_PARAMETERS_PATH,
        json={'category': mlcc_catalog['category']['pk'], 'template': template['pk'], 'default_value': ''},
    )
    yield mlcc_catalog
    rest_api.delete_parameter_templates_named(RIPPLE_CURRENT)


def test_without_digikey_the_card_says_so_and_receives_only_once_the_rest_is_left_empty(
    mlcc_catalog_with_ripple_current, no_digikey_credentials, receive_page
):
    mlcc_catalog = mlcc_catalog_with_ripple_current
    rest_api = mlcc_catalog['rest_api']
    card, section = scan_the_mlcc_and_pick_its_category(receive_page, mlcc_catalog)

    assert section.get_attribute('data-digikey-fallback-status') == 'no_credentials'
    assert section.locator('[data-digikey-fallback-line]').is_visible()
    assert section.get_attribute('data-category-parameters-blank') == '3'
    assert receive_button(card).is_disabled()

    asked_row(section, RIPPLE_CURRENT).locator('input').fill('lots')
    section.locator('input[data-category-parameters-leave-empty]').check()
    press_receive(receive_page, 1)
    card = wait_for_receive_answer(receive_page, 1, 'category_parameter_values_invalid')
    ripple_input = asked_row(category_parameters_section(card, mlcc_catalog['category']), RIPPLE_CURRENT)
    assert ripple_input.locator('[class*="error"]').count() >= 1
    assert rest_api.parts_with_manufacturer_part_number(MLCC_MANUFACTURER_PART_NUMBER) == []

    ripple_input.locator('input').fill('0.5')
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    values = rest_api.part_parameter_values_by_template_name(mlcc_part(rest_api)['pk'])
    assert values['Package / Case'] == '0402'
    assert values['Voltage - Rated'] == '16'
    assert values[RIPPLE_CURRENT] == '0.5'
    assert 'Mounting Type' not in values and 'Operating Temperature' not in values


def test_a_part_check_offers_the_templates_the_part_still_lacks(mlcc_catalog, no_digikey_credentials, receive_page):
    rest_api = mlcc_catalog['rest_api']
    card, section = scan_the_mlcc_and_pick_its_category(receive_page, mlcc_catalog)
    section.locator('input[data-category-parameters-leave-empty]').check()
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')

    choose_scan_mode(receive_page, 'Part check', 'part_check')
    scan(receive_page, MLCC_SCAN)
    receive_page.wait_for_outcome(2, 'add_stock_to_existing_part', timeout_ms=20_000)
    panel = check_panel(receive_page, 2, 'part_check')
    check_section = category_parameters_section(panel, mlcc_catalog['category'])
    assert {
        each.get_attribute('data-category-parameter') for each in check_section.locator('[data-category-parameter]').all()
    } == {'Mounting Type', 'Operating Temperature'}
    assert panel.locator('button[data-check-apply="part_check"]').is_disabled()
    asked_row(check_section, 'Operating Temperature').locator('input').fill(OPERATING_TEMPERATURE)
    check_section.locator('input[data-category-parameters-leave-empty]').check()
    press_check_apply(receive_page, 2, 'part_check')
    result = wait_for_check_answer(receive_page, 2, 'checked').locator('[data-check-result="checked"]')
    assert result.locator('[data-check-category-parameter="Operating Temperature"]').get_attribute(
        'data-check-category-parameter-source'
    ) == 'user'
    values = rest_api.part_parameter_values_by_template_name(mlcc_part(rest_api)['pk'])
    assert values['Operating Temperature'] == OPERATING_TEMPERATURE
    assert 'Mounting Type' not in values
