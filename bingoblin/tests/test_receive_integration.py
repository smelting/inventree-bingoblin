"""Runs only inside InvenTree's test runner: the receive plan of /identify/ and POST /receive/ against real InvenTree rows.

DigiKey answers come from recorded responses through the live plugin's client provider; nothing reaches DigiKey.
"""

from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from audit.models import AuditLogEntry
from common.models import Attachment
from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part, PartCategory
from plugin.models import PluginConfig
from stock.models import StockItem, StockLocation
from stock.status_codes import StockHistoryCode

from bingoblin.receiving.receive_plan import receipt_key_for_label
from bingoblin.scanner.identify import decode_scanned_barcode
from bingoblin.suppliers.digikey_api.products import category_path_from_json, digikey_product_from_json
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import json_response, recorded_body, recorded_response
from bingoblin.tests.test_identify_integration import (
    PRODUCT_33R0,
    STACKPOLE_DIGIKEY_ID,
    STACKPOLE_EXACT_NAME,
    IdentifyTestCase,
)
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG

CHIP_RESISTOR_DIGIKEY_CATEGORY_ID = 52
CHIP_RESISTOR_DIGIKEY_CATEGORY_NAME = 'Chip Resistor - Surface Mount'
PICKED_33R0_WITH_SALES_ORDER = payloads.SITE_DIGIKEY_RMCF_33R0_BACKTICK_SEPARATORS
PICKED_33R0_WITHOUT_SALES_ORDER = payloads.SITE_DIGIKEY_RMCF_33R0


def product_33r0_with_category_chain():
    """The recorded fixture lost ChildCategories when it was trimmed; this restores DigiKey's nesting."""
    body = recorded_body(PRODUCT_33R0)
    body['Product']['Category']['ChildCategories'] = [
        {
            'CategoryId': CHIP_RESISTOR_DIGIKEY_CATEGORY_ID,
            'ParentId': 2,
            'Name': CHIP_RESISTOR_DIGIKEY_CATEGORY_NAME,
            'ChildCategories': [],
        }
    ]
    return json_response(200, body)


def yageo_prepack_product():
    body = recorded_body(PRODUCT_33R0)
    product = body['Product']
    product['ManufacturerProductNumber'] = 'PU5931FKNPA0U5L'
    product['Manufacturer'] = {'Id': 13, 'Name': 'YAGEO'}
    product['ProductVariations'] = [
        {'DigiKeyProductNumber': 'YAG4099CT-ND', 'PackageType': {'Id': 2, 'Name': 'Cut Tape (CT)'}}
    ]
    return json_response(200, body)


class DigiKeyCategoryParsingTest(IdentifyTestCase):
    def test_the_scrubbed_fixture_has_only_the_top_category(self):
        product = digikey_product_from_json(recorded_body(PRODUCT_33R0)['Product'])
        self.assertEqual([(each.category_id, each.name) for each in product.category_path], [(2, 'Resistors')])
        self.assertEqual(product.photo_url, 'https://mm.digikey.com/Volume0/opasdata/d220001/medias/images/639/0805-RMCF-Series.jpg')

    def test_nested_child_categories_are_followed_to_the_deepest(self):
        path = category_path_from_json(
            {'CategoryId': 1, 'Name': 'A', 'ChildCategories': [{'CategoryId': 2, 'Name': 'B', 'ChildCategories': [{'CategoryId': 3, 'Name': 'C'}]}]}
        )
        self.assertEqual([each.category_id for each in path], [1, 2, 3])

    def test_several_children_or_a_malformed_child_end_the_path(self):
        two_children = {'CategoryId': 1, 'Name': 'A', 'ChildCategories': [{'CategoryId': 2, 'Name': 'B'}, {'CategoryId': 3, 'Name': 'C'}]}
        self.assertEqual([each.category_id for each in category_path_from_json(two_children)], [1])
        malformed = {'CategoryId': 1, 'Name': 'A', 'ChildCategories': [{'CategoryId': 'x', 'Name': 'B'}]}
        self.assertEqual([each.category_id for each in category_path_from_json(malformed)], [1])
        self.assertEqual(category_path_from_json(None), ())
        self.assertEqual(category_path_from_json([1]), ())

    def test_identify_reports_the_category_path_and_photo(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(product_33r0_with_category_chain())
        product = self.identify()['digikey']['product']
        self.assertEqual(
            product['category_path'],
            [
                {'digikey_category_id': 2, 'name': 'Resistors'},
                {'digikey_category_id': CHIP_RESISTOR_DIGIKEY_CATEGORY_ID, 'name': CHIP_RESISTOR_DIGIKEY_CATEGORY_NAME},
            ],
        )
        self.assertTrue(product['photo_url'].endswith('0805-RMCF-Series.jpg'))


class ReceiptKeyTest(IdentifyTestCase):
    def test_prepack_uses_the_license_plate_and_picked_the_bag_fields(self):
        prepack = decode_scanned_barcode(payloads.SITE_DIGIKEY_YAGEO_PREPACK_BACKTICK_SEPARATORS)
        self.assertEqual(receipt_key_for_label(prepack), 'digikey:prepack:00000000.11111111.22222222.33333333AAAA')
        picked = decode_scanned_barcode(PICKED_33R0_WITH_SALES_ORDER)
        self.assertEqual(receipt_key_for_label(picked), 'digikey:picked:RMCF0805FT33R0CT-ND|10000001|E2243101460|100')

    def test_a_label_without_lot_has_no_receipt_key(self):
        from bingoblin.scanner.identify import label_from_manually_entered_sku
        from bingoblin.scanner.scanned_label import Supplier

        self.assertIsNone(receipt_key_for_label(label_from_manually_entered_sku(Supplier.DIGIKEY, 'RMCF0805FT33R0CT-ND')))


class ReceiveTestCase(IdentifyTestCase):
    roles = ['part.view', 'part.add', 'stock.view', 'stock.add', 'purchase_order.view', 'purchase_order.add']

    def setUp(self):
        super().setUp()
        self.resistors = PartCategory.objects.create(name='Resistors')
        self.electronics = PartCategory.objects.create(name='Electronics', structural=True)
        self.shelf = StockLocation.objects.create(name='Shelf A')
        self.building = StockLocation.objects.create(name='Building', structural=True)

    def receive(self, expected_code=200, **body):
        if 'supplier_sku' not in body and 'manufacturer_part_number' not in body:
            body.setdefault('barcode', PICKED_33R0_WITH_SALES_ORDER)
        body.setdefault('stock_location_id', self.shelf.pk)
        body.setdefault('quantity', 100)
        return self.post(reverse(f'plugin:{PLUGIN_SLUG}:receive'), body, format='json', expected_code=expected_code).data

    def counts(self) -> dict:
        return {
            model.__name__: model.objects.count()
            for model in (Company, Part, ManufacturerPart, SupplierPart, StockItem, Attachment)
        }

    def stock_tracking_entries(self, stock_item):
        return AuditLogEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(StockItem), object_pk=str(stock_item.pk)
        )

    def remembered_categories(self) -> dict:
        return PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata('remembered_categories', {}) or {}


class ReceiveNewPartTest(ReceiveTestCase):
    def test_url(self):
        self.assertEqual(reverse(f'plugin:{PLUGIN_SLUG}:receive'), f'/plugin/{PLUGIN_SLUG}/receive/')

    def test_identify_plans_a_new_part_and_writes_nothing(self):
        stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(product_33r0_with_category_chain())
        before = self.counts()
        plan = self.identify(barcode=PICKED_33R0_WITH_SALES_ORDER)['receive_plan']
        self.assertEqual(self.counts(), before)
        self.assertEqual(plan['kind'], 'new_part')
        self.assertIsNone(plan['part'])
        self.assertEqual(plan['proposed_part'], {'name': 'RMCF0805FT33R0', 'description': 'RES 33 OHM 1% 1/8W 0805'})
        self.assertEqual(plan['manufacturer'], {'company': plan['manufacturer']['company'], 'will_create': False, 'name': STACKPOLE_EXACT_NAME})
        self.assertEqual(plan['manufacturer']['company']['company_id'], stackpole.pk)
        self.assertEqual(plan['manufacturer_part'], {'existing': None, 'will_create': True, 'manufacturer_part_number': 'RMCF0805FT33R0'})
        self.assertEqual(
            plan['supplier_part'], {'existing': None, 'will_create': True, 'sku': 'RMCF0805FT33R0CT-ND', 'packaging': 'Cut Tape (CT)'}
        )
        self.assertEqual(plan['digikey_supplier']['company']['company_id'], self.digikey.pk)
        self.assertFalse(plan['digikey_supplier']['will_create'])
        self.assertFalse(plan['variant_choice_needed'])
        self.assertEqual(len(plan['variant_options']), 3)
        self.assertEqual(
            plan['category'],
            {
                'needed': True,
                'resolution': 'unresolved',
                'category': None,
                'remembered_choice': None,
                'digikey_category': {'digikey_category_id': CHIP_RESISTOR_DIGIKEY_CATEGORY_ID, 'name': CHIP_RESISTOR_DIGIKEY_CATEGORY_NAME},
                'starter_suggestion': None,
            },
        )
        self.assertEqual(plan['quantity_from_label'], 100)
        self.assertEqual(plan['batch'], 'E2243101460')
        self.assertEqual(plan['receipt_key'], 'digikey:picked:RMCF0805FT33R0CT-ND|10000001|E2243101460|100')
        self.assertEqual(plan['previous_receipts'], [])
        self.assertIsNone(plan['blocked_reason'])

    def test_a_question_outcome_has_no_plan(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify()
        self.assertEqual(data['outcome'], 'choose_manufacturer')
        self.assertIsNone(data['receive_plan'])

    def test_new_part_end_to_end(self):
        stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.receive(part_category_id=self.resistors.pk, quantity=90)
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual(data['identify']['outcome'], 'new_part')

        part = Part.objects.get(name='RMCF0805FT33R0')
        self.assertEqual(part.description, 'RES 33 OHM 1% 1/8W 0805')
        self.assertEqual(part.category, self.resistors)
        self.assertTrue(part.purchaseable)
        self.assertTrue(part.component)
        self.assertEqual(part.creation_user, self.user)

        manufacturer_part = ManufacturerPart.objects.get(part=part)
        self.assertEqual((manufacturer_part.manufacturer, manufacturer_part.MPN), (stackpole, 'RMCF0805FT33R0'))

        supplier_part = SupplierPart.objects.get(part=part)
        self.assertEqual(supplier_part.supplier, self.digikey)
        self.assertEqual(supplier_part.SKU, 'RMCF0805FT33R0CT-ND')
        self.assertEqual(supplier_part.manufacturer_part, manufacturer_part)
        self.assertEqual(supplier_part.packaging, 'Cut Tape (CT)')
        self.assertEqual(supplier_part.link, 'https://www.digikey.com/en/products/detail/stackpole-electronics-inc/RMCF0805FT33R0/1760586')
        self.assertEqual(supplier_part.description, 'RES 33 OHM 1% 1/8W 0805')

        (attachment,) = Attachment.objects.filter(model_type='part', model_id=part.pk)
        self.assertEqual(attachment.link, 'https://www.seielect.com/catalog/SEI-RMCF_RMCP.pdf')
        self.assertEqual(attachment.upload_user, self.user)

        stock_item = StockItem.objects.get(part=part)
        self.assertEqual(stock_item.quantity, 90)
        self.assertEqual(stock_item.location, self.shelf)
        self.assertEqual(stock_item.supplier_part, supplier_part)
        self.assertEqual(stock_item.batch, 'E2243101460')
        self.assertEqual(stock_item.packaging, 'Cut Tape (CT)')
        recorded = stock_item.metadata['bingoblin']
        self.assertEqual(recorded['date_code'], '2250')
        self.assertEqual(recorded['country_of_origin'], 'TW')
        self.assertEqual(recorded['sales_order'], '10000001')
        self.assertEqual(recorded['invoice'], '200000002')
        self.assertEqual(recorded['label_quantity'], 100)
        self.assertEqual(recorded['raw_barcode'], decode_scanned_barcode(PICKED_33R0_WITH_SALES_ORDER).raw_barcode)
        self.assertEqual(recorded['received_by_username'], self.user.get_username())
        self.assertIsNone(recorded['prepack_license_plate'])

        (entry,) = self.stock_tracking_entries(stock_item)
        self.assertEqual(entry.event_type, StockHistoryCode.CREATED)
        self.assertEqual(entry.actor, self.user)
        self.assertIn('BinGoblin plugin', entry.notes)
        self.assertIn(self.user.get_username(), entry.notes)
        self.assertIn('lot E2243101460', entry.notes)

        created = data['created']
        self.assertEqual(created['part']['part_id'], part.pk)
        self.assertEqual(created['manufacturer_part']['manufacturer_part_id'], manufacturer_part.pk)
        self.assertEqual(created['supplier_part']['supplier_part_id'], supplier_part.pk)
        self.assertIsNone(created['manufacturer'])
        self.assertIsNone(created['digikey_supplier'])
        self.assertEqual(
            data['stock_item'],
            {
                'stock_item_id': stock_item.pk,
                'quantity': 90,
                'location': {'location_id': self.shelf.pk, 'pathstring': 'Shelf A'},
                'batch': 'E2243101460',
                'part_id': part.pk,
                'web_url': stock_item.get_absolute_url(),
            },
        )

        remembered = self.remembered_categories()[str(CHIP_RESISTOR_DIGIKEY_CATEGORY_ID)]
        self.assertEqual(remembered['category_id'], self.resistors.pk)
        self.assertEqual(remembered['digikey_category_name'], CHIP_RESISTOR_DIGIKEY_CATEGORY_NAME)

    def test_new_manufacturer_is_created_and_remembered(self):
        self.digikey_answers(product_33r0_with_category_chain(), recorded_response(PRODUCT_33R0))
        plan = self.identify(manufacturer_choice={'new_manufacturer': True})['receive_plan']
        self.assertEqual(plan['manufacturer'], {'company': None, 'will_create': True, 'name': STACKPOLE_EXACT_NAME})
        data = self.receive(manufacturer_choice={'new_manufacturer': True}, part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'received', data['message'])
        company = Company.objects.get(pk=data['created']['manufacturer']['company_id'])
        self.assertEqual(company.name, STACKPOLE_EXACT_NAME)
        self.assertTrue(company.is_manufacturer)
        self.assertFalse(company.is_supplier)
        self.assertEqual(ManufacturerPart.objects.get(MPN='RMCF0805FT33R0').manufacturer, company)
        stored = PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata('remembered_manufacturer_choices')
        self.assertEqual(stored[str(STACKPOLE_DIGIKEY_ID)]['company_id'], company.pk)

    def test_digikey_supplier_is_created_once_and_the_setting_points_at_it(self):
        self.digikey.delete()
        self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(3)))
        plan = self.identify()['receive_plan']
        self.assertEqual(plan['digikey_supplier'], {'company': None, 'will_create': True, 'name': 'DigiKey'})

        first = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(first['outcome'], 'received', first['message'])
        digikey = Company.objects.get(pk=first['created']['digikey_supplier']['company_id'])
        self.assertEqual(digikey.name, 'DigiKey')
        self.assertTrue(digikey.is_supplier)
        self.assertFalse(digikey.is_manufacturer)
        self.assertEqual(int(self.plugin.get_setting('DIGIKEY_SUPPLIER_COMPANY')), digikey.pk)

        second = self.receive(barcode=payloads.SITE_DIGIKEY_RMCF_33R0_BACKTICK_SEPARATORS, receive_duplicate_anyway=True)
        self.assertEqual(second['outcome'], 'received', second['message'])
        self.assertIsNone(second['created']['digikey_supplier'])
        self.assertIsNone(second['created']['supplier_part'])
        self.assertEqual(Company.objects.filter(is_supplier=True).count(), 1)


class ReceiveAddStockTest(ReceiveTestCase):
    def test_add_stock_creates_a_new_stock_item_and_reuses_the_supplier_part(self):
        existing = self.manufacturer_part(self.manufacturer(STACKPOLE_EXACT_NAME), 'RMCF0805FT33R0')
        supplier_part = SupplierPart.objects.create(
            part=existing.part, supplier=self.digikey, SKU='RMCF0805FT33R0CT-ND', manufacturer_part=existing
        )
        earlier_stock = StockItem.objects.create(part=existing.part, supplier_part=supplier_part, quantity=5, location=self.shelf)
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))

        plan = self.identify()['receive_plan']
        self.assertEqual(plan['kind'], 'add_stock')
        self.assertEqual(plan['part']['part_id'], existing.part.pk)
        self.assertIsNone(plan['proposed_part'])
        self.assertEqual(plan['supplier_part']['existing']['supplier_part_id'], supplier_part.pk)
        self.assertFalse(plan['supplier_part']['will_create'])
        self.assertEqual(plan['category'], {**plan['category'], 'needed': False, 'resolution': 'not_needed'})

        before = self.counts()
        data = self.receive(part_category_id=self.electronics.pk)
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual(
            data['created'],
            {
                **{key: None for key in ('manufacturer', 'part', 'manufacturer_part', 'supplier_part', 'digikey_supplier')},
                'supplier_parts': [],
                'supplier_companies': [],
            },
        )
        self.assertEqual(self.counts(), {**before, 'StockItem': before['StockItem'] + 1})
        earlier_stock.refresh_from_db()
        self.assertEqual(earlier_stock.quantity, 5)
        new_stock = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        self.assertEqual((new_stock.part, new_stock.supplier_part, new_stock.quantity), (existing.part, supplier_part, 100))

    def test_add_stock_without_a_supplier_part_creates_one(self):
        existing = self.manufacturer_part(self.manufacturer(STACKPOLE_EXACT_NAME), 'RMCF0805FT33R0')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.receive()
        self.assertEqual(data['outcome'], 'received', data['message'])
        supplier_part = SupplierPart.objects.get(pk=data['created']['supplier_part']['supplier_part_id'])
        self.assertEqual((supplier_part.part, supplier_part.manufacturer_part), (existing.part, existing))
        self.assertFalse(Attachment.objects.exists())

    def test_a_supplier_part_of_another_part_with_the_same_mpn_blocks(self):
        stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        first = self.manufacturer_part(stackpole, 'RMCF0805FT33R0', 'R 33 ohm A')
        second = self.manufacturer_part(stackpole, 'RMCF0805FT33R0', 'R 33 ohm B')
        SupplierPart.objects.create(part=first.part, supplier=self.digikey, SKU='RMCF0805FT33R0CT-ND', manufacturer_part=first)
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        plan = self.identify(manufacturer_part_choice=second.pk)['receive_plan']
        self.assertIn('R 33 ohm A', plan['blocked_reason'])
        before = self.counts()
        data = self.receive(manufacturer_part_choice=second.pk)
        self.assertEqual(data['outcome'], 'not_receivable')
        self.assertEqual(self.counts(), before)


class ReceiveChecksTest(ReceiveTestCase):
    def setUp(self):
        super().setUp()
        self.manufacturer(STACKPOLE_EXACT_NAME)

    def test_category_missing_unknown_or_structural(self):
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(4)))
        before = self.counts()
        for category_id in (None, 999999, self.electronics.pk, 'abc'):
            with self.subTest(category_id):
                body = {} if category_id is None else {'part_category_id': category_id}
                data = self.receive(**body)
                self.assertEqual(data['outcome'], 'category_needed')
                self.assertEqual(data['identify']['outcome'], 'new_part')
        self.assertEqual(self.counts(), before)

    def test_a_category_pick_is_remembered_and_preselected_next_time(self):
        self.digikey_answers(*(product_33r0_with_category_chain() for _ in range(2)))
        self.assertEqual(self.receive(part_category_id=self.resistors.pk)['outcome'], 'received')
        Part.objects.all().delete()
        category = self.identify()['receive_plan']['category']
        self.assertEqual(category['resolution'], 'remembered')
        self.assertEqual(category['category'], {'category_id': self.resistors.pk, 'pathstring': 'Resistors', 'structural': False})
        self.assertEqual(category['remembered_choice']['digikey_category_id'], CHIP_RESISTOR_DIGIKEY_CATEGORY_ID)
        self.assertEqual(category['remembered_choice']['chosen_by_username'], self.user.get_username())

    def test_a_remembered_category_that_became_structural_is_dropped(self):
        self.digikey_answers(*(product_33r0_with_category_chain() for _ in range(2)))
        self.receive(part_category_id=self.resistors.pk)
        Part.objects.all().delete()
        PartCategory.objects.filter(pk=self.resistors.pk).update(structural=True)
        self.assertEqual(self.identify()['receive_plan']['category']['resolution'], 'unresolved')
        self.assertEqual(self.remembered_categories(), {})

    def test_location_missing_unknown_or_structural(self):
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(4)))
        before = self.counts()
        for location_id in (None, 999999, self.building.pk, True):
            with self.subTest(location_id):
                data = self.receive(part_category_id=self.resistors.pk, stock_location_id=location_id)
                self.assertEqual(data['outcome'], 'location_invalid')
        self.assertEqual(self.counts(), before)

    def test_quantity_must_be_a_whole_number_above_zero(self):
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(6)))
        before = self.counts()
        for quantity in (None, 0, -3, 1.5, 'abc', True):
            with self.subTest(quantity):
                data = self.receive(part_category_id=self.resistors.pk, quantity=quantity)
                self.assertEqual(data['outcome'], 'quantity_invalid')
        self.assertEqual(self.counts(), before)

    def test_a_malformed_body_is_a_bad_request(self):
        self.receive(expected_code=400, receive_duplicate_anyway='perhaps')
        self.receive(expected_code=400, barcode='not a label')

    def test_duplicate_picked_bag_needs_an_explicit_override(self):
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(5)))
        first = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(first['outcome'], 'received')

        again = self.receive()
        self.assertEqual(again['outcome'], 'duplicate_receipt')
        (previous,) = again['previous_receipts']
        self.assertEqual(previous['stock_item']['stock_item_id'], first['stock_item']['stock_item_id'])
        self.assertEqual(previous['received_by_username'], self.user.get_username())
        self.assertTrue(previous['received_at'])
        self.assertEqual(StockItem.objects.count(), 1)

        without_sales_order = self.receive(barcode=PICKED_33R0_WITHOUT_SALES_ORDER)
        self.assertEqual(without_sales_order['outcome'], 'duplicate_receipt')

        plan = self.identify(barcode=PICKED_33R0_WITH_SALES_ORDER)['receive_plan']
        self.assertEqual(len(plan['previous_receipts']), 1)

        anyway = self.receive(receive_duplicate_anyway=True)
        self.assertEqual(anyway['outcome'], 'received')
        self.assertEqual(StockItem.objects.count(), 2)

    def test_duplicate_prepack_bag_is_found_by_its_license_plate(self):
        self.manufacturer('YAGEO')
        self.digikey_answers(*(yageo_prepack_product() for _ in range(3)))
        body = {'barcode': payloads.SITE_DIGIKEY_YAGEO_PREPACK_BACKTICK_SEPARATORS, 'quantity': 5}
        first = self.receive(**body, part_category_id=self.resistors.pk)
        self.assertEqual(first['outcome'], 'received', first['message'])
        stock_item = StockItem.objects.get(pk=first['stock_item']['stock_item_id'])
        self.assertEqual(stock_item.metadata['bingoblin']['prepack_license_plate'], '00000000.11111111.22222222.33333333AAAA')
        self.assertEqual(self.receive(**body)['outcome'], 'duplicate_receipt')
        self.assertEqual(self.receive(**body, receive_duplicate_anyway=True)['outcome'], 'received')

    def test_permission_denied_lists_what_is_missing_and_writes_nothing(self):
        self.digikey.delete()
        self.clearRoles()
        self.assignRole('part.view')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        before = self.counts()
        data = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'permission_denied')
        self.assertEqual(data['missing_permissions'], ['part.add', 'purchase_order.add', 'stock.add'])
        self.assertEqual(self.counts(), before)

    def test_adding_stock_with_an_existing_supplier_part_needs_only_stock_add(self):
        existing = ManufacturerPart.objects.get(pk=self.manufacturer_part(Company.objects.get(name=STACKPOLE_EXACT_NAME), 'RMCF0805FT33R0').pk)
        SupplierPart.objects.create(part=existing.part, supplier=self.digikey, SKU='RMCF0805FT33R0CT-ND', manufacturer_part=existing)
        self.clearRoles()
        self.assignRole('part.view')
        self.assignRole('stock.add')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.assertEqual(self.receive()['outcome'], 'received')


class ReceiveVariantChoiceTest(ReceiveTestCase):
    def test_the_variant_is_asked_for_and_validated_when_the_label_number_is_unknown(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        renamed = recorded_body('product_details_738-RMCF0805FT51R0CT-ND')['Product']
        search = json_response(200, {'Products': [renamed], 'ExactMatches': [], 'ProductsCount': 1})
        not_found = recorded_response('product_details_RMCF0805FT51R0CT-ND')
        self.digikey_answers(*(response for _ in range(4) for response in (not_found, search)))
        body = {
            'supplier': 'DigiKey',
            'supplier_sku': 'RMCF0805FT51R0CT-ND',
            'typed_manufacturer_part_number': 'RMCF0805FT51R0',
            'part_category_id': self.resistors.pk,
        }
        plan = self.identify(**{key: body[key] for key in ('supplier', 'supplier_sku', 'typed_manufacturer_part_number')})['receive_plan']
        self.assertTrue(plan['variant_choice_needed'])
        self.assertIsNone(plan['supplier_part']['sku'])
        options = [each['digikey_product_number'] for each in plan['variant_options']]
        self.assertIn('738-RMCF0805FT51R0CT-ND', options)
        self.assertIsNone(plan['receipt_key'])

        self.assertEqual(self.receive(**body)['outcome'], 'variant_choice_needed')
        forged = self.receive(**body, digikey_variant_product_number='RMCF0805FT33R0CT-ND')
        self.assertEqual(forged['outcome'], 'variant_choice_needed')
        self.assertEqual(forged['identify']['rejected_choices'][-1]['choice'], 'digikey_variant_product_number')
        self.assertFalse(SupplierPart.objects.exists())

        data = self.receive(**body, digikey_variant_product_number='738-RMCF0805FT51R0CT-ND')
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual(SupplierPart.objects.get().SKU, '738-RMCF0805FT51R0CT-ND')

    def test_a_variant_answer_is_refused_when_the_label_already_names_it(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify(digikey_variant_product_number='RMCF0805FT33R0TR-ND')
        self.assertEqual(data['receive_plan']['supplier_part']['sku'], 'RMCF0805FT33R0CT-ND')
        self.assertEqual(data['rejected_choices'][-1]['choice'], 'digikey_variant_product_number')


class ReceiveSafetyTest(ReceiveTestCase):
    def setUp(self):
        super().setUp()
        self.stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)

    def test_data_changed_since_identify_is_not_receivable(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        self.assertEqual(self.identify()['outcome'], 'new_part')
        wrong = self.manufacturer_part(self.stackpole, 'RMCF0805FT33R1')
        SupplierPart.objects.create(part=wrong.part, supplier=self.digikey, SKU='RMCF0805FT33R0CT-ND', manufacturer_part=wrong)
        before = self.counts()
        data = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'not_receivable')
        self.assertEqual(data['identify']['outcome'], 'inventree_conflict')
        self.assertEqual(self.counts(), before)

    def test_a_part_created_meanwhile_by_another_receive_is_not_created_twice(self):
        """The other receive commits while this one waits for DigiKey; matching runs afterwards, under the lock."""
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        original_send = self.transport.send

        def send_then_let_the_other_receive_commit(*arguments, **keyword_arguments):
            response = original_send(*arguments, **keyword_arguments)
            if not arguments[1].endswith('/v1/oauth2/token') and not Part.objects.filter(name='RMCF0805FT33R0').exists():
                self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0')
            return response

        self.transport.send = send_then_let_the_other_receive_commit
        refused = self.receive(part_category_id=self.resistors.pk, expected_receive_plan_kind='new_part')
        self.assertEqual(refused['outcome'], 'not_receivable')
        self.assertEqual(refused['identify']['outcome'], 'add_stock_to_existing_part')

        data = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'received')
        self.assertEqual(Part.objects.filter(name='RMCF0805FT33R0').count(), 1)
        self.assertEqual(data['stock_item']['part_id'], Part.objects.get(name='RMCF0805FT33R0').pk)

    def test_an_exception_mid_transaction_rolls_everything_back(self):
        self.digikey.delete()
        self.digikey_answers(product_33r0_with_category_chain())
        before = self.counts()
        with mock.patch.object(StockItem, 'save', side_effect=RuntimeError('disk on fire')):
            data = self.receive(manufacturer_choice={'new_manufacturer': True}, part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'receive_failed')
        self.assertIn('nothing was written', data['message'])
        self.assertIn('disk on fire', data['message'])
        self.assertEqual(data['identify']['outcome'], 'new_part')
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.remembered_categories(), {})
        self.assertFalse(PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata('remembered_manufacturer_choices'))
        self.assertFalse(self.plugin.get_setting('DIGIKEY_SUPPLIER_COMPANY'))

    def test_digikey_errors_are_not_receivable_with_the_identify_outcome_inside(self):
        self.digikey_answers(json_response(500, {'ErrorMessage': 'x'}))
        before = self.counts()
        data = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'not_receivable')
        self.assertEqual(data['identify']['outcome'], 'digikey_server_error')
        self.assertIsNone(data['identify']['receive_plan'])
        self.assertEqual(self.counts(), before)

    def test_anonymous_receive_is_refused(self):
        self.client.logout()
        self.post(reverse(f'plugin:{PLUGIN_SLUG}:receive'), {'barcode': 'x'}, expected_code=401)


class ReceiveIdempotencyTest(ReceiveTestCase):
    """A retried submission (same receive_id) after a lost answer gets the earlier result, never a second stock item."""

    RECEIVE_ID = '5f0c8a4e-1b9d-4c3e-9a71-0d2f6b8e4c10'
    ANOTHER_RECEIVE_ID = '9b1e2d3c-4a5f-4e6d-8c7b-1a2b3c4d5e6f'

    def setUp(self):
        super().setUp()
        self.stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)

    def test_a_retry_answers_the_earlier_result_without_asking_digikey_or_writing(self):
        self.digikey_answers(product_33r0_with_category_chain())
        first = self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        self.assertEqual(first['outcome'], 'received', first['message'])
        digikey_requests_before_retry = len(self.transport.sent_requests)
        before = self.counts()

        retry = self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        self.assertEqual(retry['outcome'], 'received', retry['message'])
        self.assertEqual(retry['stock_item'], first['stock_item'])
        self.assertEqual(retry['created'], first['created'])
        self.assertIsNone(retry['identify'])
        self.assertEqual(len(retry['notices']), 1)
        self.assertIn('nothing was written again', retry['notices'][0])
        self.assertEqual(self.counts(), before)
        self.assertEqual(len(self.transport.sent_requests), digikey_requests_before_retry)

    def test_the_receive_id_and_created_records_are_recorded_on_the_stock_item(self):
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        recorded = StockItem.objects.get(pk=data['stock_item']['stock_item_id']).metadata['bingoblin']
        self.assertEqual(recorded['receive_id'], self.RECEIVE_ID)
        self.assertEqual(
            recorded['created_record_ids'],
            {
                'manufacturer': None,
                'part': data['created']['part']['part_id'],
                'manufacturer_part': data['created']['manufacturer_part']['manufacturer_part_id'],
                'supplier_part': data['created']['supplier_part']['supplier_part_id'],
                'digikey_supplier': None,
            },
        )

    def test_a_retry_that_changed_the_form_still_gets_what_was_written(self):
        self.digikey_answers(product_33r0_with_category_chain())
        first = self.receive(part_category_id=self.resistors.pk, quantity=100, receive_id=self.RECEIVE_ID)
        retry = self.receive(quantity=7, receive_duplicate_anyway=True, receive_id=self.RECEIVE_ID)
        self.assertEqual(retry['outcome'], 'received')
        self.assertEqual(retry['stock_item']['stock_item_id'], first['stock_item']['stock_item_id'])
        self.assertEqual(retry['stock_item']['quantity'], 100)
        self.assertEqual(StockItem.objects.count(), 1)

    def test_a_new_receive_id_is_a_new_submission_and_still_needs_receive_again_anyway(self):
        self.digikey_answers(*(product_33r0_with_category_chain() for _ in range(3)))
        first = self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        self.assertEqual(first['outcome'], 'received')
        again = self.receive(receive_id=self.ANOTHER_RECEIVE_ID)
        self.assertEqual(again['outcome'], 'duplicate_receipt')
        anyway = self.receive(receive_duplicate_anyway=True, receive_id=self.ANOTHER_RECEIVE_ID)
        self.assertEqual(anyway['outcome'], 'received')
        self.assertNotEqual(anyway['stock_item']['stock_item_id'], first['stock_item']['stock_item_id'])
        self.assertEqual(StockItem.objects.count(), 2)
        replayed = self.receive(receive_duplicate_anyway=True, receive_id=self.ANOTHER_RECEIVE_ID)
        self.assertEqual(replayed['stock_item']['stock_item_id'], anyway['stock_item']['stock_item_id'])
        self.assertEqual(StockItem.objects.count(), 2)

    def test_a_retry_that_overtakes_its_first_attempt_is_found_again_under_the_lock(self):
        """The early check runs before the first attempt commits; the check under the lock then finds its item."""
        from bingoblin.api.receive_views import ReceiveView

        self.digikey_answers(*(product_33r0_with_category_chain() for _ in range(2)))
        first = self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        real_check = ReceiveView.replayed_receive_or_none
        checks_made = []

        def early_check_misses_then_real(view, *arguments):
            checks_made.append(len(checks_made))
            return None if len(checks_made) == 1 else real_check(view, *arguments)

        with mock.patch.object(ReceiveView, 'replayed_receive_or_none', early_check_misses_then_real):
            retry = self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        self.assertEqual(checks_made, [0, 1])
        self.assertEqual(retry['outcome'], 'received')
        self.assertEqual(retry['stock_item']['stock_item_id'], first['stock_item']['stock_item_id'])
        self.assertEqual(StockItem.objects.count(), 1)

    def test_a_receive_id_that_received_another_scan_is_refused(self):
        self.digikey_answers(product_33r0_with_category_chain())
        self.receive(part_category_id=self.resistors.pk, receive_id=self.RECEIVE_ID)
        before = self.counts()
        data = self.receive(
            barcode=payloads.SITE_DIGIKEY_YAGEO_PREPACK_BACKTICK_SEPARATORS,
            part_category_id=self.resistors.pk,
            receive_id=self.RECEIVE_ID,
        )
        self.assertEqual(data['outcome'], 'receive_failed')
        self.assertIn('another scan', data['message'])
        self.assertEqual(self.counts(), before)

    def test_without_a_receive_id_a_repeat_is_a_duplicate_as_before(self):
        self.digikey_answers(*(product_33r0_with_category_chain() for _ in range(2)))
        self.assertEqual(self.receive(part_category_id=self.resistors.pk, receive_id='')['outcome'], 'received')
        self.assertEqual(self.receive(receive_id=None)['outcome'], 'duplicate_receipt')

    def test_a_receive_id_that_is_too_long_is_a_bad_request(self):
        self.receive(expected_code=400, receive_id='x' * 101)


class PickerRoutesTest(ReceiveTestCase):
    def test_part_categories_route(self):
        url = reverse(f'plugin:{PLUGIN_SLUG}:part-categories')
        self.assertEqual(url, f'/plugin/{PLUGIN_SLUG}/part-categories/')
        categories = self.get(url, expected_code=200).data['categories']
        self.assertEqual([each['pathstring'] for each in categories], ['Electronics', 'Resistors'])

    def test_stock_locations_route(self):
        url = reverse(f'plugin:{PLUGIN_SLUG}:stock-locations')
        self.assertEqual(url, f'/plugin/{PLUGIN_SLUG}/stock-locations/')
        locations = self.get(url, expected_code=200).data['locations']
        self.assertEqual({each['location_id']: each['structural'] for each in locations}, {self.shelf.pk: False, self.building.pk: True})

    def test_remembered_categories_routes(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(product_33r0_with_category_chain())
        self.receive(part_category_id=self.resistors.pk)
        list_url = reverse(f'plugin:{PLUGIN_SLUG}:remembered-categories')
        self.assertEqual(list_url, f'/plugin/{PLUGIN_SLUG}/remembered-categories/')
        (listed,) = self.get(list_url, expected_code=200).data['remembered_categories']
        self.assertEqual(listed['digikey_category_id'], CHIP_RESISTOR_DIGIKEY_CATEGORY_ID)
        self.assertTrue(listed['category_is_usable'])

        detail_url = reverse(
            f'plugin:{PLUGIN_SLUG}:remembered-category', kwargs={'digikey_category_id': CHIP_RESISTOR_DIGIKEY_CATEGORY_ID}
        )
        self.assertEqual(detail_url, f'/plugin/{PLUGIN_SLUG}/remembered-categories/{CHIP_RESISTOR_DIGIKEY_CATEGORY_ID}/')
        self.delete(detail_url, expected_code=204)
        self.delete(detail_url, expected_code=404)
        self.assertEqual(self.get(list_url).data['remembered_categories'], [])
