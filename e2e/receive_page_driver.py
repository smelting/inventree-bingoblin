"""Drives the BinGoblin page inside the real InvenTree web UI and captures every decode and identify request it
makes."""

import dataclasses
import os
import re
import time

from browser_event_log import install_browser_event_log, recorded_browser_event_lines
from cdp_keystroke_replay import replay_keystrokes
from keystroke_scripts import Keystroke

RECEIVE_PAGE_PATH = '/web/plugin/bingoblin/receive'
SCAN_ENDPOINT_PATH = '/plugin/bingoblin/scan/'
IDENTIFY_ENDPOINT_PATH = '/plugin/bingoblin/identify/'
SCAN_INPUT_ACCESSIBLE_NAME = re.compile(r'^\s*scan', re.IGNORECASE)
MANUAL_SKU_INPUT_ACCESSIBLE_NAME = re.compile(r'supplier part number', re.IGNORECASE)
QUIET_PERIOD_PROVING_NO_FURTHER_SCAN_SECONDS = 1.0
CPU_THROTTLING_RATE = float(os.environ.get('BROWSER_TEST_CPU_THROTTLING_RATE', '1'))


def log_in_through_web_ui(page, server_url: str, username: str, password: str) -> None:
    try:
        page.goto(f'{server_url}/web/login', timeout=15_000)
    except Exception as error:
        raise AssertionError(
            f'InvenTree is not reachable at {server_url}: start it with scripts/start_inventree_dev_server.sh '
            'or run the tests through scripts/run_browser_tests.sh'
        ) from error
    page.get_by_label('login-username').fill(username)
    page.get_by_label('login-password').fill(password)
    page.get_by_role('button', name='Log In').click()
    page.wait_for_url(re.compile(r'/web/(home|dashboard)'), timeout=30_000)


def is_scan_request(request) -> bool:
    return request.method == 'POST' and request.url.split('?')[0].endswith(SCAN_ENDPOINT_PATH)


def is_identify_request(request) -> bool:
    return request.method == 'POST' and request.url.split('?')[0].endswith(IDENTIFY_ENDPOINT_PATH)


@dataclasses.dataclass
class ScanExchange:
    """One POST to the scan endpoint: what the page sent and what the server answered."""

    request_body: dict
    status: int
    response_body: dict

    @property
    def sent_barcode(self) -> str | None:
        return self.request_body.get('barcode')

    @property
    def label(self) -> dict | None:
        return self.response_body.get('label')

    @property
    def outcome(self) -> str | None:
        return self.response_body.get('outcome')


SETTINGS_SUB_TAB_NAMES = (
    'Scanner setup',
    'Remembered manufacturers',
    'Remembered categories',
    'Parameter mapping',
    'Starter categories',
    'Duplicate parameters',
    'Pricing',
)


class ReceivePageDriver:
    """The page, its scan input, and every scan exchange so far, in the order the responses arrived.

    BROWSER_TEST_CPU_THROTTLING_RATE (e.g. 6) slows the page's CPU like a weak shop-floor PC.
    """

    def __init__(self, page, server_url: str):
        self.page = page
        self.server_url = server_url
        self.scan_exchanges: list[ScanExchange] = []
        self.identify_exchanges: list[ScanExchange] = []
        self.cdp_session = page.context.new_cdp_session(page)
        page.on('response', self.record_scan_exchange)
        page.on('response', self.record_identify_exchange)
        if CPU_THROTTLING_RATE != 1:
            self.cdp_session.send('Emulation.setCPUThrottlingRate', {'rate': CPU_THROTTLING_RATE})

    @classmethod
    def open(cls, page, server_url: str) -> 'ReceivePageDriver':
        driver = cls(page, server_url)
        page.goto(f'{server_url}{RECEIVE_PAGE_PATH}')
        driver.scan_input.wait_for(state='visible', timeout=30_000)
        page.wait_for_function('document.activeElement && document.activeElement.tagName === "INPUT"', timeout=10_000)
        install_browser_event_log(page)
        return driver

    @property
    def scan_input(self):
        return self.page.get_by_role('textbox', name=SCAN_INPUT_ACCESSIBLE_NAME).first

    @property
    def manual_sku_input(self):
        return self.page.get_by_role('textbox', name=MANUAL_SKU_INPUT_ACCESSIBLE_NAME).first

    def open_tab(self, tab_name: str, tab_focuses_an_input: bool = True) -> None:
        """Opens the Scan tab (also by its old name Receive) or a settings sub-tab, going through Settings first."""
        if tab_name in SETTINGS_SUB_TAB_NAMES:
            self.page.get_by_role('tab', name='Settings', exact=True).click()
        tab = self.page.get_by_role('tab', name='Scan' if tab_name == 'Receive' else tab_name, exact=True)
        if tab.get_attribute('aria-selected') != 'true':
            tab.click()
        if tab_focuses_an_input:
            self.page.wait_for_function('document.activeElement && document.activeElement.tagName === "INPUT"', timeout=10_000)

    def open_scanner_setup_tab(self) -> None:
        self.open_tab('Scanner setup')
        self.page.wait_for_function('document.activeElement && document.activeElement.matches("[data-scanner-wizard-capture]")')

    @property
    def wizard_capture_input(self):
        """The setup wizard's one scanner capture; visually hidden on the start screen and in set phases."""
        return self.page.locator('[data-scanner-wizard-capture]')

    @property
    def rendered_barcodes(self):
        return self.page.locator('svg[data-code128-content]:visible')

    @property
    def barcodes_in_dom(self):
        return self.page.locator('svg[data-code128-content]')

    def wizard_phase(self) -> tuple[str, str]:
        """(phase, step id): start, set, check, test-scan or configured; the step id is empty outside set and check."""
        wizard = self.page.locator('[data-wizard-phase]')
        return wizard.get_attribute('data-wizard-phase'), wizard.get_attribute('data-wizard-step-id')

    def wait_for_wizard_phase(self, phase: str, step_id: str = '', timeout_ms: float = 10_000) -> None:
        self.page.locator(f'[data-wizard-phase="{phase}"][data-wizard-step-id="{step_id}"]').wait_for(timeout=timeout_ms)

    def wait_for_scanner_reply_verdict(self, timeout_ms: float = 10_000) -> str:
        """pass or fail, for the reply to the read code shown."""
        verdict = self.page.locator('[data-scanner-reply-verdict]')
        verdict.wait_for(state='visible', timeout=timeout_ms)
        return verdict.get_attribute('data-scanner-reply-verdict')

    def wait_for_test_scan_verdict(self, timeout_ms: float = 15_000) -> str:
        """usable, or the problem the page diagnosed."""
        verdict = self.page.locator('[data-test-scan-verdict]')
        verdict.wait_for(state='visible', timeout=timeout_ms)
        return verdict.get_attribute('data-test-scan-verdict')

    def record_scan_exchange(self, response) -> None:
        if not is_scan_request(response.request):
            return
        try:
            response_body = response.json()
        except ValueError:
            response_body = {'unparsed': response.text()}
        self.scan_exchanges.append(ScanExchange(response.request.post_data_json or {}, response.status, response_body))

    def record_identify_exchange(self, response) -> None:
        if not is_identify_request(response.request):
            return
        try:
            response_body = response.json()
        except ValueError:
            response_body = {'unparsed': response.text()}
        self.identify_exchanges.append(ScanExchange(response.request.post_data_json or {}, response.status, response_body))

    def scan_card(self, attempt_number: int):
        """The card of the attempt_number-th scan of this page visit (1 is the first)."""
        return self.page.locator(f'[data-scan-attempt="{attempt_number}"]')

    def wait_for_outcome(self, attempt_number: int, outcome: str, timeout_ms: float = 15_000):
        """The card's identify result, once the scan's latest lookup settled on outcome; a folded card is unfolded."""
        card = self.scan_card(attempt_number)
        settled_card = self.page.locator(
            f'[data-scan-attempt="{attempt_number}"][data-lookup-outcome="{outcome}"][data-lookup-busy="false"]'
        )
        try:
            settled_card.wait_for(state='visible', timeout=timeout_ms)
        except Exception as error:
            card_text = card.inner_text(timeout=1_000) if card.count() else 'no such card'
            raise AssertionError(
                f'scan {attempt_number} never settled on {outcome}; identify answers so far: '
                f'{[exchange.outcome for exchange in self.identify_exchanges]}; the card shows:\n{card_text}'
            ) from error
        if card.get_attribute('data-scan-expanded') != 'true':
            card.locator('[data-scan-summary-line]').click()
        result = card.locator(f'[data-identify-outcome="{outcome}"]')
        result.wait_for(state='visible', timeout=5_000)
        return result

    def summary_badge(self, attempt_number: int) -> str:
        return self.scan_card(attempt_number).get_attribute('data-scan-summary-badge')

    def answer_input(self, answer_field_name: str):
        return self.page.locator(f'input[data-identify-answer-input="{answer_field_name}"]:visible')

    def wait_for_identify_exchanges(self, expected_count: int, timeout_seconds: float = 20.0) -> list[ScanExchange]:
        deadline = time.monotonic() + timeout_seconds
        while len(self.identify_exchanges) < expected_count and time.monotonic() < deadline:
            self.page.wait_for_timeout(50)
        return list(self.identify_exchanges)

    def type_keystrokes(self, keystrokes: list[Keystroke], delay_scale: float = 1.0) -> None:
        replay_keystrokes(self.page, keystrokes, delay_scale, cdp_session=self.cdp_session)

    def scan_and_wait_for_response(self, keystrokes: list[Keystroke], delay_scale: float = 1.0, timeout_ms: float = 15_000) -> ScanExchange:
        """Uses expect_response, so the response belongs to this scan; fails if the page never posts one."""
        with self.page.expect_response(lambda response: is_scan_request(response.request), timeout=timeout_ms) as response_info:
            self.type_keystrokes(keystrokes, delay_scale)
        response = response_info.value
        return ScanExchange(response.request.post_data_json or {}, response.status, response.json())

    def wait_for_scan_exchanges_to_settle(self, expected_count: int, timeout_seconds: float = 20.0) -> list[ScanExchange]:
        """Waits for expected_count exchanges, then a quiet period so an extra (split or empty) scan would show up."""
        deadline = time.monotonic() + timeout_seconds
        while len(self.scan_exchanges) < expected_count and time.monotonic() < deadline:
            self.page.wait_for_timeout(50)
        quiet_until = time.monotonic() + QUIET_PERIOD_PROVING_NO_FURTHER_SCAN_SECONDS
        while time.monotonic() < quiet_until:
            self.page.wait_for_timeout(50)
        return list(self.scan_exchanges)

    def browser_event_lines(self) -> list[str]:
        return recorded_browser_event_lines(self.page)

    def visible_text(self) -> str:
        return self.page.locator('#root').inner_text()
