"""Typed Mouser lookup failures. Each one leaves the bag unidentified: nothing is guessed from a partial answer."""


class MouserApiError(Exception):
    """Base class; status_code is None when no HTTP response arrived. No message ever contains the API key."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.request_id = None


class MouserApiKeyNotSetError(MouserApiError):
    """No Mouser Search API key is set, so no request was made."""


class MouserProductNotFoundError(MouserApiError):
    """Mouser has no part with exactly that Mouser part number."""


class MouserAuthenticationError(MouserApiError):
    """Mouser refused the API key (401 or 403, or an Errors entry about the key)."""


class MouserRateLimitedError(MouserApiError):
    """Mouser answered 429, or this plugin's own per-minute or per-day limit for Mouser is used up."""

    def __init__(self, message: str, retry_after_seconds: int | None, status_code: int | None = None):
        super().__init__(message, status_code)
        self.retry_after_seconds = retry_after_seconds


class MouserRequestRejectedError(MouserApiError):
    """A 200 whose Errors list says the request was invalid (other than the key)."""


class MouserServerError(MouserApiError):
    """Any non-200 answer other than 401, 403 and 429, a redirect included."""


class MouserMalformedResponseError(MouserApiError):
    """A 200 whose body is not JSON, has another shape, or lacks a field the identity check depends on."""


class MouserTransportError(MouserApiError):
    """No HTTP response at all: DNS, connection, TLS or timeout failure."""
