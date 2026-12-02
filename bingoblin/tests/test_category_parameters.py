"""Runs only inside InvenTree's test runner: every parameter template of the part's category is accounted for (filled
by the supplier, a category default, the DigiKey fallback or the user, or left empty on purpose), through /identify/,
/receive/ and /part-check/ against real InvenTree rows.

LCSC answers come from recordings (lcsc_api_responses/), DigiKey answers from recordings or the synthetic
keyword_search_CL05B104KO5NNNC listing (digikey_api_responses/), all through the live plugin's providers; nothing
reaches LCSC or DigiKey. Every order and pick number is a dummy.
"""

import copy
import json

from django.contrib.contenttypes.models import ContentType
from django.test import SimpleTestCase
from django.urls import reverse

from common.models import Parameter, ParameterTemplate
from company.models import SupplierPart
from part.models import Part, PartCategory, PartCategoryParameterTemplate
from stock.models import StockItem

from bingoblin.checking.part_check import part_checks_recorded_on
from bingoblin.receiving.category_parameters import stored_value_typed_for
from bingoblin.receiving.django_catalog import RememberedManufacturerChoices
from bingoblin.receiving.inventree_catalog import RememberedManufacturerChoice
from bingoblin.scanner.scanned_label import Supplier
from bingoblin.suppliers.digikey_api.rate_limit import RateLimitStatus
from bingoblin.tests.digikey_api_test_support import json_response, recorded_fixture, recorded_response
from bingoblin.tests.lcsc_api_test_support import recorded_lcsc_response
from bingoblin.tests.test_check_integration import CHECK_ID, CheckTestCase, LABEL_DIGIKEY_NUMBER
from bingoblin.tests.test_identify_integration import PRODUCT_33R0, STACKPOLE_EXACT_NAME
from bingoblin.tests.mouser_api_test_support import mouser_response
from bingoblin.tests.test_lcsc_integration import LcscTestCase
from bingoblin.tests.test_mouser_integration import MouserTestCase
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG

SAMSUNG = 'Samsung Electro-Mechanics'
MLCC_MPN = 'CL05B104KO5NNNC'
LCSC_BAG_OF_C1525 = '{pbn:PICK0000000002,on:SO00000000002,pc:C1525,pm:CL05B104KO5NNNC,qty:100,mc:,cc:1,pdi:10000002}'
DIGIKEY_LISTING_OF_THE_MLCC = 'keyword_search_CL05B104KO5NNNC.synthetic'


def template_named(name: str, units: str = '', checkbox: bool = False, choices: str = '') -> ParameterTemplate:
    return ParameterTemplate(name=name, units=units, checkbox=checkbox, choices=choices)


class TypedValueTest(SimpleTestCase):
    def stored(self, typed: str, template: ParameterTemplate):
        decision = stored_value_typed_for(typed, template)
        return decision.value if decision.value is not None else ('refused', decision.skip_reason)

    def test_unit_values_are_stored_as_a_number_with_at_most_a_prefix(self):
        capacitance = template_named('Capacitance', 'F')
        self.assertEqual(self.stored('100nF', capacitance), '100n')
        self.assertEqual(self.stored('0.1 µF', capacitance), '0.1u')
        self.assertEqual(self.stored('100n', capacitance), '100n')
        self.assertEqual(self.stored('1e-7', capacitance), '100n')
        self.assertEqual(self.stored('16', template_named('Voltage - Rated', 'V')), '16')
        self.assertEqual(self.stored('4.7K', template_named('Resistance', 'ohm')), '4.7k')

    def test_unit_values_inventree_cannot_hold_as_one_number_are_refused_with_a_reason(self):
        capacitance = template_named('Capacitance', 'F')
        for typed in ('±10%', '16V @ 25C', '1 ~ 2 uF', 'green', '5 V'):
            outcome = self.stored(typed, capacitance)
            self.assertEqual(outcome[0], 'refused', typed)
            self.assertTrue(outcome[1], typed)

    def test_checkbox_and_choices(self):
        checkbox = template_named('RoHS', checkbox=True)
        self.assertEqual(self.stored('Yes', checkbox), 'True')
        self.assertEqual(self.stored('off', checkbox), 'False')
        self.assertEqual(self.stored('maybe', checkbox)[0], 'refused')
        mounting = template_named('Mounting Type', choices='Surface Mount, Through Hole')
        self.assertEqual(self.stored('surface mount', mounting), 'Surface Mount')
        self.assertIn('allowed values', self.stored('Chassis', mounting)[1])

    def test_text_is_trimmed_and_limited(self):
        operating = template_named('Operating Temperature')
        self.assertEqual(self.stored('  -55°C ~ 125°C ', operating), '-55°C ~ 125°C')
        self.assertEqual(self.stored('x' * 501, operating)[0], 'refused')


class MlccTestCase(LcscTestCase):
    """An MLCC category like the starter tree's leaf, a Samsung manufacturer, and C1525 (CL05B104KO5NNNC) from LCSC,
    whose answer has Capacitance, Tolerance, Temperature Coefficient, Voltage Rating and the package 0402."""

    def setUp(self):
        super().setUp()
        self.samsung = self.manufacturer(SAMSUNG)
        self.mlcc = PartCategory.objects.create(name='MLCC')
        self.capacitance = ParameterTemplate.objects.create(name='Capacitance', units='F')
        self.tolerance = ParameterTemplate.objects.create(name='Tolerance')
        self.voltage = ParameterTemplate.objects.create(name='Voltage - Rated', units='V')
        self.temperature_coefficient = ParameterTemplate.objects.create(name='Temperature Coefficient')
        self.package = ParameterTemplate.objects.create(name='Package / Case')
        self.mounting = ParameterTemplate.objects.create(name='Mounting Type')
        self.operating_temperature = ParameterTemplate.objects.create(name='Operating Temperature')
        for template in (
            self.capacitance,
            self.tolerance,
            self.voltage,
            self.temperature_coefficient,
            self.package,
            self.mounting,
            self.operating_temperature,
        ):
            PartCategoryParameterTemplate.objects.create(category=self.mlcc, template=template, default_value='')
        self.part_content_type = ContentType.objects.get_for_model(Part)

    def identify_mlcc(self, *digikey_responses, **body) -> dict:
        self.lcsc_answers(recorded_lcsc_response('C1525'))
        if digikey_responses:
            self.digikey_answers(*digikey_responses)
        body.setdefault('part_category_id', self.mlcc.pk)
        return self.identify_lcsc(LCSC_BAG_OF_C1525, **body)

    def receive_mlcc(self, *digikey_responses, **body) -> dict:
        self.lcsc_answers(recorded_lcsc_response('C1525'))
        if digikey_responses:
            self.digikey_answers(*digikey_responses)
        body.setdefault('part_category_id', self.mlcc.pk)
        return self.receive_lcsc(LCSC_BAG_OF_C1525, **body)

    def rows(self, data: dict) -> dict:
        return {each['template']['name']: each for each in data['receive_plan']['category_parameters']['rows']}

    def sources(self, data: dict) -> dict:
        return {name: (each['source'], each['value']) for name, each in self.rows(data).items()}

    def parameters_of(self, part_id: int) -> dict:
        return {
            each.template.name: each.data
            for each in Parameter.objects.filter(model_type=self.part_content_type, model_id=part_id)
        }

    def keyword_requests(self) -> list:
        return [each for each in self.transport.api_requests if 'keyword' in each.url]


class LcscPackageTest(MlccTestCase):
    def test_the_package_of_an_lcsc_mlcc_fills_package_case(self):
        self.plugin.set_setting('DIGIKEY_CLIENT_ID', '')
        data = self.identify_mlcc(leave_missing_parameters_empty=True)
        self.assertEqual(self.sources(data)['Package / Case'], ('supplier', '0402'))
        self.assertEqual(self.rows(data)['Package / Case']['supplier_parameter_name'], 'Package')

    def test_the_package_of_an_lcsc_resistor_fills_a_package_template(self):
        package = ParameterTemplate.objects.create(name='Package')
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=package, default_value='')
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        data = self.identify_lcsc(part_category_id=self.resistors.pk)
        rows = {each['template']['name']: each for each in data['receive_plan']['category_parameters']['rows']}
        self.assertEqual((rows['Package']['source'], rows['Package']['value']), ('supplier', '0402'))


class CategoryParameterIdentifyTest(MlccTestCase):
    def test_every_template_has_one_source_and_digikey_fills_the_gaps(self):
        data = self.identify_mlcc(recorded_response(DIGIKEY_LISTING_OF_THE_MLCC))
        self.assertEqual(
            self.sources(data),
            {
                'Capacitance': ('supplier', '100n'),
                'Mounting Type': ('digikey_fallback', 'Surface Mount, MLCC'),
                'Operating Temperature': ('missing', None),
                'Package / Case': ('supplier', '0402'),
                'Temperature Coefficient': ('supplier', 'X7R'),
                'Tolerance': ('supplier', '±10%'),
                'Voltage - Rated': ('supplier', '16'),
            },
        )
        self.assertEqual(self.rows(data)['Voltage - Rated']['supplier_parameter_name'], 'Voltage Rating')
        category_parameters = data['receive_plan']['category_parameters']
        self.assertEqual(category_parameters['digikey_fallback']['status'], 'filled')
        self.assertIn('DigiKey filled 1 of 2', category_parameters['digikey_fallback']['message'])
        self.assertEqual(category_parameters['missing_count'], 1)
        self.assertEqual(self.rows(data)['Mounting Type']['supplier_parameter_name'], 'Mounting Type')
        self.assertEqual(len(self.keyword_requests()), 1)
        self.assertEqual(self.keyword_requests()[0].json_body['Keywords'], MLCC_MPN)

    def test_without_a_category_there_are_no_rows_and_digikey_is_not_asked(self):
        data = self.identify_mlcc(part_category_id=None)
        self.assertIsNone(data['receive_plan']['category_parameters'])
        self.assertEqual(self.transport.sent_requests, [])

    def test_the_search_is_kept_so_a_second_identify_asks_digikey_nothing(self):
        self.identify_mlcc(recorded_response(DIGIKEY_LISTING_OF_THE_MLCC))
        again = self.identify_mlcc()
        self.assertEqual(self.sources(again)['Mounting Type'], ('digikey_fallback', 'Surface Mount, MLCC'))
        self.assertEqual(len(self.keyword_requests()), 1)

    def test_a_category_default_is_proposed_and_digikey_is_asked_only_for_the_rest(self):
        PartCategoryParameterTemplate.objects.filter(category=self.mlcc, template=self.mounting).update(default_value='SMD')
        data = self.identify_mlcc(recorded_response(DIGIKEY_LISTING_OF_THE_MLCC))
        self.assertEqual(self.sources(data)['Mounting Type'], ('category_default', 'SMD'))
        self.assertIn('has no value for the missing parameters', data['receive_plan']['category_parameters']['digikey_fallback']['message'])

    def test_without_credentials_the_card_says_so_and_nothing_is_asked(self):
        self.plugin.set_setting('DIGIKEY_CLIENT_ID', '')
        data = self.identify_mlcc()
        fallback = data['receive_plan']['category_parameters']['digikey_fallback']
        self.assertEqual(fallback['status'], 'no_credentials')
        self.assertIn('no DigiKey credentials', fallback['message'])
        self.assertEqual(self.sources(data)['Mounting Type'], ('missing', None))
        self.assertEqual(self.transport.sent_requests, [])

    def test_a_low_daily_quota_is_kept_for_digikey_bags(self):
        self.provider.client_for(self.plugin.digikey_credentials()).last_rate_limit = RateLimitStatus(daily_remaining=5)
        data = self.identify_mlcc()
        fallback = data['receive_plan']['category_parameters']['digikey_fallback']
        self.assertEqual(fallback['status'], 'quota_low')
        self.assertIn('only 5 DigiKey requests', fallback['message'])
        self.assertEqual(self.transport.sent_requests, [])

    def test_a_rate_limited_answer_is_quota_low_and_the_receive_still_goes_ahead(self):
        data = self.identify_mlcc(json_response(429, {'detail': 'too many'}, {'Retry-After': '30'}))
        self.assertEqual(data['receive_plan']['category_parameters']['digikey_fallback']['status'], 'quota_low')
        self.assertEqual(data['outcome'], 'new_part')

    def test_a_digikey_failure_is_one_line_and_never_blocks(self):
        data = self.identify_mlcc(json_response(500, {'detail': 'boom'}))
        fallback = data['receive_plan']['category_parameters']['digikey_fallback']
        self.assertEqual(fallback['status'], 'failed')
        self.assertNotIn('\n', fallback['message'])


class DigiKeyFallbackIdentityTest(MlccTestCase):
    def listing(self, change=None) -> object:
        fixture = recorded_fixture(DIGIKEY_LISTING_OF_THE_MLCC)
        body = copy.deepcopy(fixture['body'])
        if change is not None:
            change(body)
        return json_response(200, body, fixture['rate_limit_headers'])

    def fallback_of(self, data: dict) -> dict:
        return data['receive_plan']['category_parameters']['digikey_fallback']

    def test_another_manufacturer_with_the_same_mpn_fills_nothing(self):
        def other_manufacturer(body):
            for product in body['Products']:
                product['Manufacturer'] = {'Id': 4242, 'Name': 'Samsung Electronics'}

        data = self.identify_mlcc(self.listing(other_manufacturer))
        self.assertEqual(self.fallback_of(data)['status'], 'no_exact_match')
        self.assertIn('only by Samsung Electronics', self.fallback_of(data)['message'])
        self.assertEqual(self.sources(data)['Mounting Type'], ('missing', None))

    def test_a_manufacturer_spelled_otherwise_counts_only_when_it_is_the_same_inventree_company(self):
        def otherwise_spelled(body):
            for product in body['Products']:
                product['Manufacturer'] = {'Id': 1276, 'Name': 'Samsung EM'}

        self.assertEqual(self.fallback_of(self.identify_mlcc(self.listing(otherwise_spelled)))['status'], 'no_exact_match')
        RememberedManufacturerChoices(PLUGIN_SLUG, Supplier.DIGIKEY).remember(
            RememberedManufacturerChoice(
                digikey_manufacturer_id=1276,
                digikey_manufacturer_name='Samsung EM',
                company_id=self.samsung.pk,
                chosen_by_username='receiving_clerk',
                chosen_at_iso8601='2026-01-01T00:00:00+00:00',
            )
        )
        self.provider.forget_client()
        data = self.identify_mlcc(self.listing(otherwise_spelled))
        self.assertEqual(self.fallback_of(data)['status'], 'filled', self.fallback_of(data)['message'])

    def test_an_mpn_one_character_off_fills_nothing(self):
        def one_character_off(body):
            for product in body['Products']:
                product['ManufacturerProductNumber'] = 'CL05B104KO5NNND'

        data = self.identify_mlcc(self.listing(one_character_off))
        self.assertEqual(self.fallback_of(data)['status'], 'no_exact_match')
        self.assertIn('no part numbered exactly', self.fallback_of(data)['message'])

    def test_packaging_variants_that_disagree_leave_that_template_to_the_user(self):
        def tape_and_reel_says_otherwise(body):
            for parameter in body['Products'][1]['Parameters']:
                if parameter['ParameterText'] == 'Mounting Type':
                    parameter['ValueText'] = 'Surface Mount'

        data = self.identify_mlcc(self.listing(tape_and_reel_says_otherwise))
        self.assertEqual(self.sources(data)['Mounting Type'], ('missing', None))
        self.assertEqual(self.sources(data)['Voltage - Rated'], ('supplier', '16'))
        self.assertIn('disagree on Mounting Type', self.fallback_of(data)['message'])

    def test_a_listing_that_does_not_hold_every_product_fills_nothing(self):
        def truncated(body):
            body['ProductsCount'] = 60

        self.assertEqual(self.fallback_of(self.identify_mlcc(self.listing(truncated)))['status'], 'no_exact_match')

    def test_a_digikey_bag_never_asks_the_fallback(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=self.mounting, default_value='')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify(part_category_id=self.resistors.pk)
        category_parameters = data['receive_plan']['category_parameters']
        self.assertEqual(category_parameters['digikey_fallback']['status'], 'not_needed')
        self.assertEqual(len(self.transport.api_requests), 1)


class MouserCategoryParameterTest(MouserTestCase):
    """A Mouser bag gets the same treatment as an LCSC one: the NTC thermistor NTCG103JF103JTDS (TDK) received into a
    category of five templates. Mouser fills Resistance, Tolerance and, from "Case Code - in", Package / Case; DigiKey's
    listing (the synthetic MLCC listing renumbered to the thermistor) fills Mounting Type; Operating Temperature is left
    to the user."""

    def setUp(self):
        super().setUp()
        self.thermistors = PartCategory.objects.create(name='Thermistors')
        for name, units in (
            ('Resistance', 'ohm'),
            ('Tolerance', ''),
            ('Package / Case', ''),
            ('Mounting Type', ''),
            ('Operating Temperature', ''),
        ):
            template = ParameterTemplate.objects.create(name=name, units=units)
            PartCategoryParameterTemplate.objects.create(category=self.thermistors, template=template, default_value='')

    def digikey_listing_of_the_thermistor(self) -> object:
        fixture = recorded_fixture(DIGIKEY_LISTING_OF_THE_MLCC)
        body = copy.deepcopy(fixture['body'])
        for product in body['Products']:
            product['Manufacturer'] = {'Id': 445, 'Name': 'TDK'}
            product['ManufacturerProductNumber'] = 'NTCG103JF103JTDS'
        return json_response(200, body, fixture['rate_limit_headers'])

    def sources(self, data: dict) -> dict:
        rows = data['receive_plan']['category_parameters']['rows']
        return {each['template']['name']: (each['source'], each['value']) for each in rows}

    def test_mouser_fills_its_attributes_and_digikey_the_gaps(self):
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        self.digikey_answers(self.digikey_listing_of_the_thermistor())
        data = self.identify_mouser(part_category_id=self.thermistors.pk)
        self.assertEqual(
            self.sources(data),
            {
                'Mounting Type': ('digikey_fallback', 'Surface Mount, MLCC'),
                'Operating Temperature': ('missing', None),
                'Package / Case': ('supplier', '0402'),
                'Resistance': ('supplier', '10k'),
                'Tolerance': ('supplier', '5 %'),
            },
        )
        rows = {each['template']['name']: each for each in data['receive_plan']['category_parameters']['rows']}
        self.assertEqual(rows['Package / Case']['supplier_parameter_name'], 'Case Code - in')
        self.assertEqual(data['receive_plan']['category_parameters']['digikey_fallback']['status'], 'filled')
        self.assertFalse(SupplierPart.objects.filter(supplier=self.digikey).exists())

    def test_a_mouser_receive_waits_for_the_missing_template_then_records_every_source(self):
        self.plugin.set_setting('DIGIKEY_CLIENT_ID', '')
        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        refused = self.receive_mouser(part_category_id=self.thermistors.pk)
        self.assertEqual(refused['outcome'], 'category_parameters_missing', refused['message'])
        self.assertEqual(
            sorted(each['name'] for each in refused['category_parameter_errors']),
            ['Mounting Type', 'Operating Temperature'],
        )
        self.assertFalse(StockItem.objects.exists())

        self.mouser_answers(mouser_response('NTCG103JF103JTDS'))
        mounting = ParameterTemplate.objects.get(name='Mounting Type')
        data = self.receive_mouser(
            part_category_id=self.thermistors.pk,
            category_parameter_values=[{'parameter_template_id': mounting.pk, 'value': 'Surface Mount'}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        recorded = {each['name']: each['source'] for each in self.receipt_of(data)['category_parameters']}
        self.assertEqual(recorded['Package / Case'], 'supplier')
        self.assertEqual(recorded['Mounting Type'], 'user')
        self.assertEqual(recorded['Operating Temperature'], 'left_empty')


class CategoryParameterReceiveTest(MlccTestCase):
    def test_receive_is_refused_while_a_template_is_missing_and_nothing_is_written(self):
        before = self.counts()
        data = self.receive_mlcc(recorded_response(DIGIKEY_LISTING_OF_THE_MLCC))
        self.assertEqual(data['outcome'], 'category_parameters_missing', data['message'])
        self.assertIn('Operating Temperature', data['message'])
        self.assertEqual(
            [each['name'] for each in data['category_parameter_errors']], ['Operating Temperature']
        )
        self.assertEqual(self.counts(), before)

    def test_a_typed_value_fills_the_template_and_every_source_is_recorded(self):
        data = self.receive_mlcc(
            recorded_response(DIGIKEY_LISTING_OF_THE_MLCC),
            category_parameter_values=[
                {'parameter_template_id': self.operating_temperature.pk, 'value': '-55°C ~ 125°C'}
            ],
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        part_id = data['created']['part']['part_id']
        self.assertEqual(
            self.parameters_of(part_id),
            {
                'Capacitance': '100n',
                'Tolerance': '±10%',
                'Temperature Coefficient': 'X7R',
                'Package / Case': '0402',
                'Mounting Type': 'Surface Mount, MLCC',
                'Voltage - Rated': '16',
                'Operating Temperature': '-55°C ~ 125°C',
            },
        )
        recorded = {each['name']: each['source'] for each in self.receipt_of(data)['category_parameters']}
        self.assertEqual(
            recorded,
            {
                'Capacitance': 'supplier',
                'Mounting Type': 'digikey_fallback',
                'Operating Temperature': 'user',
                'Package / Case': 'supplier',
                'Temperature Coefficient': 'supplier',
                'Tolerance': 'supplier',
                'Voltage - Rated': 'supplier',
            },
        )
        self.assertEqual(data['category_parameters'], self.receipt_of(data)['category_parameters'])
        stock_item = StockItem.objects.get(pk=data['stock_item']['stock_item_id'])
        notes = ' '.join(each.notes or '' for each in self.stock_tracking_entries(stock_item))
        self.assertIn('from DigiKey: Mounting Type Surface Mount, MLCC', notes)
        self.assertNotIn('Voltage - Rated 16', notes)
        self.assertFalse(SupplierPart.objects.filter(supplier=self.digikey).exists())

    def test_the_user_overrides_a_digikey_value(self):
        data = self.receive_mlcc(
            recorded_response(DIGIKEY_LISTING_OF_THE_MLCC),
            category_parameter_values=[{'parameter_template_id': self.mounting.pk, 'value': 'Through Hole'}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        recorded = {each['name']: (each['source'], each['value']) for each in self.receipt_of(data)['category_parameters']}
        self.assertEqual(recorded['Mounting Type'], ('user', 'Through Hole'))
        self.assertEqual(self.parameters_of(data['created']['part']['part_id'])['Mounting Type'], 'Through Hole')

    def test_the_user_clears_a_digikey_value(self):
        data = self.receive_mlcc(
            recorded_response(DIGIKEY_LISTING_OF_THE_MLCC),
            category_parameter_values=[{'parameter_template_id': self.mounting.pk, 'value': ''}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        recorded = {each['name']: (each['source'], each['value']) for each in self.receipt_of(data)['category_parameters']}
        self.assertEqual(recorded['Mounting Type'], ('left_empty', None))
        self.assertEqual(recorded['Operating Temperature'], ('left_empty', None))
        self.assertNotIn('Mounting Type', self.parameters_of(data['created']['part']['part_id']))

    def test_leave_the_rest_empty_follows_the_keep_empty_setting(self):
        data = self.receive_mlcc(recorded_response(DIGIKEY_LISTING_OF_THE_MLCC), leave_missing_parameters_empty=True)
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertNotIn('Operating Temperature', self.parameters_of(data['created']['part']['part_id']))
        self.assertIn(
            {'parameter_template_id': self.operating_temperature.pk, 'name': 'Operating Temperature'},
            data['parameters_left_out_empty'],
        )

        self.plugin.set_setting('KEEP_EMPTY_CATEGORY_PARAMETERS', True)
        SupplierPart.objects.all().delete()
        StockItem.objects.all().delete()
        for part in Part.objects.all():
            part.active = False
            part.save()
            part.delete()
        kept = self.receive_mlcc(leave_missing_parameters_empty=True)
        self.assertEqual(kept['outcome'], 'received', kept['message'])
        self.assertEqual(self.parameters_of(kept['created']['part']['part_id'])['Operating Temperature'], '')

    def test_an_invalid_typed_value_is_refused_with_its_row_and_nothing_is_written(self):
        ripple_current = ParameterTemplate.objects.create(name='Ripple Current', units='A')
        PartCategoryParameterTemplate.objects.create(category=self.mlcc, template=ripple_current, default_value='')
        before = self.counts()
        data = self.receive_mlcc(
            recorded_response(DIGIKEY_LISTING_OF_THE_MLCC),
            category_parameter_values=[{'parameter_template_id': ripple_current.pk, 'value': 'sixteen'}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'category_parameter_values_invalid', data['message'])
        errors = {each['name']: each['error'] for each in data['category_parameter_errors']}
        self.assertIn('not a value InvenTree reads in A', errors['Ripple Current'])
        self.assertEqual(self.counts(), before)

    def test_a_value_for_a_template_outside_the_category_is_ignored(self):
        stranger = ParameterTemplate.objects.create(name='Colour')
        data = self.receive_mlcc(
            recorded_response(DIGIKEY_LISTING_OF_THE_MLCC),
            category_parameter_values=[{'parameter_template_id': stranger.pk, 'value': 'red'}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertNotIn('Colour', self.parameters_of(data['created']['part']['part_id']))


class CategoryParameterPartCheckTest(CheckTestCase):
    """The recorded 33 Ω DigiKey resistor, checked in a category that also asks for ESR (nothing fills it) and Assembly
    (default SMD)."""

    def setUp(self):
        super().setUp()
        self.part_content_type = ContentType.objects.get_for_model(Part)
        self.part.category = self.resistors
        self.part.save()
        SupplierPart.objects.create(
            part=self.part, supplier=self.digikey, SKU=LABEL_DIGIKEY_NUMBER, manufacturer_part=self.existing
        )
        self.esr = ParameterTemplate.objects.create(name='ESR', units='ohm')
        self.assembly = ParameterTemplate.objects.create(name='Assembly')
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=self.esr, default_value='')
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=self.assembly, default_value='SMD')

    def parameters_of_part(self) -> dict:
        return {
            each.template.name: each.data
            for each in Parameter.objects.filter(model_type=self.part_content_type, model_id=self.part.pk)
        }

    def test_the_plan_offers_each_category_template_the_part_has_no_value_for(self):
        plan = self.check_plan('part_check')['check_plan']['part_check']['category_parameters']
        rows = {each['template']['name']: each for each in plan['rows']}
        self.assertEqual((rows['Assembly']['source'], rows['Assembly']['value']), ('category_default', 'SMD'))
        self.assertEqual(rows['ESR']['source'], 'missing')
        self.assertEqual(plan['digikey_fallback']['status'], 'not_needed')

    def test_apply_is_refused_while_a_template_is_missing(self):
        data = self.part_check(check_id=CHECK_ID, parameter_selections=[{'parameter_template_id': self.assembly.pk}])
        self.assertEqual(data['outcome'], 'category_parameters_missing', data['message'])
        self.assertEqual(self.parameters_of_part(), {})

    def test_only_what_is_ticked_or_typed_is_written_and_recorded(self):
        data = self.part_check(
            check_id=CHECK_ID,
            parameter_selections=[],
            category_parameter_values=[{'parameter_template_id': self.esr.pk, 'value': '0.1'}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(self.parameters_of_part(), {'ESR': '0.1'})
        self.part.refresh_from_db()
        recorded = part_checks_recorded_on(self.part)[CHECK_ID]['category_parameters']
        self.assertEqual(
            {each['name']: each['source'] for each in recorded}, {'ESR': 'user', 'Assembly': 'left_empty'}
        )

    def test_a_ticked_category_default_is_written(self):
        data = self.part_check(
            check_id=CHECK_ID,
            parameter_selections=[{'parameter_template_id': self.assembly.pk}],
            leave_missing_parameters_empty=True,
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(self.parameters_of_part(), {'Assembly': 'SMD'})


class CategoryParameterJsonTest(SimpleTestCase):
    def test_the_synthetic_listing_is_marked_synthetic(self):
        fixture = recorded_fixture(DIGIKEY_LISTING_OF_THE_MLCC)
        self.assertIn('synthetic', json.dumps(fixture['_fixture_provenance']).lower())


LCSC_BAG_OF_C307339 = '{pbn:PICK0000000031,on:SO00000000031,pc:C307339,pm:CL05B473KB5VPNC,qty:1000,mc:,cc:1,pdi:10000031}'
DIGIKEY_LISTING_OF_C307339 = 'keyword_search_CL05B473KB5VPNC.synthetic'


class OneTemplatePerQuantityTest(MlccTestCase):
    """The reported card: C307339 (CL05B473KB5VPNC) from LCSC into the MLCC category while templates named like LCSC's
    "Package" and "Voltage Rating" also exist. LCSC's package and voltage fill the category's Package / Case and Voltage
    - Rated; the DigiKey fallback (the synthetic listing, which also has both) fills only Mounting Type and Operating
    Temperature; no part gets a quantity twice."""

    def setUp(self):
        super().setUp()
        self.package_by_lcsc_name = ParameterTemplate.objects.create(name='Package')
        self.voltage_by_lcsc_name = ParameterTemplate.objects.create(name='Voltage Rating', units='V')

    def card_of_c307339(self, **body) -> dict:
        self.lcsc_answers(recorded_lcsc_response('C307339'))
        self.digikey_answers(recorded_response(DIGIKEY_LISTING_OF_C307339))
        return self.identify_lcsc(LCSC_BAG_OF_C307339, part_category_id=self.mlcc.pk, **body)

    def receive_c307339(self, **body) -> dict:
        self.lcsc_answers(recorded_lcsc_response('C307339'))
        return self.receive_lcsc(LCSC_BAG_OF_C307339, part_category_id=self.mlcc.pk, **body)

    def assert_one_value_per_quantity(self, data: dict) -> None:
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual(
            self.parameters_of(data['created']['part']['part_id']),
            {
                'Capacitance': '47n',
                'Tolerance': '±10%',
                'Temperature Coefficient': 'X7R',
                'Voltage - Rated': '50',
                'Package / Case': '0402',
                'Mounting Type': 'Surface Mount, MLCC',
                'Operating Temperature': '-55°C ~ 125°C',
            },
        )

    def test_lcsc_fills_the_category_templates_and_digikey_only_the_rest(self):
        data = self.card_of_c307339()
        planned = {each['digikey_name']: each for each in data['receive_plan']['parameters']}
        self.assertEqual(
            {name: (each['resolution'], each['template']['name']) for name, each in planned.items() if each['template']},
            {
                'Capacitance': ('name_match', 'Capacitance'),
                'Temperature Coefficient': ('name_match', 'Temperature Coefficient'),
                'Tolerance': ('name_match', 'Tolerance'),
                'Voltage Rating': ('starter_alias', 'Voltage - Rated'),
                'Package': ('starter_alias', 'Package / Case'),
            },
        )
        self.assertFalse(data['receive_plan']['parameters_provisional'])
        self.assertEqual(
            self.sources(data),
            {
                'Capacitance': ('supplier', '47n'),
                'Tolerance': ('supplier', '±10%'),
                'Temperature Coefficient': ('supplier', 'X7R'),
                'Voltage - Rated': ('supplier', '50'),
                'Package / Case': ('supplier', '0402'),
                'Mounting Type': ('digikey_fallback', 'Surface Mount, MLCC'),
                'Operating Temperature': ('digikey_fallback', '-55°C ~ 125°C'),
            },
        )
        self.assertIn('DigiKey filled 2 of 2', data['receive_plan']['category_parameters']['digikey_fallback']['message'])

        self.assert_one_value_per_quantity(self.receive_c307339())
        self.assertFalse(Parameter.objects.filter(template__in=[self.package_by_lcsc_name, self.voltage_by_lcsc_name]).exists())

    def test_templates_of_one_quantity_in_the_category_get_one_value(self):
        for template in (self.package_by_lcsc_name, self.voltage_by_lcsc_name):
            PartCategoryParameterTemplate.objects.create(category=self.mlcc, template=template, default_value='')
        data = self.card_of_c307339()
        rows = self.rows(data)
        self.assertEqual((rows['Package']['source'], rows['Package']['same_quantity_as']), ('same_quantity', 'Package / Case'))
        self.assertEqual(
            (rows['Voltage Rating']['source'], rows['Voltage Rating']['same_quantity_as']),
            ('same_quantity', 'Voltage - Rated'),
        )
        self.assertEqual(data['receive_plan']['category_parameters']['missing_count'], 0)

        self.assert_one_value_per_quantity(self.receive_c307339())

    def test_before_a_category_is_picked_the_matches_are_provisional(self):
        self.lcsc_answers(recorded_lcsc_response('C307339'))
        data = self.identify_lcsc(LCSC_BAG_OF_C307339, part_category_id=None)
        self.assertTrue(data['receive_plan']['parameters_provisional'])
        planned = {each['digikey_name']: each for each in data['receive_plan']['parameters']}
        self.assertEqual(planned['Package']['template']['name'], 'Package / Case')
        self.assertIsNone(planned['Package']['in_category'])
