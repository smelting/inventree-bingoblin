#!/usr/bin/env python3
"""Opt-in live check of the DigiKey API using DIGIKEY_CLIENT_ID / DIGIKEY_CLIENT_SECRET from the repository's .env.

Prints only HTTP status, rate-limit headers and product identity fields; never a credential or token.
--save-fixtures DIR writes each scrubbed API response (never the token exchange) as a test fixture.

    .dev/venv/bin/python scripts/digikey_api_smoke.py RMCF0805FT33R0CT-ND --mpn RMCF0805FT33R0
"""

import argparse
import json
import re
import sys
from pathlib import Path

from inventree_scan_import.suppliers.digikey_api.client import TOKEN_PATH, DigiKeyApiClient, DigiKeyLocale
from inventree_scan_import.suppliers.digikey_api.credentials import digikey_credentials_from_dotenv_file
from inventree_scan_import.suppliers.digikey_api.errors import DigiKeyApiError
from inventree_scan_import.suppliers.digikey_api.fixture_scrubbing import scrubbed_for_fixture
from inventree_scan_import.suppliers.digikey_api.products import DigiKeyProduct
from inventree_scan_import.suppliers.digikey_api.rate_limit import RateLimitStatus
from inventree_scan_import.suppliers.digikey_api.transport import HttpResponse, RequestsHttpTransport

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
RATE_LIMIT_HEADER_NAMES = (
    'x-burstlimit-limit',
    'x-burstlimit-remaining',
    'x-burstlimit-reset',
    'x-ratelimit-limit',
    'x-ratelimit-remaining',
    'x-ratelimit-reset',
    'retry-after',
)


class ApiResponseRecordingTransport(RequestsHttpTransport):
    """Keeps the last non-token response so the script can report and save it."""

    last_api_response: HttpResponse | None = None
    last_api_request: tuple[str, str] | None = None

    def send(self, method, url, headers, form_fields=None, json_body=None) -> HttpResponse:
        response = super().send(method, url, headers, form_fields, json_body)
        if not url.endswith(TOKEN_PATH):
            self.last_api_response = response
            self.last_api_request = (method, url.split('://', 1)[-1].split('/', 1)[-1])
        return response


def print_product_identity(product: DigiKeyProduct) -> None:
    print(f'  manufacturer:  {product.manufacturer.name} (id {product.manufacturer.manufacturer_id})')
    print(f'  MPN:           {product.manufacturer_product_number}')
    print(f'  description:   {product.product_description}')
    print(
        f'  status:        {product.product_status_text} discontinued={product.is_discontinued} '
        f'end_of_life={product.is_end_of_life}'
    )
    print(f'  datasheet:     {product.datasheet_url}')
    for variation in product.variations:
        print(f'  variation:     {variation.digikey_product_number}  [{variation.package_type_name}]')


def report_and_save_last_response(
    transport: ApiResponseRecordingTransport,
    fixture_name: str,
    fixture_directory: Path | None,
    forbidden_substrings: tuple[str, ...],
) -> None:
    response = transport.last_api_response
    if response is None:
        return
    rate_limit_headers = {
        name: response.headers[name] for name in RATE_LIMIT_HEADER_NAMES if name in response.headers
    }
    print(f'  HTTP {response.status_code}; rate limit {RateLimitStatus.from_lowercased_headers(response.headers)}')
    if fixture_directory is None:
        return
    try:
        body = json.loads(response.body.decode('utf-8'))
    except ValueError:
        body = None
    fixture = {
        '_fixture_provenance': 'live DigiKey Product Information v4 response, scrubbed of account/pricing data '
        'and trimmed (FilterOptions, MediaLinks, ChildCategories dropped; 2 price breaks kept)',
        'request': {'method': transport.last_api_request[0], 'path': '/' + transport.last_api_request[1]},
        'status_code': response.status_code,
        'rate_limit_headers': rate_limit_headers,
        'body': scrubbed_for_fixture(body, forbidden_substrings),
    }
    fixture_path = fixture_directory / f'{re.sub(r"[^A-Za-z0-9.-]", "_", fixture_name)}.json'
    fixture_path.write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'  saved {fixture_path}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('digikey_part_numbers', nargs='*', help='looked up with ProductDetails')
    parser.add_argument('--mpn', action='append', default=[], help='looked up with KeywordSearch')
    parser.add_argument('--save-fixtures', type=Path, help='directory for scrubbed response fixtures')
    parser.add_argument('--keyword-limit', type=int, default=50, help='KeywordSearch Limit (1..50)')
    parser.add_argument('--site', default='US')
    parser.add_argument('--currency', default='USD')
    arguments = parser.parse_args()

    credentials = digikey_credentials_from_dotenv_file(REPOSITORY_ROOT / '.env')
    if credentials is None:
        print('No DIGIKEY_CLIENT_ID / DIGIKEY_CLIENT_SECRET in .env; nothing looked up.')
        return 2
    transport = ApiResponseRecordingTransport()
    client = DigiKeyApiClient(
        credentials, transport, DigiKeyLocale(site=arguments.site, currency=arguments.currency)
    )
    forbidden_substrings = (credentials.client_id, credentials.client_secret)
    if arguments.save_fixtures:
        arguments.save_fixtures.mkdir(parents=True, exist_ok=True)

    failures = 0
    lookups = [('product_details', each) for each in arguments.digikey_part_numbers]
    lookups += [('keyword_search', each) for each in arguments.mpn]
    for lookup_kind, product_number in lookups:
        print(f'{lookup_kind} {product_number}')
        transport.last_api_response = None
        try:
            if lookup_kind == 'product_details':
                print_product_identity(client.product_details(product_number).product)
            else:
                search = client.keyword_search(product_number, arguments.keyword_limit).result
                print(
                    f'  ProductsCount {search.products_count}, returned {len(search.products)}, '
                    f'ExactMatches {len(search.exact_matches)}'
                )
                for product in search.exact_matches or search.products:
                    print_product_identity(product)
        except DigiKeyApiError as error:
            failures += 1
            print(f'  {type(error).__name__}: {error}')
        report_and_save_last_response(
            transport, f'{lookup_kind}_{product_number}', arguments.save_fixtures, forbidden_substrings
        )
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
