"""Runs only inside InvenTree's test runner: DigiKey parameters as part parameters of a part the receive creates.

DigiKey answers are the recorded RMCF0805FT33R0 product, with its Parameters changed in memory where a test needs
another value; nothing reaches DigiKey.
"""

import json
from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse

from common.models import Parameter, ParameterTemplate
from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part, PartCategoryParameterTemplate
from plugin.models import PluginConfig
from stock.models import StockItem

from InvenTree.conversion import convert_physical_value

from bingoblin.receiving.part_parameters import (
    certain_quantity_of,
    magnitude_of_existing_text,
    stored_value_for_template,
)
from bingoblin.receiving.remembered_parameter_mappings import (
    REMEMBERED_PARAMETER_MAPPINGS_METADATA_KEY,
    RememberedParameterMappings,
)
from bingoblin.tests.digikey_api_test_support import json_response
from bingoblin.tests.test_identify_integration import PRODUCT_33R0, STACKPOLE_EXACT_NAME
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG
from bingoblin.tests.test_receive_integration import ReceiveTestCase, product_33r0_with_category_chain

RESISTANCE_PARAMETER_ID = 2085
TOLERANCE_PARAMETER_ID = 3
POWER_PARAMETER_ID = 2
PACKAGE_CASE_PARAMETER_ID = 16
RATINGS_PARAMETER_ID = 707


def value_into(value_text: str, units: str = '', checkbox: bool = False, choices=()):
    decision = stored_value_for_template(
        value_text, template_units=units, template_is_checkbox=checkbox, template_choices=list(choices)
    )
    return decision.value if decision.value is not None else ('skipped', decision.skip_reason)


class StoredValueTest(TestCase):
    def assertSkipped(self, outcome, reason_part):
        self.assertIsInstance(outcome, tuple, outcome)
        self.assertIn(reason_part, outcome[1])

    def test_a_unit_template_stores_the_number_with_at_most_an_si_prefix(self):
        self.assertEqual(value_into('51 Ohms', 'ohm'), '51')
        self.assertEqual(value_into('4.7 kOhms', 'ohm'), '4.7k')
        self.assertEqual(value_into('1 MOhms', 'ohm'), '1M')
        self.assertEqual(value_into('10 mOhm', 'ohm'), '10m')
        self.assertEqual(value_into('100mOhm', 'ohm'), '100m')
        self.assertEqual(value_into('10 Ω', 'ohm'), '10')
        self.assertEqual(value_into('1500 pF', 'F'), '1500p')
        self.assertEqual(value_into('100nF', 'F'), '100n')
        self.assertEqual(value_into('0.1 µF', 'F'), '0.1u')
        self.assertEqual(value_into('0.1 μF', 'F'), '0.1u')
        self.assertEqual(value_into('0.1 uF', 'F'), '0.1u')
        self.assertEqual(value_into('10 mH', 'H'), '10m')
        self.assertEqual(value_into('2 Amps', 'A'), '2')
        self.assertEqual(value_into('500 mA', 'A'), '500m')
        self.assertEqual(value_into('100V', 'V'), '100')
        self.assertEqual(value_into('100 V', 'V'), '100')
        self.assertEqual(value_into('32.768 kHz', 'Hz'), '32.768k')
        self.assertEqual(value_into('2.4 GHz', 'Hz'), '2.4G')

    def test_prefixes_that_are_also_units_are_read_as_prefixes_next_to_the_template_units(self):
        self.assertEqual(value_into('10 mOhm', 'Ω'), '10m')
        self.assertEqual(value_into('4.7 kOhms', 'Ω'), '4.7k')
        self.assertEqual(value_into('1 MOhms', 'Ω'), '1M')
        self.assertEqual(value_into('3.3 mH', 'H'), '3.3m')

    def test_a_template_with_prefixed_units_takes_the_bare_number_of_the_same_prefix_only(self):
        self.assertEqual(value_into('1500 pF', 'pF'), '1500')
        self.assertEqual(value_into('22 μF', 'uF'), '22')
        self.assertEqual(value_into('500 mA', 'mA'), '500')
        self.assertSkipped(value_into('1.5 nF', 'pF'), 'without changing DigiKey\'s number')
        self.assertSkipped(value_into('2 Amps', 'mA'), 'without changing DigiKey\'s number')

    def test_every_stored_text_reads_back_in_inventree_as_exactly_the_digikey_value(self):
        for digikey_value, template_units in (
            ('1500 pF', 'F'),
            ('100V', 'V'),
            ('51 Ohms', 'ohm'),
            ('4.7 kOhms', 'ohm'),
            ('10 mOhm', 'ohm'),
            ('1 MOhms', 'ohm'),
            ('0.1 µF', 'F'),
            ('2 Amps', 'A'),
            ('500 mA', 'A'),
            ('0.125W, 1/8W', 'W'),
            ('1500 pF', 'pF'),
        ):
            stored = value_into(digikey_value, template_units)
            digikey_quantity = certain_quantity_of(digikey_value.split(',')[0]).quantity_text
            self.assertEqual(
                convert_physical_value(stored, template_units),
                convert_physical_value(digikey_quantity, template_units),
                (digikey_value, template_units, stored),
            )

    def test_equivalent_forms_must_all_agree(self):
        self.assertEqual(value_into('0.125W, 1/8W', 'W'), '0.125')
        self.assertSkipped(value_into('0.125W, 1/4W', 'W'), 'are not the same value')
        self.assertSkipped(value_into('0.125W, 1/8 Horsepower', 'W'), 'with a unit BinGoblin reads for certain')

    def test_a_fraction_that_a_short_decimal_cannot_hold_is_skipped(self):
        self.assertEqual(value_into('1/8W', 'W'), '0.125')
        self.assertSkipped(value_into('1/3W', 'W'), 'without changing DigiKey\'s number')

    def test_uncertain_values_are_skipped_into_a_unit_template(self):
        self.assertSkipped(value_into('1 V @ 1 A', 'V'), 'test condition (@)')
        self.assertSkipped(value_into('±1%', '%'), 'tolerance (±)')
        self.assertSkipped(value_into('-55°C ~ 155°C', 'degC'), 'is a range')
        self.assertSkipped(value_into('10 - 20 V', 'V'), 'is a range')
        self.assertSkipped(value_into('Variable', 'V'), 'is variable')
        self.assertSkipped(value_into('51', 'ohm'), 'reads for certain')
        self.assertSkipped(value_into('51 Ohms', 'V'), 'not in units that convert to V')
        self.assertSkipped(value_into('2 amps', 'A'), 'reads for certain')
        self.assertSkipped(value_into('51 Ohms', 'nosuchunit'), 'not units InvenTree knows')

    def test_a_value_without_units_is_kept_as_text_even_with_conditions(self):
        self.assertEqual(value_into('  1 V @ 1 A ', ''), '1 V @ 1 A')
        self.assertEqual(value_into('±1%', ''), '±1%')
        self.assertSkipped(value_into('x' * 501, ''), 'longer than the 500 characters')

    def test_not_applicable_values_are_skipped_everywhere(self):
        for placeholder in ('-', '', '  ', 'Not Applicable', 'N/A'):
            self.assertSkipped(value_into(placeholder, ''), 'DigiKey has no value')
            self.assertSkipped(value_into(placeholder, 'ohm'), 'DigiKey has no value')

    def test_checkbox_and_choices_need_an_exactly_allowed_value(self):
        self.assertEqual(value_into('Yes', checkbox=True), 'True')
        self.assertEqual(value_into('No', checkbox=True), 'False')
        self.assertSkipped(value_into('yes, mostly', checkbox=True), 'not Yes or No')
        self.assertEqual(value_into('Thick Film', choices=('Thick Film', 'Thin Film')), 'Thick Film')
        self.assertSkipped(value_into('thick film', choices=('Thick Film', 'Thin Film')), 'allowed values')


class MagnitudeOfExistingTextTest(TestCase):
    """A part check compares a stored text by the number it means: as InvenTree reads it, else as a DigiKey value."""

    def test_text_inventree_reads(self):
        self.assertAlmostEqual(magnitude_of_existing_text('33', 'ohm'), 33.0)
        self.assertAlmostEqual(magnitude_of_existing_text('1500p', 'F'), 1.5e-9)

    def test_digikey_spellings_inventree_cannot_read(self):
        self.assertAlmostEqual(magnitude_of_existing_text('33 Ohms', 'ohm'), 33.0)
        self.assertAlmostEqual(magnitude_of_existing_text('4.7 kOhms', 'ohm'), 4700.0)

    def test_no_number_for_certain_is_none(self):
        self.assertIsNone(magnitude_of_existing_text('thick film', 'ohm'))
        self.assertIsNone(magnitude_of_existing_text('33 Ohms', 'F'))
        self.assertIsNone(magnitude_of_existing_text('', 'ohm'))


def product_33r0_with_parameter_values(**value_text_by_parameter_id):
    """The recorded product (with its category chain) with some ValueTexts replaced, keyed like p2085="51 Ohms"."""
    body = json.loads(product_33r0_with_category_chain().body.decode('utf-8'))
    for parameter in body['Product']['Parameters']:
        replaced = value_text_by_parameter_id.get(f'p{parameter["ParameterId"]}')
        if replaced is not None:
            parameter['ValueText'] = replaced
    return json_response(200, body)


class PartParameterTestCase(ReceiveTestCase):
    roles = ReceiveTestCase.roles + ['part.change']

    def setUp(self):
        super().setUp()
        self.stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        self.part_content_type = ContentType.objects.get_for_model(Part)
        self.resistance = ParameterTemplate.objects.create(name='resistance', units='ohm')
        self.tolerance = ParameterTemplate.objects.create(name='Tolerance', model_type=self.part_content_type)
        self.package = ParameterTemplate.objects.create(name='Package')
        self.power = ParameterTemplate.objects.create(name='Power', units='W')

    def parameters_of(self, part_id: int) -> dict:
        return {
            each.template.name: each.data
            for each in Parameter.objects.filter(model_type=self.part_content_type, model_id=part_id)
        }

    def planned(self, plan: dict) -> dict:
        return {each['digikey_parameter_id']: each for each in plan['parameters']}

    def stored_mappings(self) -> dict:
        return PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata(REMEMBERED_PARAMETER_MAPPINGS_METADATA_KEY) or {}

    def forget_everything_received(self):
        StockItem.objects.all().delete()
        SupplierPart.objects.all().delete()
        ManufacturerPart.objects.all().delete()
        for part in Part.objects.all():
            part.active = False
            part.save()
            part.delete()

    def received(self, **body) -> dict:
        body.setdefault('part_category_id', self.resistors.pk)
        data = self.receive(**body)
        self.assertEqual(data['outcome'], 'received', data['message'])
        return data


class PartParameterPlanTest(PartParameterTestCase):
    def test_exact_and_case_insensitive_names_fill_and_the_rest_are_unmatched(self):
        self.digikey_answers(product_33r0_with_category_chain())
        planned = self.planned(self.identify()['receive_plan'])
        resistance = planned[RESISTANCE_PARAMETER_ID]
        self.assertEqual(resistance['resolution'], 'name_match')
        self.assertEqual(resistance['template']['parameter_template_id'], self.resistance.pk)
        self.assertEqual(resistance['template']['units'], 'ohm')
        self.assertEqual((resistance['value'], resistance['will_fill']), ('33', True))
        self.assertEqual(planned[TOLERANCE_PARAMETER_ID]['value'], '±1%')
        power = planned[POWER_PARAMETER_ID]
        self.assertEqual((power['resolution'], power['template'], power['will_fill']), ('unmatched', None, False))
        self.assertIn('map it to one', power['skip_reason'])
        self.assertEqual(planned[POWER_PARAMETER_ID]['digikey_value'], '0.125W, 1/8W')

    def test_add_stock_plans_and_writes_no_parameters(self):
        existing = self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0')
        SupplierPart.objects.create(
            part=existing.part, supplier=self.digikey, SKU='RMCF0805FT33R0CT-ND', manufacturer_part=existing
        )
        self.digikey_answers(product_33r0_with_category_chain(), product_33r0_with_category_chain())
        plan = self.identify()['receive_plan']
        self.assertEqual((plan['kind'], plan['parameters']), ('add_stock', []))
        data = self.receive()
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual((data['parameters_filled'], data['parameters_skipped']), ([], []))
        self.assertEqual(self.parameters_of(existing.part.pk), {})

    def test_templates_that_are_disabled_or_for_another_model_are_never_offered(self):
        self.resistance.enabled = False
        self.resistance.save()
        self.tolerance.model_type = ContentType.objects.get_for_model(Company)
        self.tolerance.save()
        self.digikey_answers(product_33r0_with_category_chain())
        planned = self.planned(self.identify()['receive_plan'])
        self.assertEqual(planned[RESISTANCE_PARAMETER_ID]['resolution'], 'unmatched')
        self.assertEqual(planned[TOLERANCE_PARAMETER_ID]['resolution'], 'unmatched')

    def test_bad_picks_are_ignored_and_reported(self):
        company_template = ParameterTemplate.objects.create(
            name='Company thing', model_type=ContentType.objects.get_for_model(Company)
        )
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.identify(
            parameter_template_choices=[
                {'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': company_template.pk},
                {'digikey_parameter_id': RESISTANCE_PARAMETER_ID, 'parameter_template_id': self.package.pk},
                {'digikey_parameter_id': 999999, 'parameter_template_id': self.package.pk},
            ]
        )
        rejected = {each['sent_value']: each for each in data['rejected_choices']}
        self.assertEqual(set(rejected), {str(POWER_PARAMETER_ID), str(RESISTANCE_PARAMETER_ID), '999999'})
        self.assertTrue(all(each['choice'] == 'parameter_template_choices' for each in rejected.values()))
        planned = self.planned(data['receive_plan'])
        self.assertEqual(planned[POWER_PARAMETER_ID]['resolution'], 'unmatched')
        self.assertEqual(planned[RESISTANCE_PARAMETER_ID]['template']['name'], 'resistance')

    def test_a_template_is_filled_once_and_the_later_parameter_says_which_won(self):
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.identify(
            parameter_template_choices=[
                {'digikey_parameter_id': PACKAGE_CASE_PARAMETER_ID, 'parameter_template_id': self.tolerance.pk}
            ]
        )
        package_case = self.planned(data['receive_plan'])[PACKAGE_CASE_PARAMETER_ID]
        self.assertFalse(package_case['will_fill'])
        self.assertIn('already filled from DigiKey\'s "Tolerance"', package_case['skip_reason'])



class PartParameterPermissionTest(PartParameterTestCase):
    """InvenTree 1.7.4 saves a role with add as change too, so only a user changed outside the roles (or a later
    InvenTree) can add parts without part.change; the check is exercised by refusing exactly that role."""

    def test_without_part_change_every_parameter_is_skipped_and_the_bag_is_still_received(self):
        from users.permissions import check_user_role

        def without_part_change(user, role, permission, *arguments, **keywords):
            return (role, permission) != ('part', 'change') and check_user_role(user, role, permission, *arguments, **keywords)

        self.digikey_answers(product_33r0_with_category_chain(), product_33r0_with_category_chain())
        with mock.patch('bingoblin.api.identify_views.check_user_role', side_effect=without_part_change):
            resistance = self.planned(self.identify()['receive_plan'])[RESISTANCE_PARAMETER_ID]
            self.assertIn('part.change', resistance['skip_reason'])
            data = self.received()
        self.assertEqual(data['parameters_filled'], [])
        self.assertEqual(self.parameters_of(data['created']['part']['part_id']), {})


class PartParameterReceiveTest(PartParameterTestCase):
    def test_matched_values_are_stored_with_their_numbers_and_the_response_says_what_was_skipped(self):
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        part_id = data['created']['part']['part_id']
        self.assertEqual(self.parameters_of(part_id), {'resistance': '33', 'Tolerance': '±1%'})
        resistance = Parameter.objects.get(model_id=part_id, template=self.resistance)
        self.assertAlmostEqual(resistance.data_numeric, 33.0)
        self.assertEqual(resistance.updated_by, self.user)
        filled = {each['digikey_parameter_id']: each for each in data['parameters_filled']}
        self.assertEqual(
            filled[RESISTANCE_PARAMETER_ID],
            {
                'digikey_parameter_id': RESISTANCE_PARAMETER_ID,
                'digikey_name': 'Resistance',
                'template': {'parameter_template_id': self.resistance.pk, 'name': 'resistance'},
                'value': '33',
            },
        )
        skipped = {each['digikey_parameter_id']: each for each in data['parameters_skipped']}
        self.assertIn('map it to one', skipped[POWER_PARAMETER_ID]['reason'])
        self.assertEqual(len(filled) + len(skipped), 14)

    def test_51_ohms_into_an_ohm_template(self):
        self.digikey_answers(product_33r0_with_parameter_values(p2085='51 Ohms'))
        data = self.received()
        self.assertEqual(self.parameters_of(data['created']['part']['part_id'])['resistance'], '51')

    def test_a_prefixed_value_is_stored_with_its_prefix_and_inventree_reads_its_number(self):
        self.digikey_answers(product_33r0_with_parameter_values(p2085='4.7 kOhms'))
        data = self.received()
        resistance = Parameter.objects.get(model_id=data['created']['part']['part_id'], template=self.resistance)
        self.assertEqual((resistance.data, resistance.data_numeric), ('4.7k', 4700.0))

    def test_a_pick_is_remembered_only_when_the_receive_commits_and_is_used_next_time(self):
        power_pick = [{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': self.power.pk}]
        skip_ratings = [{'digikey_parameter_id': RATINGS_PARAMETER_ID, 'parameter_template_id': None}]
        self.digikey_answers(*(product_33r0_with_category_chain() for _ in range(3)), product_33r0_with_category_chain())
        planned = self.planned(self.identify(parameter_template_choices=power_pick + skip_ratings)['receive_plan'])
        self.assertEqual((planned[POWER_PARAMETER_ID]['resolution'], planned[POWER_PARAMETER_ID]['value']), ('chosen', '0.125'))
        self.assertEqual(planned[RATINGS_PARAMETER_ID]['resolution'], 'chosen_skip')
        self.assertEqual(self.stored_mappings(), {})

        refused = self.receive(part_category_id=self.resistors.pk, quantity=0, parameter_template_choices=power_pick)
        self.assertEqual(refused['outcome'], 'quantity_invalid')
        self.assertEqual(self.stored_mappings(), {})

        data = self.received(parameter_template_choices=power_pick + skip_ratings)
        self.assertEqual(self.parameters_of(data['created']['part']['part_id'])['Power'], '0.125')
        stored = self.stored_mappings()
        self.assertEqual(stored[str(POWER_PARAMETER_ID)]['parameter_template_id'], self.power.pk)
        self.assertEqual(stored[str(POWER_PARAMETER_ID)]['digikey_parameter_name'], 'Power (Watts)')
        self.assertEqual(stored[str(POWER_PARAMETER_ID)]['chosen_by_username'], self.user.get_username())
        self.assertIsNone(stored[str(RATINGS_PARAMETER_ID)]['parameter_template_id'])

        self.forget_everything_received()
        planned = self.planned(self.identify()['receive_plan'])
        self.assertEqual(planned[POWER_PARAMETER_ID]['resolution'], 'remembered')
        self.assertEqual(planned[POWER_PARAMETER_ID]['remembered_choice']['chosen_by_username'], self.user.get_username())
        self.assertEqual(planned[RATINGS_PARAMETER_ID]['resolution'], 'remembered_skip')

    def test_a_mapping_is_dropped_when_its_template_is_deleted_or_disabled(self):
        mappings = RememberedParameterMappings(PLUGIN_SLUG)
        mappings.remember(POWER_PARAMETER_ID, 'Power (Watts)', self.power, self.user)
        mappings.remember(PACKAGE_CASE_PARAMETER_ID, 'Package / Case', self.package, self.user)
        self.power.delete()
        self.package.enabled = False
        self.package.save()
        listed = {each['digikey_parameter_id']: each for each in mappings.listing()}
        self.assertFalse(listed[POWER_PARAMETER_ID]['template_is_usable'])
        self.assertFalse(listed[PACKAGE_CASE_PARAMETER_ID]['template_is_usable'])
        self.digikey_answers(product_33r0_with_category_chain())
        planned = self.planned(self.identify()['receive_plan'])
        self.assertEqual(planned[POWER_PARAMETER_ID]['resolution'], 'unmatched')
        self.assertEqual(planned[PACKAGE_CASE_PARAMETER_ID]['resolution'], 'unmatched')
        self.assertEqual(mappings.listing(), [])

    def test_a_disagreeing_power_and_a_placeholder_are_skipped_with_reasons(self):
        power_pick = [{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': self.power.pk}]
        ratings_pick = [{'digikey_parameter_id': RATINGS_PARAMETER_ID, 'parameter_template_id': self.package.pk}]
        self.digikey_answers(product_33r0_with_parameter_values(p2='0.125W, 1/4W'))
        data = self.received(parameter_template_choices=power_pick + ratings_pick)
        skipped = {each['digikey_parameter_id']: each for each in data['parameters_skipped']}
        self.assertIn('not the same value', skipped[POWER_PARAMETER_ID]['reason'])
        self.assertIn('DigiKey has no value', skipped[RATINGS_PARAMETER_ID]['reason'])
        self.assertNotIn('Power', self.parameters_of(data['created']['part']['part_id']))

    def test_a_test_condition_is_skipped_into_a_unit_template_but_kept_as_text_without_units(self):
        forward_voltage_with_units = ParameterTemplate.objects.create(name='Forward Voltage', units='V')
        forward_voltage_as_text = ParameterTemplate.objects.create(name='Forward Voltage Text')
        self.digikey_answers(product_33r0_with_parameter_values(p174='1 V @ 1 A'), product_33r0_with_parameter_values(p174='1 V @ 1 A'))
        composition = 174
        with_units = self.planned(
            self.identify(
                parameter_template_choices=[
                    {'digikey_parameter_id': composition, 'parameter_template_id': forward_voltage_with_units.pk}
                ]
            )['receive_plan']
        )[composition]
        self.assertIn('test condition (@)', with_units['skip_reason'])
        as_text = self.planned(
            self.identify(
                parameter_template_choices=[
                    {'digikey_parameter_id': composition, 'parameter_template_id': forward_voltage_as_text.pk}
                ]
            )['receive_plan']
        )[composition]
        self.assertEqual(as_text['value'], '1 V @ 1 A')

    def test_choices_and_checkbox_templates(self):
        ParameterTemplate.objects.create(name='Composition', choices='Thick Film, Thin Film')
        ParameterTemplate.objects.create(name='Features', choices='Commercial, Military')
        ParameterTemplate.objects.create(name='Number of Terminations', checkbox=True)
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        parameters = self.parameters_of(data['created']['part']['part_id'])
        self.assertEqual(parameters['Composition'], 'Thick Film')
        self.assertNotIn('Features', parameters)
        self.assertNotIn('Number of Terminations', parameters)
        skipped = {each['digikey_name']: each['reason'] for each in data['parameters_skipped']}
        self.assertIn('allowed values', skipped['Features'])
        self.assertIn('not Yes or No', skipped['Number of Terminations'])

    def test_a_checkbox_with_yes_is_stored_true(self):
        ParameterTemplate.objects.create(name='Features', checkbox=True)
        self.digikey_answers(product_33r0_with_parameter_values(p5='Yes'))
        data = self.received()
        self.assertEqual(self.parameters_of(data['created']['part']['part_id'])['Features'], 'True')

    def test_a_category_parameter_is_copied_and_updated_never_duplicated(self):
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=self.resistance, default_value='0')
        assembly = ParameterTemplate.objects.create(name='Assembly')
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=assembly, default_value='SMD')
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        part_id = data['created']['part']['part_id']
        self.assertEqual(Parameter.objects.filter(model_id=part_id, model_type=self.part_content_type, template=self.resistance).count(), 1)
        self.assertEqual(self.parameters_of(part_id), {'resistance': '33', 'Tolerance': '±1%', 'Assembly': 'SMD'})

    def attach_category_templates_digikey_has_no_value_for(self):
        """ESR and Ripple Current with empty defaults, as if the category held electrolytics too; Assembly's default
        is SMD and resistance's empty default is filled from DigiKey."""
        esr = ParameterTemplate.objects.create(name='ESR', units='ohm')
        ripple_current = ParameterTemplate.objects.create(name='Ripple Current', units='A')
        assembly = ParameterTemplate.objects.create(name='Assembly')
        for template, default_value in ((esr, ''), (ripple_current, ''), (assembly, 'SMD'), (self.resistance, '')):
            PartCategoryParameterTemplate.objects.create(
                category=self.resistors, template=template, default_value=default_value
            )
        return esr, ripple_current

    def test_empty_category_parameters_are_left_out_by_default(self):
        esr, ripple_current = self.attach_category_templates_digikey_has_no_value_for()
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received(receive_id='card-empty', leave_missing_parameters_empty=True)
        part_id = data['created']['part']['part_id']
        self.assertEqual(self.parameters_of(part_id), {'resistance': '33', 'Tolerance': '±1%', 'Assembly': 'SMD'})
        self.assertEqual(
            data['parameters_left_out_empty'],
            [
                {'parameter_template_id': esr.pk, 'name': 'ESR'},
                {'parameter_template_id': ripple_current.pk, 'name': 'Ripple Current'},
            ],
        )
        replayed = self.received(receive_id='card-empty', leave_missing_parameters_empty=True)
        self.assertEqual(replayed['parameters_left_out_empty'], data['parameters_left_out_empty'])

    def test_the_setting_keeps_empty_category_parameters(self):
        self.attach_category_templates_digikey_has_no_value_for()
        self.plugin.set_setting('KEEP_EMPTY_CATEGORY_PARAMETERS', True)
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received(leave_missing_parameters_empty=True)
        self.assertEqual(
            self.parameters_of(data['created']['part']['part_id']),
            {'resistance': '33', 'Tolerance': '±1%', 'Assembly': 'SMD', 'ESR': '', 'Ripple Current': ''},
        )
        self.assertEqual(data['parameters_left_out_empty'], [])

    def test_a_category_default_is_never_left_out(self):
        PartCategoryParameterTemplate.objects.create(category=self.resistors, template=self.power, default_value='0.25')
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        self.assertEqual(self.parameters_of(data['created']['part']['part_id'])['Power'], '0.25')
        self.assertEqual(data['parameters_left_out_empty'], [])

    def test_one_refused_value_skips_only_that_parameter_with_a_notice(self):
        self.tolerance.unique = ParameterTemplate.UniqueOptions.GLOBAL
        self.tolerance.save()
        other_part = Part.objects.create(name='Other resistor', description='x', component=True)
        Parameter.objects.create(model_type=self.part_content_type, model_id=other_part.pk, template=self.tolerance, data='±1%')
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        part_id = data['created']['part']['part_id']
        self.assertEqual(self.parameters_of(part_id), {'resistance': '33'})
        skipped = {each['digikey_parameter_id']: each for each in data['parameters_skipped']}
        self.assertIn('InvenTree refused "±1%"', skipped[TOLERANCE_PARAMETER_ID]['reason'])
        self.assertTrue(any('Parameter "Tolerance" was not filled' in each for each in data['notices']))

    def test_an_unexpected_error_rolls_the_whole_receive_back(self):
        self.digikey_answers(product_33r0_with_category_chain())
        before = self.counts()
        with mock.patch.object(Parameter, 'save', side_effect=RuntimeError('disk on fire')):
            data = self.receive(part_category_id=self.resistors.pk)
        self.assertEqual(data['outcome'], 'receive_failed')
        self.assertEqual(self.counts(), before)
        self.assertEqual(Parameter.objects.count(), 0)

    def test_a_replayed_receive_answers_with_the_parameters_it_filled(self):
        self.digikey_answers(product_33r0_with_category_chain())
        first = self.received(receive_id='card-1')
        replayed = self.received(receive_id='card-1')
        self.assertEqual(replayed['parameters_filled'], first['parameters_filled'])
        self.assertEqual(replayed['parameters_skipped'], first['parameters_skipped'])


class ParameterRoutesTest(PartParameterTestCase):
    def test_parameter_templates_route_lists_only_enabled_templates_for_parts_sorted_by_name(self):
        ParameterTemplate.objects.create(name='Disabled', enabled=False)
        ParameterTemplate.objects.create(name='For companies', model_type=ContentType.objects.get_for_model(Company))
        url = reverse(f'plugin:{PLUGIN_SLUG}:parameter-templates')
        self.assertEqual(url, f'/plugin/{PLUGIN_SLUG}/parameter-templates/')
        templates = self.get(url, expected_code=200).data['parameter_templates']
        self.assertEqual([each['name'] for each in templates], ['Package', 'Power', 'Tolerance', 'resistance'])
        tolerance = next(each for each in templates if each['name'] == 'Tolerance')
        self.assertEqual(
            tolerance,
            {
                'parameter_template_id': self.tolerance.pk,
                'name': 'Tolerance',
                'units': '',
                'description': '',
                'checkbox': False,
                'choices': [],
                'model_type': 'part',
            },
        )

    def test_anonymous_requests_are_refused(self):
        self.client.logout()
        self.get(reverse(f'plugin:{PLUGIN_SLUG}:parameter-templates'), expected_code=401)
        self.get(reverse(f'plugin:{PLUGIN_SLUG}:remembered-parameter-mappings'), expected_code=401)

    def test_remembered_mapping_routes_list_and_delete(self):
        RememberedParameterMappings(PLUGIN_SLUG).remember(POWER_PARAMETER_ID, 'Power (Watts)', self.power, self.user)
        RememberedParameterMappings(PLUGIN_SLUG).remember(RATINGS_PARAMETER_ID, 'Ratings', None, self.user)
        list_url = reverse(f'plugin:{PLUGIN_SLUG}:remembered-parameter-mappings')
        self.assertEqual(list_url, f'/plugin/{PLUGIN_SLUG}/remembered-parameter-mappings/')
        power, ratings = self.get(list_url, expected_code=200).data['remembered_parameter_mappings']
        self.assertEqual((power['digikey_parameter_id'], power['skip'], power['template']['name']), (POWER_PARAMETER_ID, False, 'Power'))
        self.assertTrue(power['template_is_usable'])
        self.assertEqual((ratings['skip'], ratings['template'], ratings['template_is_usable']), (True, None, True))
        self.assertEqual(ratings['digikey_parameter_name'], 'Ratings')

        detail_url = reverse(
            f'plugin:{PLUGIN_SLUG}:remembered-parameter-mapping', kwargs={'digikey_parameter_id': POWER_PARAMETER_ID}
        )
        self.assertEqual(detail_url, f'/plugin/{PLUGIN_SLUG}/remembered-parameter-mappings/{POWER_PARAMETER_ID}/')
        self.delete(detail_url, expected_code=204)
        self.delete(detail_url, expected_code=404)
        (remaining,) = self.get(list_url).data['remembered_parameter_mappings']
        self.assertEqual(remaining['digikey_parameter_id'], RATINGS_PARAMETER_ID)
