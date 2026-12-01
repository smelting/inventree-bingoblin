"""Typed LCSC lookup failures. Each one leaves the bag unidentified: nothing is guessed from a partial answer."""


class LcscApiError(Exception):
    """Base class; status_code is None when no HTTP response arrived."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.request_id = None


class LcscProductNotFoundError(LcscApiError):
    """LCSC answered with a null result: it has no part with that number."""


class LcscRateLimitedError(LcscApiError):
    """LCSC answered 429, or this plugin's own request limit for LCSC is used up; retry_after_seconds may be None."""

    def __init__(self, message: str, retry_after_seconds: int | None, status_code: int | None = None):
        super().__init__(message, status_code)
        self.retry_after_seconds = retry_after_seconds


class LcscServerError(LcscApiError):
    """Any non-200 answer other than 429, a redirect included (LCSC sends none for a product lookup)."""


class LcscMalformedResponseError(LcscApiError):
    """A 200 whose body is not JSON, has another shape, or lacks a field the identity check depends on."""


class LcscTransportError(LcscApiError):
    """No HTTP response at all: DNS, connection, TLS or timeout failure."""
