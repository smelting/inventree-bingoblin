"""DigiKey Product Information v4 over OAuth2 client credentials (2-legged), with the bearer token cached in memory.

Token: POST {base}/v1/oauth2/token, form client_id, client_secret, grant_type=client_credentials.
API calls carry X-DIGIKEY-Client-Id, Authorization: Bearer, and the X-DIGIKEY-Locale-Site/Language/Currency headers.
Neither the client secret nor the token ever appears in an exception message or repr.

last_rate_limit is the consumption DigiKey reported on its latest successful answer (None before the first), so a
caller can leave a daily reserve. cached_keyword_search keeps successful keyword search answers for
KEYWORD_SEARCH_CACHE_SECONDS (at most KEYWORD_SEARCH_CACHE_MAXIMUM_ENTRIES, oldest dropped first), keyed by the trimmed
keywords and limit; a failure is never kept. Only the parameter fallback uses it: identifying a label always asks
DigiKey afresh.
"""

import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

from .credentials import DigiKeyCredentials
from .errors import (
    DigiKeyApiError,
    DigiKeyAuthenticationError,
    DigiKeyMalformedResponseError,
    DigiKeyProductNotFoundError,
    DigiKeyRateLimitedError,
    DigiKeyRequestRejectedError,
    DigiKeyServerError,
)
from .products import (
    DigiKeyProduct,
    KeywordSearchResult,
    digikey_product_from_json,
    keyword_search_result_from_json,
    search_locale_currency,
)
from .rate_limit import RateLimitStatus
from .transport import HttpResponse, HttpTransport

PRODUCTION_BASE_URL = 'https://api.digikey.com'
SANDBOX_BASE_URL = 'https://sandbox-api.digikey.com'
TOKEN_PATH = '/v1/oauth2/token'
PRODUCT_INFORMATION_PATH = '/products/v4/search'
TOKEN_REFRESH_MARGIN_SECONDS = 60
KEYWORD_SEARCH_PAGE_LIMIT = 50
KEYWORD_SEARCH_CACHE_SECONDS = 60 * 60
KEYWORD_SEARCH_CACHE_MAXIMUM_ENTRIES = 500


@dataclass(frozen=True)
class DigiKeyLocale:
    """Sent on every call; DigiKey falls back to its defaults (US, en, USD) for missing or invalid values."""

    site: str = 'US'
    language: str = 'en'
    currency: str = 'USD'


@dataclass(frozen=True)
class DigiKeyJsonResponse:
    """A successful API answer before parsing, as the smoke script records it."""

    status_code: int
    json_body: object
    rate_limit: RateLimitStatus


@dataclass(frozen=True)
class ProductDetailsLookup:
    product: DigiKeyProduct
    rate_limit: RateLimitStatus


@dataclass(frozen=True)
class KeywordSearchLookup:
    result: KeywordSearchResult
    rate_limit: RateLimitStatus


@dataclass(frozen=True)
class _CachedAccessToken:
    bearer_token: str
    refresh_after_monotonic_seconds: float

    def __repr__(self) -> str:
        return '_CachedAccessToken(<redacted>)'


def _json_or_none(body: bytes) -> object | None:
    try:
        return json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None


def _digikey_error_text_and_request_id(body: bytes) -> tuple[str, str | None]:
    """Reads DKProblemDetails (title/detail/correlationId), the gateway form (ErrorMessage/ErrorDetails/RequestId)
    and the OAuth form (error/error_description)."""
    error_json = _json_or_none(body)
    if not isinstance(error_json, dict):
        return '', None
    text_parts = [
        str(error_json[key])
        for key in ('title', 'detail', 'ErrorMessage', 'ErrorDetails', 'error', 'error_description')
        if error_json.get(key)
    ]
    request_id = error_json.get('correlationId') or error_json.get('RequestId')
    return ': '.join(text_parts), str(request_id) if request_id else None


class DigiKeyApiClient:
    """clock is monotonic seconds; it is injectable so token expiry is testable without waiting."""

    def __init__(
        self,
        credentials: DigiKeyCredentials,
        transport: HttpTransport,
        locale: DigiKeyLocale = DigiKeyLocale(),
        account_id: str | None = None,
        base_url: str = PRODUCTION_BASE_URL,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._credentials = credentials
        self._transport = transport
        self._locale = locale
        self._account_id = account_id
        self._base_url = base_url.rstrip('/')
        self._clock = clock
        self._cached_access_token: _CachedAccessToken | None = None
        self.last_rate_limit: RateLimitStatus | None = None
        self._keyword_search_answers: OrderedDict[tuple[str, int], tuple[float, KeywordSearchLookup]] = OrderedDict()
        self._keyword_search_answers_lock = threading.Lock()

    def __repr__(self) -> str:
        return f'DigiKeyApiClient(base_url={self._base_url!r}, locale={self._locale!r})'

    def _redacted(self, text: str) -> str:
        for secret in (
            self._credentials.client_secret,
            self._credentials.client_id,
            self._cached_access_token.bearer_token if self._cached_access_token else None,
        ):
            if secret:
                text = text.replace(secret, '<redacted>')
        return text

    def _raise_for_failure(self, response: HttpResponse, what: str) -> None:
        if 200 <= response.status_code < 300:
            return
        digikey_text, request_id = _digikey_error_text_and_request_id(response.body)
        message = self._redacted(
            f'DigiKey {what} failed with HTTP {response.status_code}'
            + (f' ({digikey_text})' if digikey_text else '')
        )
        status_code = response.status_code
        if status_code == 429:
            rate_limit = RateLimitStatus.from_lowercased_headers(response.headers)
            self.last_rate_limit = rate_limit
            retry_hint = (
                f'; retry after {rate_limit.retry_after_seconds} s'
                if rate_limit.retry_after_seconds is not None
                else ''
            )
            raise DigiKeyRateLimitedError(message + retry_hint + '.', rate_limit, request_id)
        error_class: type[DigiKeyApiError]
        if status_code in (401, 403):
            error_class = DigiKeyAuthenticationError
        elif status_code == 404:
            error_class = DigiKeyProductNotFoundError
        elif status_code >= 500:
            error_class = DigiKeyServerError
        elif status_code == 400 and what == 'token request':
            error_class = DigiKeyAuthenticationError
        else:
            error_class = DigiKeyRequestRejectedError
        raise error_class(message + '.', status_code, request_id)

    def _bearer_token(self) -> str:
        now = self._clock()
        if self._cached_access_token and now < self._cached_access_token.refresh_after_monotonic_seconds:
            return self._cached_access_token.bearer_token
        self._cached_access_token = None
        response = self._transport.send(
            'POST',
            self._base_url + TOKEN_PATH,
            {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'},
            form_fields={
                'client_id': self._credentials.client_id,
                'client_secret': self._credentials.client_secret,
                'grant_type': 'client_credentials',
            },
        )
        self._raise_for_failure(response, 'token request')
        token_json = _json_or_none(response.body)
        if not isinstance(token_json, dict):
            raise DigiKeyMalformedResponseError(
                'DigiKey token response is not a JSON object.', response.status_code
            )
        bearer_token = token_json.get('access_token')
        expires_in_seconds = token_json.get('expires_in')
        if not isinstance(bearer_token, str) or not bearer_token:
            raise DigiKeyMalformedResponseError(
                'DigiKey token response has no access_token.', response.status_code
            )
        if isinstance(expires_in_seconds, str) and expires_in_seconds.isdigit():
            expires_in_seconds = int(expires_in_seconds)
        if (
            isinstance(expires_in_seconds, bool)
            or not isinstance(expires_in_seconds, int)
            or expires_in_seconds <= 0
        ):
            raise DigiKeyMalformedResponseError(
                'DigiKey token response has no positive expires_in.', response.status_code
            )
        refresh_margin = min(TOKEN_REFRESH_MARGIN_SECONDS, expires_in_seconds // 2)
        self._cached_access_token = _CachedAccessToken(bearer_token, now + expires_in_seconds - refresh_margin)
        return bearer_token

    def _api_headers(self, bearer_token: str) -> dict[str, str]:
        headers = {
            'X-DIGIKEY-Client-Id': self._credentials.client_id,
            'Authorization': f'Bearer {bearer_token}',
            'X-DIGIKEY-Locale-Site': self._locale.site,
            'X-DIGIKEY-Locale-Language': self._locale.language,
            'X-DIGIKEY-Locale-Currency': self._locale.currency,
            'Accept': 'application/json',
        }
        if self._account_id:
            headers['X-DIGIKEY-Account-Id'] = self._account_id
        return headers

    def _send_api_request(
        self, method: str, url: str, what: str, json_body: object | None = None
    ) -> DigiKeyJsonResponse:
        """A 401 discards the cached token and retries once, since DigiKey may revoke a token before expires_in."""
        response = None
        for _ in range(2):
            response = self._transport.send(
                method, url, self._api_headers(self._bearer_token()), json_body=json_body
            )
            if response.status_code != 401:
                break
            self._cached_access_token = None
        self._raise_for_failure(response, what)
        response_json = _json_or_none(response.body)
        if response_json is None:
            raise DigiKeyMalformedResponseError(
                f'DigiKey {what} answered with a body that is not JSON.', response.status_code
            )
        rate_limit = RateLimitStatus.from_lowercased_headers(response.headers)
        self.last_rate_limit = rate_limit
        return DigiKeyJsonResponse(response.status_code, response_json, rate_limit)

    def product_details_json(self, product_number: str, manufacturer_id: int | None = None) -> DigiKeyJsonResponse:
        """product_number is a DigiKey part number or an MPN; it is percent-encoded whole ('/', '#' included)."""
        url = f'{self._base_url}{PRODUCT_INFORMATION_PATH}/{quote(product_number.strip(), safe="")}/productdetails'
        if manufacturer_id is not None:
            url += f'?manufacturerId={manufacturer_id}'
        return self._send_api_request('GET', url, f'product details for "{product_number.strip()}"')

    def keyword_search_json(self, keywords: str, limit: int = KEYWORD_SEARCH_PAGE_LIMIT) -> DigiKeyJsonResponse:
        return self._send_api_request(
            'POST',
            f'{self._base_url}{PRODUCT_INFORMATION_PATH}/keyword',
            f'keyword search for "{keywords.strip()}"',
            json_body={'Keywords': keywords.strip(), 'Limit': limit, 'Offset': 0},
        )

    def product_details(self, product_number: str, manufacturer_id: int | None = None) -> ProductDetailsLookup:
        raw = self.product_details_json(product_number, manufacturer_id)
        if not isinstance(raw.json_body, dict) or 'Product' not in raw.json_body:
            raise DigiKeyMalformedResponseError(
                'DigiKey product details response has no Product.', raw.status_code
            )
        return ProductDetailsLookup(
            digikey_product_from_json(raw.json_body['Product'], search_locale_currency(raw.json_body)), raw.rate_limit
        )

    def keyword_search(self, keywords: str, limit: int = KEYWORD_SEARCH_PAGE_LIMIT) -> KeywordSearchLookup:
        raw = self.keyword_search_json(keywords, limit)
        return KeywordSearchLookup(keyword_search_result_from_json(raw.json_body), raw.rate_limit)

    def cached_keyword_search_or_none(self, keywords: str, limit: int = KEYWORD_SEARCH_PAGE_LIMIT) -> KeywordSearchLookup | None:
        """The kept answer for these keywords while it is fresh, else None; never asks DigiKey."""
        key = (keywords.strip(), limit)
        with self._keyword_search_answers_lock:
            kept = self._keyword_search_answers.get(key)
            if kept is None:
                return None
            kept_at, lookup = kept
            if self._clock() - kept_at > KEYWORD_SEARCH_CACHE_SECONDS:
                del self._keyword_search_answers[key]
                return None
            return lookup

    def cached_keyword_search(self, keywords: str, limit: int = KEYWORD_SEARCH_PAGE_LIMIT) -> KeywordSearchLookup:
        """keyword_search, answered from the kept answer while it is fresh."""
        kept = self.cached_keyword_search_or_none(keywords, limit)
        if kept is not None:
            return kept
        lookup = self.keyword_search(keywords, limit)
        with self._keyword_search_answers_lock:
            self._keyword_search_answers[(keywords.strip(), limit)] = (self._clock(), lookup)
            while len(self._keyword_search_answers) > KEYWORD_SEARCH_CACHE_MAXIMUM_ENTRIES:
                self._keyword_search_answers.popitem(last=False)
        return lookup
