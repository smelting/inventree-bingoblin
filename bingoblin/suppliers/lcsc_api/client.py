"""LCSC's public product JSON, with no key: GET LCSC_PRODUCT_DETAIL_URL?productCode=<C-number>.

Requests send a generic User-Agent naming BinGoblin and nothing about the user, go through the same HttpTransport seam
as the DigiKey client (so tests answer from recordings) and never follow a redirect.

Like the DigiKey client, one client lives per process (LcscClientProvider) and keeps its state in memory:
- an answer cache: a product, or LCSC's "no such part", is kept LCSC_ANSWER_CACHE_SECONDS, so a user stepping
  through one bag's questions asks LCSC once; failures are never cached.
- a request limit: at most LCSC_REQUESTS_PER_WINDOW requests to LCSC in any LCSC_REQUEST_WINDOW_SECONDS; past it
  the lookup fails as rate limited, naming the wait, without a request. A 429 from LCSC is rate limited too, with its
  Retry-After when given.
Every other failure is a typed error (errors.py); the caller turns each into an outcome, never into a guess.
"""

import json
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from urllib.parse import urlencode

from ... import PLUGIN_VERSION
from ..digikey_api.products import DigiKeyProduct
from ..digikey_api.transport import HttpTransport, RequestsHttpTransport
from .errors import (
    LcscMalformedResponseError,
    LcscProductNotFoundError,
    LcscRateLimitedError,
    LcscServerError,
    LcscTransportError,
)
from .products import lcsc_product_from_answer

LCSC_PRODUCT_DETAIL_URL = 'https://wmsc.lcsc.com/ftps/wm/product/detail'
LCSC_REQUEST_TIMEOUT_SECONDS = 10.0
LCSC_USER_AGENT = f'BinGoblin/{PLUGIN_VERSION} (InvenTree plugin)'
LCSC_ANSWER_CACHE_SECONDS = 15 * 60
LCSC_ANSWER_CACHE_MAXIMUM_ENTRIES = 500
LCSC_REQUESTS_PER_WINDOW = 30
LCSC_REQUEST_WINDOW_SECONDS = 60.0


def requests_transport_with_lcsc_timeout() -> HttpTransport:
    return RequestsHttpTransport(
        timeout_seconds=LCSC_REQUEST_TIMEOUT_SECONDS, service_name='LCSC', transport_error_class=LcscTransportError
    )


def _retry_after_seconds(headers) -> int | None:
    value = str(headers.get('retry-after') or '').strip()
    return int(value) if value.isdigit() else None


class LcscApiClient:
    """clock is replaceable so tests step the cache and the request limit without waiting."""

    def __init__(self, transport: HttpTransport, clock: Callable[[], float] = time.monotonic):
        self._transport = transport
        self._clock = clock
        self._lock = threading.Lock()
        self._answers: OrderedDict[str, tuple[float, DigiKeyProduct | None]] = OrderedDict()
        self._request_times: deque[float] = deque()

    def _cached_answer(self, lcsc_part_number: str, now: float) -> tuple[bool, DigiKeyProduct | None]:
        with self._lock:
            cached = self._answers.get(lcsc_part_number)
            if cached is None or now - cached[0] >= LCSC_ANSWER_CACHE_SECONDS:
                self._answers.pop(lcsc_part_number, None)
                return False, None
            return True, cached[1]

    def _remember_answer(self, lcsc_part_number: str, product: DigiKeyProduct | None, now: float) -> None:
        with self._lock:
            self._answers[lcsc_part_number] = (now, product)
            self._answers.move_to_end(lcsc_part_number)
            while len(self._answers) > LCSC_ANSWER_CACHE_MAXIMUM_ENTRIES:
                self._answers.popitem(last=False)

    def _take_request_slot(self, now: float) -> None:
        with self._lock:
            while self._request_times and now - self._request_times[0] >= LCSC_REQUEST_WINDOW_SECONDS:
                self._request_times.popleft()
            if len(self._request_times) >= LCSC_REQUESTS_PER_WINDOW:
                wait_seconds = int(LCSC_REQUEST_WINDOW_SECONDS - (now - self._request_times[0])) + 1
                raise LcscRateLimitedError(
                    f'BinGoblin asked LCSC {LCSC_REQUESTS_PER_WINDOW} times in the last '
                    f'{int(LCSC_REQUEST_WINDOW_SECONDS)} s, its own limit for LCSC.',
                    wait_seconds,
                )
            self._request_times.append(now)

    def _fetched_product(self, lcsc_part_number: str) -> DigiKeyProduct | None:
        url = f'{LCSC_PRODUCT_DETAIL_URL}?{urlencode({"productCode": lcsc_part_number})}'
        response = self._transport.send(
            'GET', url, {'Accept': 'application/json', 'User-Agent': LCSC_USER_AGENT}
        )
        if response.status_code == 429:
            raise LcscRateLimitedError(
                'LCSC answered 429: too many requests.', _retry_after_seconds(response.headers), 429
            )
        if response.status_code != 200:
            raise LcscServerError(f'LCSC answered HTTP {response.status_code}.', response.status_code)
        try:
            answer = json.loads(response.body.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise LcscMalformedResponseError('LCSC answered with something that is not JSON.', 200) from None
        try:
            product = lcsc_product_from_answer(answer)
        except LcscProductNotFoundError:
            return None
        if product.digikey_product_numbers != (lcsc_part_number,):
            raise LcscMalformedResponseError(
                f'LCSC answered the lookup of "{lcsc_part_number}" with part "{product.digikey_product_numbers[0]}".',
                200,
            )
        return product

    def product_details(self, lcsc_part_number: str) -> DigiKeyProduct:
        """LCSC's product for the part number; LcscProductNotFoundError when LCSC has none, another LcscApiError
        when the lookup failed."""
        now = self._clock()
        is_cached, product = self._cached_answer(lcsc_part_number, now)
        if not is_cached:
            self._take_request_slot(now)
            product = self._fetched_product(lcsc_part_number)
            self._remember_answer(lcsc_part_number, product, now)
        if product is None:
            raise LcscProductNotFoundError(f'LCSC has no part "{lcsc_part_number}".')
        return product


class LcscClientProvider:
    """One LcscApiClient per process, so the cache and the request limit hold across requests; transport_factory is
    replaceable so tests answer from recorded responses and never reach LCSC."""

    def __init__(self, transport_factory: Callable[[], HttpTransport] = requests_transport_with_lcsc_timeout):
        self.transport_factory = transport_factory
        self._lock = threading.Lock()
        self._client: LcscApiClient | None = None

    def client(self) -> LcscApiClient:
        with self._lock:
            if self._client is None:
                self._client = LcscApiClient(self.transport_factory())
            return self._client

    def forget_client(self) -> None:
        with self._lock:
            self._client = None


lcsc_client_provider = LcscClientProvider()
