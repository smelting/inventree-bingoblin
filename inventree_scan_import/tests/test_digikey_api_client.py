"""DigiKey API client: token caching, request shape, typed errors, parsing and secret hygiene; no network."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from inventree_scan_import.suppliers.digikey_api.client import DigiKeyApiClient, DigiKeyLocale
from inventree_scan_import.suppliers.digikey_api.credentials import (
    digikey_credentials_from_dotenv_file,
    parse_dotenv_text,
)
from inventree_scan_import.suppliers.digikey_api.errors import (
    DigiKeyAuthenticationError,
    DigiKeyMalformedResponseError,
    DigiKeyProductNotFoundError,
    DigiKeyRateLimitedError,
    DigiKeyRequestRejectedError,
    DigiKeyServerError,
)
from inventree_scan_import.suppliers.digikey_api.fixture_scrubbing import scrubbed_for_fixture
from inventree_scan_import.suppliers.digikey_api.transport import HttpResponse
from inventree_scan_import.tests.digikey_api_test_support import (
    FAKE_BEARER_TOKEN,
    FAKE_CLIENT_ID,
    FAKE_CLIENT_SECRET,
    FAKE_CREDENTIALS,
    ManualClock,
    ScriptedTransport,
    client_answering,
    json_response,
    recorded_body,
    recorded_response,
    token_response,
)

PRODUCT_33R0 = 'product_details_RMCF0805FT33R0CT-ND'
GATEWAY_BURST_LIMIT_BODY = {
    'ErrorResponseVersion': '3.0.0.0',
    'StatusCode': 429,
    'ErrorMessage': 'BurstLimit exceeded',
    'ErrorDetails': 'Please try again after the number of seconds in the Retry-After header',
    'RequestId': 'request-1',
    'ValidationErrors': [],
}


class AccessTokenCachingTest(unittest.TestCase):
    def test_token_request_is_client_credentials_form_post(self):
        client, transport = client_answering(recorded_response(PRODUCT_33R0))
        client.product_details('RMCF0805FT33R0CT-ND')
        token_request = transport.token_requests[0]
        self.assertEqual(token_request.method, 'POST')
        self.assertEqual(token_request.url, 'https://api.digikey.com/v1/oauth2/token')
        self.assertEqual(
            token_request.form_fields,
            {'client_id': FAKE_CLIENT_ID, 'client_secret': FAKE_CLIENT_SECRET, 'grant_type': 'client_credentials'},
        )

    def test_one_token_serves_calls_until_shortly_before_expiry(self):
        clock = ManualClock(1000.0)
        transport = ScriptedTransport(
            token_response('first-token', 599),
            *[recorded_response(PRODUCT_33R0)] * 2,
            token_response('second-token', 599),
            recorded_response(PRODUCT_33R0),
        )
        client = DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=clock)
        client.product_details('RMCF0805FT33R0CT-ND')
        clock.now_seconds += 599 - 60 - 1
        client.product_details('RMCF0805FT33R0CT-ND')
        self.assertEqual(len(transport.token_requests), 1)
        clock.now_seconds += 1
        client.product_details('RMCF0805FT33R0CT-ND')
        self.assertEqual(len(transport.token_requests), 2)
        self.assertEqual(
            [each.headers['Authorization'] for each in transport.api_requests],
            ['Bearer first-token', 'Bearer first-token', 'Bearer second-token'],
        )

    def test_short_lived_token_refreshes_at_half_its_lifetime(self):
        clock = ManualClock(0.0)
        transport = ScriptedTransport(
            token_response('short', 30),
            recorded_response(PRODUCT_33R0),
            token_response('next', 30),
            recorded_response(PRODUCT_33R0),
        )
        client = DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=clock)
        client.product_details('RMCF0805FT33R0CT-ND')
        clock.now_seconds = 15
        client.product_details('RMCF0805FT33R0CT-ND')
        self.assertEqual(len(transport.token_requests), 2)

    def test_api_401_discards_token_and_retries_once(self):
        transport = ScriptedTransport(
            token_response('revoked'),
            json_response(401, {'ErrorMessage': 'The Bearer token is invalid'}),
            token_response('fresh'),
            recorded_response(PRODUCT_33R0),
        )
        client = DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=ManualClock())
        self.assertEqual(
            client.product_details('RMCF0805FT33R0CT-ND').product.manufacturer_product_number, 'RMCF0805FT33R0'
        )
        self.assertEqual(transport.api_requests[-1].headers['Authorization'], 'Bearer fresh')

    def test_api_401_twice_is_authentication_error(self):
        unauthorized = json_response(401, {'ErrorMessage': 'The Bearer token is invalid'})
        transport = ScriptedTransport(token_response(), unauthorized, token_response(), unauthorized)
        client = DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=ManualClock())
        with self.assertRaises(DigiKeyAuthenticationError) as raised:
            client.product_details('RMCF0805FT33R0CT-ND')
        self.assertEqual(raised.exception.status_code, 401)
        self.assertIn('The Bearer token is invalid', str(raised.exception))


class RequestShapeTest(unittest.TestCase):
    def test_product_details_headers_and_locale(self):
        transport = ScriptedTransport(token_response(), recorded_response(PRODUCT_33R0))
        client = DigiKeyApiClient(
            FAKE_CREDENTIALS, transport, DigiKeyLocale('CA', 'fr', 'CAD'), clock=ManualClock()
        )
        client.product_details('RMCF0805FT33R0CT-ND')
        request = transport.api_requests[0]
        self.assertEqual(request.method, 'GET')
        self.assertEqual(
            request.url, 'https://api.digikey.com/products/v4/search/RMCF0805FT33R0CT-ND/productdetails'
        )
        self.assertEqual(request.headers['X-DIGIKEY-Client-Id'], FAKE_CLIENT_ID)
        self.assertEqual(request.headers['Authorization'], f'Bearer {FAKE_BEARER_TOKEN}')
        self.assertEqual(
            (
                request.headers['X-DIGIKEY-Locale-Site'],
                request.headers['X-DIGIKEY-Locale-Language'],
                request.headers['X-DIGIKEY-Locale-Currency'],
            ),
            ('CA', 'fr', 'CAD'),
        )
        self.assertNotIn('X-DIGIKEY-Account-Id', request.headers)

    def test_account_id_header_only_when_configured(self):
        transport = ScriptedTransport(token_response(), recorded_response(PRODUCT_33R0))
        DigiKeyApiClient(FAKE_CREDENTIALS, transport, account_id='42', clock=ManualClock()).product_details('X-ND')
        self.assertEqual(transport.api_requests[0].headers['X-DIGIKEY-Account-Id'], '42')

    def test_part_number_is_percent_encoded_whole(self):
        client, transport = client_answering(recorded_response(PRODUCT_33R0))
        client.product_details(' IRF540N#PBF/AB ', manufacturer_id=738)
        self.assertEqual(
            transport.api_requests[0].url,
            'https://api.digikey.com/products/v4/search/IRF540N%23PBF%2FAB/productdetails?manufacturerId=738',
        )

    def test_keyword_search_posts_keywords(self):
        client, transport = client_answering(recorded_response('keyword_search_RMCF0805FT33R0'))
        result = client.keyword_search('RMCF0805FT33R0').result
        request = transport.api_requests[0]
        self.assertEqual(
            (request.method, request.url), ('POST', 'https://api.digikey.com/products/v4/search/keyword')
        )
        self.assertEqual(request.json_body, {'Keywords': 'RMCF0805FT33R0', 'Limit': 50, 'Offset': 0})
        self.assertEqual((result.products_count, len(result.products), len(result.exact_matches)), (1, 1, 1))


class TypedErrorTest(unittest.TestCase):
    def assert_api_error(self, response: HttpResponse, error_class: type) -> Exception:
        client, _ = client_answering(response)
        with self.assertRaises(error_class) as raised:
            client.product_details('RMCF0805FT33R0CT-ND')
        return raised.exception

    def test_recorded_404_is_not_found_with_digikey_detail(self):
        error = self.assert_api_error(
            recorded_response('product_details_NOSUCHPART-XYZ123-ND'), DigiKeyProductNotFoundError
        )
        self.assertEqual(error.status_code, 404)
        self.assertIn('Requested Product nosuchpart-xyz123-nd Not Found', str(error))

    def test_429_carries_retry_after_and_rate_limit_headers(self):
        error = self.assert_api_error(
            json_response(
                429,
                GATEWAY_BURST_LIMIT_BODY,
                {
                    'Retry-After': '17',
                    'X-BurstLimit-Limit': '120',
                    'X-BurstLimit-Remaining': '0',
                    'X-RateLimit-Limit': '1000',
                    'X-RateLimit-Remaining': '900',
                },
            ),
            DigiKeyRateLimitedError,
        )
        self.assertEqual(error.retry_after_seconds, 17)
        self.assertEqual((error.rate_limit.burst_limit_per_minute, error.rate_limit.burst_remaining), (120, 0))
        self.assertEqual((error.rate_limit.daily_limit, error.rate_limit.daily_remaining), (1000, 900))
        self.assertEqual(error.request_id, 'request-1')
        self.assertIn('BurstLimit exceeded', str(error))

    def test_429_without_retry_after(self):
        error = self.assert_api_error(json_response(429, {}), DigiKeyRateLimitedError)
        self.assertIsNone(error.retry_after_seconds)

    def test_server_errors(self):
        for status_code in (500, 502, 503):
            with self.subTest(status_code=status_code):
                error = self.assert_api_error(
                    json_response(status_code, {'title': 'Service Unavailable'}), DigiKeyServerError
                )
                self.assertEqual(error.status_code, status_code)

    def test_403_is_authentication_error(self):
        self.assert_api_error(json_response(403, {'title': 'Forbidden'}), DigiKeyAuthenticationError)

    def test_other_4xx_is_request_rejected(self):
        self.assert_api_error(json_response(400, {'title': 'Bad Request'}), DigiKeyRequestRejectedError)

    def test_token_endpoint_refusal_is_authentication_error(self):
        for status_code in (400, 401):
            with self.subTest(status_code=status_code):
                transport = ScriptedTransport(
                    json_response(
                        status_code,
                        {'error': 'invalid_client', 'error_description': 'Client authentication failed'},
                    )
                )
                client = DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=ManualClock())
                with self.assertRaises(DigiKeyAuthenticationError) as raised:
                    client.product_details('RMCF0805FT33R0CT-ND')
                self.assertIn('invalid_client', str(raised.exception))
                self.assertEqual(transport.api_requests, [])

    def test_token_endpoint_rate_limit(self):
        transport = ScriptedTransport(json_response(429, GATEWAY_BURST_LIMIT_BODY, {'Retry-After': '5'}))
        with self.assertRaises(DigiKeyRateLimitedError) as raised:
            DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=ManualClock()).product_details('X-ND')
        self.assertEqual(raised.exception.retry_after_seconds, 5)

    def test_malformed_token_responses(self):
        for response in (
            HttpResponse(200, b'<html>not json</html>'),
            json_response(200, {'expires_in': 599}),
            json_response(200, {'access_token': 'token', 'expires_in': 0}),
            json_response(200, {'access_token': 'token'}),
            json_response(200, {'access_token': 'token', 'expires_in': True}),
        ):
            with self.subTest(body=response.body):
                client = DigiKeyApiClient(FAKE_CREDENTIALS, ScriptedTransport(response), clock=ManualClock())
                with self.assertRaises(DigiKeyMalformedResponseError):
                    client.product_details('X-ND')

    def test_malformed_product_responses(self):
        product_without_mpn = recorded_body(PRODUCT_33R0)
        del product_without_mpn['Product']['ManufacturerProductNumber']
        product_without_manufacturer_id = recorded_body(PRODUCT_33R0)
        del product_without_manufacturer_id['Product']['Manufacturer']['Id']
        variation_without_number = recorded_body(PRODUCT_33R0)
        del variation_without_number['Product']['ProductVariations'][1]['DigiKeyProductNumber']
        variations_not_a_list = recorded_body(PRODUCT_33R0)
        variations_not_a_list['Product']['ProductVariations'] = 'RMCF0805FT33R0CT-ND'
        for response in (
            HttpResponse(200, b'not json'),
            json_response(200, {'SearchLocaleUsed': {}}),
            json_response(200, product_without_mpn),
            json_response(200, product_without_manufacturer_id),
            json_response(200, variation_without_number),
            json_response(200, variations_not_a_list),
        ):
            with self.subTest(body=response.body[:80]):
                self.assert_api_error(response, DigiKeyMalformedResponseError)


class SecretHygieneTest(unittest.TestCase):
    def test_echoed_secrets_are_redacted_from_error_messages(self):
        transport = ScriptedTransport(
            json_response(
                401,
                {
                    'error': 'invalid_client',
                    'error_description': f'bad secret {FAKE_CLIENT_SECRET} for {FAKE_CLIENT_ID}',
                },
            )
        )
        with self.assertRaises(DigiKeyAuthenticationError) as raised:
            DigiKeyApiClient(FAKE_CREDENTIALS, transport, clock=ManualClock()).product_details('X-ND')
        self.assertNotIn(FAKE_CLIENT_SECRET, str(raised.exception))
        self.assertNotIn(FAKE_CLIENT_ID, str(raised.exception))

    def test_echoed_bearer_token_is_redacted(self):
        client, _ = client_answering(
            json_response(400, {'detail': f'Authorization Bearer {FAKE_BEARER_TOKEN} rejected'})
        )
        with self.assertRaises(DigiKeyRequestRejectedError) as raised:
            client.product_details('X-ND')
        self.assertNotIn(FAKE_BEARER_TOKEN, str(raised.exception))

    def test_reprs_show_no_credential_or_token(self):
        client, _ = client_answering(recorded_response(PRODUCT_33R0))
        client.product_details('RMCF0805FT33R0CT-ND')
        for text in (repr(client), repr(FAKE_CREDENTIALS), repr(vars(client))):
            for secret in (FAKE_CLIENT_SECRET, FAKE_BEARER_TOKEN):
                self.assertNotIn(secret, text)


class RecordedProductParsingTest(unittest.TestCase):
    def test_live_product_details_fields(self):
        client, _ = client_answering(recorded_response(PRODUCT_33R0))
        lookup = client.product_details('RMCF0805FT33R0CT-ND')
        product = lookup.product
        self.assertEqual(
            (product.manufacturer.manufacturer_id, product.manufacturer.name), (738, 'Stackpole Electronics Inc')
        )
        self.assertEqual(product.manufacturer_product_number, 'RMCF0805FT33R0')
        self.assertEqual(product.product_description, 'RES 33 OHM 1% 1/8W 0805')
        self.assertEqual(product.datasheet_url, 'https://www.seielect.com/catalog/SEI-RMCF_RMCP.pdf')
        self.assertEqual(product.product_status_text, 'Active')
        self.assertFalse(product.is_discontinued or product.is_end_of_life)
        self.assertEqual(
            product.digikey_product_numbers,
            ('RMCF0805FT33R0TR-ND', 'RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0DKR-ND'),
        )
        self.assertEqual(product.variations[1].package_type_name, 'Cut Tape (CT)')
        self.assertEqual((lookup.rate_limit.daily_limit, lookup.rate_limit.daily_remaining), (1000, 963))
        self.assertIsNone(lookup.rate_limit.burst_remaining)


class DotenvCredentialsTest(unittest.TestCase):
    def test_parser_handles_comments_quotes_and_export(self):
        self.assertEqual(
            parse_dotenv_text('# comment\n\nexport A=1\nB = "two words"\nC=\'x=y\'\nnot a pair\nD=\n'),
            {'A': '1', 'B': 'two words', 'C': 'x=y', 'D': ''},
        )

    def test_credentials_need_both_variables(self):
        with TemporaryDirectory() as directory:
            dotenv_path = Path(directory) / '.env'
            self.assertIsNone(digikey_credentials_from_dotenv_file(dotenv_path))
            dotenv_path.write_text('DIGIKEY_CLIENT_ID=abc\nDIGIKEY_CLIENT_SECRET=\n')
            self.assertIsNone(digikey_credentials_from_dotenv_file(dotenv_path))
            dotenv_path.write_text('DIGIKEY_CLIENT_ID=abc\nDIGIKEY_CLIENT_SECRET=def\n')
            credentials = digikey_credentials_from_dotenv_file(dotenv_path)
            self.assertEqual((credentials.client_id, credentials.client_secret), ('abc', 'def'))
            self.assertNotIn('def', repr(credentials))


class FixtureScrubbingTest(unittest.TestCase):
    def test_account_data_trace_ids_and_secrets_are_removed(self):
        scrubbed = scrubbed_for_fixture(
            {
                'AccountIdUsed': 1,
                'CustomerIdUsed': 2,
                'correlationId': 'trace',
                'FilterOptions': {'x': 1},
                'Product': {
                    'ProductVariations': [
                        {'MyPricing': [1], 'StandardPricing': [1, 2, 3], 'Note': 'has abc inside'}
                    ]
                },
            },
            forbidden_substrings=('abc',),
        )
        self.assertEqual(
            scrubbed,
            {
                'correlationId': '<scrubbed>',
                'Product': {'ProductVariations': [{'StandardPricing': [1, 2], 'Note': '<scrubbed>'}]},
            },
        )


if __name__ == '__main__':
    unittest.main()
