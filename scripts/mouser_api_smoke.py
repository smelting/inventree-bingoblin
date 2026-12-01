#!/usr/bin/env python3
"""Opt-in live check of Mouser's Search API using MOUSER_SEARCH_API_KEY from the repository's .env.

Each argument is searched exactly (Mouser part number or manufacturer part number), as BinGoblin searches a label's
1P. Prints only the HTTP status and the parts' identity fields; never the key (the request URL carrying it is never
printed, and Mouser's error texts have it blanked out).

    .dev/venv/bin/python scripts/mouser_api_smoke.py TCAN332DR 595-TCAN332DR
"""

import argparse
import sys
from pathlib import Path

from bingoblin.suppliers.digikey_api.products import DigiKeyProduct
from bingoblin.suppliers.digikey_api.transport import HttpResponse
from bingoblin.suppliers.mouser_api.client import MouserApiClient, requests_transport_with_mouser_timeout
from bingoblin.suppliers.mouser_api.credentials import mouser_search_api_key_from_dotenv_file
from bingoblin.suppliers.mouser_api.errors import MouserApiError

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent


class StatusRecordingTransport:
    """Wraps the real transport and keeps the last response's HTTP status, never its URL."""

    def __init__(self):
        self._transport = requests_transport_with_mouser_timeout()
        self.last_status_code: int | None = None

    def send(self, method, url, headers, form_fields=None, json_body=None) -> HttpResponse:
        response = self._transport.send(method, url, headers, form_fields, json_body)
        self.last_status_code = response.status_code
        return response


def print_product_identity(product: DigiKeyProduct) -> None:
    print(f'  Mouser part number: {", ".join(product.digikey_product_numbers)}')
    print(f'  manufacturer:       {product.manufacturer.name}')
    print(f'  MPN:                {product.manufacturer_product_number}')
    print(f'  description:        {product.product_description}')
    print(f'  category:           {", ".join(each.name for each in product.category_path)}')
    print(f'  status:             {product.product_status_text} discontinued={product.is_discontinued}')
    print(f'  photo:              {product.photo_url}')
    print(f'  attributes:         {len(product.parameters)}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('searched_texts', nargs='+', help='Mouser part numbers or manufacturer part numbers')
    arguments = parser.parse_args()

    api_key = mouser_search_api_key_from_dotenv_file(REPOSITORY_ROOT / '.env')
    if api_key is None:
        print('No MOUSER_SEARCH_API_KEY in .env; nothing looked up.')
        return 2
    transport = StatusRecordingTransport()
    client = MouserApiClient(transport)

    failures = 0
    for searched_text in arguments.searched_texts:
        print(f'search {searched_text}')
        transport.last_status_code = None
        try:
            answer = client.search(searched_text, api_key)
            print(f'  HTTP {transport.last_status_code}; NumberOfResult {answer.number_of_result}')
            for product in answer.products:
                print_product_identity(product)
        except MouserApiError as error:
            failures += 1
            print(f'  HTTP {transport.last_status_code}; {type(error).__name__}: {str(error).replace(api_key, "***")}')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
