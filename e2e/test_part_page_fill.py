"""The "Fill from supplier" panel on InvenTree's own part page: it preselects the part's DigiKey supplier part, previews
the part check (empty values ticked, a differing one unticked) with the matched product, and Apply writes only what is
ticked.

DigiKey is the recorded fake (e2e/fake_digikey_api.py); the receive test module's catalog fixtures arrange and clean up
the companies and parameter templates, and whatever the plugin wrote is deleted afterwards.
"""

import pytest
from test_receive_page_check_mode import arranged_existing_part_with_digikey_supplier_part
from test_receive_page_receive import (
    RMCF_33R0_DIGIKEY_PART_NUMBER,
    RMCF_33R0_MANUFACTURER_PART_NUMBER,
    assert_page_did_not_jump,
    part_parameter_templates,
    receiving_catalog,
    scroll_position_with_control_in_view,
)

OLD_TOLERANCE_VALUE = '±5%'
PART_FILL_PANEL_KEY = 'bingoblin-part-fill'

pytestmark = pytest.mark.usefixtures('inventree_test_data', 'fake_digikey_credentials')

__all__ = ['part_parameter_templates', 'receiving_catalog']


@pytest.fixture
def part_page_context(browser, logged_in_storage_state):
    context = browser.new_context(storage_state=logged_in_storage_state, viewport={'width': 1400, 'height': 600})
    yield context
    context.close()


def open_fill_panel(context, inventree_server_url: str, part_id: int):
    page = context.new_page()
    page.goto(f'{inventree_server_url}/web/part/{part_id}/{PART_FILL_PANEL_KEY}')
    panel = page.locator(f'[data-part-fill-panel="{part_id}"]')
    panel.wait_for(state='visible', timeout=30_000)
    return page, panel


def test_the_part_page_previews_and_applies_only_the_ticked_values(
    receiving_catalog, part_parameter_templates, part_page_context, inventree_server_url
):
    rest_api = receiving_catalog.rest_api
    part = arranged_existing_part_with_digikey_supplier_part(receiving_catalog)
    rest_api.create_part_parameter(part['pk'], part_parameter_templates['Tolerance']['pk'], OLD_TOLERANCE_VALUE)
    page, panel = open_fill_panel(part_page_context, inventree_server_url, part['pk'])

    assert RMCF_33R0_DIGIKEY_PART_NUMBER in panel.locator('[data-part-fill-default-reason]').inner_text()
    assert f'DigiKey {RMCF_33R0_DIGIKEY_PART_NUMBER}' in panel.locator('[data-part-fill-source-picker]').input_value()
    panel.locator('button[data-part-fill-preview]').click()

    check = panel.locator('[data-check-panel="part_check"]')
    check.wait_for(state='visible', timeout=30_000)
    matched = panel.locator('[data-part-fill-matched]')
    assert RMCF_33R0_MANUFACTURER_PART_NUMBER in matched.inner_text()
    assert RMCF_33R0_DIGIKEY_PART_NUMBER in matched.inner_text()
    resistance_row = check.locator('[data-check-parameter="Resistance"]')
    tolerance_row = check.locator('[data-check-parameter="Tolerance"]')
    assert resistance_row.get_attribute('data-check-parameter-status') == 'fill'
    assert resistance_row.get_attribute('data-check-parameter-ticked') == 'true'
    assert tolerance_row.get_attribute('data-check-parameter-status') == 'different'
    assert tolerance_row.get_attribute('data-check-parameter-ticked') == 'false'
    assert check.locator('[data-check-photo="add"]').get_attribute('data-check-photo-ticked') == 'true'
    tolerance_tick = tolerance_row.locator('[data-check-parameter-tick]')
    for interaction in ('ticking Tolerance', 'unticking Tolerance'):
        scroll_before = scroll_position_with_control_in_view(page, tolerance_tick, least_scroll_y=100)
        tolerance_tick.click()
        page.wait_for_timeout(300)
        assert_page_did_not_jump(page, scroll_before, interaction)
    assert tolerance_row.get_attribute('data-check-parameter-ticked') == 'false'
    photo_tick = check.locator('[data-check-photo-tick]')
    scroll_before = scroll_position_with_control_in_view(page, photo_tick, least_scroll_y=100)
    photo_tick.click()
    page.wait_for_timeout(300)
    assert_page_did_not_jump(page, scroll_before, 'unticking the photo')
    assert rest_api.part_parameter_values_by_template_name(part['pk']) == {'Tolerance': OLD_TOLERANCE_VALUE}

    apply_button = check.locator('button[data-check-apply="part_check"]')
    assert apply_button.is_enabled(), check.inner_text()
    apply_button.click()
    result = panel.locator('[data-check-result="checked"]')
    result.wait_for(state='visible', timeout=30_000)
    assert result.locator('[data-check-changed="Resistance"]').is_visible()
    assert result.locator('[data-check-changed="Tolerance"]').count() == 0
    assert rest_api.part_parameter_values_by_template_name(part['pk']) == {
        'Resistance': '33',
        'Tolerance': OLD_TOLERANCE_VALUE,
    }
    part_after = rest_api.request('GET', f'/api/part/{part["pk"]}/')
    assert not part_after['image']
    metadata = rest_api.request('GET', f'/api/part/{part["pk"]}/metadata/')['metadata']
    record = next(iter(metadata['bingoblin_part_checks'].values()))
    assert record['filled_on_part_page'] is True
    assert record['fill_source']['sku'] == RMCF_33R0_DIGIKEY_PART_NUMBER
