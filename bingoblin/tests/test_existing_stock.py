"""Runs only inside InvenTree's test runner: the existing_stock of the identify response's receive plan."""

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from stock.models import StockItem, StockLocation
from stock.status_codes import StockStatus

from bingoblin.receiving.existing_stock import MAXIMUM_LISTED_LOCATIONS, existing_stock_of_part
from bingoblin.tests.digikey_api_test_support import recorded_response
from bingoblin.tests.test_identify_integration import PRODUCT_33R0, STACKPOLE_EXACT_NAME, IdentifyTestCase
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG


class ExistingStockTestCase(IdentifyTestCase):
    roles = ['part.view', 'part.add', 'stock.view', 'purchase_order.view']

    def setUp(self):
        super().setUp()
        self.rack = StockLocation.objects.create(name='Electronics Rack')
        self.resistor_bin = StockLocation.objects.create(name='Resistor Bin', parent=self.rack)
        self.drawer = StockLocation.objects.create(name='Drawer 3')
        self.part = self.manufacturer_part(self.manufacturer(STACKPOLE_EXACT_NAME), 'RMCF0805FT33R0').part

    def stock(self, location, quantity, **fields):
        return StockItem.objects.create(part=self.part, location=location, quantity=quantity, **fields)

    def planned_existing_stock(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        return self.identify()['receive_plan']['existing_stock']


class ExistingStockLocationsTest(ExistingStockTestCase):
    def test_stock_in_two_locations_is_grouped_and_sorted_by_quantity(self):
        self.stock(self.drawer, 40)
        self.stock(self.resistor_bin, 100)
        self.stock(self.resistor_bin, 20)
        existing_stock = self.planned_existing_stock()
        self.assertEqual(existing_stock['more_location_count'], 0)
        self.assertEqual(
            [(each['pathstring'], each['quantity'], each['stock_item_count']) for each in existing_stock['locations']],
            [('Electronics Rack/Resistor Bin', 120, 2), ('Drawer 3', 40, 1)],
        )
        self.assertEqual(existing_stock['locations'][0]['location_id'], self.resistor_bin.pk)
        self.assertTrue(existing_stock['locations'][0]['web_url'].endswith(f'/stock/location/{self.resistor_bin.pk}'))

    def test_an_existing_part_without_stock_has_an_empty_list(self):
        self.assertEqual(self.planned_existing_stock(), {'locations': [], 'more_location_count': 0})

    def test_a_new_part_has_no_existing_stock(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.part.active = False
        self.part.save()
        self.part.delete()
        plan = self.identify()['receive_plan']
        self.assertEqual(plan['kind'], 'new_part')
        self.assertIsNone(plan['existing_stock'])

    def test_stock_without_a_location_is_listed_without_location_or_url(self):
        self.stock(None, 7)
        self.assertEqual(
            self.planned_existing_stock()['locations'],
            [{'location_id': None, 'pathstring': None, 'web_url': None, 'quantity': 7, 'stock_item_count': 1}],
        )

    def test_depleted_and_unavailable_stock_is_left_out(self):
        self.stock(self.drawer, 0)
        self.stock(self.rack, 5, status=StockStatus.LOST.value)
        self.stock(self.resistor_bin, 3)
        self.assertEqual([each['pathstring'] for each in self.planned_existing_stock()['locations']], ['Electronics Rack/Resistor Bin'])

    def test_other_parts_stock_is_left_out(self):
        StockItem.objects.create(part=self.manufacturer_part(self.manufacturer('Other'), 'OTHER').part, location=self.drawer, quantity=9)
        self.assertEqual(self.planned_existing_stock()['locations'], [])

    def test_fractional_quantities_stay_fractional(self):
        self.stock(self.drawer, 2.5)
        self.assertEqual(self.planned_existing_stock()['locations'][0]['quantity'], 2.5)

    def test_only_the_largest_locations_are_listed_and_the_rest_counted(self):
        for number in range(MAXIMUM_LISTED_LOCATIONS + 3):
            self.stock(StockLocation.objects.create(name=f'Bin {number:02d}'), number + 1)
        existing_stock = self.planned_existing_stock()
        self.assertEqual(len(existing_stock['locations']), MAXIMUM_LISTED_LOCATIONS)
        self.assertEqual(existing_stock['more_location_count'], 3)
        self.assertEqual(existing_stock['locations'][0]['quantity'], MAXIMUM_LISTED_LOCATIONS + 3)

    def test_the_query_count_does_not_grow_with_the_number_of_locations(self):
        self.stock(self.drawer, 1)
        with CaptureQueriesContext(connection) as one_location:
            existing_stock_of_part(self.part.pk)
        for number in range(8):
            self.stock(StockLocation.objects.create(name=f'Bin {number}'), 5)
        with CaptureQueriesContext(connection) as nine_locations:
            existing_stock_of_part(self.part.pk)
        self.assertEqual(len(one_location), 1)
        self.assertEqual(len(nine_locations), 1)


class ExistingStockPermissionTest(ExistingStockTestCase):
    def test_a_user_who_may_not_view_stock_gets_none(self):
        self.stock(self.drawer, 10)
        self.clearRoles()
        self.assignRole('part.view')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        response = self.identify()
        self.assertEqual(response['receive_plan']['kind'], 'add_stock')
        self.assertIsNone(response['receive_plan']['existing_stock'])
