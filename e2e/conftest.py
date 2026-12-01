"""Fixtures for the browser tests. Server-backed tests need scripts/start_inventree_dev_server.sh running (or use
scripts/run_browser_tests.sh); they fail, never skip, when it is not reachable."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from inventree_rest_api import InvenTreeRestApi, server_process_answers_digikey_from_recordings
from keystroke_scripts import RECORDINGS_DIRECTORY, KeystrokeRecording
from receive_page_driver import ReceivePageDriver, log_in_through_web_ui

WINDOWS_ALT_CODE_RECORDING_PATH = RECORDINGS_DIRECTORY / 'windows_chrome_digikey_rmcf0805ft51r0_alt_code_separators.json'


def pytest_addoption(parser):
    parser.addoption(
        '--test-shard',
        default=None,
        metavar='K/N',
        help='Run only shard K of N (1-based): every N-th collected test starting at the K-th, so the N shards together '
        'run each test exactly once and each file is spread evenly over them. CI runs the shards on separate servers.',
    )


def shard_number_and_count(test_shard_option: str) -> tuple[int, int]:
    shard_number_text, _, shard_count_text = test_shard_option.partition('/')
    if not (shard_number_text.isdigit() and shard_count_text.isdigit()):
        raise pytest.UsageError(f'--test-shard takes K/N, e.g. 2/3, not {test_shard_option!r}')
    shard_number, shard_count = int(shard_number_text), int(shard_count_text)
    if not 1 <= shard_number <= shard_count:
        raise pytest.UsageError(f'--test-shard {test_shard_option}: K must be between 1 and N')
    return shard_number, shard_count


def pytest_collection_modifyitems(config, items):
    test_shard_option = config.getoption('--test-shard')
    if test_shard_option is None:
        return
    shard_number, shard_count = shard_number_and_count(test_shard_option)
    tests_in_other_shards = [item for index, item in enumerate(items) if index % shard_count != shard_number - 1]
    items[:] = [item for index, item in enumerate(items) if index % shard_count == shard_number - 1]
    config.hook.pytest_deselected(items=tests_in_other_shards)


@pytest.fixture(scope='session')
def windows_alt_code_recording() -> KeystrokeRecording:
    return KeystrokeRecording.load(WINDOWS_ALT_CODE_RECORDING_PATH)


@pytest.fixture(scope='session')
def inventree_server_url() -> str:
    return os.environ.get('BROWSER_TEST_SERVER_URL', 'http://127.0.0.1:8765')


@pytest.fixture(scope='session')
def logged_in_storage_state(browser, inventree_server_url, inventree_rest_api) -> dict:
    """The REST client is requested first: a browser login as the very first request to a freshly started server is
    rejected on the next call (401), so the token request goes ahead of it whichever test runs first."""
    context = browser.new_context()
    try:
        log_in_through_web_ui(
            context.new_page(),
            inventree_server_url,
            os.environ.get('BROWSER_TEST_ADMIN_USERNAME', 'admin'),
            os.environ.get('BROWSER_TEST_ADMIN_PASSWORD', 'bingoblin-e2e-throwaway'),
        )
        return context.storage_state()
    finally:
        context.close()


@pytest.fixture
def receive_page(browser, inventree_server_url, logged_in_storage_state) -> ReceivePageDriver:
    context = browser.new_context(storage_state=logged_in_storage_state, viewport={'width': 1400, 'height': 1000})
    driver = ReceivePageDriver.open(context.new_page(), inventree_server_url)
    yield driver
    context.close()


@pytest.fixture(scope='session')
def inventree_rest_api(inventree_server_url) -> InvenTreeRestApi:
    return InvenTreeRestApi(
        inventree_server_url,
        os.environ.get('BROWSER_TEST_ADMIN_USERNAME', 'admin'),
        os.environ.get('BROWSER_TEST_ADMIN_PASSWORD', 'bingoblin-e2e-throwaway'),
    )


@pytest.fixture
def inventree_test_data(inventree_rest_api) -> InvenTreeRestApi:
    """The REST client, with every object the test creates and every remembered manufacturer choice removed after."""
    inventree_rest_api.forget_every_remembered_manufacturer_choice()
    yield inventree_rest_api
    inventree_rest_api.delete_everything_created()
    inventree_rest_api.forget_every_remembered_manufacturer_choice()


@pytest.fixture
def fake_digikey_credentials(inventree_rest_api) -> None:
    """Sets throwaway DigiKey credentials for the test, but only on a server whose DigiKey is the recorded fake, so a
    browser test can never make the plugin call the live DigiKey API. Clears them afterwards."""
    is_faked, explanation = server_process_answers_digikey_from_recordings()
    if not is_faked:
        raise AssertionError(
            f'Refusing to set DigiKey credentials: {explanation}. Stop the server and run scripts/run_browser_tests.sh, '
            'or start it with scripts/start_inventree_dev_server.sh (fake DigiKey by default).'
        )
    inventree_rest_api.set_fake_digikey_credentials()
    yield
    inventree_rest_api.clear_digikey_credentials()


@pytest.fixture
def no_digikey_credentials(inventree_rest_api) -> None:
    inventree_rest_api.clear_digikey_credentials()
