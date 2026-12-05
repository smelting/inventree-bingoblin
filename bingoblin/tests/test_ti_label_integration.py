"""A TI 2D label is identified and received as a DigiKey part found by its TI part number (1P) with manufacturer Texas
Instruments; without an exact DigiKey match nothing is received. DigiKey answers from the synthetic
keyword_search_TL082IDR fixture; ship trace code and lot are dummies."""

from company.models import SupplierPart
from stock.models import StockItem

from bingoblin.receiving.receive_plan import receipt_key_for_label
from bingoblin.scanner.identify import decode_scanned_barcode
from bingoblin.suppliers.digikey_api.label_lookup import LabelLookupOutcome, LabelLookupRequest
from bingoblin.suppliers.digikey_api.identity_check import LabelIdentityClaim, label_identity_claim_from_scanned_label
from bingoblin.suppliers.digikey_api.rate_limit import RateLimitStatus
from bingoblin.suppliers.digikey_api.ti_label_lookup import TiLookupKeptInReserveError, look_up_ti_label_with_digikey
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import client_answering, json_response, recorded_body, recorded_response
from bingoblin.tests.test_receive_integration import ReceiveTestCase

TL082IDR_SEARCH = 'keyword_search_TL082IDR.synthetic'
CUT_TAPE_SKU = '296-00000-1-ND'
TI_RECEIPT_KEY = f'ti:trace:TL082IDR|{payloads.DUMMY_TI_SHIP_TRACE_CODE}|{payloads.DUMMY_TI_LOT}'


def search_answer(products: list[dict]):
    return json_response(
        200, {'Products': products, 'ExactMatches': [], 'ProductsCount': len(products)}, {'X-RateLimit-Remaining': '900'}
    )


def tl082idr_product(**changes) -> dict:
    return {**recorded_body(TL082IDR_SEARCH)['Products'][0], **changes}


def lookup_request(barcode: str = payloads.TI_TL082IDR, **follow_up) -> LabelLookupRequest:
    return LabelLookupRequest(label_identity_claim_from_scanned_label(decode_scanned_barcode(barcode)), **follow_up)


class TiLabelLookupTest(ReceiveTestCase):
    def test_one_texas_instruments_product_is_verified_without_a_packaging(self):
        client, transport = client_answering(recorded_response(TL082IDR_SEARCH))
        result = look_up_ti_label_with_digikey(lookup_request(), client)
        self.assertIs(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.verified_product.manufacturer_product_number, 'TL082IDR')
        self.assertIsNone(result.identity_check.verified_identity.matched_variation)
        self.assertIn('TI label, matched to DigiKey by the TI part number (1P)', result.notices[0])
        self.assertEqual(transport.api_requests[0].json_body['Keywords'], 'TL082IDR')

    def test_suffix_is_searched_as_printed_and_a_shorter_mpn_is_no_match(self):
        shorter = tl082idr_product(ManufacturerProductNumber='TL082ID')
        client, transport = client_answering(search_answer([shorter]))
        barcode = payloads.as_group_separated(payloads.ti_label_fields(ti_part_number='TL082IDR'))
        result = look_up_ti_label_with_digikey(lookup_request(barcode), client)
        self.assertIs(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertIn('DigiKey has no exact match for TI part number "TL082IDR"', result.identity_check.explanation)

    def test_a_part_number_ending_in_parentheses_is_never_searched_without_them(self):
        client, transport = client_answering(search_answer([]))
        claim = LabelIdentityClaim(None, 'TL082IDR(LF)')
        result = look_up_ti_label_with_digikey(LabelLookupRequest(claim), client)
        self.assertIs(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertEqual(len(transport.api_requests), 1)

    def test_same_part_number_by_another_manufacturer_is_no_match_and_named(self):
        other = tl082idr_product(Manufacturer={'Id': 497, 'Name': 'STMicroelectronics'})
        client, _ = client_answering(search_answer([other]))
        result = look_up_ti_label_with_digikey(lookup_request(), client)
        self.assertIs(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertIn('only by STMicroelectronics', result.identity_check.explanation)

    def test_letter_case_aside_the_part_number_matches_and_digikey_spelling_is_noted(self):
        client, _ = client_answering(search_answer([tl082idr_product(ManufacturerProductNumber='tl082idr')]))
        result = look_up_ti_label_with_digikey(lookup_request(), client)
        self.assertIs(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertIn('differ only in letter case', result.notices[1])

    def test_two_texas_instruments_listings_are_candidates_to_pick(self):
        second = tl082idr_product(
            ProductVariations=[{**tl082idr_product()['ProductVariations'][0], 'DigiKeyProductNumber': '296-00001-1-ND'}]
        )
        client, _ = client_answering(search_answer([tl082idr_product(), second]))
        result = look_up_ti_label_with_digikey(lookup_request(), client)
        self.assertIs(result.outcome, LabelLookupOutcome.CHOOSE_CANDIDATE)
        self.assertEqual(len(result.candidates), 2)

    def test_a_typed_mpn_is_refused(self):
        client, transport = client_answering(recorded_response(TL082IDR_SEARCH))
        result = look_up_ti_label_with_digikey(lookup_request(typed_manufacturer_part_number='TL082ID'), client)
        self.assertIs(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.rejected_choices[0].choice.value, 'typed_manufacturer_part_number')
        self.assertEqual(transport.api_requests[0].json_body['Keywords'], 'TL082IDR')

    def test_the_daily_reserve_refuses_a_new_search(self):
        client, transport = client_answering()
        client.last_rate_limit = RateLimitStatus(daily_remaining=99)
        with self.assertRaises(TiLookupKeptInReserveError):
            look_up_ti_label_with_digikey(lookup_request(), client)
        self.assertEqual(transport.api_requests, [])


class TiLabelReceiveTest(ReceiveTestCase):
    def setUp(self):
        super().setUp()
        self.manufacturer('Texas Instruments')

    def test_receipt_key_is_part_number_trace_code_and_lot(self):
        self.assertEqual(receipt_key_for_label(decode_scanned_barcode(payloads.TI_TL082IDR)), TI_RECEIPT_KEY)
        without_trace = tuple(each for each in payloads.ti_label_fields() if not each.startswith('1T'))
        self.assertIsNone(receipt_key_for_label(decode_scanned_barcode(payloads.as_group_separated(without_trace))))

    def test_ti_bag_is_received_as_a_digikey_part_after_the_packaging_pick(self):
        self.digikey_answers(recorded_response(TL082IDR_SEARCH))
        identified = self.identify(barcode=payloads.TI_TL082IDR)
        self.assertEqual(identified['outcome'], 'new_part', identified['message'])
        self.assertEqual(identified['label']['barcode_format'], 'ti_2d_label')
        self.assertTrue(any('TI label, matched to DigiKey' in each for each in identified['notices']))
        plan = identified['receive_plan']
        self.assertTrue(plan['variant_choice_needed'])
        self.assertEqual(plan['receipt_key'], TI_RECEIPT_KEY)

        body = {'barcode': payloads.TI_TL082IDR, 'part_category_id': self.resistors.pk, 'quantity': 2500}
        self.assertEqual(self.receive(**body)['outcome'], 'variant_choice_needed')
        data = self.receive(**body, digikey_variant_product_number=CUT_TAPE_SKU)
        self.assertEqual(data['outcome'], 'received', data['message'])

        supplier_part = SupplierPart.objects.get()
        self.assertEqual((supplier_part.supplier, supplier_part.SKU), (self.digikey, CUT_TAPE_SKU))
        self.assertEqual(supplier_part.manufacturer_part.MPN, 'TL082IDR')
        self.assertEqual(supplier_part.manufacturer_part.manufacturer.name, 'Texas Instruments')
        stock_item = StockItem.objects.get()
        self.assertEqual(stock_item.batch, payloads.DUMMY_TI_LOT)
        recorded = stock_item.metadata['bingoblin']
        self.assertEqual(recorded['digikey_product_number'], CUT_TAPE_SKU)
        self.assertEqual(recorded['ti_ship_trace_code'], payloads.DUMMY_TI_SHIP_TRACE_CODE)
        self.assertEqual(recorded['receipt_key'], TI_RECEIPT_KEY)
        self.assertEqual((recorded['date_code'], recorded['country_of_origin']), ('2401+5', 'MX'))
        (entry,) = self.stock_tracking_entries(stock_item)
        self.assertIn(f'DigiKey {CUT_TAPE_SKU}', entry.notes)
        self.assertIn(f'TI label, ship trace code {payloads.DUMMY_TI_SHIP_TRACE_CODE}', entry.notes)

        again = self.receive(**body, digikey_variant_product_number=CUT_TAPE_SKU)
        self.assertEqual(again['outcome'], 'duplicate_receipt')
        self.assertEqual(len(again['previous_receipts']), 1)

    def test_no_exact_digikey_match_is_refused_and_nothing_is_received(self):
        self.digikey_answers(search_answer([]))
        identified = self.identify(barcode=payloads.TI_NO_DIGIKEY_MATCH)
        self.assertEqual(identified['outcome'], 'ti_no_digikey_match')
        self.assertIn('DigiKey has no exact match for TI part number "TI0000NOMATCH"', identified['message'])
        self.assertEqual(identified['label']['lot_code'], payloads.DUMMY_TI_LOT)
        self.assertEqual(identified['label']['date_code'], '2401+5')
        self.assertIsNone(identified.get('receive_plan'))
        data = self.receive(barcode=payloads.TI_NO_DIGIKEY_MATCH, part_category_id=self.resistors.pk)
        self.assertNotEqual(data['outcome'], 'received')
        self.assertFalse(StockItem.objects.exists())

    def test_without_digikey_credentials_the_ti_label_says_why(self):
        self.plugin.set_setting('DIGIKEY_CLIENT_ID', '')
        identified = self.identify(barcode=payloads.TI_TL082IDR)
        self.assertEqual(identified['outcome'], 'credentials_not_set')
        self.assertIn('TI label', identified['message'])
