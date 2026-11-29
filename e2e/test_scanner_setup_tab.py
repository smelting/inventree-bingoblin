"""The Scanner setup tab: its Code 128 codes must scan to their exact contents, scanner replies and test scans are
judged on the page, and nothing typed there reaches the Receive scan queue."""

import dataclasses
import io
import os
from pathlib import Path

import pytest
import zxingcpp
from keystroke_scripts import (
    SeparatorMode,
    keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick,
    keystrokes_typing_barcode,
)
from PIL import Image
from receive_page_driver import ReceivePageDriver, is_scan_request

from inventree_scan_import.scanner import keyboard_wedge_normalization
from inventree_scan_import.tests import barcode_payloads

GS = '\x1d'
BACKEND_RESTORES_BACKTICK_SEPARATORS = hasattr(keyboard_wedge_normalization, 'restore_backtick_separators')
NETUM_C750_CODE_CONTENTS = [
    '%KB#SP1', '$KEY#M3', '$DATA#7000#', '$DATA#7001\\x1D01`#', '$LAN#EN', '$KB#OS0', '%LKLED#0',
    '%KB#SP?', '$DATA#700A#', '$LAN#', '$KB#OS', '$KEY#M0', '$DATA#7000#',
]
SCANNER_INTER_KEY_DELAY_MS = 1.0
SETUP_TAB_SCREENSHOT_PATH = os.environ.get('SCANNER_SETUP_TAB_SCREENSHOT_PATH')


@pytest.fixture(params=[1.0, 1.25, 2.0], ids=lambda scale: f'device-scale-{scale}')
def scanner_setup_page_at_device_scale(request, browser, inventree_server_url, logged_in_storage_state) -> ReceivePageDriver:
    context = browser.new_context(
        storage_state=logged_in_storage_state, viewport={'width': 1400, 'height': 1000}, device_scale_factor=request.param
    )
    driver = ReceivePageDriver.open(context.new_page(), inventree_server_url)
    driver.open_scanner_setup_tab()
    yield driver
    context.close()


@pytest.fixture
def scanner_setup_page(receive_page) -> ReceivePageDriver:
    receive_page.open_scanner_setup_tab()
    return receive_page


def decoded_code_128_texts(png_bytes: bytes) -> list[str]:
    image = Image.open(io.BytesIO(png_bytes))
    return [result.text for result in zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.Code128)]


def test_every_rendered_barcode_scans_to_its_exact_content(scanner_setup_page_at_device_scale):
    page = scanner_setup_page_at_device_scale.page
    page.get_by_role('button', name='Undo: back to factory behaviour').click()
    page.wait_for_function(
        '[...document.querySelectorAll("svg[data-code128-content]")].filter(svg => svg.checkVisibility()).length === '
        f'{len(NETUM_C750_CODE_CONTENTS)}'
    )
    page.wait_for_timeout(500)
    barcodes = scanner_setup_page_at_device_scale.rendered_barcodes
    assert barcodes.evaluate_all('svgs => svgs.map(svg => svg.dataset.code128Content)') == NETUM_C750_CODE_CONTENTS
    for index, expected_content in enumerate(NETUM_C750_CODE_CONTENTS):
        barcode = barcodes.nth(index)
        barcode.scroll_into_view_if_needed()
        assert decoded_code_128_texts(barcode.screenshot()) == [expected_content]
        assert page.get_by_text(expected_content, exact=True).first.is_visible()
    if SETUP_TAB_SCREENSHOT_PATH and page.evaluate('window.devicePixelRatio') == 1:
        page.evaluate('window.scrollTo(0, 0)')
        Path(SETUP_TAB_SCREENSHOT_PATH).parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=SETUP_TAB_SCREENSHOT_PATH, full_page=True)


def test_barcode_modules_are_whole_device_pixels(scanner_setup_page_at_device_scale):
    module_widths_in_device_pixels = scanner_setup_page_at_device_scale.rendered_barcodes.evaluate_all(
        'svgs => svgs.map(svg => svg.getBoundingClientRect().width / svg.viewBox.baseVal.width * window.devicePixelRatio)'
    )
    assert module_widths_in_device_pixels
    for width in module_widths_in_device_pixels:
        assert width >= 2 and abs(width - round(width)) < 1e-3, module_widths_in_device_pixels


def test_scanner_replies_are_judged_and_never_reach_the_receive_queue(scanner_setup_page):
    assert scanner_setup_page.scanner_reply_input.evaluate('input => input === document.activeElement')
    replies = [
        ('KB SP=15', SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, 'pass'),
        ('-`', SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, 'pass'),
        ('nul', SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, 'fail'),
        (GS + '-`', SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, 'fail'),
        ('EN', SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, 'unknown'),
    ]
    for reply, separator_mode, _ in replies:
        scanner_setup_page.type_keystrokes(keystrokes_typing_barcode(reply, separator_mode, SCANNER_INTER_KEY_DELAY_MS))
        scanner_setup_page.page.wait_for_timeout(300)
    assert scanner_setup_page.judged_scanner_reply_outcomes() == [outcome for _, _, outcome in reversed(replies)]
    assert 'scan step 2' in scanner_setup_page.visible_text()
    assert scanner_setup_page.wait_for_scan_exchanges_to_settle(0) == []
    scanner_setup_page.open_tab('Receive')
    assert 'Earlier scans' not in scanner_setup_page.visible_text()
    assert 'Decoding' not in scanner_setup_page.visible_text()


def test_scanning_on_the_receive_tab_after_the_setup_tab_still_posts_one_scan(scanner_setup_page):
    scanner_setup_page.open_tab('Receive')
    exchange = scanner_setup_page.scan_and_wait_for_response(
        keystrokes_typing_barcode(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS)
    )
    assert exchange.sent_barcode == barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS
    assert len(scanner_setup_page.wait_for_scan_exchanges_to_settle(1)) == 1


def keystrokes_with_pause_in_the_middle(keystrokes, pause_ms: float):
    middle = len(keystrokes) // 2
    return [*keystrokes[:middle], dataclasses.replace(keystrokes[middle], delay_ms=pause_ms), *keystrokes[middle + 1:]]


TEST_SCAN_CASES = {
    'backtick-separators': (
        keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS),
        'usable',
    ),
    'alt-code-separators': (
        keystrokes_typing_barcode(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, SCANNER_INTER_KEY_DELAY_MS),
        'separators-typed-as-control-characters',
    ),
    'separators-dropped': (
        keystrokes_typing_barcode(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_AS_CHROME_TYPED, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS),
        'separator-replacement-missing',
    ),
    'chunked-at-slowest-speed': (
        keystrokes_with_pause_in_the_middle(
            keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS), 800.0
        ),
        'arrived-in-chunks',
    ),
}


@pytest.mark.parametrize('case_name', list(TEST_SCAN_CASES))
def test_test_scan_verdict(scanner_setup_page, case_name):
    if case_name == 'backtick-separators' and not BACKEND_RESTORES_BACKTICK_SEPARATORS:
        pytest.skip('the backend does not decode backtick separators yet')
    keystrokes, expected_verdict = TEST_SCAN_CASES[case_name]
    scanner_setup_page.test_scan_input.click()
    page = scanner_setup_page.page
    with page.expect_response(lambda response: is_scan_request(response.request), timeout=15_000):
        scanner_setup_page.type_keystrokes(keystrokes)
    assert scanner_setup_page.wait_for_test_scan_verdict() == expected_verdict
    scanner_setup_page.open_tab('Receive')
    assert 'Earlier scans' not in scanner_setup_page.visible_text()
    assert 'Decoding' not in scanner_setup_page.visible_text()
