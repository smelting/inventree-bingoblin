"""A fake Mouser Search API for the browser-test InvenTree server, answering from the hand-written answers in
bingoblin/tests/mouser_api_responses/, so no browser test ever reaches Mouser.

install_fake_mouser_into_requests() wraps requests.Session.request in the server process (after the fake DigiKey's and
LCSC's wraps): requests to MOUSER_API_HOSTS are answered here; every other host goes on to the wrapped request. It is
installed only by scripts/run_inventree_server_with_fake_digikey.py, never by the plugin.

Routes:
- POST /api/v1/search/partnumber with {"SearchByPartRequest": {"mouserPartNumber": <text>}}: search_<text>.json ("#"
  read as "_"), else search_two_mouser_part_numbers_<text>.json, else Mouser's answer for a text it does not know (no
  parts). e2e/mpn_search_responses/search_<text>.json, hand-written searches of dummy manufacturer part numbers, comes
  first. The apiKey must be FAKE_MOUSER_SEARCH_API_KEY; any other key gets search_invalid_api_key.json.
- MOUSER_PART_ANSWERED_WITH_SERVER_ERROR answers 503 and MOUSER_PART_ANSWERED_WITH_NO_RESPONSE raises a connection
  error.
- GET on Mouser's photo host (MOUSER_PRODUCT_PHOTO_HOSTS): the same small generated JPEG the fake DigiKey photo host
  gives.
"""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests

from fake_digikey_api import fake_product_photo_response, fake_response

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
MOUSER_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'bingoblin' / 'tests' / 'mouser_api_responses'
MPN_SEARCH_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'e2e' / 'mpn_search_responses'
MOUSER_API_HOSTS = frozenset({'api.mouser.com'})
MOUSER_PRODUCT_PHOTO_HOSTS = frozenset({'www.mouser.com'})
PART_NUMBER_SEARCH_PATH = '/api/v1/search/partnumber'
FAKE_MOUSER_SEARCH_API_KEY = 'fake-mouser-key-00000000'
MOUSER_PART_ANSWERED_WITH_SERVER_ERROR = 'MOUSERFAKE503'
MOUSER_PART_ANSWERED_WITH_NO_RESPONSE = 'MOUSERFAKEDEAD'


def mouser_fixture_body(name: str) -> dict:
    fixture = json.loads((MOUSER_RESPONSES_DIRECTORY / f'search_{name}.json').read_text(encoding='utf-8'))
    return fixture['body']


def mouser_search_response(searched_text: str, api_key: str, url: str) -> requests.Response:
    if api_key != FAKE_MOUSER_SEARCH_API_KEY:
        return fake_response(200, mouser_fixture_body('invalid_api_key'), url)
    if searched_text == MOUSER_PART_ANSWERED_WITH_SERVER_ERROR:
        return fake_response(503, {'Message': 'Service Unavailable'}, url)
    if searched_text == MOUSER_PART_ANSWERED_WITH_NO_RESPONSE:
        raise requests.ConnectionError('fake Mouser: no response')
    fixture_name = searched_text.replace('#', '_')
    mpn_search_fixture = MPN_SEARCH_RESPONSES_DIRECTORY / f'search_{fixture_name}.json'
    if mpn_search_fixture.is_file():
        return fake_response(200, json.loads(mpn_search_fixture.read_text(encoding='utf-8'))['body'], url)
    for candidate in (fixture_name, f'two_mouser_part_numbers_{fixture_name}'):
        if (MOUSER_RESPONSES_DIRECTORY / f'search_{candidate}.json').is_file():
            return fake_response(200, mouser_fixture_body(candidate), url)
    return fake_response(200, mouser_fixture_body('not_found'), url)


def fake_mouser_response(method: str, url: str, json_body: object) -> requests.Response:
    split_url = urlsplit(url)
    if method == 'POST' and split_url.path == PART_NUMBER_SEARCH_PATH:
        api_key = parse_qs(split_url.query).get('apiKey', [''])[0]
        request = (json_body or {}).get('SearchByPartRequest') or {}
        return mouser_search_response(str(request.get('mouserPartNumber') or ''), api_key, url)
    return fake_response(404, {'Errors': [{'Message': f'fake Mouser has no route for {method} {split_url.path}'}]}, url)


def install_fake_mouser_into_requests() -> None:
    wrapped_session_request = requests.Session.request

    def session_request_answering_mouser_from_fakes(session, method, url, *args, **kwargs):
        hostname = urlsplit(url).hostname
        if hostname in MOUSER_API_HOSTS:
            return fake_mouser_response(method.upper(), url, kwargs.get('json'))
        if hostname in MOUSER_PRODUCT_PHOTO_HOSTS:
            return fake_product_photo_response(method.upper(), url)
        return wrapped_session_request(session, method, url, *args, **kwargs)

    requests.Session.request = session_request_answering_mouser_from_fakes
