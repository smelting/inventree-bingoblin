"""The one seam between the client and the network, so tests replace it with a scripted fake."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from .errors import DigiKeyTransportError


@dataclass(frozen=True)
class HttpResponse:
    """headers keys are lower-cased; body is the raw bytes."""

    status_code: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


class HttpTransport(Protocol):
    def send(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        form_fields: Mapping[str, str] | None = None,
        json_body: object | None = None,
    ) -> HttpResponse: ...


class RequestsHttpTransport:
    """requests-backed transport; network failures become transport_error_class (DigiKeyTransportError unless the
    LCSC client passes its own) naming only the service and the exception type."""

    def __init__(
        self,
        timeout_seconds: float = 20.0,
        service_name: str = 'DigiKey',
        transport_error_class: type[Exception] = DigiKeyTransportError,
    ):
        import requests

        self._session = requests.Session()
        self._requests_exception = requests.RequestException
        self.timeout_seconds = timeout_seconds
        self.service_name = service_name
        self.transport_error_class = transport_error_class

    def send(self, method, url, headers, form_fields=None, json_body=None) -> HttpResponse:
        try:
            response = self._session.request(
                method,
                url,
                headers=dict(headers),
                data=dict(form_fields) if form_fields is not None else None,
                json=json_body,
                timeout=self.timeout_seconds,
                allow_redirects=False,
            )
        except self._requests_exception as error:
            raise self.transport_error_class(
                f'No response from {self.service_name} for {method} {url.split("?")[0]} ({type(error).__name__}).'
            ) from None
        return HttpResponse(
            status_code=response.status_code,
            body=response.content,
            headers={name.lower(): value for name, value in response.headers.items()},
        )
