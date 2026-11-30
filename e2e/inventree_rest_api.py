"""The InvenTree REST calls the identify browser tests make to arrange their data: companies, parts, manufacturer
parts, the plugin's DigiKey settings and its remembered manufacturer choices.

InvenTree answers /plugin/ URLs only to a session or a token, never to Basic auth, so the client trades the admin's
Basic credentials for an API token once and sends `Authorization: Token ...` from then on. InvenTree shows a token's
secret only when it creates it, so each client asks for a token under a name of its own.

Every object a test creates is deleted again by delete_everything_created(), newest first; parts are made inactive
before deletion, which InvenTree requires.
"""

import os
import uuid
from pathlib import Path

import requests

DIGIKEY_CREDENTIAL_SETTING_KEYS = ('DIGIKEY_CLIENT_ID', 'DIGIKEY_CLIENT_SECRET')
FAKE_DIGIKEY_CLIENT_ID = 'fake-e2e-client-id'
FAKE_DIGIKEY_CLIENT_SECRET = 'fake-e2e-client-secret'
FAKE_DIGIKEY_SERVER_LAUNCHER_NAME = 'run_inventree_server_with_fake_digikey.py'
PLUGIN_SETTINGS_PATH = '/api/plugins/scan-import/settings/'
REMEMBERED_MANUFACTURERS_PATH = '/plugin/scan-import/remembered-manufacturers/'
REQUEST_TIMEOUT_SECONDS = 15


def server_process_answers_digikey_from_recordings() -> tuple[bool, str]:
    """True only when the browser-test server was started by the fake-DigiKey launcher and is still running.

    The launcher writes its pid to BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE; the pid must be alive and its command line
    must name the launcher, so a stale marker left behind by a stopped server never counts.
    """
    marker_path = os.environ.get('BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE')
    if not marker_path:
        return False, 'BROWSER_TEST_FAKE_DIGIKEY_MARKER_FILE is not set; run the tests through scripts/run_browser_tests.sh'
    marker = Path(marker_path)
    if not marker.exists():
        return False, f'{marker} does not exist, so the server was not started with the fake DigiKey'
    pid = marker.read_text().strip()
    command_line_file = Path('/proc') / pid / 'cmdline'
    if not pid.isdigit() or not command_line_file.exists():
        return False, f'{marker} names pid {pid!r}, which is not running'
    command_line = command_line_file.read_bytes().replace(b'\0', b' ').decode(errors='replace')
    if FAKE_DIGIKEY_SERVER_LAUNCHER_NAME not in command_line:
        return False, f'pid {pid} is not the fake-DigiKey launcher: {command_line}'
    return True, f'pid {pid} answers DigiKey from the recorded responses'


class InvenTreeRestApi:
    def __init__(self, server_url: str, username: str, password: str):
        self.server_url = server_url
        self.session = requests.Session()
        token_response = self.session.get(
            f'{server_url}/api/user/token/',
            params={'name': f'scan-import-browser-tests-{uuid.uuid4().hex[:12]}'},
            auth=(username, password),
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        token_response.raise_for_status()
        self.session.headers['Authorization'] = f'Token {token_response.json()["token"]}'
        self.created_object_paths: list[str] = []

    def request(self, method: str, path: str, expected_statuses: tuple[int, ...] = (200, 201, 204), **kwargs):
        response = self.session.request(method, f'{self.server_url}{path}', timeout=REQUEST_TIMEOUT_SECONDS, **kwargs)
        if response.status_code not in expected_statuses:
            raise AssertionError(f'{method} {path} answered {response.status_code}: {response.text[:500]}')
        return response.json() if response.content else None

    def create(self, path: str, fields: dict) -> dict:
        created = self.request('POST', path, json=fields)
        self.created_object_paths.append(f'{path}{created["pk"]}/')
        return created

    def create_company(self, name: str, is_manufacturer: bool = True, is_supplier: bool = False) -> dict:
        return self.create(
            '/api/company/',
            {'name': name, 'is_manufacturer': is_manufacturer, 'is_supplier': is_supplier, 'description': 'e2e'},
        )

    def create_part(self, name: str, ipn: str = '') -> dict:
        return self.create('/api/part/', {'name': name, 'IPN': ipn, 'description': 'e2e part', 'component': True})

    def create_manufacturer_part(self, part_id: int, manufacturer_id: int, manufacturer_part_number: str) -> dict:
        return self.create(
            '/api/company/part/manufacturer/',
            {'part': part_id, 'manufacturer': manufacturer_id, 'MPN': manufacturer_part_number},
        )

    def delete_object(self, object_path: str) -> None:
        if object_path.startswith('/api/part/'):
            self.request('PATCH', object_path, expected_statuses=(200, 404), json={'active': False})
        self.request('DELETE', object_path, expected_statuses=(204, 404))

    def delete_everything_created(self) -> None:
        while self.created_object_paths:
            self.delete_object(self.created_object_paths.pop())

    def delete_companies_named(self, *names: str) -> None:
        for name in names:
            for company in self.request('GET', '/api/company/', params={'name': name}):
                self.delete_object(f'/api/company/{company["pk"]}/')

    def delete_parts_with_manufacturer_part_number(self, manufacturer_part_number: str) -> None:
        manufacturer_parts = self.request(
            'GET', '/api/company/part/manufacturer/', params={'MPN': manufacturer_part_number}
        )
        for manufacturer_part in manufacturer_parts:
            if manufacturer_part['MPN'] == manufacturer_part_number:
                self.delete_object(f'/api/part/{manufacturer_part["part"]}/')

    def set_plugin_setting(self, key: str, value: str) -> None:
        self.request('PATCH', f'{PLUGIN_SETTINGS_PATH}{key}/', json={'value': value})

    def set_fake_digikey_credentials(self) -> None:
        self.set_plugin_setting('DIGIKEY_CLIENT_ID', FAKE_DIGIKEY_CLIENT_ID)
        self.set_plugin_setting('DIGIKEY_CLIENT_SECRET', FAKE_DIGIKEY_CLIENT_SECRET)

    def clear_digikey_credentials(self) -> None:
        for key in DIGIKEY_CREDENTIAL_SETTING_KEYS:
            self.set_plugin_setting(key, '')

    def remembered_manufacturer_choices(self) -> list[dict]:
        return self.request('GET', REMEMBERED_MANUFACTURERS_PATH)['remembered_manufacturer_choices']

    def forget_every_remembered_manufacturer_choice(self) -> None:
        for choice in self.remembered_manufacturer_choices():
            self.request(
                'DELETE',
                f'{REMEMBERED_MANUFACTURERS_PATH}{choice["digikey_manufacturer_id"]}/',
                expected_statuses=(204, 404),
            )
