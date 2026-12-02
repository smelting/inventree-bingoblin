"""Runs only inside InvenTree's test runner: the starter tree's supplier names in a receive (starter aliases fill an
existing template, and a starter leaf that lists the DigiKey category is suggested but never applied unconfirmed).

The starter tree is replaced by a small one, so these tests do not depend on the shipped data; DigiKey answers are the
recorded RMCF0805FT33R0 product (category "Chip Resistor - Surface Mount"), LCSC's the recorded C17168 with the shipped
tree; nothing reaches DigiKey or LCSC.
"""

from unittest import mock

from common.models import ParameterTemplate
from part.models import Part, PartCategory

from bingoblin.starter_categories.starter_tree import starter_tree_from_json
from bingoblin.tests.lcsc_api_test_support import recorded_lcsc_response
from bingoblin.tests.test_lcsc_integration import LcscTestCase
from bingoblin.tests.test_part_parameters import POWER_PARAMETER_ID, PartParameterTestCase
from bingoblin.tests.test_receive_integration import product_33r0_with_category_chain

SMALL_STARTER_TREE = starter_tree_from_json(
    {
        'name': 'Small',
        'categories': [
            {'path': 'Passives', 'structural': True},
            {
                'path': 'Passives/Chip Resistors',
                'templates': ['Power - Max'],
                'supplier_categories': {'digikey': ['Chip Resistor - Surface Mount'], 'lcsc': ['Chip Resistor - Surface Mount']},
            },
        ],
        'templates': [
            {'name': 'Power - Max', 'units': 'W', 'description': '', 'aliases': {'digikey': ['Power (Watts)']}},
        ],
    }
)


class StarterSupplierNamesTestCase(PartParameterTestCase):
    def setUp(self):
        super().setUp()
        for module in ('starter_supplier_names', 'parameter_template_matching'):
            patcher = mock.patch(
                f'bingoblin.receiving.{module}.electronics_starter_tree', return_value=SMALL_STARTER_TREE
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def digikey_answers(self, *responses):
        """The client keeps its bearer token, so only the first scripted lookup of a test needs a token answer."""
        if getattr(self, 'token_already_answered', False):
            self.transport.remaining_responses.extend(responses)
        else:
            super().digikey_answers(*responses)
            self.token_already_answered = True

    def planned_power(self, **identify_body) -> dict:
        self.digikey_answers(product_33r0_with_category_chain())
        return self.planned(self.identify(**identify_body)['receive_plan'])[POWER_PARAMETER_ID]


class StarterAliasTest(StarterSupplierNamesTestCase):
    def test_an_alias_fills_the_existing_starter_template_and_is_not_remembered(self):
        power_max = ParameterTemplate.objects.create(name='power - max', units='W')
        power = self.planned_power()
        self.assertEqual(power['resolution'], 'starter_alias')
        self.assertEqual(power['template']['parameter_template_id'], power_max.pk)
        self.assertEqual((power['value'], power['will_fill']), ('0.125', True))

        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        self.assertEqual(self.parameters_of(data['created']['part']['part_id'])['power - max'], '0.125')
        self.assertNotIn(str(POWER_PARAMETER_ID), self.stored_mappings())

    def test_an_alias_never_creates_a_template(self):
        templates_before = ParameterTemplate.objects.count()
        power = self.planned_power()
        self.assertEqual((power['resolution'], power['template'], power['will_fill']), ('unmatched', None, False))
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received()
        self.assertEqual(ParameterTemplate.objects.count(), templates_before)
        self.assertNotIn('Power - Max', self.parameters_of(data['created']['part']['part_id']))

    def test_a_disabled_starter_template_is_not_filled_by_its_alias(self):
        ParameterTemplate.objects.create(name='Power - Max', units='W', enabled=False)
        self.assertEqual(self.planned_power()['resolution'], 'unmatched')

    def test_an_alias_beats_a_template_named_like_it_and_a_pick_beats_an_alias(self):
        power_max = ParameterTemplate.objects.create(name='Power - Max', units='W')
        ParameterTemplate.objects.create(name='Power (Watts)', units='W')
        power = self.planned_power()
        self.assertEqual((power['resolution'], power['template']['parameter_template_id']), ('starter_alias', power_max.pk))

        pick = [{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': self.power.pk}]
        power = self.planned_power(parameter_template_choices=pick)
        self.assertEqual((power['resolution'], power['template']['parameter_template_id']), ('chosen', self.power.pk))
        skip = [{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': None}]
        self.assertEqual(self.planned_power(parameter_template_choices=skip)['resolution'], 'chosen_skip')

    def test_an_alias_beats_a_remembered_mapping(self):
        pick = [{'digikey_parameter_id': POWER_PARAMETER_ID, 'parameter_template_id': self.power.pk}]
        self.digikey_answers(product_33r0_with_category_chain())
        self.received(parameter_template_choices=pick)
        self.forget_everything_received()
        self.assertEqual(self.planned_power()['resolution'], 'remembered')

        power_max = ParameterTemplate.objects.create(name='Power - Max', units='W')
        power = self.planned_power()
        self.assertEqual((power['resolution'], power['template']['parameter_template_id']), ('starter_alias', power_max.pk))


class StarterCategorySuggestionTest(StarterSupplierNamesTestCase):
    def setUp(self):
        super().setUp()
        self.passives = PartCategory.objects.create(name='Passives', structural=True)
        self.chip_resistors = PartCategory.objects.create(name='Chip Resistors', parent=self.passives)

    def planned_category(self) -> dict:
        self.digikey_answers(product_33r0_with_category_chain())
        return self.identify()['receive_plan']['category']

    def test_the_one_starter_leaf_listing_the_digikey_category_is_suggested_but_not_applied(self):
        category = self.planned_category()
        self.assertEqual((category['resolution'], category['category']), ('unresolved', None))
        self.assertEqual(category['starter_suggestion']['category']['category_id'], self.chip_resistors.pk)
        self.assertEqual(category['starter_suggestion']['starter_leaf_path'], 'Passives/Chip Resistors')

        parts_before = Part.objects.count()
        self.digikey_answers(product_33r0_with_category_chain())
        unconfirmed = self.receive(part_category_id=None)
        self.assertEqual(unconfirmed['outcome'], 'category_needed')
        self.assertEqual(Part.objects.count(), parts_before)
        self.assertEqual(self.remembered_categories(), {})

    def test_a_confirmed_suggestion_is_received_and_remembered_like_any_pick(self):
        self.digikey_answers(product_33r0_with_category_chain())
        data = self.received(part_category_id=self.chip_resistors.pk)
        self.assertEqual(Part.objects.get(pk=data['created']['part']['part_id']).category, self.chip_resistors)
        self.forget_everything_received()
        category = self.planned_category()
        self.assertEqual((category['resolution'], category['starter_suggestion']), ('remembered', None))

    def test_the_tree_under_a_parent_category_is_found(self):
        self.chip_resistors.delete()
        electronics_passives = PartCategory.objects.create(name='Passives', parent=self.electronics, structural=True)
        nested = PartCategory.objects.create(name='Chip Resistors', parent=electronics_passives)
        self.assertEqual(self.planned_category()['starter_suggestion']['category']['category_id'], nested.pk)

    def test_several_matching_leaves_or_a_structural_one_suggest_nothing(self):
        electronics_passives = PartCategory.objects.create(name='Passives', parent=self.electronics, structural=True)
        PartCategory.objects.create(name='Chip Resistors', parent=electronics_passives)
        self.assertIsNone(self.planned_category()['starter_suggestion'])
        PartCategory.objects.filter(parent=electronics_passives).delete()
        self.chip_resistors.structural = True
        self.chip_resistors.save()
        self.assertIsNone(self.planned_category()['starter_suggestion'])

    def test_a_leaf_without_the_digikey_category_suggests_nothing(self):
        other_tree = starter_tree_from_json(
            {
                'name': 'Other',
                'categories': [
                    {'path': 'Passives', 'structural': True},
                    {'path': 'Passives/Chip Resistors', 'supplier_categories': {'lcsc': ['Chip Resistor - Surface Mount']}},
                ],
                'templates': [],
            }
        )
        with mock.patch('bingoblin.receiving.starter_supplier_names.electronics_starter_tree', return_value=other_tree):
            self.assertIsNone(self.planned_category()['starter_suggestion'])


class LcscStarterSupplierNamesTest(LcscTestCase):
    """The shipped starter tree with the recorded C17168 (LCSC "Chip Resistor - Surface Mount", parameter
    "Power(Watts)")."""

    def setUp(self):
        super().setUp()
        self.power_watts = ParameterTemplate.objects.create(name='Power (Watts)', units='W')

    def test_an_lcsc_alias_fills_the_starter_template(self):
        self.lcsc_answers(recorded_lcsc_response('C17168'))
        planned = {each['digikey_name']: each for each in self.identify_lcsc()['receive_plan']['parameters']}
        power = planned['Power(Watts)']
        self.assertEqual(power['resolution'], 'starter_alias')
        self.assertEqual((power['template']['parameter_template_id'], power['value']), (self.power_watts.pk, '62.5m'))

    def test_the_starter_leaf_listing_the_lcsc_category_is_suggested_but_not_applied(self):
        smd = PartCategory.objects.create(name='SMD', parent=self.resistors)
        self.lcsc_answers(recorded_lcsc_response('C17168'), recorded_lcsc_response('C17168'))
        category = self.identify_lcsc()['receive_plan']['category']
        self.assertEqual((category['resolution'], category['category']), ('unresolved', None))
        self.assertEqual(category['starter_suggestion']['category']['category_id'], smd.pk)
        self.assertEqual(category['starter_suggestion']['starter_leaf_path'], 'Resistors/SMD')
        self.assertEqual(self.receive_lcsc(part_category_id=None)['outcome'], 'category_needed')
        self.assertFalse(Part.objects.exists())
