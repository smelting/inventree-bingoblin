"""Runs only inside InvenTree's test runner: LCSC bags through /identify/, /receive/ and the checks, against real
InvenTree rows.

LCSC answers come from recordings (lcsc_api_responses/) through the live plugin's LCSC client provider; nothing
reaches LCSC. Every order and pick number is a dummy.
"""

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from common.models import Attachment, Parameter, ParameterTemplate
from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part, PartCategory
from plugin.models import PluginConfig
from stock.models import StockItem

from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import ScriptedTransport, json_response
from bingoblin.tests.lcsc_api_test_support import UNKNOWN_LCSC_PART_NUMBER, recorded_lcsc_response
from bingoblin.tests.product_photo_test_support import generated_image_bytes, photo_response
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG
from bingoblin.tests.test_receive_integration import ReceiveTestCase

UNI_ROYAL = 'UNI-ROYAL'
UNI_ROYAL_LCSC_ID = 99
CHIP_RESISTOR_LCSC_CATEGORY_ID = 1199
RESISTANCE_LCSC_PARAMETER_ID = 11205
SECOND_BAG_OF_C17168 = (
    payloads.SITE_LCSC.replace('PICK0000000001', 'PICK0000000002')
    .replace('SO00000000001', 'SO00000000002')
    .replace('pdi:10000001', 'pdi:10000002')
)
ANOTHER_BAG_OF_C17168_FROM_THE_SAME_PICK = payloads.SITE_LCSC.replace('pdi:10000001', 'pdi:10000003')
SITE_LCSC_WITHOUT_BAG_ID = payloads.SITE_LCSC.replace(',pdi:10000001', '')


def sentences_naming_digikey(value, path='response') -> list[str]:
    """Every string in an API answer that says "DigiKey" with its capitals, i.e. text for people; the machine-readable
    values and field names (digikey_part_number, digikey_*) are lower-case and never match."""
    if isinstance(value, str):
        return [f'{path}: {value}'] if 'DigiKey' in value else []
    if isinstance(value, dict):
        return [found for key, each in value.items() for found in sentences_naming_digikey(each, f'{path}.{key}')]
    if isinstance(value, (list, tuple)):
        return [found for index, each in enumerate(value) for found in sentences_naming_digikey(each, f'{path}[{index}]')]
    return []


class LcscTestCase(ReceiveTestCase):
    roles = ReceiveTestCase.roles + ['part.change', 'stock.change']

    def setUp(self):
        super().setUp()
        self.lcsc_provider = self.plugin.lcsc_client_provider()
        self.original_lcsc_transport_factory = self.lcsc_provider.transport_factory
        self.lcsc_provider.forget_client()
        self.lcsc_transport = ScriptedTransport()
        self.lcsc_provider.transport_factory = lambda: self.lcsc_transport
        self.uni_royal = self.manufacturer(UNI_ROYAL)

    def tearDown(self):
        self.lcsc_provider.transport_factory = self.original_lcsc_transport_factory
        self.lcsc_provider.forget_client()
        super().tearDown()

    def lcsc_answers(self, *responses):
        self.lcsc_transport.remaining_responses.extend(responses)

    def identify_lcsc(self, barcode=payloads.SITE_LCSC, **body) -> dict:
        if 'supplier_sku' not in body:
            body['barcode'] = barcode
        return self.identify(**body)

    def receive_lcsc(self, barcode=payloads.SITE_LCSC, **body) -> dict:
        body.setdefault('part_category_id', self.resistors.pk)
        return self.receive(barcode=barcode, **body)

    def receipt_of(self, data) -> dict:
        return StockItem.objects.get(pk=data['stock_item']['stock_item_id']).metadata['bingoblin']

    def plugin_metadata(self, key: str) -> dict:
        return PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata(key, {}) or {}


class LcscIdentifyTest(LcscTestCase):
    def test_new_part_plan_names_lcsc_everywhere(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc()
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(data['label']['supplier'], 'LCSC')
        self.assertEqual(data['manufacturer']['company']['company_id'], self.uni_royal.pk)
        plan = data['receive_plan']
        self.assertEqual(plan['proposed_part']['name'], '0402WGF0000TCE')
        self.assertEqual(plan['supplier_part']['sku'], 'C17168')
        self.assertEqual(plan['supplier_part']['packaging'], 'Tape & Reel (TR)')
        self.assertEqual(plan['digikey_supplier'], {'company': None, 'will_create': True, 'name': 'LCSC'})
        self.assertEqual(plan['category']['digikey_category']['digikey_category_id'], CHIP_RESISTOR_LCSC_CATEGORY_ID)
        self.assertEqual(plan['receipt_key'], 'lcsc:bag:10000001')
        self.assertIsNone(plan['batch'])
        self.assertTrue(plan['photo_will_be_added'])
        self.assertEqual(len(self.lcsc_transport.sent_requests), 1)

    def test_label_mpn_that_differs_from_lcsc_blocks(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(payloads.SITE_LCSC.replace('0402WGF0000TCE', '0402WGF1000TCE'))
        self.assertEqual(data['outcome'], 'identity_conflict')
        self.assertIn('LCSC', data['message'])
        self.assertIsNone(data['receive_plan'])

    def test_every_real_bag_is_verified_by_its_recorded_lcsc_answer(self):
        for barcode in payloads.SITE_LCSC_BAGS:
            label_part_number = barcode.split('pc:')[1].split(',')[0]
            self.lcsc_answers(recorded_lcsc_response(label_part_number))
            data = self.identify_lcsc(barcode)
            self.assertNotEqual(data['outcome'], 'identity_conflict', label_part_number)
            self.assertTrue(data['digikey']['verified'], label_part_number)
            self.assertEqual(data['label']['manufacturer_part_number'], data['digikey']['product']['manufacturer_part_number'])

    def test_garbled_scan_asks_lcsc_nothing(self):
        data = self.identify_lcsc(payloads.SITE_LCSC.replace('pm:', 'PM:'))
        self.assertEqual(data['outcome'], 'refused_garbled_scan')
        self.assertEqual(self.lcsc_transport.sent_requests, [])

    def test_typed_c_number_is_looked_up(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify(supplier='LCSC', supplier_sku='c17168')
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(data['label']['supplier_sku'], 'C17168')
        self.assertIsNone(data['receive_plan']['receipt_key'])

    def test_typed_text_that_is_no_c_number_is_refused_without_a_lookup(self):
        response = self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:identify'), {'supplier': 'LCSC', 'supplier_sku': '0402WGF0000TCE'},
            format='json',
            expected_code=400,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('C followed by digits', str(response.data))
        self.assertEqual(self.lcsc_transport.sent_requests, [])

    def test_unknown_c_number_is_lcsc_not_found_without_mpn_entry(self):
        self.lcsc_answers(recorded_lcsc_response(UNKNOWN_LCSC_PART_NUMBER))
        data = self.identify(supplier='LCSC', supplier_sku=UNKNOWN_LCSC_PART_NUMBER)
        self.assertEqual(data['outcome'], 'lcsc_not_found')
        self.assertFalse(data['digikey']['manual_mpn_entry_offered'])

    def test_lookup_failures_block_with_their_reason(self):
        for response, outcome in (
            (json_response(500, {}), 'lcsc_server_error'),
            (json_response(429, {}, {'Retry-After': '30'}), 'lcsc_rate_limited'),
            (json_response(200, {'code': 200, 'ok': True, 'result': {'productCode': 'C17168'}}), 'lcsc_malformed_response'),
        ):
            with self.subTest(outcome=outcome):
                self.lcsc_provider.forget_client()
                self.lcsc_answers(response)
                data = self.identify_lcsc()
                self.assertEqual(data['outcome'], outcome)
                self.assertIsNone(data['receive_plan'])

    def test_unreachable_lcsc_blocks(self):
        def unreachable():
            raise_transport = ScriptedTransport()

            def send(*arguments, **keyword_arguments):
                from bingoblin.suppliers.lcsc_api.errors import LcscTransportError

                raise LcscTransportError('No response from LCSC for GET (ConnectTimeout).')

            raise_transport.send = send
            return raise_transport

        self.lcsc_provider.forget_client()
        self.lcsc_provider.transport_factory = unreachable
        self.assertEqual(self.identify_lcsc()['outcome'], 'lcsc_unreachable')

    def test_lookups_switched_off_block_without_a_request(self):
        self.plugin.set_setting('LCSC_LOOKUPS', False)
        data = self.identify_lcsc()
        self.assertEqual(data['outcome'], 'lcsc_lookups_off')
        self.assertIn('switched off', data['message'])
        self.assertEqual(self.lcsc_transport.sent_requests, [])

    def test_lookups_are_on_by_default(self):
        self.assertTrue(self.plugin.get_setting('LCSC_LOOKUPS'))

    def test_two_lcsc_like_suppliers_block_until_the_setting_names_one(self):
        first = Company.objects.create(name='LCSC Electronics', is_supplier=True)
        Company.objects.create(name='LCSC', is_supplier=True)
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc()
        self.assertEqual(data['outcome'], 'digikey_supplier_company_unclear')
        self.assertIn('LCSC', data['message'])
        self.plugin.set_setting('LCSC_SUPPLIER_COMPANY', first.pk)
        data = self.identify_lcsc()
        self.assertEqual(data['outcome'], 'new_part')
        self.assertEqual(data['inventree']['digikey_supplier']['company_id'], first.pk)

    def test_digikey_supplier_parts_never_match_an_lcsc_bag(self):
        existing = self.manufacturer_part(self.uni_royal, '0402WGF0000TCE')
        SupplierPart.objects.create(part=existing.part, supplier=self.digikey, SKU='C17168', manufacturer_part=existing)
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc()
        self.assertEqual(data['outcome'], 'add_stock_to_existing_part')
        self.assertTrue(data['receive_plan']['supplier_part']['will_create'])


class LcscReceiveTest(LcscTestCase):
    def setUp(self):
        super().setUp()
        part_content_type = ContentType.objects.get_for_model(Part)
        self.resistance = ParameterTemplate.objects.create(name='Resistance', units='ohm')
        self.power = ParameterTemplate.objects.create(name='Power', units='W', model_type=part_content_type)
        self.voltage = ParameterTemplate.objects.create(name='Voltage Rating', units='V')
        self.temperature_coefficient = ParameterTemplate.objects.create(name='Temperature Coefficient', units='')

    def parameters_of(self, part: Part) -> dict:
        return {
            each.template.name: each.data
            for each in Parameter.objects.filter(model_type=ContentType.objects.get_for_model(Part), model_id=part.pk)
        }

    def test_no_text_for_people_names_digikey_on_an_lcsc_new_part_card_or_its_receipt(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'), recorded_lcsc_response('C17168'))
        self.answer_photo_requests_with(photo_response(generated_image_bytes('JPEG')))
        identified = self.identify_lcsc(
            parameter_template_choices=[{'digikey_parameter_id': 10837, 'parameter_template_id': self.power.pk}]
        )
        self.assertEqual(identified['outcome'], 'new_part')
        self.assertEqual(sentences_naming_digikey(identified), [])
        received = self.receive_lcsc(
            quantity=10000, parameter_template_choices=[{'digikey_parameter_id': 10837, 'parameter_template_id': self.power.pk}]
        )
        self.assertEqual(received['outcome'], 'received', received['message'])
        self.assertEqual(sentences_naming_digikey(received), [])

        stock_item = StockItem.objects.get(pk=received['stock_item']['stock_item_id'])
        tracking_notes = [each.notes or '' for each in self.stock_tracking_entries(stock_item)]
        self.assertTrue(any('Received by the BinGoblin plugin' in each for each in tracking_notes), tracking_notes)
        self.assertEqual([each for each in tracking_notes if 'DigiKey' in each], [])
        self.assertEqual(sentences_naming_digikey(stock_item.metadata), [])
        self.assertEqual(SupplierPart.objects.get(SKU='C17168').supplier.name, 'LCSC')

    def test_new_part_end_to_end(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.answer_photo_requests_with(photo_response(generated_image_bytes('JPEG')))
        data = self.receive_lcsc(
            quantity=10000, parameter_template_choices=[{'digikey_parameter_id': 10837, 'parameter_template_id': self.power.pk}]
        )
        self.assertEqual(data['outcome'], 'received', data['message'])

        part = Part.objects.get(name='0402WGF0000TCE')
        self.assertEqual(part.description, '0Ω ±1% 62.5mW 0402 Thick Film Resistor')
        self.assertEqual(part.category, self.resistors)
        lcsc = Company.objects.get(name='LCSC')
        self.assertTrue(lcsc.is_supplier)
        self.assertEqual(lcsc.website, 'https://www.lcsc.com')
        self.assertEqual(int(self.plugin.get_setting('LCSC_SUPPLIER_COMPANY')), lcsc.pk)
        self.assertFalse(self.plugin.get_setting('DIGIKEY_SUPPLIER_COMPANY'))
        supplier_part = SupplierPart.objects.get(supplier=lcsc)
        self.assertEqual((supplier_part.SKU, supplier_part.packaging), ('C17168', 'Tape & Reel (TR)'))
        self.assertEqual(supplier_part.manufacturer_part.manufacturer, self.uni_royal)
        self.assertEqual(data['created']['digikey_supplier']['company_id'], lcsc.pk)

        stock_item = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        self.assertEqual(stock_item.quantity, 10000)
        self.assertEqual(stock_item.supplier_part, supplier_part)
        self.assertFalse(stock_item.batch)
        receipt = self.receipt_of(data)
        self.assertEqual(receipt['supplier'], 'LCSC')
        self.assertEqual(receipt['lcsc_product_number'], 'C17168')
        self.assertNotIn('digikey_product_number', receipt)
        self.assertEqual(receipt['sales_order'], 'SO00000000001')
        self.assertEqual(receipt['pick_batch'], 'PICK0000000001')
        self.assertEqual(receipt['label_quantity'], 10000)
        self.assertEqual(receipt['lcsc_bag_id'], '10000001')
        self.assertEqual(receipt['receipt_key'], 'lcsc:bag:10000001')
        self.assertEqual(receipt['raw_barcode'], payloads.SITE_LCSC)

        self.assertEqual(
            self.parameters_of(part),
            {'Resistance': '0', 'Power': '62.5m', 'Voltage Rating': '50', 'Temperature Coefficient': '±800ppm/℃'},
        )
        skipped = {each['digikey_name']: each['reason'] for each in data['parameters_skipped']}
        self.assertIn('No parameter template is named "Type"', skipped['Type'])

        datasheet = Attachment.objects.get(model_type='part', model_id=part.pk)
        self.assertTrue(datasheet.link.startswith('https://datasheet.lcsc.com/'))
        self.assertEqual(datasheet.comment, 'Datasheet (link from LCSC, added by BinGoblin)')

        self.assertTrue(data['part_photo_attached'])
        (photo_request,) = self.photo_session.sent_requests
        self.assertTrue(photo_request.url.startswith('https://assets.lcsc.com/'))
        part.refresh_from_db()
        self.assertTrue(part.image)

    def test_stores_are_kept_per_supplier(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.receive_lcsc(
            parameter_template_choices=[{'digikey_parameter_id': 10837, 'parameter_template_id': self.power.pk}]
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertIn(str(CHIP_RESISTOR_LCSC_CATEGORY_ID), self.plugin_metadata('remembered_categories_lcsc'))
        self.assertEqual(self.plugin_metadata('remembered_categories'), {})
        self.assertIn('10837', self.plugin_metadata('remembered_parameter_mappings_lcsc'))
        self.assertEqual(self.plugin_metadata('remembered_parameter_mappings'), {})

        categories_url = reverse(f'plugin:{PLUGIN_SLUG}:remembered-categories')
        (listed,) = self.get(categories_url, expected_code=200).data['remembered_categories']
        self.assertEqual((listed['supplier'], listed['digikey_category_id']), ('LCSC', CHIP_RESISTOR_LCSC_CATEGORY_ID))
        detail_url = reverse(
            f'plugin:{PLUGIN_SLUG}:remembered-category', kwargs={'digikey_category_id': CHIP_RESISTOR_LCSC_CATEGORY_ID}
        )
        self.delete(detail_url, expected_code=404)
        self.delete(f'{detail_url}?supplier=Mouser', expected_code=400)
        self.delete(f'{detail_url}?supplier=LCSC', expected_code=204)
        self.assertEqual(self.get(categories_url).data['remembered_categories'], [])

    def test_a_remembered_category_is_used_for_the_next_lcsc_bag(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        self.lcsc_provider.forget_client()
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        plan = self.identify_lcsc(SECOND_BAG_OF_C17168)['receive_plan']
        self.assertEqual(plan['kind'], 'add_stock')
        self.assertFalse(plan['supplier_part']['will_create'])
        self.assertEqual(plan['previous_receipts'], [])

    def test_the_same_bag_twice_is_refused_as_a_duplicate(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        data = self.receive_lcsc()
        self.assertEqual(data['outcome'], 'duplicate_receipt')
        self.assertEqual(len(data['previous_receipts']), 1)
        self.assertEqual(self.receive_lcsc(receive_duplicate_anyway=True)['outcome'], 'received')

    def test_a_scan_without_order_or_pick_number_has_no_receipt_key(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        plan = self.identify_lcsc('{pc:C17168,pm:0402WGF0000TCE,qty:10000}')['receive_plan']
        self.assertIsNone(plan['receipt_key'])
        self.assertEqual(plan['previous_receipts'], [])

    def test_a_bag_sharing_only_the_pick_number_is_the_same_bag(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        plan = self.identify_lcsc('{pbn:PICK0000000001,pc:C17168,pm:0402WGF0000TCE,qty:10000}')['receive_plan']
        self.assertEqual(len(plan['previous_receipts']), 1)

    def test_a_bag_with_another_pick_number_is_another_bag(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        plan = self.identify_lcsc(
            SITE_LCSC_WITHOUT_BAG_ID.replace('PICK0000000001', 'PICK0000000009')
        )['receive_plan']
        self.assertEqual(plan['previous_receipts'], [])

    def test_a_bag_of_the_same_part_order_and_pick_with_another_bag_id_is_another_bag(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        plan = self.identify_lcsc(ANOTHER_BAG_OF_C17168_FROM_THE_SAME_PICK)['receive_plan']
        self.assertEqual(plan['receipt_key'], 'lcsc:bag:10000003')
        self.assertEqual(plan['previous_receipts'], [])
        self.assertEqual(self.receive_lcsc(ANOTHER_BAG_OF_C17168_FROM_THE_SAME_PICK)['outcome'], 'received')

    def test_the_same_bag_id_is_the_same_bag_whatever_else_the_label_says(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        plan = self.identify_lcsc(payloads.SITE_LCSC.replace('PICK0000000001', 'PICK0000000009'))['receive_plan']
        self.assertEqual(len(plan['previous_receipts']), 1)

    def test_a_label_without_bag_id_falls_back_to_order_pick_and_quantity(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc(SITE_LCSC_WITHOUT_BAG_ID)['outcome'], 'received')
        plan = self.identify_lcsc(SITE_LCSC_WITHOUT_BAG_ID)['receive_plan']
        self.assertEqual(plan['receipt_key'], 'lcsc:picked:C17168|SO00000000001|PICK0000000001|10000')
        self.assertEqual(len(plan['previous_receipts']), 1)

    def test_real_bags_of_one_order_and_pick_are_received_separately(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'), recorded_lcsc_response('C15195'))
        self.assertEqual(self.receive_lcsc(payloads.SITE_LCSC_BAGS[1])['outcome'], 'received')
        data = self.identify_lcsc(payloads.SITE_LCSC_BAGS[3], manufacturer_choice={'new_manufacturer': True})
        self.assertEqual(data['label']['supplier_sku'], 'C15195')
        self.assertEqual(data['receive_plan']['receipt_key'], 'lcsc:bag:100000014')
        self.assertEqual(data['receive_plan']['previous_receipts'], [])

    def test_lcsc_categories_never_answer_for_digikey_ids(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'received')
        stored = self.plugin_metadata('remembered_manufacturer_choices_lcsc')
        self.assertEqual(self.plugin_metadata('remembered_manufacturer_choices'), {})
        self.assertTrue(stored == {} or str(UNI_ROYAL_LCSC_ID) in stored)


class LcscCheckTest(LcscTestCase):
    def setUp(self):
        super().setUp()
        self.lcsc = Company.objects.create(name='LCSC', is_supplier=True, is_manufacturer=False)
        self.existing = self.manufacturer_part(self.uni_royal, '0402WGF0000TCE', 'R 0 ohm 0402')
        self.part = self.existing.part
        self.supplier_part = SupplierPart.objects.create(
            part=self.part, supplier=self.lcsc, SKU='C17168', manufacturer_part=self.existing
        )
        self.resistance = ParameterTemplate.objects.create(name='Resistance', units='ohm')

    def test_stock_check_names_the_lcsc_supplier_part(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(check_mode='stock_check')
        check_plan = data['check_plan']
        self.assertEqual(check_plan['identified_by'], 'digikey_supplier_part')
        self.assertEqual(check_plan['part']['part_id'], self.part.pk)
        self.assertEqual(check_plan['supplier_part']['sku'], 'C17168')

    def test_part_check_offers_lcsc_parameters(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(check_mode='part_check')
        parameters = data['check_plan']['part_check']['parameters']
        resistance = next(each for each in parameters if each['digikey_name'] == 'Resistance')
        self.assertEqual(resistance['value'], '0')
        self.assertEqual(resistance['status'], 'fill')

    def test_supplier_part_on_another_part_than_the_picked_one_says_lcsc(self):
        other = self.manufacturer_part(self.uni_royal, '0402WGF0000TCE', 'R 0 ohm other')
        self.lcsc_answers(recorded_lcsc_response('C17168'), recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(check_mode='stock_check', manufacturer_part_choice=other.pk)
        reason = data['check_plan']['blocked_reason']
        self.assertIn('LCSC supplier part "C17168"', reason)


class LcscCategoryPathTest(LcscTestCase):
    def test_structural_categories_are_not_used(self):
        PartCategory.objects.filter(pk=self.resistors.pk).update(structural=True)
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        self.assertEqual(self.receive_lcsc()['outcome'], 'category_needed')


LABEL_MPN_LCSC_DOES_NOT_CONFIRM = '0402WGF1000TCE'
SITE_LCSC_WITH_ANOTHER_MPN = payloads.SITE_LCSC.replace('0402WGF0000TCE', LABEL_MPN_LCSC_DOES_NOT_CONFIRM)
MPN_CONFLICT_KIND = 'manufacturer_part_number_differs'


def label_mpn_resolution(bag_checked: bool) -> dict:
    return {
        'conflict_kind': MPN_CONFLICT_KIND,
        'choice': 'label',
        'value': LABEL_MPN_LCSC_DOES_NOT_CONFIRM,
        'bag_checked': bag_checked,
    }


class LcscConflictResolutionTest(LcscTestCase):
    """A label whose pm LCSC does not confirm is resolved row by row like a DigiKey one, in LCSC's words: the MPN row
    is serious and needs the bag check; LCSC part numbers have no packaging-variant rule."""

    def test_the_blocked_card_offers_one_serious_mpn_row_in_lcsc_words(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(SITE_LCSC_WITH_ANOTHER_MPN)
        self.assertEqual(data['outcome'], 'identity_conflict')
        self.assertIn('The label and LCSC disagree', data['message'])
        (conflict,) = data['identity_conflicts']
        self.assertEqual(conflict['kind'], MPN_CONFLICT_KIND)
        self.assertEqual(conflict['label_value'], LABEL_MPN_LCSC_DOES_NOT_CONFIRM)
        self.assertEqual(conflict['digikey_values'], ['0402WGF0000TCE'])
        self.assertIn('but LCSC has "0402WGF0000TCE"', conflict['message'])
        self.assertTrue(conflict['is_serious'])
        self.assertTrue(conflict['needs_bag_check_confirmation'])
        self.assertTrue(conflict['allows_typed_value'])
        self.assertIsNone(conflict['packaging_variant'])

    def test_a_resolution_without_the_bag_check_stays_blocked(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(
            SITE_LCSC_WITH_ANOTHER_MPN, identity_conflict_resolutions=[label_mpn_resolution(bag_checked=False)]
        )
        self.assertEqual(data['outcome'], 'identity_conflict')
        self.assertIsNone(data['receive_plan'])
        self.assertIn('Confirm that you checked the bag', data['rejected_choices'][-1]['message'])

    def test_a_resolved_mpn_is_received_and_recorded_in_lcsc_words(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.receive_lcsc(
            SITE_LCSC_WITH_ANOTHER_MPN,
            quantity=10000,
            identity_conflict_resolutions=[label_mpn_resolution(bag_checked=True)],
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        part = Part.objects.get(name=LABEL_MPN_LCSC_DOES_NOT_CONFIRM)
        supplier_part = SupplierPart.objects.get(part=part)
        self.assertEqual(supplier_part.SKU, 'C17168')
        self.assertEqual(supplier_part.supplier.name, 'LCSC')
        stock_item = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        (recorded,) = stock_item.metadata['bingoblin']['identity_conflict_resolutions']
        self.assertEqual(recorded['choice'], 'label')
        self.assertEqual(recorded['chosen_value'], LABEL_MPN_LCSC_DOES_NOT_CONFIRM)
        self.assertTrue(recorded['bag_checked'])
        notes = ' '.join(each.notes or '' for each in self.stock_tracking_entries(stock_item))
        self.assertIn(
            f'label and LCSC disagreed, chosen: MPN the label\'s "{LABEL_MPN_LCSC_DOES_NOT_CONFIRM}" '
            '(LCSC: 0402WGF0000TCE, bag checked)',
            notes,
        )

    def test_a_resolution_for_a_label_lcsc_confirms_is_rejected_in_lcsc_words(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(
            identity_conflict_resolutions=[{**label_mpn_resolution(bag_checked=True), 'value': '0402WGF0000TCE'}]
        )
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertEqual(
            data['rejected_choices'][-1]['message'],
            'The label and LCSC do not disagree here, so there is nothing to resolve.',
        )
