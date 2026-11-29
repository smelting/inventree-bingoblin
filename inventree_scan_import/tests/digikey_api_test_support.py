"""Recorded DigiKey responses and a scripted transport, so DigiKey API tests never touch the network."""

import copy
import json
from dataclasses import dataclass
from pathlib import Path

from inventree_scan_import.suppliers.digikey_api.client import DigiKeyApiClient
from inventree_scan_import.suppliers.digikey_api.credentials import DigiKeyCredentials
from inventree_scan_import.suppliers.digikey_api.transport import HttpResponse

RECORDED_RESPONSES_DIRECTORY = Path(__file__).parent / 'digikey_api_responses'
FAKE_CLIENT_ID = 'test-client-id-0000'
FAKE_CLIENT_SECRET = 'test-client-secret-1111'
FAKE_BEARER_TOKEN = 'test-bearer-token-2222'
FAKE_CREDENTIALS = DigiKeyCredentials(FAKE_CLIENT_ID, FAKE_CLIENT_SECRET)


def recorded_fixture(file_stem: str) -> dict:
    return json.loads((RECORDED_RESPONSES_DIRECTORY / f'{file_stem}.json').read_text(encoding='utf-8'))


def recorded_response(file_stem: str) -> HttpResponse:
    fixture = recorded_fixture(file_stem)
    return json_response(fixture['status_code'], fixture['body'], fixture['rate_limit_headers'])


def recorded_body(file_stem: str) -> dict:
    return copy.deepcopy(recorded_fixture(file_stem)['body'])


def json_response(status_code: int, body: object, headers: dict | None = None) -> HttpResponse:
    return HttpResponse(
        status_code, json.dumps(body).encode('utf-8'), {k.lower(): v for k, v in (headers or {}).items()}
    )


def token_response(bearer_token: str = FAKE_BEARER_TOKEN, expires_in_seconds: object = 599) -> HttpResponse:
    return json_response(
        200, {'access_token': bearer_token, 'expires_in': expires_in_seconds, 'token_type': 'Bearer'}
    )


@dataclass(frozen=True)
class SentRequest:
    method: str
    url: str
    headers: dict
    form_fields: dict | None
    json_body: object | None


class ScriptedTransport:
    """Answers each request with the next scripted response and records what was sent."""

    def __init__(self, *responses: HttpResponse):
        self.remaining_responses = list(responses)
        self.sent_requests: list[SentRequest] = []

    def send(self, method, url, headers, form_fields=None, json_body=None) -> HttpResponse:
        self.sent_requests.append(
            SentRequest(method, url, dict(headers), dict(form_fields) if form_fields else None, json_body)
        )
        if not self.remaining_responses:
            raise AssertionError(f'unexpected request {method} {url}')
        return self.remaining_responses.pop(0)

    @property
    def api_requests(self) -> list[SentRequest]:
        return [each for each in self.sent_requests if not each.url.endswith('/v1/oauth2/token')]

    @property
    def token_requests(self) -> list[SentRequest]:
        return [each for each in self.sent_requests if each.url.endswith('/v1/oauth2/token')]


class ManualClock:
    def __init__(self, now_seconds: float = 1000.0):
        self.now_seconds = now_seconds

    def __call__(self) -> float:
        return self.now_seconds


def client_answering(
    *api_responses: HttpResponse, clock: ManualClock | None = None
) -> tuple[DigiKeyApiClient, ScriptedTransport]:
    """A client whose first request gets a token, then each API request the next of api_responses."""
    transport = ScriptedTransport(token_response(), *api_responses)
    return DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=clock or ManualClock()), transport
