"""Runs only inside InvenTree's test runner: a manufacturer part number typed on the card, searched at DigiKey and
Mouser, through /identify/, /receive/ and the checks, against real InvenTree rows.

Every supplier answer is hand-written here from the recorded fixtures' shapes, with dummy manufacturers, part numbers
and supplier part numbers; nothing reaches DigiKey or Mouser.
"""

import copy

from django.urls import reverse

from company.models import Company, ManufacturerPart, SupplierPart
from plugin.models import PluginConfig
from stock.models import StockItem

from bingoblin.tests.digikey_api_test_support import json_response, recorded_body
from bingoblin.tests.mouser_api_test_support import mouser_body
from bingoblin.tests.test_mouser_integration import MouserTestCase
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG

TYPED_MPN = 'BG7001IDE#PBF'
ACME = 'Acme Semiconductor'
GLOBEX = 'Globex Devices'
ACME_DIGIKEY_ID = 90001
GLOBEX_DIGIKEY_ID = 90002
ACME_DIGIKEY_SKUS = ('BG7001IDE#PBF-ND', 'BG7001IDE#PBFCT-ND')
ACME_MOUSER_SKU = '999-BG7001IDE#PBF'
GLOBEX_MOUSER_SKU = '998-BG7001IDE#PBF'
RECEIVE_ID = '5d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a'
CHECK_ID = '6e2f3a4b-5c6d-4e7f-8a9b-0c1d2e3f4a5b'


def digikey_product(mpn: str, manufacturer_name: str, manufacturer_id: int, skus=ACME_DIGIKEY_SKUS) -> dict:
    product = copy.deepcopy(recorded_body('keyword_search_RMCF0805FT33R0')['Products'][0])
    template_variation = product['ProductVariations'][0]
    product.update(
        {
            'Manufacturer': {'Id': manufacturer_id, 'Name': manufacturer_name},
            'ManufacturerProductNumber': mpn,
            'Description': {'ProductDescription': f'TEST PART {mpn}', 'DetailedDescription': f'Dummy part {mpn}'},
            'ProductUrl': f'https://www.digikey.com/en/products/detail/dummy/{mpn}/1',
            'ProductVariations': [
                {**copy.deepcopy(template_variation), 'DigiKeyProductNumber': sku} for sku in skus
            ],
        }
    )
    return product


def digikey_search_response(*products: dict, products_count: int | None = None):
    return json_response(
        200,
        {
            'Products': list(products),
            'ProductsCount': len(products) if products_count is None else products_count,
            'ExactMatches': [],
            'SearchLocaleUsed': {'Site': 'US', 'Language': 'en', 'Currency': 'USD'},
        },
    )


def mouser_part(mpn: str, manufacturer_name: str, mouser_sku: str) -> dict:
    part = mouser_body('LTC2865IDE#PBF')['SearchResults']['Parts'][0]
    part.update(
        {
            'Manufacturer': manufacturer_name,
            'ManufacturerPartNumber': mpn,
            'MouserPartNumber': mouser_sku,
            'Description': f'Dummy Mouser part {mpn}',
            'ProductDetailUrl': f'https://www.mouser.com/ProductDetail/dummy/{mpn}',
        }
    )
    return part


def mouser_search_response(*parts: dict):
    return json_response(200, {'Errors': [], 'SearchResults': {'NumberOfResult': len(parts), 'Parts': list(parts)}})


class MpnSearchTestCase(MouserTestCase):
    def setUp(self):
        super().setUp()
        self.acme = self.manufacturer(ACME)
        self.globex = self.manufacturer(GLOBEX)

    def suppliers_answer(self, digikey_products=(), mouser_parts=(), digikey_response=None, mouser_response=None):
        self.digikey_answers(digikey_response or digikey_search_response(*digikey_products))
        self.mouser_answers(mouser_response or mouser_search_response(*mouser_parts))

    def acme_at_both_suppliers(self):
        self.suppliers_answer(
            [digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)], [mouser_part(TYPED_MPN, ACME, ACME_MOUSER_SKU)]
        )

    def identify_mpn(self, mpn=TYPED_MPN, **body) -> dict:
        return self.identify(manufacturer_part_number=mpn, **body)

    def receive_mpn(self, mpn=TYPED_MPN, **body) -> dict:
        body.setdefault('part_category_id', self.resistors.pk)
        body.setdefault('quantity', 25)
        return self.receive(manufacturer_part_number=mpn, **body)

    def source(self, data, supplier: str) -> dict:
        return next(each for each in data['mpn_search']['sources'] if each['supplier'] == supplier)


class MpnSearchIdentifyTest(MpnSearchTestCase):
    def test_one_manufacturer_at_both_suppliers_is_chosen_without_asking(self):
        self.acme_at_both_suppliers()
        before = self.counts()
        data = self.identify_mpn(f'  {TYPED_MPN.lower()} ')
        self.assertEqual(self.counts(), before)
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        search = data['mpn_search']
        self.assertEqual(search['typed_manufacturer_part_number'], TYPED_MPN.lower())
        self.assertEqual([each['key'] for each in search['manufacturers']], [f'company:{self.acme.pk}'])
        self.assertEqual(search['chosen_manufacturer_key'], f'company:{self.acme.pk}')
        self.assertFalse(search['manufacturer_chosen_by_user'])
        self.assertEqual(search['data_source_supplier'], 'DigiKey')
        self.assertEqual(
            [(each['supplier'], each['status']) for each in search['sources']],
            [('DigiKey', 'matched'), ('Mouser', 'matched'), ('LCSC', 'not_searchable')],
        )
        self.assertIn('partner API', self.source(data, 'LCSC')['message'])
        self.assertEqual(
            [(each['supplier'], each['sku'], each['ticked']) for each in search['supplier_part_options']],
            [('DigiKey', ACME_DIGIKEY_SKUS[0], False), ('DigiKey', ACME_DIGIKEY_SKUS[1], False), ('Mouser', ACME_MOUSER_SKU, False)],
        )
        self.assertEqual(data['manufacturer']['company']['company_id'], self.acme.pk)
        plan = data['receive_plan']
        self.assertEqual(plan['proposed_part'], {'name': TYPED_MPN, 'description': f'TEST PART {TYPED_MPN}'})
        self.assertFalse(plan['supplier_part']['will_create'])
        self.assertIsNone(plan['supplier_part']['sku'])
        self.assertFalse(plan['digikey_supplier']['will_create'])
        self.assertFalse(plan['variant_choice_needed'])
        self.assertIsNone(plan['receipt_key'])
        self.assertEqual(plan['previous_receipts'], [])
        self.assertEqual(plan['mpn_search']['data_source']['supplier'], 'DigiKey')
        self.assertTrue(all(each['status'] == 'will_create' for each in plan['mpn_search']['supplier_part_options']))
        (sent,) = self.mouser_transport.sent_requests
        self.assertEqual(sent.json_body['SearchByPartRequest']['partSearchOptions'], 'Exact')

    def test_near_misses_are_other_parts(self):
        self.suppliers_answer(
            [
                digikey_product('BG7001IDE', ACME, ACME_DIGIKEY_ID, ('BG7001IDE-ND',)),
                digikey_product('BG7001IDE#PBF-TR', ACME, ACME_DIGIKEY_ID, ('BG7001IDE#PBFTR-ND',)),
            ],
            [mouser_part('BG7001IDE#TRPBF', ACME, '999-BG7001IDE#TRPBF')],
        )
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'mpn_search_no_match', data['message'])
        self.assertEqual(self.source(data, 'DigiKey')['status'], 'no_match')
        self.assertEqual(self.source(data, 'Mouser')['status'], 'no_match')
        self.assertEqual(data['mpn_search']['manufacturers'], [])
        self.assertIsNone(data['receive_plan'])

    def test_two_manufacturers_with_the_same_mpn_ask_and_preselect_nothing(self):
        self.suppliers_answer(
            [digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)], [mouser_part(TYPED_MPN, GLOBEX, GLOBEX_MOUSER_SKU)]
        )
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'mpn_search_choose_manufacturer', data['message'])
        self.assertIsNone(data['mpn_search']['chosen_manufacturer_key'])
        self.assertTrue(data['message'].startswith('2 manufacturers make a part numbered'), data['message'])
        self.assertEqual(
            sorted(each['name'] for each in data['mpn_search']['manufacturers']), [ACME, GLOBEX]
        )
        self.assertIsNone(data['receive_plan'])

        picked = self.identify_mpn(mpn_manufacturer_key=f'company:{self.globex.pk}')
        self.assertEqual(picked['outcome'], 'new_part', picked['message'])
        self.assertTrue(picked['mpn_search']['manufacturer_chosen_by_user'])
        self.assertEqual(picked['mpn_search']['data_source_supplier'], 'Mouser')
        self.assertEqual(picked['manufacturer']['company']['company_id'], self.globex.pk)
        self.assertEqual(
            [each['sku'] for each in picked['mpn_search']['supplier_part_options']], [GLOBEX_MOUSER_SKU]
        )

    def test_an_unknown_manufacturer_key_is_rejected_and_asked_again(self):
        self.suppliers_answer(
            [digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)], [mouser_part(TYPED_MPN, GLOBEX, GLOBEX_MOUSER_SKU)]
        )
        data = self.identify_mpn(mpn_manufacturer_key='company:999999')
        self.assertEqual(data['outcome'], 'mpn_search_choose_manufacturer')
        self.assertEqual([each['choice'] for each in data['rejected_choices']], ['mpn_manufacturer_key'])

    def test_a_manufacturer_not_in_inventree_goes_through_the_usual_manufacturer_question(self):
        self.suppliers_answer([digikey_product(TYPED_MPN, 'Initrode Labs', 90003)], [])
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'choose_manufacturer', data['message'])
        self.assertEqual(data['mpn_search']['manufacturers'][0]['key'], 'name:Initrode Labs')
        self.assertEqual(data['mpn_search']['chosen_manufacturer_key'], 'name:Initrode Labs')
        data = self.identify_mpn(manufacturer_choice={'new_manufacturer': True})
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertTrue(data['receive_plan']['manufacturer']['will_create'])

    def test_an_existing_part_with_the_mpn_and_manufacturer_adds_stock(self):
        existing = self.manufacturer_part(self.acme, TYPED_MPN.lower(), 'BG7001 transceiver')
        StockItem.objects.create(part=existing.part, quantity=7, location=self.shelf)
        self.acme_at_both_suppliers()
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'add_stock_to_existing_part', data['message'])
        self.assertEqual(data['receive_plan']['part']['part_id'], existing.part.pk)
        self.assertEqual(data['receive_plan']['existing_stock']['locations'][0]['quantity'], 7)
        group = data['mpn_search']['manufacturers'][0]
        self.assertEqual(group['inventree_parts'][0]['manufacturer_part_id'], existing.pk)

    def test_mouser_not_configured_still_answers_from_digikey(self):
        self.plugin.set_setting('MOUSER_SEARCH_API_KEY', '')
        self.digikey_answers(digikey_search_response(digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)))
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(self.source(data, 'Mouser')['status'], 'not_configured')
        self.assertEqual(data['mpn_search']['chosen_manufacturer_key'], f'company:{self.acme.pk}')
        self.assertEqual(self.mouser_transport.sent_requests, [])

    def test_digikey_not_configured_still_answers_from_mouser(self):
        self.plugin.set_setting('DIGIKEY_CLIENT_ID', '')
        self.plugin.set_setting('DIGIKEY_CLIENT_SECRET', '')
        self.mouser_answers(mouser_search_response(mouser_part(TYPED_MPN, ACME, ACME_MOUSER_SKU)))
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(self.source(data, 'DigiKey')['status'], 'not_configured')
        self.assertEqual(data['mpn_search']['data_source_supplier'], 'Mouser')
        self.assertEqual(data['label']['supplier'], 'Mouser')
        self.assertEqual(self.transport.sent_requests, [])

    def test_a_failed_supplier_leaves_doubt_so_even_one_manufacturer_is_asked(self):
        self.suppliers_answer(
            [digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)], mouser_response=json_response(500, {'Errors': []})
        )
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'mpn_search_choose_manufacturer', data['message'])
        self.assertEqual(self.source(data, 'Mouser')['status'], 'failed')
        self.assertFalse(data['mpn_search']['every_source_answered_without_doubt'])

    def test_a_cut_short_digikey_list_leaves_doubt(self):
        self.suppliers_answer(
            digikey_response=digikey_search_response(
                digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID), products_count=40
            )
        )
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'mpn_search_choose_manufacturer', data['message'])
        self.assertFalse(self.source(data, 'DigiKey')['returned_every_match'])

    def test_the_user_may_take_the_data_from_mouser_instead(self):
        self.acme_at_both_suppliers()
        first = self.identify_mpn()
        mouser_key = next(
            product['data_source_key']
            for product in first['mpn_search']['manufacturers'][0]['products']
            if product['supplier'] == 'Mouser'
        )
        data = self.identify_mpn(mpn_data_source_key=mouser_key)
        self.assertEqual(data['mpn_search']['data_source_supplier'], 'Mouser')
        self.assertEqual(data['receive_plan']['proposed_part']['description'], f'Dummy Mouser part {TYPED_MPN}')

    def test_blank_and_garbled_mpns_are_refused_before_any_search(self):
        for typed in ('   ', 'BG7001\x00'):
            response = self.client.post(
                reverse(f'plugin:{PLUGIN_SLUG}:identify'), {'manufacturer_part_number': typed}, format='json'
            )
            self.assertIn(response.status_code, (200, 400), response.content)
            if response.status_code == 200:
                self.assertEqual(response.data['outcome'], 'unrecognized_barcode')
        self.assertEqual(self.transport.sent_requests, [])
        self.assertEqual(self.mouser_transport.sent_requests, [])

    def test_a_barcode_and_an_mpn_together_are_refused(self):
        self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:identify'),
            {'manufacturer_part_number': TYPED_MPN, 'barcode': 'x'},
            format='json',
            expected_code=400,
        )


class MpnSearchByHandTest(MpnSearchTestCase):
    def test_no_match_lets_the_user_type_the_manufacturer_and_create_the_part(self):
        self.suppliers_answer([], [])
        data = self.identify_mpn()
        self.assertEqual(data['outcome'], 'mpn_search_no_match')

        new_manufacturer = {'new_manufacturer': True}
        asked = self.identify_mpn(mpn_typed_manufacturer_name='Initech Components')
        self.assertEqual(asked['outcome'], 'choose_manufacturer', asked['message'])
        typed = self.identify_mpn(mpn_typed_manufacturer_name='Initech Components', manufacturer_choice=new_manufacturer)
        self.assertEqual(typed['outcome'], 'new_part', typed['message'])
        self.assertTrue(typed['mpn_search']['identified_by_hand'])
        self.assertIsNone(typed['receive_plan']['mpn_search']['data_source'])
        self.assertEqual(typed['receive_plan']['category']['resolution'], 'unresolved')

        before = self.counts()
        received = self.receive_mpn(mpn_typed_manufacturer_name='Initech Components', manufacturer_choice=new_manufacturer)
        self.assertEqual(received['outcome'], 'received', received['message'])
        after = self.counts()
        self.assertEqual(after['Company'], before['Company'] + 1)
        self.assertEqual(after['SupplierPart'], before['SupplierPart'])
        stock_item = StockItem.objects.get(pk=received['stock_item']['stock_item_id'])
        self.assertIsNone(stock_item.supplier_part)
        self.assertEqual(stock_item.part.manufacturer_parts.get().manufacturer.name, 'Initech Components')
        recorded = stock_item.metadata['bingoblin']['mpn_search']
        self.assertIsNone(recorded['data_source'])
        self.assertEqual(recorded['typed_manufacturer_name'], 'Initech Components')
        self.assertIn('manufacturer typed by hand', self.stock_tracking_entries(stock_item).get().notes)
        remembered = PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata('remembered_manufacturers', {}) or {}
        self.assertNotIn('0', remembered)

    def test_a_typed_manufacturer_inventree_knows_by_that_exact_name_is_taken(self):
        self.suppliers_answer([], [])
        data = self.identify_mpn(mpn_typed_manufacturer_name=f' {GLOBEX} ')
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(data['manufacturer']['company']['company_id'], self.globex.pk)

    def test_a_typed_manufacturer_is_refused_while_a_supplier_knows_the_mpn(self):
        self.acme_at_both_suppliers()
        data = self.identify_mpn(mpn_typed_manufacturer_name='Initech Components')
        self.assertEqual(data['outcome'], 'new_part')
        self.assertEqual(data['mpn_search']['chosen_manufacturer_key'], f'company:{self.acme.pk}')
        self.assertIn('mpn_typed_manufacturer_name', [each['choice'] for each in data['rejected_choices']])


class MpnSearchReceiveTest(MpnSearchTestCase):
    def test_receive_without_supplier_origin_records_the_search(self):
        self.acme_at_both_suppliers()
        before = self.counts()
        data = self.receive_mpn(receive_id=RECEIVE_ID)
        self.assertEqual(data['outcome'], 'received', data['message'])
        after = self.counts()
        self.assertEqual(after['SupplierPart'], before['SupplierPart'])
        self.assertEqual(after['Part'], before['Part'] + 1)
        stock_item = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        self.assertIsNone(stock_item.supplier_part)
        self.assertEqual(stock_item.quantity, 25)
        receipt = self.receipt_of(data)
        self.assertEqual(receipt['supplier'], 'DigiKey')
        self.assertIsNone(receipt['receipt_key'])
        recorded = receipt['mpn_search']
        self.assertEqual(recorded['typed_manufacturer_part_number'], TYPED_MPN)
        self.assertEqual(recorded['data_source'], {'supplier': 'DigiKey', 'skus': list(ACME_DIGIKEY_SKUS)})
        self.assertEqual(
            recorded['sources'],
            [
                {'supplier': 'DigiKey', 'status': 'matched'},
                {'supplier': 'Mouser', 'status': 'matched'},
                {'supplier': 'LCSC', 'status': 'not_searchable'},
            ],
        )
        self.assertEqual(recorded['supplier_parts_added'], [])
        manufacturer_part = ManufacturerPart.objects.get(part=stock_item.part)
        self.assertEqual(recorded['manufacturer_part_id'], manufacturer_part.pk)
        note = self.stock_tracking_entries(stock_item).get().notes
        self.assertIn(f'identified by manufacturer part number search for "{TYPED_MPN}"', note)
        self.assertIn('data from DigiKey', note)

        replay = self.receive_mpn(receive_id=RECEIVE_ID)
        self.assertEqual(replay['outcome'], 'received', replay['message'])
        self.assertEqual(replay['stock_item']['stock_item_id'], stock_item.pk)
        self.assertEqual(self.counts(), after)

    def test_ticked_options_become_supplier_parts_with_a_new_supplier_company(self):
        self.acme_at_both_suppliers()
        ticked = [f'DigiKey|{ACME_DIGIKEY_SKUS[1]}', f'Mouser|{ACME_MOUSER_SKU}']
        plan = self.identify_mpn(mpn_supplier_part_keys=ticked)['receive_plan']
        options = {each['key']: each for each in plan['mpn_search']['supplier_part_options']}
        self.assertTrue(options[ticked[0]]['will_be_created'])
        self.assertIsNone(options[ticked[1]]['supplier_company'])
        self.assertFalse(options[f'DigiKey|{ACME_DIGIKEY_SKUS[0]}']['will_be_created'])

        data = self.receive_mpn(mpn_supplier_part_keys=ticked)
        self.assertEqual(data['outcome'], 'received', data['message'])
        stock_item = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        self.assertIsNone(stock_item.supplier_part)
        added = SupplierPart.objects.filter(part=stock_item.part).order_by('pk')
        self.assertEqual([(each.supplier.name, each.SKU) for each in added], [('DigiKey', ACME_DIGIKEY_SKUS[1]), ('Mouser', ACME_MOUSER_SKU)])
        self.assertTrue(all(each.manufacturer_part.MPN == TYPED_MPN for each in added))
        self.assertEqual(Company.objects.filter(name='Mouser').count(), 1)
        self.assertEqual([each['sku'] for each in data['created']['supplier_parts']], [ACME_DIGIKEY_SKUS[1], ACME_MOUSER_SKU])
        self.assertEqual([each['name'] for each in data['created']['supplier_companies']], ['Mouser'])
        self.assertEqual(data['message'].count(ACME_MOUSER_SKU), 0, data['message'])
        self.assertIn('Mouser supplier part, ', data['message'])
        self.assertEqual(
            self.receipt_of(data)['mpn_search']['supplier_parts_added'],
            [{'supplier': 'DigiKey', 'sku': ACME_DIGIKEY_SKUS[1]}, {'supplier': 'Mouser', 'sku': ACME_MOUSER_SKU}],
        )
        self.assertIn(f'added Mouser supplier part {ACME_MOUSER_SKU}', self.stock_tracking_entries(stock_item).get().notes)

    def test_a_ticked_supplier_part_of_another_part_blocks_the_receive(self):
        other = self.manufacturer_part(self.globex, 'OTHER-1', 'another part')
        SupplierPart.objects.create(part=other.part, supplier=self.digikey, SKU=ACME_DIGIKEY_SKUS[0], manufacturer_part=other)
        self.acme_at_both_suppliers()
        before = self.counts()
        data = self.receive_mpn(mpn_supplier_part_keys=[f'DigiKey|{ACME_DIGIKEY_SKUS[0]}'])
        self.assertNotEqual(data['outcome'], 'received')
        self.assertIn('another part', data['message'])
        self.assertEqual(self.counts(), before)

    def test_an_unknown_ticked_key_is_rejected(self):
        self.acme_at_both_suppliers()
        data = self.identify_mpn(mpn_supplier_part_keys=['DigiKey|NOT-OFFERED-ND'])
        self.assertIn('mpn_supplier_part_keys', [each['choice'] for each in data['rejected_choices']])

    def test_a_choose_manufacturer_answer_cannot_be_received(self):
        self.suppliers_answer(
            [digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)], [mouser_part(TYPED_MPN, GLOBEX, GLOBEX_MOUSER_SKU)]
        )
        before = self.counts()
        data = self.receive_mpn()
        self.assertEqual(data['outcome'], 'not_receivable', data['message'])
        self.assertEqual(self.counts(), before)


class MpnSearchCheckTest(MpnSearchTestCase):
    roles = MpnSearchTestCase.roles + ['stock.change']

    def test_part_check_finds_the_part_by_mpn_and_manufacturer(self):
        existing = self.manufacturer_part(self.acme, TYPED_MPN, 'BG7001 transceiver')
        self.acme_at_both_suppliers()
        data = self.identify_mpn(check_mode='part_check')
        plan = data['check_plan']
        self.assertEqual(plan['identified_by'], 'manufacturer_part_number')
        self.assertEqual(plan['part']['part_id'], existing.part.pk)

    def test_stock_check_counts_stock_of_the_part_picked_among_manufacturers(self):
        existing = self.manufacturer_part(self.globex, TYPED_MPN, 'BG7001 Globex')
        item = StockItem.objects.create(part=existing.part, quantity=40, location=self.shelf)
        self.suppliers_answer(
            [digikey_product(TYPED_MPN, ACME, ACME_DIGIKEY_ID)], [mouser_part(TYPED_MPN, GLOBEX, GLOBEX_MOUSER_SKU)]
        )
        asked = self.identify_mpn(check_mode='stock_check')
        self.assertEqual(asked['outcome'], 'mpn_search_choose_manufacturer')
        self.assertIsNone(asked['check_plan'])
        data = self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:stock-check'),
            {
                'manufacturer_part_number': TYPED_MPN,
                'mpn_manufacturer_key': f'company:{self.globex.pk}',
                'stock_item_id': item.pk,
                'counted_quantity': 33,
                'check_id': CHECK_ID,
            },
            format='json',
            expected_code=200,
        ).data
        self.assertEqual(data['outcome'], 'counted', data['message'])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 33)
