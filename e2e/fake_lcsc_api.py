"""A fake LCSC product JSON for the browser-test InvenTree server, answering from the recorded answers in
bingoblin/tests/lcsc_api_responses/, so no browser test ever reaches LCSC.

install_fake_lcsc_into_requests() wraps requests.Session.request in the server process (after the fake DigiKey's
wrap): requests to LCSC_API_HOSTS are answered here; every other host goes on to the wrapped request. It is installed
only by scripts/run_inventree_server_with_fake_digikey.py, never by the plugin.

Routes:
- GET /ftps/wm/product/detail?productCode=<C-number>: product_detail_<C-number>.json, else LCSC's own answer for a part
  it does not know (HTTP 200 with a null result). Besides the recordings, e2e/wiki_screenshot_lcsc_responses/ holds
  hand-written products that only the wiki screenshots scan.
- LCSC_PART_ANSWERED_WITH_SERVER_ERROR answers 503 and LCSC_PART_ANSWERED_WITH_NO_RESPONSE raises a connection error.
- GET on LCSC's photo host (LCSC_PRODUCT_PHOTO_HOSTS): the same small generated JPEG the fake DigiKey photo host gives.
"""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests

from fake_digikey_api import fake_product_photo_response, fake_response

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
RECORDED_LCSC_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'bingoblin' / 'tests' / 'lcsc_api_responses'
WIKI_SCREENSHOT_LCSC_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'e2e' / 'wiki_screenshot_lcsc_responses'
LCSC_RESPONSE_DIRECTORIES = (RECORDED_LCSC_RESPONSES_DIRECTORY, WIKI_SCREENSHOT_LCSC_RESPONSES_DIRECTORY)
LCSC_API_HOSTS = frozenset({'wmsc.lcsc.com'})
LCSC_PRODUCT_PHOTO_HOSTS = frozenset({'assets.lcsc.com'})
PRODUCT_DETAIL_PATH = '/ftps/wm/product/detail'
LCSC_PART_ANSWERED_WITH_SERVER_ERROR = 'C900000001'
LCSC_PART_ANSWERED_WITH_NO_RESPONSE = 'C900000002'
UNKNOWN_PART_BODY = {'code': 200, 'msg': None, 'result': None, 'ok': True}


def lcsc_product_detail_response(lcsc_part_number: str, url: str) -> requests.Response:
    if lcsc_part_number == LCSC_PART_ANSWERED_WITH_SERVER_ERROR:
        return fake_response(503, {'code': 503, 'msg': 'Service Unavailable', 'ok': False}, url)
    if lcsc_part_number == LCSC_PART_ANSWERED_WITH_NO_RESPONSE:
        raise requests.ConnectionError('fake LCSC: no response')
    for responses_directory in LCSC_RESPONSE_DIRECTORIES:
        fixture_path = responses_directory / f'product_detail_{lcsc_part_number}.json'
        if fixture_path.is_file():
            fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
            return fake_response(fixture['status_code'], fixture['body'], url)
    return fake_response(200, UNKNOWN_PART_BODY, url)


def fake_lcsc_response(method: str, url: str) -> requests.Response:
    split_url = urlsplit(url)
    if method == 'GET' and split_url.path == PRODUCT_DETAIL_PATH:
        lcsc_part_number = parse_qs(split_url.query).get('productCode', [''])[0]
        return lcsc_product_detail_response(lcsc_part_number, url)
    return fake_response(404, {'code': 404, 'msg': f'fake LCSC has no route for {method} {split_url.path}'}, url)


def install_fake_lcsc_into_requests() -> None:
    wrapped_session_request = requests.Session.request

    def session_request_answering_lcsc_from_recordings(session, method, url, *args, **kwargs):
        hostname = urlsplit(url).hostname
        if hostname in LCSC_API_HOSTS:
            return fake_lcsc_response(method.upper(), url)
        if hostname in LCSC_PRODUCT_PHOTO_HOSTS:
            return fake_product_photo_response(method.upper(), url)
        return wrapped_session_request(session, method, url, *args, **kwargs)

    requests.Session.request = session_request_answering_lcsc_from_recordings
