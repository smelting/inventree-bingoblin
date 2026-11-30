"""One DigiKeyApiClient per process, so its bearer token is reused across requests; rebuilt when credentials change.

The locale is fixed at US / en / USD and no account ID is sent (milestone 2 decisions 3 and 4).
"""

import threading
from collections.abc import Callable

from .client import DigiKeyApiClient, DigiKeyLocale
from .credentials import DigiKeyCredentials
from .transport import HttpTransport, RequestsHttpTransport

DIGIKEY_REQUEST_TIMEOUT_SECONDS = 10.0
US_ENGLISH_DOLLARS = DigiKeyLocale(site='US', language='en', currency='USD')


def requests_transport_with_lookup_timeout() -> HttpTransport:
    return RequestsHttpTransport(timeout_seconds=DIGIKEY_REQUEST_TIMEOUT_SECONDS)


class DigiKeyClientProvider:
    """transport_factory is replaceable so tests answer from recorded responses and never reach DigiKey."""

    def __init__(self, transport_factory: Callable[[], HttpTransport] = requests_transport_with_lookup_timeout):
        self.transport_factory = transport_factory
        self._lock = threading.Lock()
        self._client: DigiKeyApiClient | None = None
        self._client_credentials: DigiKeyCredentials | None = None

    def client_for(self, credentials: DigiKeyCredentials) -> DigiKeyApiClient:
        with self._lock:
            if self._client is None or self._client_credentials != credentials:
                self._client = DigiKeyApiClient(credentials, self.transport_factory(), US_ENGLISH_DOLLARS)
                self._client_credentials = credentials
            return self._client

    def forget_client(self) -> None:
        with self._lock:
            self._client = None
            self._client_credentials = None


digikey_client_provider = DigiKeyClientProvider()
