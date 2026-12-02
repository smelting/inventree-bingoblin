"""Recorded LCSC answers (lcsc_api_responses/), so LCSC tests never touch the network.

Each recording is {"_fixture_provenance", "status_code", "body"}: a live answer of LCSC's public product JSON, trimmed
to the fields BinGoblin reads.
"""

import copy
import json
from pathlib import Path

from bingoblin.suppliers.digikey_api.transport import HttpResponse
from bingoblin.tests.digikey_api_test_support import json_response

RECORDED_LCSC_RESPONSES_DIRECTORY = Path(__file__).parent / 'lcsc_api_responses'
UNKNOWN_LCSC_PART_NUMBER = 'C99999999999'


def recorded_lcsc_fixture(lcsc_part_number: str) -> dict:
    path = RECORDED_LCSC_RESPONSES_DIRECTORY / f'product_detail_{lcsc_part_number}.json'
    return json.loads(path.read_text(encoding='utf-8'))


def recorded_lcsc_body(lcsc_part_number: str) -> dict:
    return copy.deepcopy(recorded_lcsc_fixture(lcsc_part_number)['body'])


def recorded_lcsc_response(lcsc_part_number: str) -> HttpResponse:
    fixture = recorded_lcsc_fixture(lcsc_part_number)
    return json_response(fixture['status_code'], fixture['body'])


def lcsc_response_with_result_changes(lcsc_part_number: str, **changes) -> HttpResponse:
    """The recording with result fields replaced; a change to None removes the field."""
    body = recorded_lcsc_body(lcsc_part_number)
    for key, value in changes.items():
        if value is None:
            body['result'].pop(key, None)
        else:
            body['result'][key] = value
    return json_response(200, body)


SYNTHETIC_LCSC_PRICE_LIST = [
    {'ladder': 1, 'usdPrice': 0.0076, 'productPrice': 0.0076, 'currencySymbol': '$', 'currencyPrice': 0.0076},
    {'ladder': 100, 'usdPrice': 0.0034, 'productPrice': 0.0034, 'currencySymbol': '$', 'currencyPrice': 0.0034},
    {'ladder': 5000, 'usdPrice': 0.0017, 'productPrice': 0.0017, 'currencySymbol': '$', 'currencyPrice': 0.0017},
]
"""Synthetic: the recordings were trimmed of prices, so this productPriceList is hand-written in the shape of LCSC's
product JSON (ladder, usdPrice, productPrice, currencySymbol, currencyPrice); the values are illustrative."""


def lcsc_response_with_prices(lcsc_part_number: str, price_list: list | None = None) -> HttpResponse:
    return lcsc_response_with_result_changes(
        lcsc_part_number, productPriceList=SYNTHETIC_LCSC_PRICE_LIST if price_list is None else price_list
    )
