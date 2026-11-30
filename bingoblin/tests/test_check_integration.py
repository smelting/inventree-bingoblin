"""Runs only inside InvenTree's test runner: check mode (/identify/ with check_mode, /stock-check/ and /part-check/)
against real InvenTree rows.

DigiKey answers are the recorded RMCF0805FT33R0 product through the live plugin's client provider, and photos come
from the fake photo session; nothing reaches DigiKey.
"""

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from common.models import Parameter, ParameterTemplate
from company.models import SupplierPart
from part.models import Part
from stock.models import StockItem
from stock.status_codes import StockHistoryCode

from bingoblin.checking.part_check import PART_CHECKS_METADATA_KEY
from bingoblin.checking.stock_check import STOCK_CHECKS_METADATA_KEY
from bingoblin.receiving.remembered_parameter_mappings import REMEMBERED_PARAMETER_MAPPINGS_METADATA_KEY
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import json_response, recorded_response
from bingoblin.tests.product_photo_test_support import generated_image_bytes, photo_response
from bingoblin.tests.test_identify_integration import PRODUCT_33R0, STACKPOLE_EXACT_NAME
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG
from bingoblin.tests.test_receive_integration import (
    PICKED_33R0_WITH_SALES_ORDER,
    ReceiveTestCase,
    product_33r0_with_category_chain,
)

LABEL_DIGIKEY_NUMBER = 'RMCF0805FT33R0CT-ND'
CHECK_ID = '0b7c2a3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d'
ANOTHER_CHECK_ID = '1c8d3b4e-5f6a-4b7c-9d8e-0f1a2b3c4d5e'
RESISTANCE_PARAMETER_ID = 2085
TOLERANCE_PARAMETER_ID = 3
POWER_PARAMETER_ID = 2
COMPOSITION_PARAMETER_ID = 174
TERMINATIONS_PARAMETER_ID = 1127


class CheckTestCase(ReceiveTestCase):
    roles = ReceiveTestCase.roles + ['part.change', 'stock.change']

    def setUp(self):
        super().setUp()
        self.stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        self.existing = self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0', 'R 33 ohm 0805')
        self.part = self.existing.part

    def digikey_answers(self, *responses):
        """The client keeps its bearer token, so only the first scripted lookup of a test needs a token answer."""
        if getattr(self, 'token_already_answered', False):
            self.transport.remaining_responses.extend(responses)
        else:
            super().digikey_answers(*responses)
            self.token_already_answered = True

    def digikey_supplier_part(self, manufacturer_part=None, sku=LABEL_DIGIKEY_NUMBER):
        manufacturer_part = manufacturer_part or self.existing
        return SupplierPart.objects.create(
            part=manufacturer_part.part, supplier=self.digikey, SKU=sku, manufacturer_part=manufacturer_part
        )

    def stock_item(self, quantity=100, part=None, **fields):
        return StockItem.objects.create(part=part or self.part, quantity=quantity, location=self.shelf, **fields)

    def received_bag(self) -> StockItem:
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.receive()
        self.assertEqual(data['outcome'], 'received', data['message'])
        return StockItem.objects.get(pk=data['stock_item']['stock_item_id'])

    def check_plan(self, mode, product=None, **body) -> dict:
        self.digikey_answers(product or recorded_response(PRODUCT_33R0))
        body.setdefault('barcode', PICKED_33R0_WITH_SALES_ORDER)
        data = self.identify(check_mode=mode, **body)
        return data

    def stock_check(self, product=None, **body) -> dict:
        if product is not False:
            self.digikey_answers(product or recorded_response(PRODUCT_33R0))
        body.setdefault('barcode', PICKED_33R0_WITH_SALES_ORDER)
        return self.post(reverse(f'plugin:{PLUGIN_SLUG}:stock-check'), body, format='json', expected_code=200).data

    def part_check(self, product=None, **body) -> dict:
        if product is not False:
            self.digikey_answers(product or recorded_response(PRODUCT_33R0))
        body.setdefault('barcode', PICKED_33R0_WITH_SALES_ORDER)
        return self.post(reverse(f'plugin:{PLUGIN_SLUG}:part-check'), body, format='json', expected_code=200).data

    def stock_count_entries(self, stock_item):
        return self.stock_tracking_entries(stock_item).filter(event_type=StockHistoryCode.STOCK_COUNT)


class CheckIdentificationTest(CheckTestCase):
    def test_urls(self):
        self.assertEqual(reverse(f'plugin:{PLUGIN_SLUG}:stock-check'), f'/plugin/{PLUGIN_SLUG}/stock-check/')
        self.assertEqual(reverse(f'plugin:{PLUGIN_SLUG}:part-check'), f'/plugin/{PLUGIN_SLUG}/part-check/')

    def test_without_check_mode_there_is_no_check_plan(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.assertIsNone(self.identify()['check_plan'])

    def test_the_digikey_supplier_part_identifies_the_part(self):
        self.digikey_supplier_part()
        self.stock_item()
        plan = self.check_plan('stock_check')['check_plan']
        self.assertEqual(plan['mode'], 'stock_check')
        self.assertEqual(plan['part']['part_id'], self.part.pk)
        self.assertEqual(plan['identified_by'], 'digikey_supplier_part')
        self.assertEqual(plan['supplier_part']['sku'], LABEL_DIGIKEY_NUMBER)
        self.assertIsNone(plan['blocked_reason'])
        self.assertIsNone(plan['part_check'])

    def test_without_a_supplier_part_the_mpn_and_manufacturer_identify_the_part(self):
        self.stock_item()
        plan = self.check_plan('stock_check')['check_plan']
        self.assertEqual(plan['identified_by'], 'manufacturer_part_number')
        self.assertEqual(plan['part']['part_id'], self.part.pk)
        self.assertIsNone(plan['supplier_part'])

    def test_a_part_that_does_not_exist_offers_receive_and_writes_nothing(self):
        self.existing.delete()
        before = self.counts()
        data = self.check_plan('stock_check')
        self.assertEqual(data['outcome'], 'new_part')
        self.assertTrue(data['check_plan']['offer_receive'])
        self.assertIn('Switch this card to Receive', data['check_plan']['blocked_reason'])
        self.assertIsNone(data['check_plan']['part'])
        self.assertEqual(data['receive_plan']['kind'], 'new_part')
        self.assertEqual(self.counts(), before)

    def test_the_supplier_part_settles_which_of_two_same_mpn_parts(self):
        second = self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0', 'R 33 ohm 0805 B')
        self.digikey_supplier_part(second)
        data = self.check_plan('part_check')
        self.assertEqual(data['outcome'], 'choose_existing_part')
        self.assertEqual(data['check_plan']['part']['part_id'], second.part.pk)
        self.assertEqual(data['check_plan']['identified_by'], 'digikey_supplier_part')

    def test_two_same_mpn_parts_without_a_supplier_part_ask_and_have_no_plan(self):
        self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0', 'R 33 ohm 0805 B')
        data = self.check_plan('part_check')
        self.assertEqual(data['outcome'], 'choose_existing_part')
        self.assertIsNone(data['check_plan'])

    def test_picking_another_part_than_the_supplier_part_names_blocks(self):
        second = self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0', 'R 33 ohm 0805 B')
        self.digikey_supplier_part(second)
        plan = self.check_plan('stock_check', manufacturer_part_choice=self.existing.pk)['check_plan']
        self.assertIsNone(plan['part'])
        self.assertIn('R 33 ohm 0805 B', plan['blocked_reason'])
        self.assertFalse(plan['offer_receive'])

    def test_the_supplier_part_settles_an_open_manufacturer_question(self):
        similar = self.manufacturer('Stackpole Electronics')
        self.existing.delete()
        self.stackpole.delete()
        on_similar = self.manufacturer_part(similar, 'RMCF0805FT33R0', 'R 33 ohm similar')
        self.digikey_supplier_part(on_similar)
        data = self.check_plan('part_check')
        self.assertEqual(data['outcome'], 'choose_manufacturer')
        self.assertEqual(data['check_plan']['part']['part_id'], on_similar.part.pk)

    def test_digikey_errors_have_no_plan(self):
        data = self.check_plan('stock_check', product=json_response(500, {'detail': 'down'}))
        self.assertEqual(data['outcome'], 'digikey_server_error')
        self.assertIsNone(data['check_plan'])

    def test_missing_permission_is_listed_but_the_plan_is_shown(self):
        self.clearRoles()
        self.assignRole('part.view')
        self.assignRole('stock.view')
        self.stock_item()
        plan = self.check_plan('stock_check')['check_plan']
        self.assertEqual(plan['missing_permissions'], ['stock.change'])
        self.assertEqual(len(plan['stock_check']['candidates']), 1)
        self.assertEqual(self.check_plan('part_check')['check_plan']['missing_permissions'], ['part.change'])


class StockCheckPlanTest(CheckTestCase):
    def test_the_bag_received_by_bingoblin_is_suggested(self):
        bag = self.received_bag()
        other = self.stock_item(quantity=7)
        stock_check = self.check_plan('stock_check')['check_plan']['stock_check']
        self.assertEqual(stock_check['suggested_stock_item_id'], bag.pk)
        rows = [(each['stock_item']['stock_item_id'], each['received_from_this_bag']) for each in stock_check['candidates']]
        self.assertEqual(rows, [(bag.pk, True), (other.pk, False)])
        self.assertTrue(stock_check['candidates'][0]['received_at'])
        self.assertEqual(stock_check['label_quantity'], 100)

    def test_without_a_receipt_every_countable_item_is_listed_and_none_is_suggested(self):
        first = self.stock_item(quantity=5, batch='LOT-A')
        second = self.stock_item(quantity=9)
        self.stock_item(quantity=0)
        self.stock_item(quantity=1, serial='7')
        stock_check = self.check_plan('stock_check')['check_plan']['stock_check']
        self.assertIsNone(stock_check['suggested_stock_item_id'])
        self.assertEqual([each['stock_item']['stock_item_id'] for each in stock_check['candidates']], [first.pk, second.pk])
        self.assertEqual(stock_check['candidates'][0]['stock_item']['batch'], 'LOT-A')
        self.assertEqual(stock_check['candidates'][0]['stock_item']['location']['pathstring'], 'Shelf A')

    def test_the_same_bag_received_twice_suggests_neither(self):
        first = self.received_bag()
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        second = self.receive(receive_duplicate_anyway=True)['stock_item']['stock_item_id']
        stock_check = self.check_plan('stock_check')['check_plan']['stock_check']
        self.assertIsNone(stock_check['suggested_stock_item_id'])
        self.assertEqual(
            [(each['stock_item']['stock_item_id'], each['received_from_this_bag']) for each in stock_check['candidates']],
            [(first.pk, True), (second, True)],
        )

    def test_a_part_without_stock_cannot_be_counted(self):
        plan = self.check_plan('stock_check')['check_plan']
        self.assertIn('no stock item in stock', plan['blocked_reason'])
        self.assertEqual(plan['stock_check']['candidates'], [])

    def test_serialized_stock_only_cannot_be_counted(self):
        self.stock_item(quantity=1, serial='1')
        self.assertIn('only serialized stock', self.check_plan('stock_check')['check_plan']['blocked_reason'])

    def test_a_receipt_of_this_bag_on_another_part_blocks(self):
        bag = self.received_bag()
        elsewhere = Part.objects.create(name='Something else', component=True)
        StockItem.objects.filter(pk=bag.pk).update(part=elsewhere, supplier_part=None)
        self.stock_item()
        plan = self.check_plan('stock_check')['check_plan']
        self.assertIn('Something else', plan['blocked_reason'])
        self.assertEqual(plan['stock_check']['candidates'], [])


class StockCheckApplyTest(CheckTestCase):
    def test_the_count_goes_through_inventree_stocktake_with_before_and_after(self):
        bag = self.received_bag()
        data = self.stock_check(stock_item_id=bag.pk, counted_quantity=85, check_id=CHECK_ID, expected_part_id=self.part.pk)
        self.assertEqual(data['outcome'], 'counted', data['message'])
        self.assertEqual(data['count']['quantity_before'], 100)
        self.assertEqual(data['count']['quantity_after'], 85)
        self.assertEqual(data['count']['stock_item']['quantity'], 85)
        self.assertIn('was 100, now 85', data['message'])
        bag.refresh_from_db()
        self.assertEqual(bag.quantity, 85)
        self.assertEqual(bag.stocktake_user, self.user)
        (entry,) = self.stock_count_entries(bag)
        self.assertIn('Counted by the BinGoblin plugin (bingoblin)', entry.notes)
        self.assertIn('quantity before 100', entry.notes)
        self.assertEqual(entry.actor, self.user)
        recorded = bag.metadata[STOCK_CHECKS_METADATA_KEY][CHECK_ID]
        self.assertEqual((recorded['quantity_before'], recorded['quantity_after']), (100, 85))
        self.assertEqual(bag.metadata['bingoblin']['label_quantity'], 100)

    def test_a_count_equal_to_the_quantity_still_records_the_stocktake(self):
        item = self.stock_item(quantity=12)
        data = self.stock_check(stock_item_id=item.pk, counted_quantity='12')
        self.assertEqual(data['outcome'], 'counted', data['message'])
        self.assertEqual(self.stock_count_entries(item).count(), 1)

    def test_a_retry_answers_the_earlier_count_without_digikey_or_writing(self):
        item = self.stock_item(quantity=40)
        first = self.stock_check(stock_item_id=item.pk, counted_quantity=30, check_id=CHECK_ID)
        requests_before = len(self.transport.sent_requests)
        retry = self.stock_check(product=False, stock_item_id=item.pk, counted_quantity=10, check_id=CHECK_ID)
        self.assertEqual(retry['outcome'], 'counted')
        self.assertEqual(retry['count'], first['count'])
        self.assertIsNone(retry['identify'])
        self.assertIn('nothing was written again', retry['notices'][0])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 30)
        self.assertEqual(self.stock_count_entries(item).count(), 1)
        self.assertEqual(len(self.transport.sent_requests), requests_before)

    def test_a_check_id_used_for_another_scan_is_refused(self):
        item = self.stock_item(quantity=40)
        self.stock_check(stock_item_id=item.pk, counted_quantity=30, check_id=CHECK_ID)
        other_scan = self.stock_check(
            product=False, barcode=payloads.SITE_DIGIKEY_RMCF_33R0, stock_item_id=item.pk, counted_quantity=5, check_id=CHECK_ID
        )
        self.assertEqual(other_scan['outcome'], 'check_failed')
        item.refresh_from_db()
        self.assertEqual(item.quantity, 30)

    def test_a_new_check_id_counts_again(self):
        item = self.stock_item(quantity=40)
        self.stock_check(stock_item_id=item.pk, counted_quantity=30, check_id=CHECK_ID)
        again = self.stock_check(stock_item_id=item.pk, counted_quantity=20, check_id=ANOTHER_CHECK_ID)
        self.assertEqual((again['count']['quantity_before'], again['count']['quantity_after']), (30, 20))
        self.assertEqual(self.stock_count_entries(item).count(), 2)

    def test_the_count_must_be_a_whole_number_of_zero_or_more(self):
        item = self.stock_item(quantity=40)
        for bad in (None, -1, 2.5, 'abc', True, ''):
            data = self.stock_check(product=False, stock_item_id=item.pk, counted_quantity=bad)
            self.assertEqual(data['outcome'], 'quantity_invalid', bad)
        item.refresh_from_db()
        self.assertEqual(item.quantity, 40)

    def test_counting_to_zero_is_refused_when_inventree_would_delete_the_item(self):
        deleting = self.stock_item(quantity=3, delete_on_deplete=True)
        data = self.stock_check(stock_item_id=deleting.pk, counted_quantity=0)
        self.assertEqual(data['outcome'], 'quantity_invalid')
        self.assertTrue(StockItem.objects.filter(pk=deleting.pk, quantity=3).exists())
        kept = self.stock_item(quantity=3, delete_on_deplete=False)
        data = self.stock_check(stock_item_id=kept.pk, counted_quantity=0)
        self.assertEqual(data['outcome'], 'counted', data['message'])
        kept.refresh_from_db()
        self.assertEqual(kept.quantity, 0)

    def test_a_stock_item_of_another_part_is_refused(self):
        self.stock_item()
        elsewhere = self.stock_item(part=Part.objects.create(name='Other', component=True))
        data = self.stock_check(stock_item_id=elsewhere.pk, counted_quantity=1)
        self.assertEqual(data['outcome'], 'stock_item_invalid')
        self.assertEqual(self.stock_check(counted_quantity=1)['outcome'], 'stock_item_invalid')

    def test_a_part_that_changed_since_it_was_shown_is_refused(self):
        item = self.stock_item()
        data = self.stock_check(stock_item_id=item.pk, counted_quantity=1, expected_part_id=self.part.pk + 1000)
        self.assertEqual(data['outcome'], 'not_checkable')
        self.assertIn('changed since it was shown', data['message'])

    def test_permission_denied_without_stock_change_and_nothing_counted(self):
        item = self.stock_item(quantity=40)
        self.clearRoles()
        self.assignRole('part.view')
        self.assignRole('stock.view')
        data = self.stock_check(product=False, stock_item_id=item.pk, counted_quantity=1)
        self.assertEqual(data['outcome'], 'permission_denied')
        self.assertEqual(data['missing_permissions'], ['stock.change'])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 40)

    def test_a_new_part_is_not_checkable(self):
        self.existing.delete()
        data = self.stock_check(stock_item_id=1, counted_quantity=1)
        self.assertEqual(data['outcome'], 'not_checkable')
        self.assertTrue(data['identify']['check_plan']['offer_receive'])

    def test_digikey_errors_are_not_checkable_with_the_identify_outcome(self):
        item = self.stock_item()
        data = self.stock_check(product=json_response(500, {'detail': 'down'}), stock_item_id=item.pk, counted_quantity=1)
        self.assertEqual(data['outcome'], 'not_checkable')
        self.assertEqual(data['identify']['outcome'], 'digikey_server_error')

    def test_anonymous_checks_are_refused(self):
        self.client.logout()
        for name in ('stock-check', 'part-check'):
            self.post(reverse(f'plugin:{PLUGIN_SLUG}:{name}'), {'barcode': 'x'}, format='json', expected_code=401)


class PartCheckTestCase(CheckTestCase):
    def setUp(self):
        super().setUp()
        self.part_content_type = ContentType.objects.get_for_model(Part)
        self.resistance = ParameterTemplate.objects.create(name='resistance', units='ohm')
        self.tolerance = ParameterTemplate.objects.create(name='Tolerance')
        self.composition = ParameterTemplate.objects.create(name='Composition')
        self.terminations = ParameterTemplate.objects.create(name='Number of Terminations')
        self.power = ParameterTemplate.objects.create(name='Power', units='W')
        self.digikey_supplier_part()

    def give_parameter(self, template, data):
        return Parameter.objects.create(model_type=self.part_content_type, model_id=self.part.pk, template=template, data=data)

    def parameters_of_part(self) -> dict:
        return {
            each.template.name: each.data
            for each in Parameter.objects.filter(model_type=self.part_content_type, model_id=self.part.pk)
        }

    def rows(self, plan: dict) -> dict:
        return {each['digikey_parameter_id']: each for each in plan['check_plan']['part_check']['parameters']}

    def give_part_an_image(self):
        from django.core.files.base import ContentFile

        self.part.image.save('existing.png', ContentFile(generated_image_bytes(color=(10, 200, 10))), save=True)
        self.part.refresh_from_db()
        return self.part.image.name


class PartCheckPlanTest(PartCheckTestCase):
    def test_each_parameter_is_compared_with_the_part(self):
        self.give_parameter(self.resistance, '33 Ohms')
        self.give_parameter(self.tolerance, '±5%')
        self.give_parameter(self.terminations, '2')
        before = self.parameters_of_part()
        rows = self.rows(self.check_plan('part_check'))
        self.assertEqual(self.parameters_of_part(), before)

        resistance = rows[RESISTANCE_PARAMETER_ID]
        self.assertEqual((resistance['status'], resistance['current_value'], resistance['value']), ('reformat', '33 Ohms', '33'))
        self.assertTrue(resistance['ticked_by_default'])
        tolerance = rows[TOLERANCE_PARAMETER_ID]
        self.assertEqual((tolerance['status'], tolerance['current_value'], tolerance['value']), ('different', '±5%', '±1%'))
        self.assertFalse(tolerance['ticked_by_default'])
        composition = rows[COMPOSITION_PARAMETER_ID]
        self.assertEqual((composition['status'], composition['current_value']), ('fill', None))
        self.assertTrue(composition['ticked_by_default'])
        self.assertEqual(rows[TERMINATIONS_PARAMETER_ID]['status'], 'same')
        self.assertFalse(rows[TERMINATIONS_PARAMETER_ID]['ticked_by_default'])
        power = rows[POWER_PARAMETER_ID]
        self.assertEqual((power['status'], power['resolution']), ('no_template', 'unmatched'))

    def test_a_different_number_in_a_units_template_is_different_and_an_equal_one_in_other_text_reformats(self):
        self.give_parameter(self.resistance, '51')
        self.assertEqual(self.rows(self.check_plan('part_check'))[RESISTANCE_PARAMETER_ID]['status'], 'different')
        Parameter.objects.filter(template=self.resistance).update(data='0.033k', data_numeric=33.0)
        self.assertEqual(self.rows(self.check_plan('part_check'))[RESISTANCE_PARAMETER_ID]['status'], 'reformat')

    def test_an_empty_parameter_is_filled(self):
        self.give_parameter(self.composition, '')
        self.assertEqual(self.rows(self.check_plan('part_check'))[COMPOSITION_PARAMETER_ID]['status'], 'fill')

    def test_a_template_picked_on_the_card_is_compared_too(self):
        self.give_parameter(self.power, '0.25')
        plan = self.check_plan(
            'part_check',
            parameter_template_choices=[{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': self.power.pk}],
        )
        power = self.rows(plan)[POWER_PARAMETER_ID]
        self.assertEqual((power['status'], power['resolution'], power['current_value']), ('different', 'chosen', '0.25'))

    def test_a_value_digikey_has_not_for_certain_is_no_value(self):
        ratings = ParameterTemplate.objects.create(name='Ratings')
        self.give_parameter(ratings, 'AEC-Q200')
        row = self.rows(self.check_plan('part_check'))[707]
        self.assertEqual((row['status'], row['current_value'], row['ticked_by_default']), ('no_value', 'AEC-Q200', False))

    def test_a_part_without_an_image_is_offered_the_photo_ticked(self):
        photo = self.check_plan('part_check')['check_plan']['part_check']['photo']
        self.assertEqual(photo['status'], 'add')
        self.assertTrue(photo['ticked_by_default'])
        self.assertTrue(photo['digikey_photo_url'].endswith('0805-RMCF-Series.jpg'))
        self.assertIsNone(photo['current_image_url'])

    def test_a_part_with_an_image_is_offered_replacing_it_unticked(self):
        self.give_part_an_image()
        photo = self.check_plan('part_check')['check_plan']['part_check']['photo']
        self.assertEqual(photo['status'], 'replace')
        self.assertFalse(photo['ticked_by_default'])
        self.assertTrue(photo['current_image_url'])

    def test_no_photo_is_offered_when_the_setting_is_off(self):
        self.plugin.set_setting('DOWNLOAD_PART_PHOTOS', False)
        photo = self.check_plan('part_check')['check_plan']['part_check']['photo']
        self.assertEqual(photo['status'], 'unavailable')
        self.assertIn('off in the plugin settings', photo['reason'])


class PartCheckApplyTest(PartCheckTestCase):
    def selection(self, template, expected_current_value=None):
        return {'parameter_template_id': template.pk, 'expected_current_value': expected_current_value}

    def test_only_ticked_rows_are_written_and_an_unticked_difference_stays(self):
        self.give_parameter(self.resistance, '33 Ohms')
        self.give_parameter(self.tolerance, '±5%')
        data = self.part_check(
            parameter_selections=[self.selection(self.resistance, '33 Ohms'), self.selection(self.composition)],
            check_id=CHECK_ID,
            expected_part_id=self.part.pk,
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(
            self.parameters_of_part(), {'resistance': '33', 'Tolerance': '±5%', 'Composition': 'Thick Film'}
        )
        changed = {each['template']['name']: each for each in data['parameters_changed']}
        self.assertEqual(changed['resistance']['value_before'], '33 Ohms')
        self.assertEqual(changed['resistance']['value'], '33')
        self.assertEqual(changed['resistance']['status'], 'reformat')
        self.assertEqual(changed['Composition']['status'], 'fill')
        self.assertIn('2 parameters changed', data['message'])
        self.assertAlmostEqual(Parameter.objects.get(template=self.resistance).data_numeric, 33.0)

    def test_a_ticked_difference_is_overwritten(self):
        self.give_parameter(self.tolerance, '±5%')
        data = self.part_check(parameter_selections=[self.selection(self.tolerance, '±5%')])
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(self.parameters_of_part()['Tolerance'], '±1%')
        self.assertEqual(data['parameters_changed'][0]['status'], 'different')

    def test_a_value_that_changed_since_it_was_shown_is_not_overwritten(self):
        self.give_parameter(self.tolerance, '±2%')
        data = self.part_check(parameter_selections=[self.selection(self.tolerance, '±5%')])
        self.assertEqual(data['parameters_changed'], [])
        self.assertIn('changed since it was shown', data['parameters_not_changed'][0]['reason'])
        self.assertEqual(self.parameters_of_part()['Tolerance'], '±2%')

    def test_a_same_row_or_unknown_template_is_never_written(self):
        self.give_parameter(self.terminations, '2')
        unrelated = ParameterTemplate.objects.create(name='Unrelated')
        data = self.part_check(parameter_selections=[self.selection(self.terminations, '2'), self.selection(unrelated)])
        self.assertEqual(data['parameters_changed'], [])
        self.assertEqual(self.parameters_of_part(), {'Number of Terminations': '2'})

    def test_a_template_pick_fills_and_is_remembered(self):
        data = self.part_check(
            parameter_template_choices=[{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': self.power.pk}],
            parameter_selections=[self.selection(self.power)],
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(self.parameters_of_part()['Power'], '0.125')
        from plugin.models import PluginConfig

        mappings = PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata(REMEMBERED_PARAMETER_MAPPINGS_METADATA_KEY)
        self.assertEqual(mappings[str(POWER_PARAMETER_ID)]['parameter_template_id'], self.power.pk)

    def test_the_ticked_photo_is_added_after_the_commit(self):
        data = self.part_check(photo_action='add')
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertTrue(data['photo_attached'])
        self.assertEqual(data['photo_action'], 'add')
        self.part.refresh_from_db()
        self.assertTrue(self.part.image)
        self.assertIn('photo added', data['message'])

    def test_without_a_photo_tick_an_existing_image_stays(self):
        image_name = self.give_part_an_image()
        data = self.part_check(parameter_selections=[])
        self.assertFalse(data['photo_attached'])
        self.part.refresh_from_db()
        self.assertEqual(self.part.image.name, image_name)
        self.assertEqual(self.photo_session.sent_requests, [])

    def test_a_ticked_replace_replaces_the_image(self):
        image_name = self.give_part_an_image()
        data = self.part_check(photo_action='replace')
        self.assertTrue(data['photo_attached'], data['notices'])
        self.part.refresh_from_db()
        self.assertNotEqual(self.part.image.name, image_name)

    def test_an_add_tick_for_a_part_that_got_an_image_meanwhile_does_nothing(self):
        image_name = self.give_part_an_image()
        data = self.part_check(photo_action='add')
        self.assertFalse(data['photo_attached'])
        self.assertTrue(any('photo changed since it was shown' in each for each in data['notices']))
        self.part.refresh_from_db()
        self.assertEqual(self.part.image.name, image_name)

    def test_a_photo_that_fails_to_download_leaves_the_part_and_says_why(self):
        self.answer_photo_requests_with(photo_response(status_code=404))
        data = self.part_check(photo_action='add')
        self.assertEqual(data['outcome'], 'checked')
        self.assertFalse(data['photo_attached'])
        self.assertTrue(any('not added to the part' in each for each in data['notices']), data['notices'])

    def test_a_retry_answers_the_earlier_result_without_digikey_or_writing(self):
        self.give_parameter(self.tolerance, '±5%')
        first = self.part_check(
            parameter_selections=[self.selection(self.tolerance, '±5%')], photo_action='add', check_id=CHECK_ID
        )
        Parameter.objects.filter(template=self.tolerance).update(data='±5%')
        requests_before = len(self.transport.sent_requests)
        photo_requests_before = len(self.photo_session.sent_requests)
        retry = self.part_check(
            product=False, parameter_selections=[self.selection(self.tolerance, '±5%')], check_id=CHECK_ID
        )
        self.assertEqual(retry['outcome'], 'checked')
        self.assertEqual(retry['parameters_changed'], first['parameters_changed'])
        self.assertTrue(retry['photo_attached'])
        self.assertIn('nothing was written again', retry['notices'][0])
        self.assertEqual(self.parameters_of_part()['Tolerance'], '±5%')
        self.assertEqual(len(self.transport.sent_requests), requests_before)
        self.assertEqual(len(self.photo_session.sent_requests), photo_requests_before)
        self.part.refresh_from_db()
        self.assertIn(CHECK_ID, self.part.metadata[PART_CHECKS_METADATA_KEY])

    def test_permission_denied_without_part_change_and_nothing_written(self):
        self.clearRoles()
        self.assignRole('part.view')
        data = self.part_check(product=False, parameter_selections=[self.selection(self.composition)])
        self.assertEqual(data['outcome'], 'permission_denied')
        self.assertEqual(data['missing_permissions'], ['part.change'])
        self.assertEqual(self.parameters_of_part(), {})

    def test_one_refused_value_skips_only_that_parameter(self):
        from unittest import mock

        original_full_clean = Parameter.full_clean

        def refuse_composition(parameter, *arguments, **keywords):
            from django.core.exceptions import ValidationError

            if parameter.template_id == self.composition.pk:
                raise ValidationError('no thank you')
            return original_full_clean(parameter, *arguments, **keywords)

        with mock.patch.object(Parameter, 'full_clean', refuse_composition):
            data = self.part_check(
                parameter_selections=[self.selection(self.composition), self.selection(self.tolerance)]
            )
        self.assertEqual([each['template']['name'] for each in data['parameters_changed']], ['Tolerance'])
        self.assertIn('no thank you', data['parameters_not_changed'][0]['reason'])
        self.assertEqual(self.parameters_of_part(), {'Tolerance': '±1%'})
