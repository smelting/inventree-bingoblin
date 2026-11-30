"""Text on the Scan & Receive page can be selected by mouse and copied with Ctrl+C while the scan capture stays
ready: the focus-keeper must not collapse a selection, Ctrl+C must not become scan input, and a scan arriving while
text is selected must still be captured."""

import pytest
from keystroke_scripts import keystrokes_typing_barcode
from receive_page_driver import ReceivePageDriver

from bingoblin.tests import barcode_payloads

BACKTICK_CAPTURE_RMCF_33R0 = barcode_payloads.SITE_DIGIKEY_RMCF_33R0_BACKTICK_SEPARATORS
SECOND_SCAN_BARCODE = barcode_payloads.as_backtick_separated(barcode_payloads.SITE_DIGIKEY_SAMSUNG_CL21C101_FIELDS)
SCANNER_INTER_KEY_DELAY_MS = 1.0
SELECTION_MUST_SURVIVE_MILLISECONDS = 1_000
LAYOUT_SETTLE_MILLISECONDS = 300
WINDOW_SELECTION_TEXT = 'window.getSelection().toString()'


@pytest.fixture
def receive_page_with_clipboard(browser, inventree_server_url, logged_in_storage_state, no_digikey_credentials):
    context = browser.new_context(
        storage_state=logged_in_storage_state,
        viewport={'width': 1400, 'height': 1000},
        permissions=['clipboard-read', 'clipboard-write'],
    )
    driver = ReceivePageDriver.open(context.new_page(), inventree_server_url)
    yield driver
    context.close()


def drag_select_across(page, locator) -> None:
    """Presses the mouse at the start of the element's text, drags to the end of it and releases, like a person.

    The text is first scrolled to the middle of the viewport, since a drag near its edge makes Chrome auto-scroll and
    extend the selection, and the bounds are those of the text itself, not of its block, which may be far wider.
    """
    locator.evaluate('element => element.scrollIntoView({ block: "center" })')
    page.wait_for_timeout(LAYOUT_SETTLE_MILLISECONDS)
    text_bounds = locator.evaluate(
        """element => {
            const range = document.createRange();
            range.selectNodeContents(element);
            const bounds = range.getBoundingClientRect();
            return { left: bounds.left, right: bounds.right, top: bounds.top, height: bounds.height };
        }"""
    )
    vertical_middle = text_bounds['top'] + text_bounds['height'] / 2
    page.mouse.move(text_bounds['left'] + 0.5, vertical_middle)
    page.mouse.down()
    page.mouse.move((text_bounds['left'] + text_bounds['right']) / 2, vertical_middle, steps=5)
    page.mouse.move(text_bounds['right'] - 0.5, vertical_middle, steps=5)
    page.mouse.up()


def scan_first_label(driver: ReceivePageDriver):
    """Scans the RMCF 33R0 label and returns its lot-code text once the card's lookup settled, so nothing moves."""
    exchange = driver.scan_and_wait_for_response(
        keystrokes_typing_barcode(BACKTICK_CAPTURE_RMCF_33R0, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS)
    )
    assert exchange.status == 200, exchange.response_body
    driver.page.locator(
        '[data-scan-attempt="1"][data-lookup-busy="false"]:not([data-lookup-outcome=""])'
    ).wait_for(timeout=15_000)
    return driver.scan_card(1).get_by_text(exchange.label['lot_code'], exact=True).first


def test_card_text_selected_by_mouse_drag_survives_and_a_following_scan_is_still_captured(receive_page_with_clipboard):
    driver = receive_page_with_clipboard
    page = driver.page
    lot_code_text = scan_first_label(driver)
    drag_select_across(page, lot_code_text)
    assert page.evaluate(WINDOW_SELECTION_TEXT).strip() == 'E2243101460'

    page.wait_for_timeout(SELECTION_MUST_SURVIVE_MILLISECONDS)
    assert page.evaluate(WINDOW_SELECTION_TEXT).strip() == 'E2243101460'
    assert page.evaluate('document.activeElement === document.body || !document.activeElement.matches("input")')

    exchange = driver.scan_and_wait_for_response(
        keystrokes_typing_barcode(SECOND_SCAN_BARCODE, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS)
    )
    assert exchange.sent_barcode == SECOND_SCAN_BARCODE
    assert exchange.label['date_code'] == '240613'
    assert exchange.label['scan_is_garbled'] is False


def test_ctrl_c_copies_the_selection_and_is_not_scan_input(receive_page_with_clipboard):
    driver = receive_page_with_clipboard
    page = driver.page
    drag_select_across(page, scan_first_label(driver))
    page.keyboard.press('Control+c')
    assert page.evaluate('navigator.clipboard.readText()').strip() == 'E2243101460'
    assert driver.scan_input.input_value() == ''
    assert page.evaluate(WINDOW_SELECTION_TEXT).strip() == 'E2243101460'
    assert len(driver.wait_for_scan_exchanges_to_settle(1)) == 1


def test_summary_line_text_can_be_selected_without_folding_the_card(receive_page_with_clipboard):
    driver = receive_page_with_clipboard
    page = driver.page
    scan_first_label(driver)
    card = driver.scan_card(1)
    expanded_before = card.get_attribute('data-scan-expanded')
    drag_select_across(page, card.locator('[data-scan-summary-line] [data-scan-summary-text]'))
    assert 'RMCF0805FT33R0CT-ND' in page.evaluate(WINDOW_SELECTION_TEXT)
    page.wait_for_timeout(SELECTION_MUST_SURVIVE_MILLISECONDS)
    assert 'RMCF0805FT33R0CT-ND' in page.evaluate(WINDOW_SELECTION_TEXT)
    assert card.get_attribute('data-scan-expanded') == expanded_before


def test_typing_into_the_manual_entry_field_still_works_after_a_selection(receive_page_with_clipboard):
    driver = receive_page_with_clipboard
    page = driver.page
    drag_select_across(page, scan_first_label(driver))
    driver.manual_sku_input.click()
    driver.manual_sku_input.press_sequentially('738-RMCF0805FT51R0CT-ND', delay=60)
    assert driver.manual_sku_input.input_value() == '738-RMCF0805FT51R0CT-ND'
    assert driver.scan_input.input_value() == ''
