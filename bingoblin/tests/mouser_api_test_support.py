"""Hand-written Mouser Search API answers (mouser_api_responses/, see PROVENANCE.md there), so Mouser tests never touch
the network.

Each file is {"_fixture_provenance", "status_code", "body"}; mouser_response names one by what it answers: the
manufacturer part number it was searched by ("LTC2865IDE#PBF"), or a case ("not_found", "invalid_api_key").
"""

import copy
import json
from pathlib import Path

from bingoblin.suppliers.digikey_api.transport import HttpResponse
from bingoblin.tests.digikey_api_test_support import json_response

MOUSER_API_RESPONSES_DIRECTORY = Path(__file__).parent / 'mouser_api_responses'
TEST_MOUSER_API_KEY = 'test-mouser-key-00000000'


def mouser_fixture(name: str) -> dict:
    path = MOUSER_API_RESPONSES_DIRECTORY / f'search_{name.replace("#", "_")}.json'
    return json.loads(path.read_text(encoding='utf-8'))


def mouser_body(name: str) -> dict:
    return copy.deepcopy(mouser_fixture(name)['body'])


def mouser_response(name: str) -> HttpResponse:
    fixture = mouser_fixture(name)
    return json_response(fixture['status_code'], fixture['body'])


def mouser_response_with_part_changes(name: str, **changes) -> HttpResponse:
    """The answer with its first part's fields replaced; a change to None removes the field."""
    body = mouser_body(name)
    part = body['SearchResults']['Parts'][0]
    for key, value in changes.items():
        if value is None:
            part.pop(key, None)
        else:
            part[key] = value
    return json_response(200, body)
