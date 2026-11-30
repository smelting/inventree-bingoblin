"""Runs only inside InvenTree's test runner: remembered part-category choices stored in the plugin's metadata."""

from part.models import PartCategory
from plugin.models import PluginConfig

from bingoblin.receiving.django_catalog import RememberedManufacturerChoices
from bingoblin.receiving.inventree_catalog import RememberedManufacturerChoice
from bingoblin.receiving.remembered_categories import (
    REMEMBERED_CATEGORIES_METADATA_KEY,
    RememberedCategoryChoices,
)
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG, BinGoblinPluginTestCase


class RememberedCategoryChoicesTest(BinGoblinPluginTestCase):
    def setUp(self):
        super().setUp()
        self.choices = RememberedCategoryChoices(PLUGIN_SLUG)
        self.resistors = PartCategory.objects.create(name='Resistors')
        self.capacitors = PartCategory.objects.create(name='Capacitors')

    def test_nothing_is_remembered_at_first(self):
        self.assertIsNone(self.choices.usable_category_for(1))
        self.assertEqual(self.choices.listing(), [])
        self.assertFalse(self.choices.forget(1))

    def test_a_remembered_category_is_returned_with_name_user_and_time_stored(self):
        self.choices.remember(42, 'Chip Resistor - Surface Mount', self.resistors, self.user)
        self.assertEqual(self.choices.usable_category_for(42), self.resistors)
        (listed,) = self.choices.listing()
        self.assertEqual(listed['digikey_category_id'], 42)
        self.assertEqual(listed['digikey_category_name'], 'Chip Resistor - Surface Mount')
        self.assertEqual(listed['chosen_by_username'], self.user.get_username())
        self.assertRegex(listed['chosen_at'], r'^\d{4}-\d\d-\d\dT')
        self.assertEqual(
            listed['category'], {'category_id': self.resistors.pk, 'pathstring': 'Resistors', 'structural': False}
        )
        self.assertTrue(listed['category_is_usable'])

    def test_remembering_again_overwrites(self):
        self.choices.remember(42, 'Old name', self.resistors, self.user)
        self.choices.remember(42, 'New name', self.capacitors, self.user)
        self.assertEqual(self.choices.usable_category_for(42), self.capacitors)
        (listed,) = self.choices.listing()
        self.assertEqual(listed['digikey_category_name'], 'New name')

    def test_listing_is_sorted_by_digikey_category_id(self):
        self.choices.remember(300, 'C', self.resistors, self.user)
        self.choices.remember(5, 'A', self.resistors, self.user)
        self.choices.remember(40, 'B', self.capacitors, self.user)
        self.assertEqual([each['digikey_category_id'] for each in self.choices.listing()], [5, 40, 300])

    def test_a_deleted_category_is_dropped_on_use_and_listed_as_null_before(self):
        self.choices.remember(42, 'Resistors', self.resistors, self.user)
        self.resistors.delete()
        (listed,) = self.choices.listing()
        self.assertIsNone(listed['category'])
        self.assertFalse(listed['category_is_usable'])
        self.assertIsNone(self.choices.usable_category_for(42))
        self.assertEqual(self.choices.listing(), [])

    def test_a_category_that_became_structural_is_dropped_on_use_and_listed_unusable_before(self):
        self.choices.remember(42, 'Resistors', self.resistors, self.user)
        PartCategory.objects.filter(pk=self.resistors.pk).update(structural=True)
        (listed,) = self.choices.listing()
        self.assertTrue(listed['category']['structural'])
        self.assertFalse(listed['category_is_usable'])
        self.assertIsNone(self.choices.usable_category_for(42))
        self.assertEqual(self.choices.listing(), [])

    def test_forget_removes_one_entry_and_reports_whether_it_existed(self):
        self.choices.remember(1, 'A', self.resistors, self.user)
        self.choices.remember(2, 'B', self.capacitors, self.user)
        self.assertTrue(self.choices.forget(1))
        self.assertFalse(self.choices.forget(1))
        self.assertEqual([each['digikey_category_id'] for each in self.choices.listing()], [2])

    def test_malformed_stored_entries_are_ignored_not_fatal(self):
        plugin_config = PluginConfig.objects.get(key=PLUGIN_SLUG)
        plugin_config.metadata = {
            REMEMBERED_CATEGORIES_METADATA_KEY: {'7': 'junk', 'x': {'category_id': 1}, '8': {'category_id': True}}
        }
        plugin_config.save()
        (listed,) = self.choices.listing()
        self.assertEqual((listed['digikey_category_id'], listed['category']), (8, None))
        self.assertIsNone(self.choices.usable_category_for(7))
        self.assertIsNone(self.choices.usable_category_for(8))
        self.assertEqual(self.choices.listing(), [])

    def test_manufacturer_choices_and_other_metadata_are_untouched_both_ways(self):
        manufacturer_choices = RememberedManufacturerChoices(PLUGIN_SLUG)
        manufacturer_choices.remember(
            RememberedManufacturerChoice(
                digikey_manufacturer_id=738,
                digikey_manufacturer_name='Stackpole',
                company_id=3,
                chosen_by_username='receiving_clerk',
                chosen_at_iso8601='2026-01-01T00:00:00+00:00',
            )
        )
        plugin_config = PluginConfig.objects.get(key=PLUGIN_SLUG)
        plugin_config.metadata = {**plugin_config.metadata, 'unrelated': {'kept': True}}
        plugin_config.save()
        manufacturers_before = manufacturer_choices.all_choices()

        self.choices.remember(42, 'Resistors', self.resistors, self.user)
        self.choices.forget(42)
        self.choices.remember(43, 'Caps', self.capacitors, self.user)

        self.assertEqual(manufacturer_choices.all_choices(), manufacturers_before)
        self.assertEqual(PluginConfig.objects.get(key=PLUGIN_SLUG).metadata['unrelated'], {'kept': True})
        manufacturer_choices.forget(738)
        self.assertEqual(self.choices.usable_category_for(43), self.capacitors)
