"""identify_label and its JSON without Django: refusals before any lookup, DigiKey failures as outcomes, the contract."""

import json
import unittest

from inventree_scan_import.receiving.identify_label import (
    CREDENTIALS_NOT_SET_MESSAGE,
    IdentifyOutcome,
    IdentifyRequest,
    identify_label,
)
from inventree_scan_import.receiving.identify_response_json import identify_result_json
from inventree_scan_import.receiving.inventree_matching import ManufacturerChoice
from inventree_scan_import.scanner.identify import decode_scanned_barcode, label_from_manually_entered_sku
from inventree_scan_import.scanner.scanned_label import Supplier
from inventree_scan_import.suppliers.digikey_api.client_provider import DigiKeyClientProvider
from inventree_scan_import.suppliers.digikey_api.errors import DigiKeyTransportError
from inventree_scan_import.tests import barcode_payloads
from inventree_scan_import.tests.digikey_api_test_support import (
    FAKE_BEARER_TOKEN,
    FAKE_CLIENT_ID,
    FAKE_CLIENT_SECRET,
    FAKE_CREDENTIALS,
    ScriptedTransport,
    json_response,
    recorded_response,
    token_response,
)
from inventree_scan_import.tests.inventree_catalog_test_support import InMemoryCatalog, manufacturer, manufacturer_part

CONTRACT_TOP_LEVEL_KEYS = {
    'outcome',
    'message',
    'label',
    'digikey',
    'identity_conflicts',
    'lifecycle_notices',
    'manufacturer',
    'inventree',
    'inventree_conflicts',
    'notices',
    'rejected_choices',
    'digikey_error',
    'rate_limit',
}
STACKPOLE_DIGIKEY_ID = 738


class UnreachableTransport:
    def __init__(self):
        self.sent_requests = []

    def send(self, method, url, headers, form_fields=None, json_body=None):
        self.sent_requests.append(url)
        raise DigiKeyTransportError('DigiKey request failed: ConnectTimeout')


def provider_answering(*responses) -> tuple[DigiKeyClientProvider, ScriptedTransport]:
    transport = ScriptedTransport(*responses)
    return DigiKeyClientProvider(transport_factory=lambda: transport), transport


def rmcf_33r0_label():
    return decode_scanned_barcode(barcode_payloads.SITE_DIGIKEY_RMCF_33R0)


def identify(label, provider, catalog=None, credentials=FAKE_CREDENTIALS, **follow_up):
    return identify_label(
        IdentifyRequest(label=label, username='receiver', **follow_up),
        credentials=credentials,
        client_provider=provider,
        catalog=catalog or InMemoryCatalog(),
        now_iso8601='2026-01-02T03:04:05+00:00',
    )


class RefusedBeforeAnyLookupTest(unittest.TestCase):
    def test_garbled_scan_is_refused_without_a_request(self):
        provider, transport = provider_answering()
        label = decode_scanned_barcode(barcode_payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL)
        result = identify(label, provider, typed_manufacturer_part_number='RNCP0805FTD180R')
        self.assertEqual(result.outcome, IdentifyOutcome.REFUSED_GARBLED_SCAN)
        self.assertEqual(transport.sent_requests, [])

    def test_other_suppliers_are_not_supported(self):
        provider, transport = provider_answering()
        result = identify(label_from_manually_entered_sku(Supplier.MOUSER, '595-TCAN332DR'), provider)
        self.assertEqual(result.outcome, IdentifyOutcome.SUPPLIER_NOT_SUPPORTED)
        self.assertEqual(transport.sent_requests, [])

    def test_missing_credentials_say_where_to_set_them(self):
        provider, transport = provider_answering()
        result = identify(rmcf_33r0_label(), provider, credentials=None)
        self.assertEqual(result.outcome, IdentifyOutcome.CREDENTIALS_NOT_SET)
        self.assertEqual(
            result.message,
            'DigiKey API credentials are not set — add them in Admin Center > Plugins > Scan & Import',
        )
        self.assertEqual(result.message, CREDENTIALS_NOT_SET_MESSAGE)
        self.assertEqual(transport.sent_requests, [])


class DigiKeyFailureTest(unittest.TestCase):
    def assert_failure(self, provider, expected_outcome, expected_status):
        result = identify(rmcf_33r0_label(), provider)
        self.assertEqual(result.outcome, expected_outcome)
        response_json = identify_result_json(result)
        self.assertEqual(set(response_json), CONTRACT_TOP_LEVEL_KEYS)
        self.assertEqual(response_json['digikey_error']['http_status'], expected_status)
        serialized = json.dumps(response_json)
        for secret in (FAKE_CLIENT_SECRET, FAKE_BEARER_TOKEN, FAKE_CLIENT_ID):
            self.assertNotIn(secret, serialized)
        return response_json

    def test_refused_credentials(self):
        provider, _ = provider_answering(json_response(401, {'ErrorMessage': 'Invalid client'}))
        self.assert_failure(provider, IdentifyOutcome.DIGIKEY_AUTHENTICATION_FAILED, 401)

    def test_rate_limited_reports_retry_after(self):
        provider, _ = provider_answering(
            token_response(),
            json_response(429, {'ErrorMessage': 'limit'}, {'Retry-After': '42', 'X-RateLimit-Remaining': '0'}),
        )
        response_json = self.assert_failure(provider, IdentifyOutcome.DIGIKEY_RATE_LIMITED, 429)
        self.assertEqual(response_json['digikey_error']['retry_after_seconds'], 42)
        self.assertIn('42 s', response_json['message'])

    def test_server_error(self):
        provider, _ = provider_answering(token_response(), json_response(500, {'ErrorMessage': 'oops'}))
        self.assert_failure(provider, IdentifyOutcome.DIGIKEY_SERVER_ERROR, 500)

    def test_malformed_answer(self):
        provider, _ = provider_answering(token_response(), json_response(200, {'Product': 'not an object'}))
        self.assert_failure(provider, IdentifyOutcome.DIGIKEY_MALFORMED_RESPONSE, None)

    def test_unreachable(self):
        provider = DigiKeyClientProvider(transport_factory=UnreachableTransport)
        self.assert_failure(provider, IdentifyOutcome.DIGIKEY_UNREACHABLE, None)


class IdentifiedScanTest(unittest.TestCase):
    def test_exact_manufacturer_and_manufacturer_part_mean_add_stock(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        existing = manufacturer_part(stackpole, 'RMCF0805FT33R0')
        catalog = InMemoryCatalog(companies=[stackpole], manufacturer_parts=[existing])
        provider, _ = provider_answering(token_response(), recorded_response('product_details_RMCF0805FT33R0CT-ND'))
        result = identify(rmcf_33r0_label(), provider, catalog)
        self.assertEqual(result.outcome, IdentifyOutcome.ADD_STOCK_TO_EXISTING_PART)
        response_json = identify_result_json(result)
        self.assertEqual(set(response_json), CONTRACT_TOP_LEVEL_KEYS)
        self.assertTrue(response_json['digikey']['verified'])
        self.assertEqual(response_json['manufacturer']['resolution'], 'exact_name_match')
        self.assertEqual(response_json['inventree']['chosen_part']['manufacturer_part_id'], existing.manufacturer_part_id)
        self.assertEqual(response_json['rate_limit']['daily_remaining'], 963)

    def test_the_client_and_its_token_are_reused_across_scans(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        catalog = InMemoryCatalog(companies=[stackpole])
        provider, transport = provider_answering(
            token_response(),
            recorded_response('product_details_RMCF0805FT33R0CT-ND'),
            recorded_response('product_details_RMCF0805FT33R0CT-ND'),
        )
        self.assertEqual(identify(rmcf_33r0_label(), provider, catalog).outcome, IdentifyOutcome.NEW_PART)
        self.assertEqual(identify(rmcf_33r0_label(), provider, catalog).outcome, IdentifyOutcome.NEW_PART)
        self.assertEqual(len(transport.token_requests), 1)

    def test_a_picked_manufacturer_is_remembered_under_the_digikey_id(self):
        stackpole = manufacturer('Stackpole Electronics')
        catalog = InMemoryCatalog(companies=[stackpole])
        provider, _ = provider_answering(
            token_response(),
            recorded_response('product_details_RMCF0805FT33R0CT-ND'),
            recorded_response('product_details_RMCF0805FT33R0CT-ND'),
        )
        asked = identify(rmcf_33r0_label(), provider, catalog)
        self.assertEqual(asked.outcome, IdentifyOutcome.CHOOSE_MANUFACTURER)
        self.assertTrue(identify_result_json(asked)['manufacturer']['new_manufacturer_allowed'])

        picked = identify(rmcf_33r0_label(), provider, catalog, manufacturer_choice=ManufacturerChoice(stackpole.company_id))
        self.assertEqual(picked.outcome, IdentifyOutcome.NEW_PART)
        remembered = catalog.remembered[STACKPOLE_DIGIKEY_ID]
        self.assertEqual(
            (remembered.company_id, remembered.digikey_manufacturer_name, remembered.chosen_by_username),
            (stackpole.company_id, 'Stackpole Electronics Inc', 'receiver'),
        )
        self.assertEqual(remembered.chosen_at_iso8601, '2026-01-02T03:04:05+00:00')

    def test_not_found_offers_manual_mpn_entry(self):
        provider, _ = provider_answering(token_response(), recorded_response('product_details_NOSUCHPART-XYZ123-ND'))
        result = identify(label_from_manually_entered_sku(Supplier.DIGIKEY, 'NOSUCHPART-XYZ123-ND'), provider)
        self.assertEqual(result.outcome, IdentifyOutcome.DIGIKEY_NOT_FOUND)
        self.assertTrue(identify_result_json(result)['digikey']['manual_mpn_entry_offered'])


if __name__ == '__main__':
    unittest.main()
