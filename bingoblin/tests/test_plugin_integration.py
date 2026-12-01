"""Runs only inside InvenTree's test runner (scripts/run_tests.sh); checks registration, the route and the scan API."""

from django.urls import reverse

from common.models import InvenTreeSetting
from InvenTree.unit_test import InvenTreeAPITestCase
from plugin import PluginMixinEnum, registry

from bingoblin.tests import barcode_payloads as payloads

PLUGIN_SLUG = 'bingoblin'


class BinGoblinPluginTestCase(InvenTreeAPITestCase):
    """Reloads the registry against the test database, so the plugin and its URL namespace exist.

    The app-ready load ran before the test database existed and registered nothing.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        InvenTreeSetting.set_setting('ENABLE_PLUGINS_URL', True, change_user=None)
        InvenTreeSetting.set_setting('ENABLE_PLUGINS_INTERFACE', True, change_user=None)
        registry.reload_plugins(full_reload=True, force_reload=True, collect=True)
        registry.set_plugin_state(PLUGIN_SLUG, True)


class BinGoblinPluginRegistrationTest(BinGoblinPluginTestCase):

    def test_plugin_is_discovered_through_its_entry_point_and_active(self):
        plugin = registry.get_plugin(PLUGIN_SLUG)
        self.assertIsNotNone(plugin)
        self.assertTrue(plugin.is_active())
        self.assertIn(plugin, registry.with_mixin(PluginMixinEnum.USER_INTERFACE))
        self.assertIn(plugin, registry.with_mixin(PluginMixinEnum.URLS))

    def test_receive_page_route_points_at_the_built_bundle(self):
        response = self.get(reverse('api-plugin-ui-feature-list', kwargs={'feature': 'route'}))
        routes = {route['key']: route for route in response.data if route['plugin_name'] == PLUGIN_SLUG}
        receive_route = routes['bingoblin-receive']
        self.assertEqual(receive_route['options'], {'path': 'receive'})
        self.assertRegex(
            receive_route['source'],
            r'^/static/plugins/bingoblin/ReceivePage(-[\w-]+)?\.js:renderReceivePage$',
        )

    def test_navigation_item_links_to_the_receive_page(self):
        response = self.get(reverse('api-plugin-ui-feature-list', kwargs={'feature': 'navigation'}))
        items = [item for item in response.data if item['plugin_name'] == PLUGIN_SLUG]
        self.assertEqual(items[0]['options'], {'url': 'plugin/bingoblin/receive'})


class ScanEndpointTest(BinGoblinPluginTestCase):
    def scan_url(self):
        return reverse(f'plugin:{PLUGIN_SLUG}:scan')

    def test_url_is_served_under_plugin_slug(self):
        self.assertEqual(self.scan_url(), f'/plugin/{PLUGIN_SLUG}/scan/')

    def test_site_captured_digikey_scan_decodes(self):
        response = self.post(
            self.scan_url(), {'barcode': payloads.SITE_DIGIKEY_ROHM_ESR10}, expected_code=200
        )
        label = response.data['label']
        self.assertEqual(label['supplier'], 'DigiKey')
        self.assertEqual(label['supplier_sku'], '846-ESR10EZPF1R20CT-ND')
        self.assertEqual(label['manufacturer_part_number'], 'ESR10EZPF1R20')
        self.assertEqual(label['quantity'], 100)

    def test_control_characters_survive_the_json_round_trip(self):
        response = self.post(
            self.scan_url(),
            {'barcode': payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED + '\r\n'},
            expected_code=200,
        )
        self.assertEqual(response.data['label']['barcode_format'], 'iso15434')
        self.assertEqual(response.data['label']['lot_code'], '12508H')

    def test_unrecognized_scan_returns_actionable_error_echoing_the_scan(self):
        response = self.post(
            self.scan_url(), {'barcode': payloads.SITE_MOUSER_PART_NUMBER_ONLY}, expected_code=400
        )
        self.assertIn('This barcode is not a supplier label; type the part number', response.data['error'])
        self.assertEqual(response.data['raw_barcode'], payloads.SITE_MOUSER_PART_NUMBER_ONLY)
        self.assertTrue(response.data['not_a_supplier_label'])
        self.assertIsNone(response.data['suggested_manual_supplier'])

    def test_lcsc_reel_code_suggests_typing_an_lcsc_part_number(self):
        response = self.post(self.scan_url(), {'barcode': payloads.LCSC_REEL_X_CODE + '\r\n'}, expected_code=400)
        self.assertIn('not a supplier label', response.data['error'])
        self.assertEqual(response.data['suggested_manual_supplier'], 'LCSC')

    def test_a_garbled_qr_is_not_called_a_one_dimensional_code(self):
        response = self.post(self.scan_url(), {'barcode': 'pc:C17168,qty:10'}, expected_code=400)
        self.assertNotIn('not_a_supplier_label', response.data)

    def test_manual_entry(self):
        response = self.post(
            self.scan_url(), {'supplier': 'Mouser', 'supplier_sku': '595-TCAN332DR'}, expected_code=200
        )
        self.assertEqual(response.data['label']['barcode_format'], 'manual_entry')
        self.assertEqual(response.data['label']['supplier_sku'], '595-TCAN332DR')

    def test_barcode_and_manual_entry_together_are_rejected(self):
        self.post(
            self.scan_url(),
            {'barcode': payloads.SITE_DIGIKEY_ROHM_ESR10, 'supplier': 'DigiKey', 'supplier_sku': 'x'},
            expected_code=400,
        )

    def test_anonymous_requests_are_refused(self):
        self.client.logout()
        response = self.client.post(self.scan_url(), {'barcode': payloads.SITE_DIGIKEY_ROHM_ESR10})
        self.assertIn(response.status_code, (401, 403))
