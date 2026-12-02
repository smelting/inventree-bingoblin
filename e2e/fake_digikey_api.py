"""A fake DigiKey Product Information v4 for the browser-test InvenTree server, answering from the recorded responses
in bingoblin/tests/digikey_api_responses/, so no browser test ever reaches the live DigiKey API.

install_fake_digikey_into_requests() replaces requests.Session.request in the server process. Requests to a DigiKey
API host are answered here; every other host goes to the real requests. It is installed only by
scripts/run_inventree_server_with_fake_digikey.py, never by the plugin.

Routes:
- POST /v1/oauth2/token: a fake bearer token.
- GET /products/v4/search/<number>/productdetails: product_details_<number>.json, or DigiKey's 404 problem. Besides the
  recordings, e2e/wiki_screenshot_digikey_responses/ holds hand-written products that only the wiki screenshots scan.
- POST /products/v4/search/keyword: keyword_search_<Keywords>.json (or keyword_search_<Keywords>.<variant>.json), or an
  empty search result. Besides the recordings, e2e/mpn_search_responses/ holds hand-written searches of dummy
  manufacturer part numbers for the manufacturer part number search.
- SKU_ANSWERED_WITH_SERVER_ERROR answers 503 and SKU_ANSWERED_WITH_NO_RESPONSE raises a connection error, every time.
- GET on a DigiKey product photo host (DIGIKEY_PRODUCT_PHOTO_HOSTS): a small generated JPEG, so a receive's part photo
  download never reaches DigiKey's media server either.
"""

import io
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests
from requests.structures import CaseInsensitiveDict

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
RECORDED_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'bingoblin' / 'tests' / 'digikey_api_responses'
WIKI_SCREENSHOT_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'e2e' / 'wiki_screenshot_digikey_responses'
PRODUCT_DETAILS_RESPONSE_DIRECTORIES = (RECORDED_RESPONSES_DIRECTORY, WIKI_SCREENSHOT_RESPONSES_DIRECTORY)
MPN_SEARCH_RESPONSES_DIRECTORY = REPOSITORY_ROOT / 'e2e' / 'mpn_search_responses'
KEYWORD_SEARCH_RESPONSE_DIRECTORIES = (RECORDED_RESPONSES_DIRECTORY, MPN_SEARCH_RESPONSES_DIRECTORY)
DIGIKEY_API_HOSTS = frozenset({'api.digikey.com', 'sandbox-api.digikey.com'})
DIGIKEY_PRODUCT_PHOTO_HOSTS = frozenset({'mm.digikey.com'})
FAKE_PRODUCT_PHOTO_SIZE_PIXELS = (64, 48)
TOKEN_PATH = '/v1/oauth2/token'
PRODUCT_DETAILS_PATH_PREFIX = '/products/v4/search/'
PRODUCT_DETAILS_PATH_SUFFIX = '/productdetails'
KEYWORD_SEARCH_PATH = '/products/v4/search/keyword'
SKU_ANSWERED_WITH_SERVER_ERROR = 'E2E-SERVER-ERROR-ND'
SKU_ANSWERED_WITH_NO_RESPONSE = 'E2E-UNREACHABLE-ND'
FAKE_RATE_LIMIT_HEADERS = {'x-ratelimit-limit': '1000', 'x-ratelimit-remaining': '999'}


def fake_response(status_code: int, body: object, url: str, headers: dict | None = None) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = json.dumps(body).encode('utf-8')
    response.headers = CaseInsensitiveDict({'content-type': 'application/json', **(headers or {})})
    response.url = url
    response.encoding = 'utf-8'
    return response


def recorded_fixture_response(fixture_path: Path, url: str) -> requests.Response:
    fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
    return fake_response(fixture['status_code'], fixture['body'], url, fixture.get('rate_limit_headers'))


def not_found_problem_response(product_number: str, url: str) -> requests.Response:
    problem = {
        'type': 'https://httpstatuses.io/404',
        'title': 'Not Found',
        'status': 404,
        'detail': f'Product {product_number} not found.',
        'correlationId': 'fake-digikey-correlation-id',
    }
    return fake_response(404, problem, url, FAKE_RATE_LIMIT_HEADERS)


def product_details_response(product_number: str, url: str) -> requests.Response:
    if product_number == SKU_ANSWERED_WITH_SERVER_ERROR:
        return fake_response(503, {'title': 'Service Unavailable', 'status': 503}, url, FAKE_RATE_LIMIT_HEADERS)
    if product_number == SKU_ANSWERED_WITH_NO_RESPONSE:
        raise requests.ConnectionError('fake DigiKey: no response')
    for responses_directory in PRODUCT_DETAILS_RESPONSE_DIRECTORIES:
        fixture_path = responses_directory / f'product_details_{product_number}.json'
        if fixture_path.is_file():
            return recorded_fixture_response(fixture_path, url)
    return not_found_problem_response(product_number, url)


def keyword_search_response(keywords: str, url: str) -> requests.Response:
    for responses_directory in KEYWORD_SEARCH_RESPONSE_DIRECTORIES:
        exact_fixture = responses_directory / f'keyword_search_{keywords}.json'
        variant_fixtures = sorted(responses_directory.glob(f'keyword_search_{keywords}.*.json'))
        fixture_path = exact_fixture if exact_fixture.is_file() else next(iter(variant_fixtures), None)
        if fixture_path is not None:
            return recorded_fixture_response(fixture_path, url)
    empty_result = {'Products': [], 'ProductsCount': 0, 'ExactMatches': [], 'SearchLocaleUsed': {}}
    return fake_response(200, empty_result, url, FAKE_RATE_LIMIT_HEADERS)


def fake_digikey_response(method: str, url: str, json_body: object | None) -> requests.Response:
    path = urlsplit(url).path
    if method == 'POST' and path == TOKEN_PATH:
        return fake_response(200, {'access_token': 'fake-digikey-bearer-token', 'expires_in': 599, 'token_type': 'Bearer'}, url)
    if method == 'POST' and path == KEYWORD_SEARCH_PATH:
        keywords = str((json_body or {}).get('Keywords', '')).strip()
        return keyword_search_response(keywords, url)
    if method == 'GET' and path.startswith(PRODUCT_DETAILS_PATH_PREFIX) and path.endswith(PRODUCT_DETAILS_PATH_SUFFIX):
        product_number = unquote(path[len(PRODUCT_DETAILS_PATH_PREFIX) : -len(PRODUCT_DETAILS_PATH_SUFFIX)])
        return product_details_response(product_number, url)
    return fake_response(400, {'title': f'fake DigiKey has no route for {method} {path}'}, url)


def fake_product_photo_response(method: str, url: str) -> requests.Response:
    """A streamable response (its body already read), as requests.Session.request(stream=True) would return."""
    from PIL import Image

    if method != 'GET':
        return fake_response(405, {'title': 'fake DigiKey photo host takes GET only'}, url)
    encoded = io.BytesIO()
    Image.new('RGB', FAKE_PRODUCT_PHOTO_SIZE_PIXELS, (180, 120, 40)).save(encoded, format='JPEG')
    response = requests.Response()
    response.status_code = 200
    response._content = encoded.getvalue()
    response._content_consumed = True
    response.headers = CaseInsensitiveDict(
        {'content-type': 'image/jpeg', 'content-length': str(len(response._content))}
    )
    response.url = url
    return response


def install_fake_digikey_into_requests() -> None:
    real_session_request = requests.Session.request

    def session_request_answering_digikey_from_recordings(session, method, url, *args, **kwargs):
        if urlsplit(url).hostname in DIGIKEY_API_HOSTS:
            return fake_digikey_response(method.upper(), url, kwargs.get('json'))
        if urlsplit(url).hostname in DIGIKEY_PRODUCT_PHOTO_HOSTS:
            return fake_product_photo_response(method.upper(), url)
        return real_session_request(session, method, url, *args, **kwargs)

    requests.Session.request = session_request_answering_digikey_from_recordings
