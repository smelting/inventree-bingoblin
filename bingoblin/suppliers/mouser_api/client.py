"""Mouser's Search API, v1 search by part number: POST MOUSER_PART_NUMBER_SEARCH_URL?apiKey=<key> with
{"SearchByPartRequest": {"mouserPartNumber": "<text>", "partSearchOptions": "Exact"}}. The one text is matched exactly
against both Mouser part numbers and manufacturer part numbers, so the same request looks up a Mouser part number and
searches a manufacturer part number.

The API key travels only in the query string, which no error message, log line or exception ever contains (the
transport names only the URL before "?"), and an error text Mouser sends back has the key blanked out.

Like the LCSC client, one client lives per process (MouserClientProvider) and keeps its state in memory:
- an answer cache: Mouser's parts for a searched text are kept MOUSER_ANSWER_CACHE_SECONDS, so a user stepping through
  one bag's questions asks Mouser once; failures are never cached.
- request limits: Mouser allows 30 calls a minute and 1,000 a day per key. At most MOUSER_REQUESTS_PER_MINUTE requests
  in any 60 s and MOUSER_REQUESTS_PER_DAY in any 24 h are sent; past either the lookup fails as rate limited, naming
  the wait, without a request. A 429 from Mouser is rate limited too.
MouserLookupClient binds the key and gives the two calls the shared label lookup makes (product_details,
keyword_search). Every failure is a typed error (errors.py); the caller turns each into an outcome, never into a guess.
"""

import json
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlencode

from ... import PLUGIN_VERSION
from ..digikey_api.products import DigiKeyProduct, KeywordSearchResult
from ..digikey_api.transport import HttpTransport, RequestsHttpTransport
from .errors import (
    MouserApiKeyNotSetError,
    MouserAuthenticationError,
    MouserMalformedResponseError,
    MouserProductNotFoundError,
    MouserRateLimitedError,
    MouserRequestRejectedError,
    MouserServerError,
    MouserTransportError,
)
from .products import MouserSearchAnswer, mouser_search_answer_from_json

MOUSER_PART_NUMBER_SEARCH_URL = 'https://api.mouser.com/api/v1/search/partnumber'
MOUSER_REQUEST_TIMEOUT_SECONDS = 15.0
MOUSER_USER_AGENT = f'BinGoblin/{PLUGIN_VERSION} (InvenTree plugin)'
MOUSER_ANSWER_CACHE_SECONDS = 60 * 60
MOUSER_ANSWER_CACHE_MAXIMUM_ENTRIES = 500
MOUSER_REQUESTS_PER_MINUTE = 30
MOUSER_MINUTE_WINDOW_SECONDS = 60.0
MOUSER_REQUESTS_PER_DAY = 1000
MOUSER_DAY_WINDOW_SECONDS = 24 * 60 * 60.0
MOUSER_EXACT_SEARCH_OPTION = 'Exact'
MOUSER_KEY_ERROR_WORDS = ('api key', 'apikey', 'unique identifier', 'invalididentifier', 'unauthorized')
MOUSER_LIMIT_ERROR_WORDS = ('too many', 'exceeded', 'maximum calls', 'rate limit')
BLANKED_API_KEY = '***'


def requests_transport_with_mouser_timeout() -> HttpTransport:
    return RequestsHttpTransport(
        timeout_seconds=MOUSER_REQUEST_TIMEOUT_SECONDS, service_name='Mouser', transport_error_class=MouserTransportError
    )


def _retry_after_seconds(headers) -> int | None:
    value = str(headers.get('retry-after') or '').strip()
    return int(value) if value.isdigit() else None


def _error_entry_text(entry: object) -> str:
    if not isinstance(entry, dict):
        return str(entry)
    return ' '.join(
        str(entry.get(key)) for key in ('Code', 'Message', 'ResourceKey', 'PropertyName') if entry.get(key)
    )


@dataclass(frozen=True)
class _RequestWindow:
    limit: int
    seconds: float
    description: str


class MouserApiClient:
    """clock is replaceable so tests step the cache and the request limits without waiting."""

    def __init__(self, transport: HttpTransport, clock: Callable[[], float] = time.monotonic):
        self._transport = transport
        self._clock = clock
        self._lock = threading.Lock()
        self._answers: OrderedDict[str, tuple[float, MouserSearchAnswer]] = OrderedDict()
        self._windows = (
            (_RequestWindow(MOUSER_REQUESTS_PER_MINUTE, MOUSER_MINUTE_WINDOW_SECONDS, 'minute'), deque()),
            (_RequestWindow(MOUSER_REQUESTS_PER_DAY, MOUSER_DAY_WINDOW_SECONDS, '24 hours'), deque()),
        )

    def _cached_answer(self, searched_text: str, now: float) -> MouserSearchAnswer | None:
        with self._lock:
            cached = self._answers.get(searched_text)
            if cached is None or now - cached[0] >= MOUSER_ANSWER_CACHE_SECONDS:
                self._answers.pop(searched_text, None)
                return None
            return cached[1]

    def _remember_answer(self, searched_text: str, answer: MouserSearchAnswer, now: float) -> None:
        with self._lock:
            self._answers[searched_text] = (now, answer)
            self._answers.move_to_end(searched_text)
            while len(self._answers) > MOUSER_ANSWER_CACHE_MAXIMUM_ENTRIES:
                self._answers.popitem(last=False)

    def _take_request_slot(self, now: float) -> None:
        with self._lock:
            for window, request_times in self._windows:
                while request_times and now - request_times[0] >= window.seconds:
                    request_times.popleft()
                if len(request_times) >= window.limit:
                    wait_seconds = int(window.seconds - (now - request_times[0])) + 1
                    raise MouserRateLimitedError(
                        f'BinGoblin asked Mouser {window.limit} times in the last {window.description}, its own '
                        'limit for Mouser (Mouser allows 30 calls a minute and 1,000 a day).',
                        wait_seconds,
                    )
            for _, request_times in self._windows:
                request_times.append(now)

    def _fetched_answer(self, searched_text: str, api_key: str) -> MouserSearchAnswer:
        url = f'{MOUSER_PART_NUMBER_SEARCH_URL}?{urlencode({"apiKey": api_key})}'
        response = self._transport.send(
            'POST',
            url,
            {'Accept': 'application/json', 'Content-Type': 'application/json', 'User-Agent': MOUSER_USER_AGENT},
            json_body={
                'SearchByPartRequest': {
                    'mouserPartNumber': searched_text,
                    'partSearchOptions': MOUSER_EXACT_SEARCH_OPTION,
                }
            },
        )
        if response.status_code == 429:
            raise MouserRateLimitedError(
                'Mouser answered 429: too many requests.', _retry_after_seconds(response.headers), 429
            )
        if response.status_code in (401, 403):
            raise MouserAuthenticationError(f'Mouser answered HTTP {response.status_code}.', response.status_code)
        if response.status_code != 200:
            raise MouserServerError(f'Mouser answered HTTP {response.status_code}.', response.status_code)
        try:
            answer = json.loads(response.body.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise MouserMalformedResponseError('Mouser answered with something that is not JSON.', 200) from None
        self._raise_for_reported_errors(answer, api_key)
        return mouser_search_answer_from_json(answer)

    @staticmethod
    def _raise_for_reported_errors(answer: object, api_key: str) -> None:
        errors = answer.get('Errors') if isinstance(answer, dict) else None
        if not errors:
            return
        if not isinstance(errors, list):
            raise MouserMalformedResponseError('Mouser product data is malformed: Errors is not a list.', 200)
        text = '; '.join(_error_entry_text(each) for each in errors).replace(api_key, BLANKED_API_KEY)
        folded = text.casefold()
        if any(word in folded for word in MOUSER_KEY_ERROR_WORDS):
            raise MouserAuthenticationError(f'Mouser refused the API key: {text}', 200)
        if any(word in folded for word in MOUSER_LIMIT_ERROR_WORDS):
            raise MouserRateLimitedError(f'Mouser reports a request limit: {text}', None, 200)
        raise MouserRequestRejectedError(f'Mouser rejected the search: {text}', 200)

    def search(self, searched_text: str, api_key: str | None) -> MouserSearchAnswer:
        """Mouser's parts whose Mouser part number or manufacturer part number is exactly searched_text."""
        if not (api_key or '').strip():
            raise MouserApiKeyNotSetError('No Mouser Search API key is set.')
        searched_text = searched_text.strip()
        now = self._clock()
        answer = self._cached_answer(searched_text, now)
        if answer is None:
            self._take_request_slot(now)
            answer = self._fetched_answer(searched_text, api_key.strip())
            self._remember_answer(searched_text, answer, now)
        return answer


@dataclass(frozen=True)
class MouserProductDetailsLookup:
    product: DigiKeyProduct
    rate_limit: None = None


@dataclass(frozen=True)
class MouserKeywordSearchLookup:
    result: KeywordSearchResult
    rate_limit: None = None


class MouserLookupClient:
    """The shared label lookup's client for one Mouser key (suppliers/digikey_api/label_lookup.py)."""

    def __init__(self, client: MouserApiClient, api_key: str | None):
        self._client = client
        self._api_key = api_key

    def product_details(self, mouser_part_number: str) -> MouserProductDetailsLookup:
        """The part whose Mouser part number is exactly mouser_part_number; MouserProductNotFoundError otherwise."""
        wanted = mouser_part_number.strip()
        answer = self._client.search(wanted, self._api_key)
        product = next((each for each in answer.products if each.digikey_product_numbers == (wanted,)), None)
        if product is None:
            raise MouserProductNotFoundError(f'Mouser has no part "{wanted}".')
        return MouserProductDetailsLookup(product)

    def keyword_search(self, manufacturer_part_number: str) -> MouserKeywordSearchLookup:
        answer = self._client.search(manufacturer_part_number, self._api_key)
        return MouserKeywordSearchLookup(KeywordSearchResult(answer.products, (), answer.number_of_result))


class MouserClientProvider:
    """One MouserApiClient per process, so the cache and the request limits hold across requests; transport_factory is
    replaceable so tests answer from hand-written responses and never reach Mouser."""

    def __init__(self, transport_factory: Callable[[], HttpTransport] = requests_transport_with_mouser_timeout):
        self.transport_factory = transport_factory
        self._lock = threading.Lock()
        self._client: MouserApiClient | None = None

    def client(self) -> MouserApiClient:
        with self._lock:
            if self._client is None:
                self._client = MouserApiClient(self.transport_factory())
            return self._client

    def lookup_client(self, api_key: str | None) -> MouserLookupClient:
        return MouserLookupClient(self.client(), api_key)

    def forget_client(self) -> None:
        with self._lock:
            self._client = None


mouser_client_provider = MouserClientProvider()
