"""Runs only inside InvenTree's test runner: the picker and remembered-category views, called directly.

The views are not routed here, so each request goes straight to the view through APIRequestFactory.
"""

from rest_framework.test import APIRequestFactory, force_authenticate

from part.models import PartCategory
from plugin import registry
from stock.models import StockLocation

from bingoblin.api.catalog_views import (
    PartCategoryListView,
    RememberedCategoryDetailView,
    RememberedCategoryListView,
    StockLocationListView,
)
from bingoblin.receiving.remembered_categories import RememberedCategoryChoices
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG, BinGoblinPluginTestCase


class CatalogViewsTest(BinGoblinPluginTestCase):
    def setUp(self):
        super().setUp()
        self.plugin = registry.get_plugin(PLUGIN_SLUG)
        self.requests = APIRequestFactory()

    def call(self, view_class, method='get', user='default', **url_kwargs):
        request = getattr(self.requests, method)('/unrouted/')
        if user == 'default':
            force_authenticate(request, user=self.user)
        elif user is not None:
            force_authenticate(request, user=user)
        return view_class.as_view(plugin=self.plugin)(request, **url_kwargs)

    def test_categories_are_sorted_by_pathstring_with_structural_flag_and_parent(self):
        electronics = PartCategory.objects.create(name='Electronics', structural=True)
        resistors = PartCategory.objects.create(name='Resistors', parent=electronics)
        PartCategory.objects.create(name='Aardvarks')
        response = self.call(PartCategoryListView)
        self.assertEqual(response.status_code, 200)
        rows = response.data['categories']
        self.assertEqual([each['pathstring'] for each in rows], ['Aardvarks', 'Electronics', 'Electronics/Resistors'])
        by_path = {each['pathstring']: each for each in rows}
        self.assertTrue(by_path['Electronics']['structural'])
        self.assertFalse(by_path['Electronics/Resistors']['structural'])
        self.assertEqual(by_path['Electronics/Resistors']['parent_id'], electronics.pk)
        self.assertEqual(by_path['Electronics/Resistors']['category_id'], resistors.pk)
        self.assertIsNone(by_path['Electronics']['parent_id'])
        self.assertEqual(set(rows[0]), {'category_id', 'pathstring', 'structural', 'parent_id'})

    def test_locations_are_sorted_by_pathstring_with_structural_flag_and_parent(self):
        warehouse = StockLocation.objects.create(name='Warehouse', structural=True)
        shelf = StockLocation.objects.create(name='Shelf', parent=warehouse)
        StockLocation.objects.create(name='Bench')
        response = self.call(StockLocationListView)
        rows = response.data['locations']
        self.assertEqual([each['pathstring'] for each in rows], ['Bench', 'Warehouse', 'Warehouse/Shelf'])
        by_path = {each['pathstring']: each for each in rows}
        self.assertTrue(by_path['Warehouse']['structural'])
        self.assertEqual(by_path['Warehouse/Shelf']['parent_id'], warehouse.pk)
        self.assertEqual(by_path['Warehouse/Shelf']['location_id'], shelf.pk)
        self.assertEqual(set(rows[0]), {'location_id', 'pathstring', 'structural', 'parent_id'})

    def test_picker_queries_do_not_grow_with_the_number_of_categories(self):
        for index in range(5):
            PartCategory.objects.create(name=f'Category {index}')
        with self.assertNumQueries(1):
            self.call(PartCategoryListView)

    def test_every_view_refuses_an_anonymous_caller(self):
        for view_class, kwargs in (
            (PartCategoryListView, {}),
            (StockLocationListView, {}),
            (RememberedCategoryListView, {}),
        ):
            self.assertIn(self.call(view_class, user=None, **kwargs).status_code, (401, 403))
        self.assertIn(
            self.call(RememberedCategoryDetailView, 'delete', user=None, digikey_category_id=1).status_code, (401, 403)
        )

    def test_remembered_categories_are_listed_then_deleted(self):
        category = PartCategory.objects.create(name='Resistors')
        RememberedCategoryChoices(PLUGIN_SLUG).remember(42, 'Chip Resistor', category, self.user)
        (listed,) = self.call(RememberedCategoryListView).data['remembered_categories']
        self.assertEqual(
            set(listed),
            {
                'supplier',
                'digikey_category_id',
                'digikey_category_name',
                'category',
                'category_is_usable',
                'chosen_by_username',
                'chosen_at',
            },
        )
        self.assertEqual(listed['supplier'], 'DigiKey')
        self.assertEqual(listed['category'], {'category_id': category.pk, 'pathstring': 'Resistors', 'structural': False})
        self.assertEqual(self.call(RememberedCategoryDetailView, 'delete', digikey_category_id=42).status_code, 204)
        self.assertEqual(self.call(RememberedCategoryListView).data['remembered_categories'], [])

    def test_deleting_a_category_nobody_remembered_is_404(self):
        self.assertEqual(self.call(RememberedCategoryDetailView, 'delete', digikey_category_id=999).status_code, 404)

    def test_a_deleted_category_is_listed_as_null_and_unusable(self):
        category = PartCategory.objects.create(name='Gone')
        RememberedCategoryChoices(PLUGIN_SLUG).remember(7, 'Gone', category, self.user)
        category.delete()
        (listed,) = self.call(RememberedCategoryListView).data['remembered_categories']
        self.assertIsNone(listed['category'])
        self.assertFalse(listed['category_is_usable'])
