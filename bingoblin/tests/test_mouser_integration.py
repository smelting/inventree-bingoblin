"""Runs only inside InvenTree's test runner: Mouser bags through /identify/, /receive/ and the checks, against real
InvenTree rows.

Mouser answers are hand-written (mouser_api_responses/) and come through the live plugin's Mouser client provider;
nothing reaches Mouser. Every order, line, sales order and lot is a dummy.
"""

from django.urls import reverse

from common.models import ParameterTemplate
from company.models import Company, SupplierPart
from plugin.models import PluginConfig
from stock.models import StockItem

from bingoblin.suppliers.mouser_api.products import mouser_name_id
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import ScriptedTransport, json_response
from bingoblin.tests.mouser_api_test_support import TEST_MOUSER_API_KEY, mouser_body, mouser_response
from bingoblin.tests.product_photo_test_support import generated_image_bytes, photo_response
from bingoblin.tests.test_lcsc_integration import sentences_naming_digikey
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG
from bingoblin.tests.test_receive_integration import ReceiveTestCase

NTC_BAG = payloads.as_group_separated(payloads.mouser_label_fields(*payloads.MOUSER_LABEL_SHAPES[4]))
NTC_RECEIPT_KEY = (
    f'mouser:line:{payloads.DUMMY_MOUSER_SALES_ORDER}|{payloads.DUMMY_MOUSER_ORDER_LINE}|NTCG103JF103JTDS'
)
NTC_BAG_OF_ANOTHER_LINE = payloads.as_group_separated(
    payloads.mouser_label_fields(*payloads.MOUSER_LABEL_SHAPES[4], order_line='002')
)
NTC_MOUSER_CATEGORY = 'NTC Thermistors'


class MouserTestCase(ReceiveTestCase):
    roles = ReceiveTestCase.roles + ['part.change', 'stock.change']

    def setUp(self):
        super().setUp()
        self.plugin.set_setting('MOUSER_SEARCH_API_KEY', TEST_MOUSER_API_KEY)
        self.mouser_provider = self.plugin.mouser_client_provider()
        self.original_mouser_transport_factory = self.mouser_provider.transport_factory
        self.mouser_provider.forget_client()
        self.mouser_transport = ScriptedTransport()
        self.mouser_provider.transport_factory = lambda: self.mouser_transport
        self.tdk = self.manufacturer('TDK')

    def tearDown(self):
        self.mouser_provider.transport_factory = self.original_mouser_transport_factory
        self.mouser_provider.forget_client()
        super().tearDown()

    def mouser_answers(self, *responses):
        self.mouser_transport.remaining_responses.extend(responses)

    def identify_mouser(self, barcode=NTC_BAG, **body) -> dict:
        if 'supplier_sku' not in body:
            body['barcode'] = barcode
        return self.identify(**body)

    def receive_mouser(self, barcode=NTC_BAG, **body) -> dict:
        body.setdefault('part_category_id', self.resistors.pk)
        body.setdefault('quantity', 10)
        return self.receive(barcode=barcode, **body)

    def receipt_of(self, data) -> dict:
        return StockItem.objects.get(pk=data['stock_item']['stock_item_id']).metadata['bingoblin']

    def plugin_metadata(self, key: str) -> dict:
        return PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata(key, {}) or {}


class MouserIdentifyTest(MouserTestCase):
    def test_new_part_plan_uses_the_mouser_part_number(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        data = self.identify_mouser()
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(data['label']['supplier'], 'Mouser')
        self.assertEqual(data['manufacturer']['company']['company_id'], self.tdk.pk)
        plan = data['receive_plan']
        self.assertEqual(plan['proposed_part']['name'], 'NTCG103JF103JTDS')
        self.assertEqual(plan['supplier_part']['sku'], '810-NTCG103JF103JTDS')
        self.assertEqual(plan['supplier_part']['packaging'], 'Reel, Cut Tape')
        self.assertEqual(plan['digikey_supplier'], {'company': None, 'will_create': True, 'name': 'Mouser'})
        self.assertEqual(plan['category']['digikey_category']['name'], NTC_MOUSER_CATEGORY)
        self.assertEqual(plan['receipt_key'], NTC_RECEIPT_KEY)
        self.assertTrue(plan['photo_will_be_added'])
        self.assertEqual(sentences_naming_digikey(data), [])
        (sent,) = self.mouser_transport.sent_requests
        self.assertEqual(sent.json_body['SearchByPartRequest']['mouserPartNumber'], 'NTCG103JF103JTDS')

    def test_label_name_short_for_mouser_s_asks_to_confirm_then_remembers(self):
        texas = self.manufacturer('Texas Instruments')
        self.mouser_answers(mouser_response('TCAN332DR'))
        data = self.identify_mouser(payloads.MOUSER_TCAN332DR)
        self.assertEqual(data['outcome'], 'choose_manufacturer', data['message'])
        self.assertEqual(data['manufacturer']['label_manufacturer_name_to_confirm'], 'TI')
        self.assertEqual([each['company']['company_id'] for each in data['manufacturer']['options']], [texas.pk])
        self.assertFalse(data['manufacturer']['new_manufacturer_allowed'])
        self.assertEqual(sentences_naming_digikey(data), [])
        data = self.identify_mouser(payloads.MOUSER_TCAN332DR, manufacturer_choice={'company_id': texas.pk})
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        remembered = self.plugin_metadata('remembered_manufacturer_choices_mouser')
        self.assertIn(str(mouser_name_id('TI')), remembered)
        self.assertEqual(self.plugin_metadata('remembered_manufacturer_choices'), {})
        self.assertEqual(self.identify_mouser(payloads.MOUSER_TCAN332DR)['outcome'], 'new_part')

    def test_an_mpn_one_character_off_offers_typing_the_mpn(self):
        self.mouser_answers(mouser_response('TCAN332DR'))
        data = self.identify_mouser(payloads.MOUSER_TCAN332DR.replace('1PTCAN332DR', '1PTCAN332D'))
        self.assertEqual(data['outcome'], 'mouser_not_found')
        self.assertTrue(data['digikey']['manual_mpn_entry_offered'])

    def test_several_mouser_part_numbers_make_the_user_pick(self):
        self.mouser_answers(mouser_response('two_mouser_part_numbers_TCAN332DR'))
        self.manufacturer('Texas Instruments')
        data = self.identify_mouser(payloads.MOUSER_TCAN332DR)
        self.assertEqual(data['outcome'], 'choose_digikey_candidate', data['message'])
        self.assertEqual(sentences_naming_digikey(data), [])

    def test_missing_key_blocks_without_a_request(self):
        self.plugin.set_setting('MOUSER_SEARCH_API_KEY', '')
        data = self.identify_mouser()
        self.assertEqual(data['outcome'], 'mouser_api_key_not_set')
        self.assertEqual(self.mouser_transport.sent_requests, [])

    def test_lookups_switched_off_block_without_a_request(self):
        self.plugin.set_setting('MOUSER_LOOKUPS', False)
        data = self.identify_mouser()
        self.assertEqual(data['outcome'], 'mouser_lookups_off')
        self.assertEqual(self.mouser_transport.sent_requests, [])

    def test_lookup_failures_block_with_their_reason(self):
        for response, outcome in (
            (json_response(500, {}), 'mouser_server_error'),
            (json_response(429, {}), 'mouser_rate_limited'),
            (json_response(200, mouser_body('invalid_api_key')), 'mouser_authentication_failed'),
            (json_response(200, {'Errors': [{'Message': 'Bad request.'}]}), 'mouser_request_rejected'),
            (json_response(200, {'Errors': [], 'SearchResults': {'Parts': 'x'}}), 'mouser_malformed_response'),
        ):
            with self.subTest(outcome=outcome):
                self.mouser_provider.forget_client()
                self.mouser_answers(response)
                data = self.identify_mouser()
                self.assertEqual(data['outcome'], outcome)
                self.assertIsNone(data['receive_plan'])
                self.assertNotIn(TEST_MOUSER_API_KEY, str(data))

    def test_typed_mouser_part_number(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        data = self.identify(supplier='Mouser', supplier_sku='810-NTCG103JF103JTDS')
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertIsNone(data['receive_plan']['receipt_key'])


class MouserReceiveTest(MouserTestCase):
    def test_new_part_end_to_end_names_mouser_never_digikey(self):
        ParameterTemplate.objects.create(name='Resistance', units='ohm')
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        self.answer_photo_requests_with(photo_response(generated_image_bytes('JPEG')))
        data = self.receive_mouser()
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual(sentences_naming_digikey(data), [])

        mouser = Company.objects.get(name='Mouser')
        self.assertEqual(mouser.website, 'https://www.mouser.com')
        self.assertEqual(int(self.plugin.get_setting('MOUSER_SUPPLIER_COMPANY')), mouser.pk)
        supplier_part = SupplierPart.objects.get(supplier=mouser)
        self.assertEqual(supplier_part.SKU, '810-NTCG103JF103JTDS')
        self.assertEqual(supplier_part.manufacturer_part.manufacturer, self.tdk)

        stock_item = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        receipt = self.receipt_of(data)
        self.assertEqual(receipt['supplier'], 'Mouser')
        self.assertEqual(receipt['mouser_product_number'], '810-NTCG103JF103JTDS')
        self.assertEqual(receipt['order_line'], payloads.DUMMY_MOUSER_ORDER_LINE)
        self.assertEqual(receipt['sales_order'], payloads.DUMMY_MOUSER_SALES_ORDER)
        self.assertEqual(receipt['customer_purchase_order'], payloads.DUMMY_MOUSER_PURCHASE_ORDER)
        self.assertEqual(receipt['receipt_key'], NTC_RECEIPT_KEY)
        self.assertNotIn('digikey_product_number', receipt)
        self.assertEqual(sentences_naming_digikey(stock_item.metadata), [])
        tracking_notes = [each.notes or '' for each in self.stock_tracking_entries(stock_item)]
        self.assertTrue(any('Mouser 810-NTCG103JF103JTDS' in each for each in tracking_notes), tracking_notes)
        self.assertEqual([each for each in tracking_notes if 'DigiKey' in each], [])

        self.assertTrue(data['part_photo_attached'])
        (photo_request,) = self.photo_session.sent_requests
        self.assertTrue(photo_request.url.startswith('https://www.mouser.com/'))
        self.assertIn(str(mouser_name_id(NTC_MOUSER_CATEGORY)), self.plugin_metadata('remembered_categories_mouser'))
        self.assertEqual(self.plugin_metadata('remembered_categories'), {})

    def test_the_same_bag_twice_is_flagged_and_can_be_received_again_anyway(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        self.assertEqual(self.receive_mouser()['outcome'], 'received')
        data = self.receive_mouser()
        self.assertEqual(data['outcome'], 'duplicate_receipt')
        self.assertEqual(len(data['previous_receipts']), 1)
        self.assertEqual(self.receive_mouser(receive_duplicate_anyway=True)['outcome'], 'received')

    def test_another_line_of_the_order_is_another_bag(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        self.assertEqual(self.receive_mouser()['outcome'], 'received')
        plan = self.identify_mouser(NTC_BAG_OF_ANOTHER_LINE)['receive_plan']
        self.assertEqual(plan['kind'], 'add_stock')
        self.assertFalse(plan['supplier_part']['will_create'])
        self.assertEqual(plan['previous_receipts'], [])

    def test_remembered_categories_are_listed_and_forgotten_as_mouser(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        self.assertEqual(self.receive_mouser()['outcome'], 'received')
        categories_url = reverse(f'plugin:{PLUGIN_SLUG}:remembered-categories')
        (listed,) = self.get(categories_url, expected_code=200).data['remembered_categories']
        self.assertEqual((listed['supplier'], listed['digikey_category_name']), ('Mouser', NTC_MOUSER_CATEGORY))
        detail_url = reverse(
            f'plugin:{PLUGIN_SLUG}:remembered-category', kwargs={'digikey_category_id': listed['digikey_category_id']}
        )
        self.delete(f'{detail_url}?supplier=Mouser', expected_code=204)


class MouserCheckTest(MouserTestCase):
    def setUp(self):
        super().setUp()
        self.mouser = Company.objects.create(name='Mouser', is_supplier=True, is_manufacturer=False)
        self.existing = self.manufacturer_part(self.tdk, 'NTCG103JF103JTDS', 'NTC 10k 0402')
        self.supplier_part = SupplierPart.objects.create(
            part=self.existing.part, supplier=self.mouser, SKU='810-NTCG103JF103JTDS', manufacturer_part=self.existing
        )
        ParameterTemplate.objects.create(name='Resistance', units='ohm')

    def test_stock_check_finds_the_mouser_supplier_part(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        data = self.identify_mouser(check_mode='stock_check')
        check_plan = data['check_plan']
        self.assertEqual(check_plan['part']['part_id'], self.existing.part.pk)
        self.assertEqual(check_plan['supplier_part']['sku'], '810-NTCG103JF103JTDS')
        self.assertEqual(sentences_naming_digikey(data), [])

    def test_part_check_offers_mouser_attributes(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        data = self.identify_mouser(check_mode='part_check')
        parameters = data['check_plan']['part_check']['parameters']
        resistance = next(each for each in parameters if each['digikey_name'] == 'Resistance')
        self.assertEqual(resistance['status'], 'fill')
        self.assertEqual(sentences_naming_digikey(data), [])
