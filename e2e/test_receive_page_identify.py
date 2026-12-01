"""The milestone 2 DigiKey identification on the real Scan & Receive page: every good decode is looked up, questions
are answered on the scan's own card, and blocking outcomes lead nowhere. DigiKey is the recorded fake
(e2e/fake_digikey_api.py); the fake_digikey_credentials fixture refuses to run against any other server."""

import pytest
from fake_digikey_api import SKU_ANSWERED_WITH_SERVER_ERROR
from keystroke_scripts import SeparatorMode, keystrokes_typed_by_hand, keystrokes_typing_barcode

from bingoblin.tests import barcode_payloads

GS, RS, EOT = '\x1d', '\x1e', '\x04'
DIGIKEY_MANUFACTURER_NAME = 'Stackpole Electronics Inc'
STACKPOLE_DIGIKEY_MANUFACTURER_ID = 738
SIMILAR_MANUFACTURER_NAME = 'Stackpole'
RMCF_33R0_SCAN = barcode_payloads.SITE_DIGIKEY_RMCF_33R0
RMCF_51R0_SCAN = barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS
GARBLED_SCAN = barcode_payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL
SKU_UNKNOWN_TO_DIGIKEY = 'NOSUCHPART-XYZ123-ND'
SCANNER_INTER_KEY_DELAY_MS = 1.0
HUMAN_INTER_KEY_DELAY_MS = 120.0
RMCF_33R0_LABEL_PRINTING_ANOTHER_MPN = (
    '[)>' + RS + '06' + GS
    + GS.join([
        'PRMCF0805FT33R0CT-ND', '1PRMCF0805FT33R1', '30PRMCF0805FT33R0CT-ND', 'K', '1K10000001', '10K200000002',
        '9D2250', '1TE2243101460', '11K1', '4LTW', 'Q100', '11ZPICK', '12Z1000006', '13Z999999', '20Z' + '0' * 71,
    ])
    + RS + EOT
)

pytestmark = pytest.mark.usefixtures('inventree_test_data')


@pytest.fixture
def clean_catalog(inventree_test_data):
    """No leftover company or part from an earlier run can change an outcome."""
    inventree_test_data.delete_companies_named(DIGIKEY_MANUFACTURER_NAME, SIMILAR_MANUFACTURER_NAME)
    for manufacturer_part_number in ('RMCF0805FT33R0', 'RMCF0805FT51R0'):
        inventree_test_data.delete_parts_with_manufacturer_part_number(manufacturer_part_number)
    return inventree_test_data


def scan(receive_page, barcode: str, separator_mode: SeparatorMode = SeparatorMode.CTRL_CHORD) -> None:
    receive_page.type_keystrokes(keystrokes_typing_barcode(barcode, separator_mode, SCANNER_INTER_KEY_DELAY_MS))


def type_supplier_sku_by_hand_and_press_enter(receive_page, supplier_sku: str) -> None:
    receive_page.manual_sku_input.click()
    receive_page.type_keystrokes(keystrokes_typed_by_hand(supplier_sku, HUMAN_INTER_KEY_DELAY_MS))


def type_answer_by_hand(receive_page, answer_field_name: str, text: str, press_enter: bool = True) -> None:
    receive_page.answer_input(answer_field_name).click()
    receive_page.type_keystrokes(
        keystrokes_typing_barcode(text, inter_key_delay_ms=HUMAN_INTER_KEY_DELAY_MS, terminate_with_enter=press_enter)
    )


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_verified_part_with_an_exact_manufacturer_name_is_a_new_part(receive_page, clean_catalog):
    clean_catalog.create_company(DIGIKEY_MANUFACTURER_NAME)
    scan(receive_page, RMCF_33R0_SCAN, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY)
    result = receive_page.wait_for_outcome(1, 'new_part')
    assert result.locator('[data-digikey-identity="verified"]').is_visible()
    assert result.locator('[data-manufacturer-resolution="exact_name_match"]').is_visible()
    card = receive_page.scan_card(1)
    assert card.locator('[data-receive-panel="new_part"] [data-receive-plan="new_part"]').is_visible()
    assert card.locator('[data-receive-plan-row="part"][data-will-create="true"]').is_visible()
    plan = receive_page.identify_exchanges[0].response_body['receive_plan']
    assert plan['proposed_part']['name'] == 'RMCF0805FT33R0'
    assert plan['manufacturer']['will_create'] is False
    assert result.locator('[data-digikey-rate-limit]').inner_text().startswith('DigiKey requests left: ')
    assert receive_page.identify_exchanges[0].request_body == {'barcode': RMCF_33R0_SCAN}


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_part_already_in_inventree_gets_its_stock_added_and_its_card_stays_open_until_received(
    receive_page, clean_catalog
):
    """An identified card waits for Receive (milestone 3) and so stays unfolded under newer scans; a card folds
    away once received (test_receive_page_receive.py)."""
    manufacturer = clean_catalog.create_company(DIGIKEY_MANUFACTURER_NAME)
    part = clean_catalog.create_part('E2E 33R 0805 resistor', ipn='E2E-R-33R')
    clean_catalog.create_manufacturer_part(part['pk'], manufacturer['pk'], 'RMCF0805FT33R0')
    scan(receive_page, RMCF_33R0_SCAN, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY)
    result = receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    assert result.locator(f'[data-chosen-part="{part["pk"]}"]').is_visible()
    assert 'IPN E2E-R-33R' in result.inner_text()
    first_card = receive_page.scan_card(1)
    assert first_card.locator('[data-receive-panel="add_stock_to_existing_part"]').is_visible()
    assert receive_page.identify_exchanges[0].response_body['receive_plan']['part']['part_id'] == part['pk']

    type_supplier_sku_by_hand_and_press_enter(receive_page, SKU_UNKNOWN_TO_DIGIKEY)
    receive_page.wait_for_outcome(2, 'digikey_not_found')
    assert first_card.get_attribute('data-scan-expanded') == 'true'
    assert first_card.get_attribute('data-receive-status') == 'editing'
    assert first_card.get_attribute('data-scan-summary-badge') == 'Add stock'
    assert 'E2E-R-33R' in first_card.inner_text()


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_several_inventree_parts_for_the_mpn_are_offered_and_the_pick_adds_stock(receive_page, clean_catalog):
    manufacturer = clean_catalog.create_company(DIGIKEY_MANUFACTURER_NAME)
    first_part = clean_catalog.create_part('E2E 33R resistor reel')
    second_part = clean_catalog.create_part('E2E 33R resistor cut tape')
    clean_catalog.create_manufacturer_part(first_part['pk'], manufacturer['pk'], 'RMCF0805FT33R0')
    second_manufacturer_part = clean_catalog.create_manufacturer_part(second_part['pk'], manufacturer['pk'], 'RMCF0805FT33R0')
    scan(receive_page, RMCF_33R0_SCAN, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY)
    result = receive_page.wait_for_outcome(1, 'choose_existing_part')
    result.locator(f'[data-existing-part-option="{second_manufacturer_part["pk"]}"]').get_by_role('button').click()
    result = receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    assert result.locator(f'[data-chosen-part="{second_part["pk"]}"]').is_visible()
    assert receive_page.identify_exchanges[-1].request_body['manufacturer_part_choice'] == second_manufacturer_part['pk']


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_unknown_sku_asks_for_the_mpn_then_narrows_and_offers_digikey_candidates(receive_page, clean_catalog):
    type_supplier_sku_by_hand_and_press_enter(receive_page, SKU_UNKNOWN_TO_DIGIKEY)
    receive_page.wait_for_outcome(1, 'digikey_not_found')

    type_answer_by_hand(receive_page, 'typed_manufacturer_part_number', ' BAT54 ')
    result = receive_page.wait_for_outcome(1, 'too_many_matches')
    assert receive_page.identify_exchanges[-1].request_body == {
        'supplier': 'DigiKey',
        'supplier_sku': SKU_UNKNOWN_TO_DIGIKEY,
        'typed_manufacturer_part_number': 'BAT54',
    }

    type_answer_by_hand(receive_page, 'narrow_by_manufacturer_name', 'diotec')
    result = receive_page.wait_for_outcome(1, 'choose_digikey_candidate')
    candidates = result.locator('[data-digikey-candidate]')
    assert candidates.count() == 2
    assert 'The list may be incomplete' in result.inner_text()

    candidates.first.get_by_role('button').click()
    receive_page.wait_for_outcome(1, 'choose_manufacturer')
    request_body = receive_page.identify_exchanges[-1].request_body
    assert request_body['digikey_candidate_key']
    assert request_body['typed_manufacturer_part_number'] == 'BAT54'
    assert request_body['narrow_by_manufacturer_name'] == 'diotec'
    assert receive_page.page.evaluate('document.activeElement.matches("[data-scan-input]")')


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_manufacturer_pick_is_remembered_for_the_next_scan_until_forgotten(receive_page, clean_catalog):
    stackpole = clean_catalog.create_company(SIMILAR_MANUFACTURER_NAME)
    scan(receive_page, RMCF_33R0_SCAN, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY)
    result = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    assert result.locator('[data-remembered-choice-note]').is_visible()
    option = result.locator(f'[data-manufacturer-option="{SIMILAR_MANUFACTURER_NAME}"]')
    assert 'similar name' in option.inner_text().lower()
    option.get_by_role('button', name=SIMILAR_MANUFACTURER_NAME).click()
    result = receive_page.wait_for_outcome(1, 'new_part')
    assert result.locator('[data-manufacturer-resolution="user_pick"]').is_visible()
    assert receive_page.identify_exchanges[-1].request_body['manufacturer_choice'] == {'company_id': stackpole['pk']}
    assert [choice['company_id'] for choice in clean_catalog.remembered_manufacturer_choices()] == [stackpole['pk']]

    scan(receive_page, RMCF_51R0_SCAN)
    result = receive_page.wait_for_outcome(2, 'new_part')
    assert result.locator('[data-matched-by-remembered-choice]').is_visible()
    assert 'manufacturer_choice' not in receive_page.identify_exchanges[-1].request_body

    receive_page.open_tab('Remembered manufacturers', tab_focuses_an_input=False)
    remembered_row = receive_page.page.locator(f'[data-remembered-choice="{STACKPOLE_DIGIKEY_MANUFACTURER_ID}"]')
    remembered_row.wait_for(state='visible')
    assert SIMILAR_MANUFACTURER_NAME in remembered_row.inner_text()
    receive_page.open_tab('Receive')

    identify_requests_before_forgetting = len(receive_page.identify_exchanges)
    result.locator(f'[data-forget-remembered-manufacturer="{STACKPOLE_DIGIKEY_MANUFACTURER_ID}"]').click()
    receive_page.wait_for_identify_exchanges(identify_requests_before_forgetting + 1)
    receive_page.wait_for_outcome(2, 'choose_manufacturer')
    assert clean_catalog.remembered_manufacturer_choices() == []

    receive_page.open_tab('Remembered manufacturers', tab_focuses_an_input=False)
    receive_page.page.get_by_text('No manufacturer choices are remembered.').wait_for(state='visible')


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_label_mpn_that_digikey_contradicts_waits_for_a_confirmed_choice(receive_page, clean_catalog):
    clean_catalog.create_company(DIGIKEY_MANUFACTURER_NAME)
    scan(receive_page, RMCF_33R0_LABEL_PRINTING_ANOTHER_MPN)
    result = receive_page.wait_for_outcome(1, 'identity_conflict')
    row = result.locator('[data-conflict-row="manufacturer_part_number_differs"]')
    assert 'RMCF0805FT33R1' in row.inner_text() and 'RMCF0805FT33R0' in row.inner_text()
    assert 'may be a different component' in row.inner_text().lower()
    assert 'cannot be received' not in result.inner_text()
    submit = result.locator('button[data-conflict-resolution-submit]')
    assert submit.is_disabled()
    assert row.locator('input[type="radio"]:checked').count() == 0

    row.locator('input[data-conflict-choice="label"]').check()
    assert submit.is_disabled()
    row.locator('input[data-conflict-bag-checked]').check()
    assert 'I checked the bag and the part is RMCF0805FT33R1' in row.inner_text()
    assert submit.is_enabled()

    result.locator('button[data-enter-manually]').click()
    assert receive_page.manual_sku_input.input_value() == 'RMCF0805FT33R0CT-ND'
    assert 'quantity 100 is kept' in receive_page.page.locator('body').inner_text()


@pytest.mark.usefixtures('no_digikey_credentials')
def test_missing_credentials_point_to_the_plugin_settings(receive_page):
    scan(receive_page, RMCF_33R0_SCAN, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY)
    result = receive_page.wait_for_outcome(1, 'credentials_not_set')
    assert 'Admin Center > Plugins > BinGoblin' in result.inner_text()
    assert receive_page.summary_badge(1) == 'No credentials'


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_garbled_scan_is_never_looked_up(receive_page):
    scan(receive_page, GARBLED_SCAN, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY)
    receive_page.wait_for_scan_exchanges_to_settle(1)
    assert receive_page.scan_exchanges[0].label['scan_is_garbled'] is True
    assert receive_page.summary_badge(1) == 'Garbled'
    assert receive_page.identify_exchanges == []


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_fast_scans_are_each_looked_up_in_order_on_their_own_card(receive_page, clean_catalog):
    manufacturer = clean_catalog.create_company(DIGIKEY_MANUFACTURER_NAME)
    part = clean_catalog.create_part('E2E 33R 0805 resistor', ipn='E2E-R-33R')
    clean_catalog.create_manufacturer_part(part['pk'], manufacturer['pk'], 'RMCF0805FT33R0')
    barcodes = [RMCF_33R0_SCAN, SKU_ANSWERED_WITH_SERVER_ERROR, GARBLED_SCAN, RMCF_51R0_SCAN]
    for barcode in barcodes:
        scan(receive_page, barcode)
        receive_page.page.wait_for_timeout(150)
    receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    receive_page.wait_for_outcome(2, 'digikey_server_error')
    receive_page.wait_for_outcome(4, 'new_part')
    assert receive_page.summary_badge(3) == 'Garbled'
    assert [exchange.request_body['barcode'] for exchange in receive_page.identify_exchanges] == [
        RMCF_33R0_SCAN,
        SKU_ANSWERED_WITH_SERVER_ERROR,
        RMCF_51R0_SCAN,
    ]
    assert [exchange.outcome for exchange in receive_page.identify_exchanges] == [
        'add_stock_to_existing_part',
        'digikey_server_error',
        'new_part',
    ]


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_transient_digikey_error_offers_a_retry_that_looks_the_scan_up_again(receive_page):
    type_supplier_sku_by_hand_and_press_enter(receive_page, SKU_ANSWERED_WITH_SERVER_ERROR)
    result = receive_page.wait_for_outcome(1, 'digikey_server_error')
    assert result.locator('[data-digikey-error]').is_visible()
    result.get_by_role('button', name='Retry').click()
    exchanges = receive_page.wait_for_identify_exchanges(2)
    assert [exchange.request_body for exchange in exchanges] == [
        {'supplier': 'DigiKey', 'supplier_sku': SKU_ANSWERED_WITH_SERVER_ERROR}
    ] * 2
    receive_page.wait_for_outcome(1, 'digikey_server_error')


@pytest.mark.usefixtures('fake_digikey_credentials')
def test_scan_arriving_while_the_mpn_box_has_focus_goes_to_the_scan_input_not_the_box(receive_page, clean_catalog):
    clean_catalog.create_company(DIGIKEY_MANUFACTURER_NAME)
    type_supplier_sku_by_hand_and_press_enter(receive_page, SKU_UNKNOWN_TO_DIGIKEY)
    receive_page.wait_for_outcome(1, 'digikey_not_found')
    type_answer_by_hand(receive_page, 'typed_manufacturer_part_number', 'BAT', press_enter=False)

    scan(receive_page, RMCF_51R0_SCAN)
    receive_page.wait_for_outcome(2, 'new_part')
    assert receive_page.scan_exchanges[-1].sent_barcode == RMCF_51R0_SCAN
    assert receive_page.answer_input('typed_manufacturer_part_number').input_value() == 'BAT'
    assert [exchange.request_body.get('barcode') for exchange in receive_page.identify_exchanges] == [
        None,
        RMCF_51R0_SCAN,
    ]
