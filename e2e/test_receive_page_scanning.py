"""Keyboard-wedge scans typed into the real Scan & Receive page of a running InvenTree 1.7.4, checked at the
decode request the page posts and the label the server returns."""

import dataclasses

import pytest
from keystroke_scripts import (
    SeparatorMode,
    keystrokes_typed_by_hand,
    keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick,
    keystrokes_typing_barcode,
    text_typed_by_plain_key_scanner_replacing_gs_with_backtick,
)

from inventree_scan_import.scanner import keyboard_wedge_normalization
from inventree_scan_import.tests import barcode_payloads

GS, RS, EOT = '\x1d', '\x1e', '\x04'
SEPARATOR_INTACT_RMCF_51R0 = barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS
SCANNER_INTER_KEY_DELAY_MS = 1.0
HUMAN_INTER_KEY_DELAY_MS = 120.0
BACKEND_RESTORES_BACKTICK_SEPARATORS = hasattr(keyboard_wedge_normalization, 'restore_backtick_separators')
NETUM_C750_BACKTICK_CAPTURE_RMCF_33R0 = (
    '[)>06`PRMCF0805FT33R0CT-ND`1PRMCF0805FT33R0`30PRMCF0805FT33R0CT-ND`K`1K10000001`10K200000002`9D2250'
    '`1TE2243101460`11K1`4LTW`Q100`11ZPICK`12Z1000006`13Z999999`20Z' + '0' * 71
)
BARCODE_PAYLOAD_NAMES = sorted(
    name
    for name, value in vars(barcode_payloads).items()
    if name.isupper() and isinstance(value, str) and value not in (GS, RS, EOT)
)


def visible(text: str | None) -> str:
    """Control characters spelled out, so a failing comparison shows where separators went missing."""
    return (text or '').replace(GS, '<GS>').replace(RS, '<RS>').replace(EOT, '<EOT>').replace('\r', '<CR>').replace('\n', '<LF>')


def assert_rmcf_51r0_label_decoded_with_separators_intact(label: dict) -> None:
    assert label is not None
    assert {
        'supplier_sku': label['supplier_sku'],
        'manufacturer_part_number': label['manufacturer_part_number'],
        'quantity': label['quantity'],
        'date_code': label['date_code'],
        'lot_code': label['lot_code'],
        'country_of_origin': label['country_of_origin'],
        'barcode_format': label['barcode_format'],
        'warnings': label['warnings'],
    } == {
        'supplier_sku': '738-RMCF0805FT51R0CT-ND',
        'manufacturer_part_number': 'RMCF0805FT51R0',
        'quantity': 100,
        'date_code': '2222',
        'lot_code': 'R182005010R',
        'country_of_origin': 'CN',
        'barcode_format': 'iso15434',
        'warnings': [],
    }


@pytest.mark.parametrize('delay_scale', [1.0, 0.0], ids=['recorded-timing', 'back-to-back'])
def test_recorded_windows_scan_decodes_the_label_with_separators_intact(receive_page, windows_alt_code_recording, delay_scale):
    exchange = receive_page.scan_and_wait_for_response(windows_alt_code_recording.keystrokes, delay_scale)
    assert exchange.status == 200, exchange.response_body
    assert_rmcf_51r0_label_decoded_with_separators_intact(exchange.label)


@pytest.mark.parametrize('delay_scale', [1.0, 0.0], ids=['recorded-timing', 'back-to-back'])
def test_recorded_windows_scan_reaches_the_server_character_for_character(receive_page, windows_alt_code_recording, delay_scale):
    exchange = receive_page.scan_and_wait_for_response(windows_alt_code_recording.keystrokes, delay_scale)
    assert visible(exchange.sent_barcode) == visible(windows_alt_code_recording.barcode)
    assert visible((exchange.label or exchange.response_body).get('raw_barcode')) == visible(windows_alt_code_recording.barcode)


def test_recorded_windows_scan_fires_the_recorded_separator_events_on_the_real_page(receive_page, windows_alt_code_recording):
    receive_page.scan_and_wait_for_response(windows_alt_code_recording.keystrokes)
    lines = receive_page.browser_event_lines()
    assert lines.count('keypress key=<U+001D> charCode=29') == windows_alt_code_recording.barcode.count(GS)
    assert lines.count('keypress key=<U+001E> charCode=30') == windows_alt_code_recording.barcode.count(RS)
    assert not any('<U+00' in line for line in lines if line.startswith(('beforeinput', 'input')))


@pytest.mark.parametrize('payload_name', BARCODE_PAYLOAD_NAMES)
def test_every_barcode_payload_typed_by_an_alt_code_scanner_reaches_the_server_unchanged(receive_page, payload_name):
    payload = getattr(barcode_payloads, payload_name)
    exchange = receive_page.scan_and_wait_for_response(
        keystrokes_typing_barcode(payload, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, SCANNER_INTER_KEY_DELAY_MS)
    )
    assert visible(exchange.sent_barcode) == visible(payload)


@pytest.mark.parametrize('separator_mode', list(SeparatorMode), ids=[mode.value for mode in SeparatorMode])
@pytest.mark.parametrize('inter_key_delay_ms', [0.0, 1.0, 2.0])
def test_separator_intact_scan_decodes_in_every_scanner_separator_mode(receive_page, separator_mode, inter_key_delay_ms):
    exchange = receive_page.scan_and_wait_for_response(
        keystrokes_typing_barcode(SEPARATOR_INTACT_RMCF_51R0, separator_mode, inter_key_delay_ms)
    )
    assert visible(exchange.sent_barcode) == visible(SEPARATOR_INTACT_RMCF_51R0)
    assert_rmcf_51r0_label_decoded_with_separators_intact(exchange.label)


@pytest.mark.parametrize('gap_between_scans_ms', [400.0, 150.0])
def test_consecutive_scans_each_produce_exactly_one_result(receive_page, gap_between_scans_ms):
    barcodes = [
        SEPARATOR_INTACT_RMCF_51R0,
        barcode_payloads.INVENTREE_DIGIKEY_LM358,
        barcode_payloads.SITE_DIGIKEY_RMCF_27R0,
        '595-TCAN332DR',
    ]
    keystrokes = []
    for barcode in barcodes:
        scan = keystrokes_typing_barcode(barcode, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS)
        keystrokes += [dataclasses.replace(scan[0], delay_ms=gap_between_scans_ms if keystrokes else 0.0), *scan[1:]]
    receive_page.type_keystrokes(keystrokes)
    exchanges = receive_page.wait_for_scan_exchanges_to_settle(len(barcodes))
    assert [visible(exchange.sent_barcode) for exchange in exchanges] == [visible(barcode) for barcode in barcodes]


def test_carriage_return_inside_a_scan_burst_does_not_split_the_scan(receive_page):
    first_half, second_half = SEPARATOR_INTACT_RMCF_51R0.split(GS + 'K' + GS)
    barcode_with_stray_carriage_return = first_half + GS + 'K' + GS + '\r' + second_half
    receive_page.type_keystrokes(keystrokes_typing_barcode(barcode_with_stray_carriage_return, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS))
    exchanges = receive_page.wait_for_scan_exchanges_to_settle(1)
    assert len(exchanges) == 1, [visible(exchange.sent_barcode) for exchange in exchanges]
    assert visible(exchanges[0].sent_barcode).replace('<CR>', '').replace('<LF>', '') == visible(SEPARATOR_INTACT_RMCF_51R0)


@pytest.mark.parametrize('trailing_terminator', ['\r', '\n', '\r\n'], ids=['CR', 'LF', 'CRLF'])
def test_extra_trailing_terminator_creates_no_empty_or_extra_scan(receive_page, trailing_terminator):
    receive_page.type_keystrokes(
        keystrokes_typing_barcode(SEPARATOR_INTACT_RMCF_51R0 + trailing_terminator, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS)
    )
    exchanges = receive_page.wait_for_scan_exchanges_to_settle(1)
    assert [visible(exchange.sent_barcode) for exchange in exchanges] == [visible(SEPARATOR_INTACT_RMCF_51R0)]
    assert_rmcf_51r0_label_decoded_with_separators_intact(exchanges[0].label)


def test_supplier_sku_typed_slowly_into_the_scan_field_is_looked_up(receive_page):
    exchange = receive_page.scan_and_wait_for_response(keystrokes_typed_by_hand('738-RMCF0805FT51R0CT-ND', HUMAN_INTER_KEY_DELAY_MS), timeout_ms=30_000)
    assert exchange.sent_barcode == '738-RMCF0805FT51R0CT-ND'
    assert exchange.status == 200, exchange.response_body
    assert exchange.label['supplier_sku'] == '738-RMCF0805FT51R0CT-ND'


def test_supplier_sku_typed_slowly_into_the_manual_entry_field_is_looked_up(receive_page):
    receive_page.manual_sku_input.click()
    exchange = receive_page.scan_and_wait_for_response(keystrokes_typed_by_hand('738-RMCF0805FT51R0CT-ND', HUMAN_INTER_KEY_DELAY_MS), timeout_ms=30_000)
    assert exchange.request_body == {'supplier': 'DigiKey', 'supplier_sku': '738-RMCF0805FT51R0CT-ND'}
    assert exchange.status == 200, exchange.response_body
    assert exchange.label['supplier_sku'] == '738-RMCF0805FT51R0CT-ND'


def test_backtick_separated_capture_reaches_the_server_unchanged_and_is_shown_literally(receive_page):
    exchange = receive_page.scan_and_wait_for_response(
        keystrokes_typing_barcode(NETUM_C750_BACKTICK_CAPTURE_RMCF_33R0, inter_key_delay_ms=4.0)
    )
    assert exchange.sent_barcode == NETUM_C750_BACKTICK_CAPTURE_RMCF_33R0
    assert exchange.status == 200, exchange.response_body
    receive_page.page.get_by_text('[)>06`PRMCF0805FT33R0CT-ND`1PRMCF0805FT33R0', exact=False).first.wait_for(timeout=5_000)
    if not BACKEND_RESTORES_BACKTICK_SEPARATORS:
        return
    label = exchange.label
    assert {
        'supplier_sku': label['supplier_sku'],
        'manufacturer_part_number': label['manufacturer_part_number'],
        'quantity': label['quantity'],
        'date_code': label['date_code'],
        'lot_code': label['lot_code'],
        'country_of_origin': label['country_of_origin'],
        'barcode_format': label['barcode_format'],
        'scan_is_garbled': label['scan_is_garbled'],
        'warnings': label['warnings'],
    } == {
        'supplier_sku': 'RMCF0805FT33R0CT-ND',
        'manufacturer_part_number': 'RMCF0805FT33R0',
        'quantity': 100,
        'date_code': '2250',
        'lot_code': 'E2243101460',
        'country_of_origin': 'TW',
        'barcode_format': 'iso15434',
        'scan_is_garbled': False,
        'warnings': [],
    }


def test_plain_key_scanner_with_backtick_rule_posts_backticks_and_no_control_characters(receive_page):
    exchange = receive_page.scan_and_wait_for_response(
        keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick(SEPARATOR_INTACT_RMCF_51R0)
    )
    assert exchange.sent_barcode == text_typed_by_plain_key_scanner_replacing_gs_with_backtick(SEPARATOR_INTACT_RMCF_51R0)
    assert exchange.sent_barcode.startswith('[)>06`P738-RMCF0805FT51R0CT-ND`1P')
    if BACKEND_RESTORES_BACKTICK_SEPARATORS:
        assert_rmcf_51r0_label_decoded_with_separators_intact(exchange.label)


def test_garbled_scan_is_shown_as_rescan_with_fields_only_as_unreliable(receive_page):
    exchange = receive_page.scan_and_wait_for_response(
        keystrokes_typing_barcode(barcode_payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS)
    )
    assert exchange.label['scan_is_garbled'] is True
    page = receive_page.page
    page.get_by_text('Garbled scan — rescan this label').wait_for(timeout=5_000)
    assert page.get_by_text(exchange.label['warnings'][0], exact=True).first.is_visible()
    disclosure = page.locator('[data-scan-is-garbled] details')
    assert disclosure.get_attribute('open') is None
    assert not page.get_by_text('Supplier SKU', exact=True).first.is_visible()
    assert 'unreliable, not used' in disclosure.locator('summary').inner_text()
