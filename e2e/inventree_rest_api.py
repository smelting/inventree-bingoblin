"""The InvenTree REST calls the browser tests make to arrange and check their data: companies, parts, manufacturer
and supplier parts, part categories, stock locations and stock items, the plugin's settings and its remembered
manufacturer and category choices.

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
PLUGIN_SETTINGS_PATH = '/api/plugins/bingoblin/settings/'
DUPLICATE_PARAMETERS_PATH = '/plugin/bingoblin/parameter-duplicates/'
REMEMBERED_MANUFACTURERS_PATH = '/plugin/bingoblin/remembered-manufacturers/'
REMEMBERED_CATEGORIES_PATH = '/plugin/bingoblin/remembered-categories/'
REMEMBERED_PARAMETER_MAPPINGS_PATH = '/plugin/bingoblin/remembered-parameter-mappings/'
PARAMETER_TEMPLATES_PATH = '/api/parameter/template/'
PARAMETERS_PATH = '/api/parameter/'
PART_MODEL_TYPE = 'part.part'
E2E_DESCRIPTION = 'e2e'
DIGIKEY_SUPPLIER_COMPANY_SETTING_KEY = 'DIGIKEY_SUPPLIER_COMPANY'
REQUEST_TIMEOUT_SECONDS = 15
TREE_NODE_DELETE_FIELDS = {
    '/api/part/category/': {'delete_parts': False, 'delete_child_categories': True},
    '/api/stock/location/': {'delete_stock_items': False, 'delete_sub_locations': True},
}


def supplier_query_of(remembered_row: dict) -> str:
    """The ?supplier= of a listed remembered row's DELETE: its ids are its supplier's own (DigiKey when unnamed)."""
    return f'?supplier={remembered_row["supplier"]}' if remembered_row.get('supplier', 'DigiKey') != 'DigiKey' else ''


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
            params={'name': f'bingoblin-browser-tests-{uuid.uuid4().hex[:12]}'},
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

    def create_part_category(self, name: str) -> dict:
        return self.create('/api/part/category/', {'name': name, 'description': 'e2e category'})

    def create_part_parameter_template(self, name: str, units: str = '') -> dict:
        return self.create(
            PARAMETER_TEMPLATES_PATH,
            {'name': name, 'units': units, 'description': E2E_DESCRIPTION, 'model_type': PART_MODEL_TYPE},
        )

    def delete_parameter_templates_named(self, *names: str) -> None:
        """Only the templates an e2e test made (description e2e), so a real template of the same name is never lost."""
        for name in names:
            for template in self.request('GET', PARAMETER_TEMPLATES_PATH, params={'name': name}):
                if template['name'] == name and template['description'] == E2E_DESCRIPTION:
                    self.delete_object(f'{PARAMETER_TEMPLATES_PATH}{template["pk"]}/')

    def part_parameter_values_by_template_name(self, part_id: int) -> dict[str, str]:
        parameters = self.request(
            'GET',
            PARAMETERS_PATH,
            params={'model_type': PART_MODEL_TYPE, 'model_id': part_id, 'template_detail': True},
        )
        return {each['template_detail']['name']: each['data'] for each in parameters}

    def create_part_parameter(self, part_id: int, template_id: int, data: str) -> dict:
        return self.create(
            PARAMETERS_PATH, {'template': template_id, 'model_type': PART_MODEL_TYPE, 'model_id': part_id, 'data': data}
        )

    def stock_tracking_entries_of(self, stock_item_id: int) -> list[dict]:
        """The stock item's own history entries (InvenTree keeps them in its audit log), newest first."""
        return self.request(
            'GET',
            '/api/audit/',
            params={'model_type': 'stock.stockitem', 'model_id': stock_item_id, 'include_children': False},
        )

    def create_stock_location(self, name: str) -> dict:
        return self.create('/api/stock/location/', {'name': name, 'description': 'e2e location'})

    def create_supplier_part(self, part_id: int, supplier_id: int, sku: str, manufacturer_part_id: int) -> dict:
        return self.create(
            '/api/company/part/',
            {'part': part_id, 'supplier': supplier_id, 'SKU': sku, 'manufacturer_part': manufacturer_part_id},
        )

    def parts_with_manufacturer_part_number(self, manufacturer_part_number: str) -> list[dict]:
        """The parts whose manufacturer part has exactly this MPN (InvenTree's MPN filter also matches substrings)."""
        manufacturer_parts = self.request(
            'GET', '/api/company/part/manufacturer/', params={'MPN': manufacturer_part_number}
        )
        part_ids = sorted({each['part'] for each in manufacturer_parts if each['MPN'] == manufacturer_part_number})
        return [self.request('GET', f'/api/part/{part_id}/') for part_id in part_ids]

    def supplier_parts_with_sku(self, sku: str) -> list[dict]:
        return [each for each in self.request('GET', '/api/company/part/', params={'SKU': sku}) if each['SKU'] == sku]

    def supplier_part(self, supplier_part_id: int) -> dict:
        return self.request('GET', f'/api/company/part/{supplier_part_id}/')

    def supplier_price_breaks_of(self, supplier_part_id: int) -> list[tuple[int, float, str]]:
        """(quantity, unit price, currency) of every price break of the supplier part, smallest quantity first."""
        breaks = self.request('GET', '/api/company/price-break/', params={'part': supplier_part_id})
        return sorted((int(float(each['quantity'])), float(each['price']), each['price_currency']) for each in breaks)

    def create_supplier_price_break(self, supplier_part_id: int, quantity: int, price: str, currency: str) -> dict:
        return self.create(
            '/api/company/price-break/',
            {'part': supplier_part_id, 'quantity': quantity, 'price': price, 'price_currency': currency},
        )

    def stock_items_of_part(self, part_id: int) -> list[dict]:
        return sorted(self.request('GET', '/api/stock/', params={'part': part_id}), key=lambda each: each['pk'])

    def stock_item(self, stock_item_id: int) -> dict:
        return self.request('GET', f'/api/stock/{stock_item_id}/')

    def companies_named(self, name: str) -> list[dict]:
        return [each for each in self.request('GET', '/api/company/', params={'name': name}) if each['name'] == name]

    def delete_object(self, object_path: str) -> None:
        """Parts are made inactive first; a category or location is deleted with its children, never its parts or
        stock items (InvenTree then moves those to the parent)."""
        tree_node_delete_fields = next(
            (fields for prefix, fields in TREE_NODE_DELETE_FIELDS.items() if object_path.startswith(prefix)), None
        )
        if tree_node_delete_fields is None and object_path.startswith('/api/part/'):
            self.request('PATCH', object_path, expected_statuses=(200, 404), json={'active': False})
        self.request('DELETE', object_path, expected_statuses=(204, 404), json=tree_node_delete_fields)

    def delete_everything_created(self) -> None:
        while self.created_object_paths:
            self.delete_object(self.created_object_paths.pop())

    def delete_companies_named(self, *names: str) -> None:
        for name in names:
            for company in self.request('GET', '/api/company/', params={'name': name}):
                self.delete_object(f'/api/company/{company["pk"]}/')

    def delete_part_categories_named(self, *names: str) -> None:
        for name in names:
            for category in self.request('GET', '/api/part/category/', params={'name': name}):
                if category['name'] == name:
                    self.delete_object(f'/api/part/category/{category["pk"]}/')

    def delete_stock_locations_named(self, *names: str) -> None:
        for name in names:
            for location in self.request('GET', '/api/stock/location/', params={'name': name}):
                if location['name'] == name:
                    self.delete_object(f'/api/stock/location/{location["pk"]}/')

    def delete_parts_with_manufacturer_part_number(self, manufacturer_part_number: str) -> None:
        manufacturer_parts = self.request(
            'GET', '/api/company/part/manufacturer/', params={'MPN': manufacturer_part_number}
        )
        for manufacturer_part in manufacturer_parts:
            if manufacturer_part['MPN'] == manufacturer_part_number:
                self.delete_object(f'/api/part/{manufacturer_part["part"]}/')

    def set_plugin_setting(self, key: str, value: str) -> None:
        self.request('PATCH', f'{PLUGIN_SETTINGS_PATH}{key}/', json={'value': value})

    def plugin_setting(self, key: str) -> str:
        return self.request('GET', f'{PLUGIN_SETTINGS_PATH}{key}/')['value']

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
                f'{REMEMBERED_MANUFACTURERS_PATH}{choice["digikey_manufacturer_id"]}/{supplier_query_of(choice)}',
                expected_statuses=(204, 404),
            )

    def remembered_category_choices(self) -> list[dict]:
        return self.request('GET', REMEMBERED_CATEGORIES_PATH)['remembered_categories']

    def forget_every_remembered_category_choice(self) -> None:
        for choice in self.remembered_category_choices():
            self.request(
                'DELETE',
                f'{REMEMBERED_CATEGORIES_PATH}{choice["digikey_category_id"]}/{supplier_query_of(choice)}',
                expected_statuses=(204, 404),
            )

    def forget_every_merged_parameter_template(self) -> None:
        """Forgets every merge Settings › Duplicate parameters remembers."""
        for record in self.request('GET', DUPLICATE_PARAMETERS_PATH)['merged']:
            self.request('POST', f'{DUPLICATE_PARAMETERS_PATH}forget/', json={'duplicate_name': record['duplicate_name']})

    def remembered_parameter_mappings(self) -> list[dict]:
        return self.request('GET', REMEMBERED_PARAMETER_MAPPINGS_PATH)['remembered_parameter_mappings']

    def forget_every_remembered_parameter_mapping(self) -> None:
        for mapping in self.remembered_parameter_mappings():
            self.request(
                'DELETE',
                f'{REMEMBERED_PARAMETER_MAPPINGS_PATH}{mapping["digikey_parameter_id"]}/{supplier_query_of(mapping)}',
                expected_statuses=(204, 404),
            )
