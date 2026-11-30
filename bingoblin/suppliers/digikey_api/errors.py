"""Typed DigiKey API failures; messages carry HTTP status and DigiKey's own error text, never a secret or token."""

from .rate_limit import RateLimitStatus


class DigiKeyApiError(Exception):
    """Base class; status_code is None when no HTTP response arrived."""

    def __init__(self, message: str, status_code: int | None = None, request_id: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.request_id = request_id


class DigiKeyAuthenticationError(DigiKeyApiError):
    """Token refused (bad client id/secret), token rejected by the API, or the app is not subscribed (401/403)."""


class DigiKeyProductNotFoundError(DigiKeyApiError):
    """DigiKey answered 404 for the requested product number."""


class DigiKeyRateLimitedError(DigiKeyApiError):
    """429 (burst or daily limit); retry_after_seconds is DigiKey's Retry-After, None when absent."""

    def __init__(self, message: str, rate_limit: RateLimitStatus, request_id: str | None = None):
        super().__init__(message, 429, request_id)
        self.rate_limit = rate_limit
        self.retry_after_seconds = rate_limit.retry_after_seconds


class DigiKeyRequestRejectedError(DigiKeyApiError):
    """Any other 4xx: DigiKey judged the request invalid."""


class DigiKeyServerError(DigiKeyApiError):
    """5xx from DigiKey."""


class DigiKeyMalformedResponseError(DigiKeyApiError):
    """A 2xx whose body is not JSON or lacks a field the identity check depends on."""


class DigiKeyTransportError(DigiKeyApiError):
    """No HTTP response at all: DNS, connection, TLS or timeout failure."""
