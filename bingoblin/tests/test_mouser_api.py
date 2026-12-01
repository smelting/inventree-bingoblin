"""Mouser's Search API: mapping answers, the client's key handling, cache, limits and failures, and the label lookup.

Answers are hand-written (mouser_api_responses/) and come through a scripted transport; nothing reaches Mouser.
"""

import unittest
from urllib.parse import parse_qs, urlsplit

from bingoblin.scanner.identify import decode_scanned_barcode, label_from_manually_entered_sku
from bingoblin.scanner.scanned_label import Supplier
from bingoblin.suppliers.digikey_api.identity_check import IdentityCheckOutcome, label_identity_claim_from_scanned_label
from bingoblin.suppliers.digikey_api.label_lookup import LabelLookupOutcome, LabelLookupRequest, candidate_key_for_product
from bingoblin.suppliers.digikey_api.transport import HttpResponse
from bingoblin.suppliers.mouser_api.client import (
    MOUSER_ANSWER_CACHE_SECONDS,
    MOUSER_PART_NUMBER_SEARCH_URL,
    MOUSER_REQUESTS_PER_DAY,
    MOUSER_REQUESTS_PER_MINUTE,
    MouserApiClient,
    MouserLookupClient,
)
from bingoblin.suppliers.mouser_api.credentials import mouser_search_api_key_from_dotenv_file
from bingoblin.suppliers.mouser_api.errors import (
    MouserApiKeyNotSetError,
    MouserAuthenticationError,
    MouserMalformedResponseError,
    MouserProductNotFoundError,
    MouserRateLimitedError,
    MouserRequestRejectedError,
    MouserServerError,
)
from bingoblin.suppliers.mouser_api.label_lookup import look_up_label_with_mouser
from bingoblin.suppliers.mouser_api.products import mouser_name_id, mouser_search_answer_from_json
from bingoblin.suppliers.product_photos import photo_url_is_downloadable, product_photo_source_for
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import ManualClock, ScriptedTransport, json_response
from bingoblin.tests.mouser_api_test_support import (
    TEST_MOUSER_API_KEY,
    mouser_body,
    mouser_response,
    mouser_response_with_part_changes,
)

EIGHT_BAG_MPNS = tuple(dict.fromkeys(shape[0] for shape in payloads.MOUSER_LABEL_SHAPES))


def mouser_client_answering(*responses: HttpResponse, clock: ManualClock | None = None):
    transport = ScriptedTransport(*responses)
    return MouserApiClient(transport, clock=clock or ManualClock()), transport


def lookup_client_answering(*responses: HttpResponse):
    client, transport = mouser_client_answering(*responses)
    return MouserLookupClient(client, TEST_MOUSER_API_KEY), transport


def lookup_request_for(label, **follow_up) -> LabelLookupRequest:
    return LabelLookupRequest(claim=label_identity_claim_from_scanned_label(label), **follow_up)


class MouserProductMappingTest(unittest.TestCase):
    def test_capacitor(self):
        answer = mouser_search_answer_from_json(mouser_body('GRM32EC72A106KE05L'))
        (product,) = answer.products
        self.assertEqual(product.supplier, Supplier.MOUSER)
        self.assertEqual(product.manufacturer_product_number, 'GRM32EC72A106KE05L')
        self.assertEqual(product.manufacturer.name, 'Murata Electronics')
        self.assertEqual(product.manufacturer.manufacturer_id, mouser_name_id('Murata Electronics'))
        self.assertEqual(product.digikey_product_numbers, ('81-GRM32EC72A106KE5L',))
        self.assertEqual(product.variations[0].package_type_name, 'Reel, Cut Tape, MouseReel')
        self.assertEqual(product.category_path[0].name, 'Multilayer Ceramic Capacitors MLCC - SMD/SMT')
        parameters = {each.parameter_text: each.value_text for each in product.parameters}
        self.assertEqual(parameters['Capacitance'], '10 uF')
        self.assertEqual(parameters['Packaging'], 'Reel, Cut Tape, MouseReel')
        self.assertFalse(product.is_discontinued)

    def test_name_ids_are_exact_name_ids(self):
        self.assertEqual(mouser_name_id(' TDK '), mouser_name_id('TDK'))
        self.assertNotEqual(mouser_name_id('TI'), mouser_name_id('Texas Instruments'))
        self.assertNotEqual(mouser_name_id('TDK'), mouser_name_id('tdk'))

    def test_a_part_mouser_does_not_sell_is_left_out(self):
        answer = mouser_search_answer_from_json(mouser_body('not_sold_N_A'))
        self.assertEqual((answer.products, answer.number_of_result), ((), 0))

    def test_a_missing_manufacturer_part_number_is_malformed(self):
        body = mouser_body('TCAN332DR')
        del body['SearchResults']['Parts'][0]['ManufacturerPartNumber']
        with self.assertRaises(MouserMalformedResponseError):
            mouser_search_answer_from_json(body)

    def test_every_bag_answer_maps(self):
        for mpn in EIGHT_BAG_MPNS:
            with self.subTest(mpn=mpn):
                (product,) = mouser_search_answer_from_json(mouser_body(mpn)).products
                self.assertEqual(product.manufacturer_product_number, mpn)

    def test_photo_host_is_allowlisted(self):
        (product,) = mouser_search_answer_from_json(mouser_body('TCAN332DR')).products
        self.assertTrue(photo_url_is_downloadable(product_photo_source_for(Supplier.MOUSER, product.photo_url)))


class MouserApiClientTest(unittest.TestCase):
    def test_request_shape_and_key_only_in_the_query_string(self):
        client, transport = mouser_client_answering(mouser_response('TCAN332DR'))
        client.search(' TCAN332DR ', TEST_MOUSER_API_KEY)
        (sent,) = transport.sent_requests
        self.assertEqual(sent.method, 'POST')
        self.assertEqual(sent.url.split('?')[0], MOUSER_PART_NUMBER_SEARCH_URL)
        self.assertEqual(parse_qs(urlsplit(sent.url).query), {'apiKey': [TEST_MOUSER_API_KEY]})
        self.assertEqual(
            sent.json_body,
            {'SearchByPartRequest': {'mouserPartNumber': 'TCAN332DR', 'partSearchOptions': 'Exact'}},
        )
        self.assertNotIn(TEST_MOUSER_API_KEY, repr(sent.headers))

    def test_blank_key_asks_nothing(self):
        client, transport = mouser_client_answering()
        with self.assertRaises(MouserApiKeyNotSetError):
            client.search('TCAN332DR', '  ')
        self.assertEqual(transport.sent_requests, [])

    def test_answers_are_cached_for_an_hour(self):
        clock = ManualClock()
        client, transport = mouser_client_answering(
            mouser_response('TCAN332DR'), mouser_response('TCAN332DR'), clock=clock
        )
        client.search('TCAN332DR', TEST_MOUSER_API_KEY)
        client.search('TCAN332DR', TEST_MOUSER_API_KEY)
        self.assertEqual(len(transport.sent_requests), 1)
        clock.now_seconds += MOUSER_ANSWER_CACHE_SECONDS
        client.search('TCAN332DR', TEST_MOUSER_API_KEY)
        self.assertEqual(len(transport.sent_requests), 2)

    def test_failures_are_not_cached(self):
        client, transport = mouser_client_answering(json_response(500, {}), mouser_response('TCAN332DR'))
        with self.assertRaises(MouserServerError):
            client.search('TCAN332DR', TEST_MOUSER_API_KEY)
        self.assertEqual(len(client.search('TCAN332DR', TEST_MOUSER_API_KEY).products), 1)
        self.assertEqual(len(transport.sent_requests), 2)

    def test_at_most_30_requests_a_minute(self):
        clock = ManualClock()
        answers = [mouser_response('not_found') for _ in range(MOUSER_REQUESTS_PER_MINUTE + 1)]
        client, transport = mouser_client_answering(*answers, clock=clock)
        for index in range(MOUSER_REQUESTS_PER_MINUTE):
            client.search(f'PART{index}', TEST_MOUSER_API_KEY)
        with self.assertRaises(MouserRateLimitedError) as raised:
            client.search('ONE-MORE', TEST_MOUSER_API_KEY)
        self.assertGreater(raised.exception.retry_after_seconds, 0)
        self.assertEqual(len(transport.sent_requests), MOUSER_REQUESTS_PER_MINUTE)
        clock.now_seconds += 60
        client.search('ONE-MORE', TEST_MOUSER_API_KEY)

    def test_at_most_1000_requests_a_day(self):
        clock = ManualClock()
        client, _ = mouser_client_answering(
            *[mouser_response('not_found') for _ in range(MOUSER_REQUESTS_PER_DAY)], clock=clock
        )
        for index in range(MOUSER_REQUESTS_PER_DAY):
            client.search(f'PART{index}', TEST_MOUSER_API_KEY)
            clock.now_seconds += 60.0 / MOUSER_REQUESTS_PER_MINUTE * 1.01
        with self.assertRaisesRegex(MouserRateLimitedError, '24 hours'):
            client.search('ONE-MORE', TEST_MOUSER_API_KEY)

    def test_http_failures_are_typed(self):
        cases = (
            (429, MouserRateLimitedError),
            (401, MouserAuthenticationError),
            (403, MouserAuthenticationError),
            (500, MouserServerError),
            (503, MouserServerError),
        )
        for status_code, error in cases:
            with self.subTest(status_code=status_code):
                client, _ = mouser_client_answering(json_response(status_code, {}))
                with self.assertRaises(error):
                    client.search('TCAN332DR', TEST_MOUSER_API_KEY)

    def test_not_json_is_malformed(self):
        client, _ = mouser_client_answering(HttpResponse(200, b'<html>maintenance</html>', {}))
        with self.assertRaises(MouserMalformedResponseError):
            client.search('TCAN332DR', TEST_MOUSER_API_KEY)

    def test_an_invalid_key_is_an_authentication_failure_that_never_repeats_the_key(self):
        body = mouser_body('invalid_api_key')
        body['Errors'][0]['Message'] = f'Invalid unique identifier {TEST_MOUSER_API_KEY}.'
        client, _ = mouser_client_answering(json_response(200, body))
        with self.assertRaises(MouserAuthenticationError) as raised:
            client.search('TCAN332DR', TEST_MOUSER_API_KEY)
        self.assertNotIn(TEST_MOUSER_API_KEY, str(raised.exception))

    def test_reported_limit_and_other_errors(self):
        for message, error in (
            ('Maximum calls per minute exceeded.', MouserRateLimitedError),
            ('Part number is required.', MouserRequestRejectedError),
        ):
            with self.subTest(message=message):
                client, _ = mouser_client_answering(json_response(200, {'Errors': [{'Message': message}]}))
                with self.assertRaises(error):
                    client.search('TCAN332DR', TEST_MOUSER_API_KEY)

    def test_product_details_needs_the_exact_mouser_part_number(self):
        lookup_client, _ = lookup_client_answering(mouser_response('TCAN332DR'), mouser_response('TCAN332DR'))
        self.assertEqual(
            lookup_client.product_details('595-TCAN332DR').product.manufacturer_product_number, 'TCAN332DR'
        )
        with self.assertRaises(MouserProductNotFoundError):
            lookup_client.product_details('595-TCAN332D')


class MouserKeyFromDotenvTest(unittest.TestCase):
    def test_reads_only_its_variable(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '.env'
            path.write_text(f'OTHER=1\nMOUSER_SEARCH_API_KEY={TEST_MOUSER_API_KEY}\n', encoding='utf-8')
            self.assertEqual(mouser_search_api_key_from_dotenv_file(path), TEST_MOUSER_API_KEY)
            path.write_text('OTHER=1\n', encoding='utf-8')
            self.assertIsNone(mouser_search_api_key_from_dotenv_file(path))


class MouserLabelLookupTest(unittest.TestCase):
    def test_every_bag_shape_is_verified_by_its_mpn(self):
        for barcode, shape in zip(payloads.MOUSER_BAGS_BACKTICK_SEPARATED, payloads.MOUSER_LABEL_SHAPES):
            with self.subTest(mpn=shape[0]):
                client, transport = lookup_client_answering(mouser_response(shape[0]))
                result = look_up_label_with_mouser(lookup_request_for(decode_scanned_barcode(barcode)), client)
                self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED, result.identity_check.explanation)
                self.assertEqual(result.verified_product.manufacturer_product_number, shape[0])
                matched = result.identity_check.verified_identity.matched_variation
                self.assertEqual(matched.digikey_product_number, result.verified_product.digikey_product_numbers[0])
                self.assertEqual(transport.sent_requests[0].json_body['SearchByPartRequest']['mouserPartNumber'], shape[0])

    def test_an_mpn_one_character_off_is_not_found_never_a_near_match(self):
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR.replace('1PTCAN332DR', '1PTCAN332D'))
        body = mouser_body('TCAN332DR')
        client, _ = lookup_client_answering(json_response(200, body))
        result = look_up_label_with_mouser(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertIn('Mouser has no product whose manufacturer part number is exactly "TCAN332D"', result.identity_check.explanation)

    def test_an_mpn_differing_only_in_case_is_not_found(self):
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR.replace('1PTCAN332DR', '1Ptcan332dr'))
        client, _ = lookup_client_answering(mouser_response('TCAN332DR'))
        self.assertEqual(look_up_label_with_mouser(lookup_request_for(label), client).outcome, LabelLookupOutcome.NOT_FOUND)

    def test_several_mouser_part_numbers_for_one_mpn_make_the_user_pick(self):
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR)
        client, _ = lookup_client_answering(mouser_response('two_mouser_part_numbers_TCAN332DR'))
        result = look_up_label_with_mouser(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.CHOOSE_CANDIDATE)
        self.assertEqual(
            {each.digikey_product_numbers[0] for each in result.candidates}, {'595-TCAN332DR', '595-TCAN332DRG4'}
        )
        picked = next(each for each in result.candidates if each.digikey_product_numbers == ('595-TCAN332DRG4',))
        result = look_up_label_with_mouser(
            lookup_request_for(label, chosen_candidate_key=candidate_key_for_product(picked)), client
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(
            result.identity_check.verified_identity.matched_variation.digikey_product_number, '595-TCAN332DRG4'
        )

    def test_a_mouser_part_number_on_the_label_is_looked_up_and_cross_checked(self):
        label = decode_scanned_barcode(payloads.as_group_separated(('P595-TCAN332DR', '1PTCAN332DR', 'Q2', '11K000000001')))
        client, _ = lookup_client_answering(mouser_response('TCAN332DR'))
        result = look_up_label_with_mouser(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)

    def test_a_mouser_part_number_naming_another_mpn_is_a_conflict(self):
        label = decode_scanned_barcode(payloads.as_group_separated(('P595-TCAN332DR', '1PTCAN334DR', 'Q2', '11K000000001')))
        client, _ = lookup_client_answering(mouser_response('TCAN332DR'))
        result = look_up_label_with_mouser(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        self.assertIn('Mouser', result.identity_check.explanation)

    def test_typed_mouser_part_number(self):
        client, _ = lookup_client_answering(mouser_response('UCC5304DWVR'))
        result = look_up_label_with_mouser(
            lookup_request_for(label_from_manually_entered_sku(Supplier.MOUSER, '595-UCC5304DWVR')), client
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.verified_product.manufacturer_product_number, 'UCC5304DWVR')

    def test_typed_mpn_after_not_found(self):
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR.replace('1PTCAN332DR', '1PTCAN332D'))
        client, _ = lookup_client_answering(mouser_response('not_found'), mouser_response('TCAN332DR'))
        self.assertEqual(look_up_label_with_mouser(lookup_request_for(label), client).outcome, LabelLookupOutcome.NOT_FOUND)
        result = look_up_label_with_mouser(
            lookup_request_for(label, typed_manufacturer_part_number='TCAN332DR'), client
        )
        self.assertEqual(result.identity_check.outcome, IdentityCheckOutcome.CONFLICT)

    def test_a_discontinued_part_is_reported(self):
        client, _ = lookup_client_answering(
            mouser_response_with_part_changes('TCAN332DR', LifecycleStatus='Obsolete', IsDiscontinued='true')
        )
        result = look_up_label_with_mouser(lookup_request_for(decode_scanned_barcode(payloads.MOUSER_TCAN332DR)), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertTrue(any('Obsolete' in each for each in result.identity_check.lifecycle_notices))

    def test_garbled_scan_asks_nothing(self):
        client, transport = lookup_client_answering()
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR.replace('\x1dQ2', ''))
        self.assertEqual(
            look_up_label_with_mouser(lookup_request_for(label), client).outcome, LabelLookupOutcome.REFUSED_GARBLED_SCAN
        )
        self.assertEqual(transport.sent_requests, [])


if __name__ == '__main__':
    unittest.main()
