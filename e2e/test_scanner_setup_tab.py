"""The Scanner setup wizard: one Code 128 code on screen at a time, scanning to its exact contents; scanner replies
judged as they arrive; and nothing typed there ever reaches the Receive scan queue."""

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

from inventree_scan_import.tests import barcode_payloads

GS = '\x1d'
NETUM_C750_STEPS = [
    ('factory-speed', '%KB#SP1', '%KB#SP'),
    ('clear-replacement-rules', '$DATA#7000#', '$DATA#700A#'),
    ('replace-gs-with-backtick', '$DATA#7001\\x1D01`#', '$DATA#700A#'),
    ('control-characters-as-plain-keys', '$KEY#M3', '$DATA#700A#'),
]
NETUM_C750_UNDO_CODES = ['$KEY#M0', '$DATA#7000#']
NETUM_C750_FACTORY_SPEED_INTER_KEY_DELAY_MS = 4.0
SCANNER_INTER_KEY_DELAY_MS = 1.0
NOTHING_ARRIVED_HINT_AFTER_MS = 6000
SCREENSHOT_DIRECTORY = os.environ.get('SCANNER_SETUP_WIZARD_SCREENSHOT_DIRECTORY')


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


def assert_the_only_barcode_scans_to(driver: ReceivePageDriver, expected_content: str) -> None:
    driver.page.wait_for_function(
        'expected => { const svgs = document.querySelectorAll("svg[data-code128-content]");'
        ' return svgs.length === 1 && svgs[0].dataset.code128Content === expected && svgs[0].checkVisibility(); }',
        arg=expected_content,
    )
    barcode = driver.barcodes_in_dom.first
    barcode.scroll_into_view_if_needed()
    assert decoded_code_128_texts(barcode.screenshot()) == [expected_content]
    assert driver.page.get_by_text(expected_content, exact=True).first.is_visible()


def assert_no_barcode(driver: ReceivePageDriver) -> None:
    assert driver.barcodes_in_dom.count() == 0


def save_screenshot(driver: ReceivePageDriver, file_name: str) -> None:
    if not SCREENSHOT_DIRECTORY:
        return
    Path(SCREENSHOT_DIRECTORY).mkdir(parents=True, exist_ok=True)
    driver.page.evaluate('window.scrollTo(0, 0)')
    driver.page.screenshot(path=str(Path(SCREENSHOT_DIRECTORY) / file_name), full_page=True)


def type_scanner_reply(driver: ReceivePageDriver, reply: str) -> None:
    """A control character in the reply is typed as a Windows Alt code, as the C750 does before plain-key mode."""
    driver.type_keystrokes(
        keystrokes_typing_barcode(reply, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, NETUM_C750_FACTORY_SPEED_INTER_KEY_DELAY_MS)
    )


def keystrokes_of_backtick_separated_digikey_label():
    return keystrokes_typed_by_plain_key_scanner_replacing_gs_with_backtick(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS)


def type_backtick_separated_digikey_label_as_test_scan(driver: ReceivePageDriver) -> None:
    with driver.page.expect_response(lambda response: is_scan_request(response.request), timeout=15_000):
        driver.type_keystrokes(keystrokes_of_backtick_separated_digikey_label())


def click_button(driver: ReceivePageDriver, name: str) -> None:
    driver.page.get_by_role('button', name=name, exact=True).click()


def click_stepper_step(driver: ReceivePageDriver, label: str) -> None:
    driver.page.locator('.mantine-Stepper-step').filter(has_text=label).first.click()


def set_phase_then_check_phase(driver: ReceivePageDriver, step_id: str, set_code: str, check_code: str) -> None:
    driver.wait_for_wizard_phase('set', step_id)
    assert_the_only_barcode_scans_to(driver, set_code)
    click_button(driver, 'I scanned it (it beeped)')
    driver.wait_for_wizard_phase('check', step_id)
    assert_the_only_barcode_scans_to(driver, check_code)
    assert driver.wizard_capture_input.evaluate('input => input === document.activeElement')


def assert_nothing_reached_the_receive_queue(driver: ReceivePageDriver, test_scan_decodes: int) -> None:
    """The only POSTs are the test scans' own decodes, and the Receive tab lists no scan."""
    assert len(driver.wait_for_scan_exchanges_to_settle(test_scan_decodes)) == test_scan_decodes
    driver.open_tab('Receive')
    assert 'Earlier scans' not in driver.visible_text()
    assert 'Decoding' not in driver.visible_text()


def test_start_screen_offers_check_and_configure_and_shows_no_barcode(scanner_setup_page):
    scanner_setup_page.wait_for_wizard_phase('start')
    assert_no_barcode(scanner_setup_page)
    assert scanner_setup_page.page.get_by_role('button', name='Check my scanner').is_visible()
    assert scanner_setup_page.page.get_by_role('button', name='Configure step by step').is_visible()
    assert '%KB#SP?' not in scanner_setup_page.page.content()
    save_screenshot(scanner_setup_page, 'wizard_start.png')


def test_every_code_scans_to_its_exact_content_one_at_a_time(scanner_setup_page_at_device_scale):
    driver = scanner_setup_page_at_device_scale
    click_button(driver, 'Configure step by step')
    for step_number, (step_id, set_code, check_code) in enumerate(NETUM_C750_STEPS, start=1):
        click_stepper_step(driver, f'Step {step_number}')
        set_phase_then_check_phase(driver, step_id, set_code, check_code)
    driver.page.get_by_role('button', name='Undo: back to factory behaviour').click()
    assert_the_only_barcode_scans_to(driver, NETUM_C750_STEPS[-1][2])
    click_button(driver, 'Show the first undo code')
    for undo_code in NETUM_C750_UNDO_CODES:
        assert_the_only_barcode_scans_to(driver, undo_code)
        click_button(driver, 'Done' if undo_code == NETUM_C750_UNDO_CODES[-1] else 'Next')
    assert_the_only_barcode_scans_to(driver, NETUM_C750_STEPS[-1][2])
    driver.page.get_by_role('button', name='Undo: back to factory behaviour').click()
    assert_the_only_barcode_scans_to(driver, NETUM_C750_STEPS[-1][2])


def test_barcode_modules_are_whole_device_pixels(scanner_setup_page_at_device_scale):
    click_button(scanner_setup_page_at_device_scale, 'Configure step by step')
    scanner_setup_page_at_device_scale.wait_for_wizard_phase('set', 'factory-speed')
    module_widths_in_device_pixels = scanner_setup_page_at_device_scale.rendered_barcodes.evaluate_all(
        'svgs => svgs.map(svg => svg.getBoundingClientRect().width / svg.viewBox.baseVal.width * window.devicePixelRatio)'
    )
    assert len(module_widths_in_device_pixels) == 1
    for width in module_widths_in_device_pixels:
        assert width >= 2 and abs(width - round(width)) < 1e-3, module_widths_in_device_pixels


def test_full_wizard_with_the_verified_replies(scanner_setup_page):
    driver = scanner_setup_page
    click_button(driver, 'Configure step by step')
    verified_replies = ['KB SP=1', 'nul', GS + '-`', '-`']
    for passed_steps, ((step_id, set_code, check_code), reply) in enumerate(zip(NETUM_C750_STEPS, verified_replies)):
        assert driver.page.locator('[data-step-passed="true"]').count() == passed_steps
        set_phase_then_check_phase(driver, step_id, set_code, check_code)
        if step_id == 'factory-speed':
            save_screenshot(driver, 'wizard_step1_check.png')
        type_scanner_reply(driver, reply)
        assert driver.wait_for_scanner_reply_verdict() == 'pass'
    driver.wait_for_wizard_phase('test-scan')
    assert_no_barcode(driver)
    assert driver.page.locator('[data-step-passed="true"]').count() == len(NETUM_C750_STEPS)
    assert driver.scan_exchanges == []
    type_backtick_separated_digikey_label_as_test_scan(driver)
    driver.wait_for_wizard_phase('configured')
    assert driver.wait_for_test_scan_verdict() == 'usable'
    assert 'Scanner is configured' in driver.visible_text()
    assert f'Backticks: {barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS.count(GS)}' in driver.visible_text()
    assert_no_barcode(driver)
    assert_nothing_reached_the_receive_queue(driver, test_scan_decodes=1)


def test_failed_checks_explain_and_lead_back_to_the_set_code(scanner_setup_page):
    driver = scanner_setup_page
    click_button(driver, 'Configure step by step')
    set_phase_then_check_phase(driver, *NETUM_C750_STEPS[0])
    type_scanner_reply(driver, 'KB SP=15')
    assert driver.wait_for_scanner_reply_verdict() == 'fail'
    assert 'slowest speed (15)' in driver.visible_text()
    assert 'USB cable' in driver.visible_text()
    click_button(driver, 'Back to the set code')
    set_phase_then_check_phase(driver, *NETUM_C750_STEPS[0])
    type_scanner_reply(driver, 'KB SP=1')
    assert driver.wait_for_scanner_reply_verdict() == 'pass'
    driver.wait_for_wizard_phase('set', NETUM_C750_STEPS[1][0])

    click_stepper_step(driver, 'Step 4')
    set_phase_then_check_phase(driver, *NETUM_C750_STEPS[3])
    type_scanner_reply(driver, GS + '-`')
    assert driver.wait_for_scanner_reply_verdict() == 'fail'
    assert 'plain-key code did not take' in driver.visible_text()
    assert 'Alt code' in driver.visible_text()
    longer_than_the_auto_advance_ms = 1500
    driver.page.wait_for_timeout(longer_than_the_auto_advance_ms)
    assert driver.wizard_phase() == ('check', NETUM_C750_STEPS[3][0])
    click_button(driver, 'Back to the set code')
    driver.wait_for_wizard_phase('set', NETUM_C750_STEPS[3][0])
    assert_the_only_barcode_scans_to(driver, NETUM_C750_STEPS[3][1])
    assert_nothing_reached_the_receive_queue(driver, test_scan_decodes=0)


def test_check_my_scanner_reads_speed_and_plain_key_mode_then_judges_a_test_scan(scanner_setup_page):
    driver = scanner_setup_page
    click_button(driver, 'Check my scanner')
    driver.wait_for_wizard_phase('check', 'factory-speed')
    assert_the_only_barcode_scans_to(driver, '%KB#SP')
    type_scanner_reply(driver, 'KB SP=1')
    assert driver.wait_for_scanner_reply_verdict() == 'pass'
    driver.wait_for_wizard_phase('check', 'control-characters-as-plain-keys')
    assert_the_only_barcode_scans_to(driver, '$DATA#700A#')
    type_scanner_reply(driver, '-`')
    assert driver.wait_for_scanner_reply_verdict() == 'pass'
    driver.wait_for_wizard_phase('test-scan')
    assert_no_barcode(driver)
    type_backtick_separated_digikey_label_as_test_scan(driver)
    driver.wait_for_wizard_phase('configured')
    assert 'Scanner is configured' in driver.visible_text()
    assert_nothing_reached_the_receive_queue(driver, test_scan_decodes=1)


def test_a_label_scanned_during_a_check_is_named_and_not_posted(scanner_setup_page):
    driver = scanner_setup_page
    click_button(driver, 'Check my scanner')
    driver.wait_for_wizard_phase('check', 'factory-speed')
    driver.type_keystrokes(keystrokes_of_backtick_separated_digikey_label())
    assert driver.wait_for_scanner_reply_verdict() == 'fail'
    assert '2D label arrived' in driver.visible_text()
    assert_nothing_reached_the_receive_queue(driver, test_scan_decodes=0)


def test_scanner_typing_reaches_the_wizard_even_after_focus_drifted(scanner_setup_page):
    driver = scanner_setup_page
    click_button(driver, 'Configure step by step')
    set_phase_then_check_phase(driver, *NETUM_C750_STEPS[0])
    driver.page.get_by_role('heading', name='NETUM C750').click()
    driver.page.evaluate('document.activeElement && document.activeElement.blur()')
    type_scanner_reply(driver, 'KB SP=1')
    assert driver.wait_for_scanner_reply_verdict() == 'pass'
    driver.wait_for_wizard_phase('set', NETUM_C750_STEPS[1][0])
    driver.page.get_by_role('heading', name='NETUM C750').click()
    type_scanner_reply(driver, 'nul')
    stray_arrival = driver.page.locator('[data-stray-arrival]')
    stray_arrival.wait_for()
    assert stray_arrival.inner_text().startswith('"nul" arrived')
    assert_nothing_reached_the_receive_queue(driver, test_scan_decodes=0)


def test_a_check_with_no_reply_hints_to_scan_the_code(scanner_setup_page):
    driver = scanner_setup_page
    click_button(driver, 'Check my scanner')
    driver.wait_for_wizard_phase('check', 'factory-speed')
    assert driver.page.locator('[data-nothing-arrived-hint]').count() == 0
    driver.page.locator('[data-nothing-arrived-hint]').wait_for(timeout=NOTHING_ARRIVED_HINT_AFTER_MS + 3000)
    assert 'Nothing arrived yet' in driver.visible_text()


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
    'backtick-separators': (keystrokes_of_backtick_separated_digikey_label(), 'usable'),
    'alt-code-separators': (
        keystrokes_typing_barcode(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS, SeparatorMode.WINDOWS_ALT_CODE_KEYPRESS_ONLY, SCANNER_INTER_KEY_DELAY_MS),
        'separators-typed-as-control-characters',
    ),
    'separators-dropped': (
        keystrokes_typing_barcode(barcode_payloads.SITE_DIGIKEY_RMCF_51R0_AS_CHROME_TYPED, inter_key_delay_ms=SCANNER_INTER_KEY_DELAY_MS),
        'separator-replacement-missing',
    ),
    'chunked-at-slowest-speed': (keystrokes_with_pause_in_the_middle(keystrokes_of_backtick_separated_digikey_label(), 800.0), 'arrived-in-chunks'),
}


@pytest.mark.parametrize('case_name', list(TEST_SCAN_CASES))
def test_test_scan_verdict(scanner_setup_page, case_name):
    keystrokes, expected_verdict = TEST_SCAN_CASES[case_name]
    driver = scanner_setup_page
    click_button(driver, 'Configure step by step')
    click_stepper_step(driver, 'Test scan')
    driver.wait_for_wizard_phase('test-scan')
    assert driver.wizard_capture_input.evaluate('input => input === document.activeElement')
    with driver.page.expect_response(lambda response: is_scan_request(response.request), timeout=15_000):
        driver.type_keystrokes(keystrokes)
    assert driver.wait_for_test_scan_verdict() == expected_verdict
    assert ('USB cable' in driver.visible_text()) == (expected_verdict != 'usable')
    assert_nothing_reached_the_receive_queue(driver, test_scan_decodes=1)
