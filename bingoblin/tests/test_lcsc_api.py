"""LCSC's public product JSON: mapping recorded answers, the client's cache, limit and failures, and the label lookup.

Answers come from recordings (lcsc_api_responses/) through a scripted transport; nothing reaches LCSC.
"""

import json
import unittest

from bingoblin.scanner.identify import decode_scanned_barcode, label_from_manually_entered_sku
from bingoblin.scanner.scanned_label import Supplier
from bingoblin.suppliers.digikey_api.identity_check import (
    IdentityCheckOutcome,
    label_identity_claim_from_scanned_label,
)
from bingoblin.suppliers.digikey_api.label_lookup import LabelLookupOutcome, LabelLookupRequest
from bingoblin.suppliers.digikey_api.transport import HttpResponse
from bingoblin.suppliers.lcsc_api.client import (
    LCSC_ANSWER_CACHE_SECONDS,
    LCSC_REQUEST_WINDOW_SECONDS,
    LCSC_REQUESTS_PER_WINDOW,
    LCSC_USER_AGENT,
    LcscApiClient,
)
from bingoblin.suppliers.lcsc_api.errors import (
    LcscMalformedResponseError,
    LcscProductNotFoundError,
    LcscRateLimitedError,
    LcscServerError,
)
from bingoblin.suppliers.lcsc_api.label_lookup import look_up_label_with_lcsc
from bingoblin.suppliers.lcsc_api.products import lcsc_parameter_id_of, lcsc_product_from_answer
from bingoblin.suppliers.product_photos import photo_url_is_downloadable, product_photo_source_for
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import ManualClock, ScriptedTransport, json_response
from bingoblin.tests.lcsc_api_test_support import (
    UNKNOWN_LCSC_PART_NUMBER,
    lcsc_response_with_result_changes,
    recorded_lcsc_body,
    recorded_lcsc_response,
)


def lcsc_client_answering(*responses: HttpResponse, clock: ManualClock | None = None):
    transport = ScriptedTransport(*responses)
    return LcscApiClient(transport, clock=clock or ManualClock()), transport


class LcscProductMappingTest(unittest.TestCase):
    def test_chip_resistor(self):
        product = lcsc_product_from_answer(recorded_lcsc_body('C17168'))
        self.assertEqual(product.supplier, Supplier.LCSC)
        self.assertEqual(product.manufacturer_product_number, '0402WGF0000TCE')
        self.assertEqual((product.manufacturer.manufacturer_id, product.manufacturer.name), (99, 'UNI-ROYAL'))
        self.assertEqual(product.product_description, '0Ω ±1% 62.5mW 0402 Thick Film Resistor')
        self.assertEqual(product.product_url, 'https://www.lcsc.com/product-detail/C17168.html')
        self.assertTrue(product.datasheet_url.startswith('https://datasheet.lcsc.com/'))
        self.assertTrue(product.photo_url.endswith('_C17168_front.jpg'))
        self.assertEqual(product.digikey_product_numbers, ('C17168',))
        self.assertEqual(product.variations[0].package_type_name, 'Tape & Reel (TR)')
        self.assertEqual(
            [(each.category_id, each.name) for each in product.category_path],
            [(30, 'Passives'), (501, 'Resistors'), (1199, 'Chip Resistor - Surface Mount')],
        )
        self.assertEqual(product.deepest_category.category_id, 1199)
        self.assertEqual(product.product_status_text, 'normal')
        by_name = {each.parameter_text: each for each in product.parameters}
        self.assertEqual((by_name['Resistance'].value_text, by_name['Resistance'].parameter_id), ('0Ω', 11205))
        self.assertEqual(by_name['Power(Watts)'].value_text, '62.5mW')
        self.assertEqual(by_name['Type'].parameter_id, 11202)

    def test_description_falls_back_to_the_introduction(self):
        product = lcsc_product_from_answer(recorded_lcsc_body('C2040'))
        self.assertEqual(product.manufacturer_product_number, 'RP2040')
        self.assertTrue(product.product_description)
        self.assertEqual(product.product_description, product.detailed_description)

    def test_every_recording_maps(self):
        for lcsc_part_number in ('C17168', 'C25804', 'C1525', 'C14663', 'C2040', 'C8734'):
            with self.subTest(lcsc_part_number=lcsc_part_number):
                product = lcsc_product_from_answer(recorded_lcsc_body(lcsc_part_number))
                self.assertEqual(product.digikey_product_numbers, (lcsc_part_number,))
                self.assertTrue(product.parameters)

    def test_null_result_is_not_found(self):
        with self.assertRaises(LcscProductNotFoundError):
            lcsc_product_from_answer(recorded_lcsc_body(UNKNOWN_LCSC_PART_NUMBER))

    def test_changed_shapes_are_malformed_never_guessed(self):
        body = recorded_lcsc_body('C17168')
        broken_answers = {
            'not ok': {**body, 'ok': False},
            'other code': {**body, 'code': 500},
            'no result': {key: value for key, value in body.items() if key != 'result'},
            'result a list': {**body, 'result': []},
            'no model': {**body, 'result': {**body['result'], 'productModel': None}},
            'model a number': {**body, 'result': {**body['result'], 'productModel': 402}},
            'no brand id': {**body, 'result': {**body['result'], 'brandId': None}},
            'brand id text': {**body, 'result': {**body['result'], 'brandId': '99'}},
            'parameters not a list': {**body, 'result': {**body['result'], 'paramVOList': 'x'}},
            'images not links': {**body, 'result': {**body['result'], 'productImages': [{}]}},
            'not an object': ['x'],
        }
        for reason, answer in broken_answers.items():
            with self.subTest(reason=reason), self.assertRaises(LcscMalformedResponseError):
                lcsc_product_from_answer(answer)

    def test_parameter_ids(self):
        self.assertEqual(lcsc_parameter_id_of('param_11205_n'), 11205)
        self.assertEqual(lcsc_parameter_id_of('param_11202'), 11202)
        self.assertEqual(lcsc_parameter_id_of('param_11185_st'), 11185)
        for code in (None, '', 'param_', 'param_x_n', 'other_12', 'param_12_N'):
            with self.subTest(code=code):
                self.assertIsNone(lcsc_parameter_id_of(code))

    def test_a_parameter_id_two_parameters_share_is_dropped(self):
        body = recorded_lcsc_body('C17168')
        body['result']['paramVOList'][1]['paramCode'] = 'param_11205_s'
        product = lcsc_product_from_answer(body)
        by_name = {each.parameter_text: each for each in product.parameters}
        self.assertIsNone(by_name['Resistance'].parameter_id)
        self.assertIsNone(by_name['Power(Watts)'].parameter_id)
        self.assertEqual(by_name['Voltage Rating'].parameter_id, 11204)

    def test_photo_host_is_allowed_for_lcsc_only(self):
        photo_url = lcsc_product_from_answer(recorded_lcsc_body('C17168')).photo_url
        self.assertTrue(photo_url_is_downloadable(product_photo_source_for(Supplier.LCSC, photo_url)))
        self.assertFalse(photo_url_is_downloadable(product_photo_source_for(Supplier.DIGIKEY, photo_url)))
        self.assertFalse(
            photo_url_is_downloadable(product_photo_source_for(Supplier.LCSC, 'https://example.com/C17168.jpg'))
        )


class LcscClientTest(unittest.TestCase):
    def test_request_names_the_part_and_bingoblin_only(self):
        client, transport = lcsc_client_answering(recorded_lcsc_response('C17168'))
        client.product_details('C17168')
        (sent,) = transport.sent_requests
        self.assertEqual(sent.method, 'GET')
        self.assertEqual(sent.url, 'https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=C17168')
        self.assertEqual(sent.headers['User-Agent'], LCSC_USER_AGENT)
        self.assertRegex(LCSC_USER_AGENT, r'^BinGoblin/[\d.]+ \(InvenTree plugin\)$')
        self.assertEqual(set(sent.headers), {'Accept', 'User-Agent'})

    def test_answers_and_not_found_are_cached_for_a_while(self):
        clock = ManualClock()
        client, transport = lcsc_client_answering(
            recorded_lcsc_response('C17168'),
            recorded_lcsc_response(UNKNOWN_LCSC_PART_NUMBER),
            recorded_lcsc_response('C17168'),
            clock=clock,
        )
        client.product_details('C17168')
        client.product_details('C17168')
        for _ in range(2):
            with self.assertRaises(LcscProductNotFoundError):
                client.product_details(UNKNOWN_LCSC_PART_NUMBER)
        self.assertEqual(len(transport.sent_requests), 2)
        clock.now_seconds += LCSC_ANSWER_CACHE_SECONDS
        client.product_details('C17168')
        self.assertEqual(len(transport.sent_requests), 3)

    def test_failures_are_not_cached(self):
        client, transport = lcsc_client_answering(
            json_response(500, {'code': 500}), recorded_lcsc_response('C17168')
        )
        with self.assertRaises(LcscServerError):
            client.product_details('C17168')
        self.assertEqual(client.product_details('C17168').manufacturer_product_number, '0402WGF0000TCE')

    def test_own_request_limit_refuses_without_asking_lcsc(self):
        clock = ManualClock()
        answers = [
            lcsc_response_with_result_changes('C17168', productCode=f'C{number}')
            for number in range(1, LCSC_REQUESTS_PER_WINDOW + 1)
        ]
        client, transport = lcsc_client_answering(*answers, clock=clock)
        for number in range(1, LCSC_REQUESTS_PER_WINDOW + 1):
            client.product_details(f'C{number}')
        with self.assertRaises(LcscRateLimitedError) as raised:
            client.product_details('C999')
        self.assertEqual(len(transport.sent_requests), LCSC_REQUESTS_PER_WINDOW)
        self.assertGreater(raised.exception.retry_after_seconds, 0)
        clock.now_seconds += LCSC_REQUEST_WINDOW_SECONDS
        transport.remaining_responses.append(lcsc_response_with_result_changes('C17168', productCode='C999'))
        client.product_details('C999')

    def test_429_is_rate_limited_with_its_retry_after(self):
        client, _ = lcsc_client_answering(json_response(429, {}, {'Retry-After': '12'}))
        with self.assertRaises(LcscRateLimitedError) as raised:
            client.product_details('C17168')
        self.assertEqual(raised.exception.retry_after_seconds, 12)

    def test_other_http_errors_are_server_errors(self):
        for status_code in (403, 404, 500, 502):
            with self.subTest(status_code=status_code):
                client, _ = lcsc_client_answering(json_response(status_code, {}))
                with self.assertRaises(LcscServerError):
                    client.product_details('C17168')

    def test_html_instead_of_json_is_malformed(self):
        client, _ = lcsc_client_answering(HttpResponse(200, b'<html>Access denied</html>', {}))
        with self.assertRaises(LcscMalformedResponseError):
            client.product_details('C17168')

    def test_an_answer_about_another_part_is_malformed(self):
        client, _ = lcsc_client_answering(recorded_lcsc_response('C25804'))
        with self.assertRaisesRegex(LcscMalformedResponseError, 'C25804'):
            client.product_details('C17168')


def lookup_request_for(label, **follow_up) -> LabelLookupRequest:
    return LabelLookupRequest(claim=label_identity_claim_from_scanned_label(label), **follow_up)


class LcscLabelLookupTest(unittest.TestCase):
    def test_matching_label_is_verified(self):
        client, _ = lcsc_client_answering(recorded_lcsc_response('C17168'))
        result = look_up_label_with_lcsc(lookup_request_for(decode_scanned_barcode(payloads.SITE_LCSC)), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.verified_product.manufacturer_product_number, '0402WGF0000TCE')
        self.assertEqual(result.identity_check.lifecycle_notices, ())

    def test_label_mpn_that_differs_from_lcsc_is_a_conflict(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('0402WGF0000TCE', '0402WGF1000TCE'))
        client, _ = lcsc_client_answering(recorded_lcsc_response('C17168'))
        result = look_up_label_with_lcsc(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        self.assertEqual(result.identity_check.outcome, IdentityCheckOutcome.CONFLICT)
        self.assertIn('LCSC', result.identity_check.explanation)
        self.assertIn('0402WGF1000TCE', json.dumps([str(each) for each in result.identity_check.conflicts]))

    def test_mpn_differing_only_in_case_is_a_conflict(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('0402WGF0000TCE', '0402wgf0000tce'))
        client, _ = lcsc_client_answering(recorded_lcsc_response('C17168'))
        self.assertEqual(look_up_label_with_lcsc(lookup_request_for(label), client).outcome, LabelLookupOutcome.CONFLICT)

    def test_typed_part_number_without_mpn_is_verified(self):
        client, _ = lcsc_client_answering(recorded_lcsc_response('C1525'))
        label = label_from_manually_entered_sku(Supplier.LCSC, 'C1525')
        result = look_up_label_with_lcsc(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.verified_product.manufacturer_product_number, 'CL05B104KO5NNNC')

    def test_unknown_part_number_is_not_found(self):
        client, _ = lcsc_client_answering(recorded_lcsc_response(UNKNOWN_LCSC_PART_NUMBER))
        label = label_from_manually_entered_sku(Supplier.LCSC, UNKNOWN_LCSC_PART_NUMBER)
        result = look_up_label_with_lcsc(lookup_request_for(label), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertIn(UNKNOWN_LCSC_PART_NUMBER, result.identity_check.explanation)

    def test_garbled_scan_asks_nothing(self):
        client, transport = lcsc_client_answering()
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('pc:C17168', 'pc:C!&!^*'))
        self.assertEqual(
            look_up_label_with_lcsc(lookup_request_for(label), client).outcome, LabelLookupOutcome.REFUSED_GARBLED_SCAN
        )
        self.assertEqual(transport.sent_requests, [])

    def test_search_answers_are_refused_not_used(self):
        client, _ = lcsc_client_answering(recorded_lcsc_response('C17168'))
        request = lookup_request_for(
            decode_scanned_barcode(payloads.SITE_LCSC), typed_manufacturer_part_number='X', manufacturer_name_filter='Y'
        )
        result = look_up_label_with_lcsc(request, client)
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(len(result.rejected_choices), 2)

    def test_a_part_lcsc_no_longer_sells_as_usual_is_reported(self):
        client, _ = lcsc_client_answering(lcsc_response_with_result_changes('C17168', productCycle='discontinued'))
        result = look_up_label_with_lcsc(lookup_request_for(decode_scanned_barcode(payloads.SITE_LCSC)), client)
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertIn('discontinued', result.identity_check.lifecycle_notices[0])


if __name__ == '__main__':
    unittest.main()
