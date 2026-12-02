"""One template per quantity, on the real BinGoblin page.

The reported card: an LCSC MLCC bag (C307339, Samsung CL05B473KB5VPNC; dummy order and bag numbers) received into a
category of seven templates while templates named like LCSC's own "Package" and "Voltage Rating" also exist. LCSC fills
"Package / Case" and "Voltage - Rated" by alias, the recorded fake DigiKey (a synthetic keyword search) fills only
Mounting Type and Operating Temperature, and the part gets exactly one value per quantity.

Settings › Duplicate parameters: parts holding a value in "Package" are merged into "Package / Case" (nothing ticked at
first, a conflict cannot be ticked), and the emptied template is deleted only once nothing uses it and its name is
typed. Forgetting the merge drops its record.

LCSC and DigiKey are the recorded fakes. Every test deletes what it wrote.
"""

import pytest
from playwright.sync_api import expect
from inventree_rest_api import PARAMETER_TEMPLATES_PATH, PARAMETERS_PATH
from test_receive_page_category_parameters import category_parameters_section, mlcc_catalog  # noqa: F401  (fixture)
from test_receive_page_lcsc import lcsc_is_the_recorded_fake  # noqa: F401  (fixture)
from test_receive_page_receive import choose_page_location, pick_category, press_receive, scan, wait_for_receive_answer

REPORTED_LCSC_SCAN = '{pbn:PICK0000000031,on:SO00000000031,pc:C307339,pm:CL05B473KB5VPNC,qty:1000,mc:,cc:1,pdi:10000031}'
REPORTED_MANUFACTURER_PART_NUMBER = 'CL05B473KB5VPNC'
LCSC_NAMED_TEMPLATES = ('Package', 'Voltage Rating')
MERGE_PART_NAMES = ('E2E merge moves', 'E2E merge same', 'E2E merge conflict')
REPORTED_CARD_VALUES = {
    'Capacitance': '47n',
    'Tolerance': '±10%',
    'Temperature Coefficient': 'X7R',
    'Voltage - Rated': '50',
    'Package / Case': '0402',
    'Mounting Type': 'Surface Mount, MLCC',
    'Operating Temperature': '-55°C ~ 125°C',
}


@pytest.fixture
def lcsc_named_templates(mlcc_catalog) -> dict:  # noqa: F811
    """"Package" and "Voltage Rating" beside the MLCC category's "Package / Case" and "Voltage - Rated", not linked to
    any category: the duplicates the reported card filled."""
    rest_api = mlcc_catalog['rest_api']
    rest_api.delete_parameter_templates_named(*LCSC_NAMED_TEMPLATES)
    templates = {name: rest_api.create_part_parameter_template(name, units='V' if 'Voltage' in name else '') for name in LCSC_NAMED_TEMPLATES}
    yield {**mlcc_catalog, 'lcsc_named_templates': templates}
    rest_api.delete_parts_with_manufacturer_part_number(REPORTED_MANUFACTURER_PART_NUMBER)
    rest_api.delete_parameter_templates_named(*LCSC_NAMED_TEMPLATES)


def test_the_reported_lcsc_card_fills_one_template_per_quantity(
    lcsc_named_templates, fake_digikey_credentials, receive_page
):
    rest_api = lcsc_named_templates['rest_api']
    choose_page_location(receive_page, lcsc_named_templates['location'])
    scan(receive_page, REPORTED_LCSC_SCAN)
    card = receive_page.wait_for_outcome(1, 'new_part', timeout_ms=20_000)
    assert card.locator('[data-plan-parameters-provisional]').is_visible()

    pick_category(receive_page, 1, lcsc_named_templates['category'])
    card = receive_page.wait_for_outcome(1, 'new_part', timeout_ms=20_000)
    section = category_parameters_section(card, lcsc_named_templates['category'])
    assert card.locator('[data-plan-parameters-provisional]').count() == 0
    planned = {
        each.get_attribute('data-plan-parameter'): each.get_attribute('data-plan-parameter-value')
        for each in card.locator('[data-plan-parameter]').all()
    }
    assert planned['Package / Case'] == '0402'
    assert planned['Voltage - Rated'] == '50'
    assert not set(LCSC_NAMED_TEMPLATES) & set(planned)
    assert 'DigiKey filled 2 of 2' in section.locator('[data-digikey-fallback-line]').inner_text()
    assert {each.get_attribute('data-category-parameter') for each in section.locator('[data-category-parameter]').all()} == {
        'Mounting Type',
        'Operating Temperature',
    }

    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    parts = rest_api.parts_with_manufacturer_part_number(REPORTED_MANUFACTURER_PART_NUMBER)
    assert len(parts) == 1, parts
    assert rest_api.part_parameter_values_by_template_name(parts[0]['pk']) == REPORTED_CARD_VALUES


@pytest.fixture
def parts_with_a_package_duplicate(inventree_test_data) -> dict:
    """Three parts with a "Package" value: one with "Package / Case" empty (move), one with the same value (remove),
    one with another value (conflict)."""
    rest_api = inventree_test_data
    rest_api.delete_parameter_templates_named('Package', 'Package / Case')
    rest_api.forget_every_merged_parameter_template()
    duplicate = rest_api.create_part_parameter_template('Package')
    canonical = rest_api.create_part_parameter_template('Package / Case')
    moves, same, conflict = (rest_api.create_part(name) for name in MERGE_PART_NAMES)
    rest_api.create_part_parameter(moves['pk'], duplicate['pk'], '0402')
    rest_api.create_part_parameter(same['pk'], duplicate['pk'], '0603')
    rest_api.create_part_parameter(same['pk'], canonical['pk'], '0603')
    rest_api.create_part_parameter(conflict['pk'], duplicate['pk'], '0805')
    rest_api.create_part_parameter(conflict['pk'], canonical['pk'], '1206')
    yield {'rest_api': rest_api, 'duplicate': duplicate, 'canonical': canonical, 'parts': (moves, same, conflict)}
    rest_api.delete_parameter_templates_named('Package', 'Package / Case')
    rest_api.forget_every_merged_parameter_template()


def duplicate_row(page, name: str):
    row = page.locator(f'[data-duplicate-template="{name}"]')
    row.wait_for(timeout=20_000)
    return row


def test_merge_moves_ticked_parts_keeps_conflicts_and_delete_waits_until_nothing_uses_the_template(
    parts_with_a_package_duplicate, receive_page
):
    rest_api = parts_with_a_package_duplicate['rest_api']
    moves, same, conflict = parts_with_a_package_duplicate['parts']
    page = receive_page.page
    receive_page.open_tab('Duplicate parameters', tab_focuses_an_input=False)
    row = duplicate_row(page, 'Package')
    assert row.get_attribute('data-canonical-template') == 'Package / Case'
    assert row.locator('[data-delete-apply]').count() == 0

    row.locator('[data-preview-merge="Package"]').click()
    preview = page.locator(f'[data-merge-preview="{parts_with_a_package_duplicate["duplicate"]["pk"]}"]')
    preview.wait_for()
    actions = {
        int(each.get_attribute('data-merge-row')): each.get_attribute('data-merge-action')
        for each in preview.locator('[data-merge-row]').all()
    }
    assert actions == {moves['pk']: 'move', same['pk']: 'remove_same', conflict['pk']: 'conflict'}
    assert not any(each.is_checked() for each in preview.locator('[data-merge-tick] input, input[data-merge-tick]').all())
    assert preview.locator(f'input[data-merge-tick="{conflict["pk"]}"]').is_disabled()
    assert preview.locator('[data-merge-apply]').is_disabled()

    preview.locator('[data-merge-tick-all]').click()
    preview.locator('[data-merge-apply]').click()
    notice = page.locator('[data-duplicate-notice]')
    notice.wait_for()
    assert notice.inner_text().startswith('Merged: 1 moved, 1 removed')

    assert rest_api.part_parameter_values_by_template_name(moves['pk']) == {'Package / Case': '0402'}
    assert rest_api.part_parameter_values_by_template_name(same['pk']) == {'Package / Case': '0603'}
    assert rest_api.part_parameter_values_by_template_name(conflict['pk']) == {'Package': '0805', 'Package / Case': '1206'}
    assert page.locator('[data-merged-name="Package"]').is_visible()
    assert duplicate_row(page, 'Package').locator('[data-delete-apply]').count() == 0

    for each in rest_api.request('GET', PARAMETERS_PATH, params={'template': parts_with_a_package_duplicate['duplicate']['pk']}):
        rest_api.delete_object(f'{PARAMETERS_PATH}{each["pk"]}/')
    page.reload()
    receive_page.open_tab('Duplicate parameters', tab_focuses_an_input=False)
    row = duplicate_row(page, 'Package')
    delete_button = row.locator('[data-delete-apply]')
    assert delete_button.is_disabled()
    row.locator('[data-delete-confirm-name] input, input[data-delete-confirm-name]').fill('package')
    assert delete_button.is_disabled()
    row.locator('[data-delete-confirm-name] input, input[data-delete-confirm-name]').fill('Package')
    delete_button.click()
    page.locator('[data-duplicate-notice]').filter(has_text='Deleted the parameter template "Package"').wait_for()
    assert [
        each for each in rest_api.request('GET', PARAMETER_TEMPLATES_PATH, params={'name': 'Package'}) if each['name'] == 'Package'
    ] == []

    page.locator('[data-forget-merge="Package"]').click()
    page.locator('[data-duplicate-notice]').filter(has_text='Forgot the merge of "Package"').wait_for()
    expect(page.locator('[data-merged-name="Package"]')).to_have_count(0)
