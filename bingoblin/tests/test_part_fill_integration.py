"""Runs only inside InvenTree's test runner: the part page panel "Fill from supplier" (/part-fill/<part_id>/, its
preview/ and apply/) against real InvenTree rows.

DigiKey answers are the recorded RMCF0805FT33R0 product, and the manufacturer part number path uses the dummy search
answers of test_mpn_search_integration; nothing reaches DigiKey, Mouser or LCSC.
"""

from django.urls import reverse

from company.models import Company, SupplierPart
from part.models import Part

from bingoblin.checking.part_check import PART_CHECKS_METADATA_KEY
from bingoblin.plugin import PART_FILL_PANEL_KEY
from bingoblin.suppliers.digikey_api.rate_limit import RateLimitStatus
from bingoblin.tests.digikey_api_test_support import recorded_response
from bingoblin.tests.test_check_integration import (
    CHECK_ID,
    COMPOSITION_PARAMETER_ID,
    LABEL_DIGIKEY_NUMBER,
    TOLERANCE_PARAMETER_ID,
    PartCheckTestCase,
)
from bingoblin.tests.test_identify_integration import PRODUCT_33R0
from bingoblin.tests.test_mpn_search_integration import (
    ACME_MOUSER_SKU,
    TYPED_MPN,
    MpnSearchTestCase,
    digikey_product,
    mouser_part,
)
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG

MOUSER_SKU = '708-RMCF0805FT33R0'
LCSC_SKU = 'C0000001'
SECOND_DIGIKEY_SKU = 'RMCF0805FT33R0TR-ND'


class PartFillTestCase(PartCheckTestCase):
    def setUp(self):
        super().setUp()
        self.digikey_supplier = SupplierPart.objects.get(part=self.part, supplier=self.digikey)

    def url(self, name: str, part=None) -> str:
        return reverse(f'plugin:{PLUGIN_SLUG}:{name}', kwargs={'part_id': (part or self.part).pk})

    def sources(self, part=None, expected_code=200) -> dict:
        return self.get(self.url('part-fill-sources', part), expected_code=expected_code).data

    def preview(self, product=None, part=None, expected_code=200, **body) -> dict:
        if product is not False:
            self.digikey_answers(product or recorded_response(PRODUCT_33R0))
        return self.post(self.url('part-fill-preview', part), body, format='json', expected_code=expected_code).data

    def apply(self, product=None, part=None, **body) -> dict:
        if product is not False:
            self.digikey_answers(product or recorded_response(PRODUCT_33R0))
        return self.post(self.url('part-fill-apply', part), body, format='json', expected_code=200).data

    def supplier_company(self, name: str) -> Company:
        return Company.objects.create(name=name, is_supplier=True, is_manufacturer=False)

    def supplier_part_of(self, company: Company, sku: str, part=None) -> SupplierPart:
        return SupplierPart.objects.create(part=part or self.part, supplier=company, SKU=sku)

    def selection(self, template, expected_current_value=None):
        return {'parameter_template_id': template.pk, 'expected_current_value': expected_current_value}

    def digikey_requests(self) -> int:
        return len(self.transport.sent_requests)


class PartFillSourcesTest(PartFillTestCase):
    def test_urls(self):
        self.assertEqual(self.url('part-fill-sources'), f'/plugin/{PLUGIN_SLUG}/part-fill/{self.part.pk}/')
        self.assertEqual(self.url('part-fill-preview'), f'/plugin/{PLUGIN_SLUG}/part-fill/{self.part.pk}/preview/')
        self.assertEqual(self.url('part-fill-apply'), f'/plugin/{PLUGIN_SLUG}/part-fill/{self.part.pk}/apply/')

    def test_digikey_comes_before_mouser_lcsc_and_the_mpn(self):
        mouser = self.supplier_part_of(self.supplier_company('Mouser'), MOUSER_SKU)
        lcsc = self.supplier_part_of(self.supplier_company('LCSC'), LCSC_SKU)
        data = self.sources()
        self.assertEqual(
            [(each['kind'], each['supplier'], each['sku']) for each in data['sources']],
            [
                ('supplier_part', 'DigiKey', LABEL_DIGIKEY_NUMBER),
                ('supplier_part', 'Mouser', MOUSER_SKU),
                ('supplier_part', 'LCSC', LCSC_SKU),
                ('manufacturer_part_number', None, None),
            ],
        )
        self.assertEqual(data['default_source_key'], f'supplier_part:{self.digikey_supplier.pk}')
        self.assertIn(LABEL_DIGIKEY_NUMBER, data['default_reason'])
        self.assertEqual(data['part']['part_id'], self.part.pk)
        self.assertEqual(data['missing_permissions'], [])
        self.digikey_supplier.delete()
        self.assertEqual(self.sources()['default_source_key'], f'supplier_part:{mouser.pk}')
        mouser.delete()
        self.assertEqual(self.sources()['default_source_key'], f'supplier_part:{lcsc.pk}')
        lcsc.delete()
        data = self.sources()
        self.assertEqual(data['default_source_key'], f'manufacturer_part:{self.existing.pk}')
        self.assertIn('RMCF0805FT33R0', data['default_reason'])
        self.assertEqual(self.digikey_requests(), 0)

    def test_two_digikey_skus_leave_the_pick_to_the_user(self):
        self.supplier_part_of(self.digikey, SECOND_DIGIKEY_SKU)
        self.supplier_part_of(self.supplier_company('Mouser'), MOUSER_SKU)
        data = self.sources()
        self.assertIsNone(data['default_source_key'])
        self.assertIn('2 DigiKey supplier parts', data['default_reason'])

    def test_two_manufacturer_parts_without_supplier_parts_leave_the_pick_to_the_user(self):
        self.digikey_supplier.delete()
        from company.models import ManufacturerPart

        ManufacturerPart.objects.create(part=self.part, manufacturer=self.manufacturer('Other Maker'), MPN='OTHER-1')
        data = self.sources()
        self.assertIsNone(data['default_source_key'])
        self.assertIn('2 manufacturer parts', data['default_reason'])

    def test_an_lcsc_sku_that_is_not_an_lcsc_part_number_is_not_offered(self):
        self.supplier_part_of(self.supplier_company('LCSC'), '0805W8F330JT5E')
        data = self.sources()
        self.assertNotIn('LCSC', [each['supplier'] for each in data['sources']])
        self.assertTrue(any('0805W8F330JT5E' in each for each in data['notices']), data['notices'])

    def test_without_part_view_the_sources_are_refused(self):
        self.clearRoles()
        data = self.sources(expected_code=403)
        self.assertEqual(data['missing_permissions'], ['part.view'])

    def test_without_part_change_the_panel_says_apply_is_not_allowed(self):
        self.clearRoles()
        self.assignRole('part.view')
        self.assertEqual(self.sources()['missing_permissions'], ['part.change'])

    def test_an_unknown_part_is_404(self):
        self.get(reverse(f'plugin:{PLUGIN_SLUG}:part-fill-sources', kwargs={'part_id': 999999}), expected_code=404)


class PartFillPreviewTest(PartFillTestCase):
    def test_the_default_digikey_supplier_part_previews_the_part_check_plan(self):
        self.give_parameter(self.tolerance, '±5%')
        before = self.parameters_of_part()
        data = self.preview()
        self.assertEqual(data['outcome'], 'previewed', data['message'])
        self.assertEqual(data['source']['key'], f'supplier_part:{self.digikey_supplier.pk}')
        self.assertRegex(data['message'], r'^DigiKey part number \S+ is .+ RMCF0805FT33R0\.$')
        plan = data['identify']['check_plan']
        self.assertEqual(plan['part']['part_id'], self.part.pk)
        self.assertEqual(plan['identified_by'], 'digikey_supplier_part')
        rows = {each['digikey_parameter_id']: each for each in plan['part_check']['parameters']}
        tolerance, composition = rows[TOLERANCE_PARAMETER_ID], rows[COMPOSITION_PARAMETER_ID]
        self.assertEqual((tolerance['status'], tolerance['ticked_by_default']), ('different', False))
        self.assertEqual((composition['status'], composition['ticked_by_default']), ('fill', True))
        self.assertEqual(plan['part_check']['photo']['status'], 'add')
        self.assertEqual(self.parameters_of_part(), before)

    def test_two_digikey_skus_refuse_without_asking_digikey(self):
        self.supplier_part_of(self.digikey, SECOND_DIGIKEY_SKU)
        data = self.preview(product=False)
        self.assertEqual(data['outcome'], 'source_needed')
        self.assertEqual(self.digikey_requests(), 0)

    def test_a_picked_source_is_used_and_a_foreign_key_is_refused(self):
        second = self.supplier_part_of(self.digikey, 'BG-UNRELATED-ND', part=Part.objects.create(name='other', purchaseable=True))
        data = self.preview(product=False, source_key=f'supplier_part:{second.pk}')
        self.assertEqual(data['outcome'], 'source_invalid')
        data = self.preview(source_key=f'supplier_part:{self.digikey_supplier.pk}')
        self.assertEqual(data['outcome'], 'previewed', data['message'])

    def test_a_supplier_part_whose_product_is_another_part_is_refused(self):
        other = self.manufacturer_part(self.stackpole, 'RMCF0805FT33R0', 'R 33 ohm 0805 B')
        self.digikey_supplier.part = other.part
        self.digikey_supplier.manufacturer_part = other
        self.digikey_supplier.save()
        self.supplier_part_of(self.digikey, LABEL_DIGIKEY_NUMBER)
        data = self.preview()
        self.assertIn(data['outcome'], ('other_part', 'not_identified'), data['message'])
        self.assertIsNone(data['identify'] and data['identify']['check_plan'])

    def test_the_digikey_reserve_stops_the_preview_before_digikey_is_asked(self):
        self.provider.client_for(self.plugin.digikey_credentials()).last_rate_limit = RateLimitStatus(daily_remaining=5)
        data = self.preview(product=False)
        self.assertEqual(data['outcome'], 'quota_reserve')
        self.assertIn('5 DigiKey requests', data['message'])
        self.assertEqual(self.digikey_requests(), 0)

    def test_without_part_view_the_preview_is_refused(self):
        self.clearRoles()
        self.preview(product=False, expected_code=403)
        self.assertEqual(self.digikey_requests(), 0)


class PartFillApplyTest(PartFillTestCase):
    def test_apply_writes_through_the_part_check_and_records_the_source(self):
        self.give_parameter(self.tolerance, '±5%')
        data = self.apply(
            parameter_selections=[self.selection(self.composition)], photo_action='add', check_id=CHECK_ID
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(self.parameters_of_part(), {'Tolerance': '±5%', 'Composition': 'Thick Film'})
        self.assertTrue(data['photo_attached'])
        self.part.refresh_from_db()
        record = self.part.metadata[PART_CHECKS_METADATA_KEY][CHECK_ID]
        self.assertTrue(record['filled_on_part_page'])
        self.assertEqual(
            record['fill_source'],
            {
                'key': f'supplier_part:{self.digikey_supplier.pk}',
                'kind': 'supplier_part',
                'supplier': 'DigiKey',
                'sku': LABEL_DIGIKEY_NUMBER,
                'manufacturer_part_number': None,
            },
        )

    def test_the_browser_cannot_name_another_part_or_scan(self):
        other = self.manufacturer_part(self.stackpole, 'OTHER-PART', 'other')
        data = self.apply(
            parameter_selections=[self.selection(self.composition)],
            expected_part_id=other.part.pk,
            supplier_sku='SOMETHING-ELSE',
            barcode='junk',
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        self.assertEqual(self.parameters_of_part(), {'Composition': 'Thick Film'})

    def test_permission_denied_without_part_change_and_nothing_written(self):
        self.clearRoles()
        self.assignRole('part.view')
        data = self.apply(product=False, parameter_selections=[self.selection(self.composition)])
        self.assertEqual(data['outcome'], 'permission_denied')
        self.assertEqual(data['missing_permissions'], ['part.change'])
        self.assertEqual(self.parameters_of_part(), {})

    def test_two_digikey_skus_refuse_and_write_nothing(self):
        self.supplier_part_of(self.digikey, SECOND_DIGIKEY_SKU)
        data = self.apply(product=False, parameter_selections=[self.selection(self.composition)])
        self.assertEqual(data['outcome'], 'source_needed')
        self.assertEqual(self.parameters_of_part(), {})


class PartFillPanelTest(PartFillTestCase):
    def panels(self, part_id, target_model='part') -> list:
        from django.test import RequestFactory

        request = RequestFactory().get('/')
        request.user = self.user
        return self.plugin.get_ui_panels(request, {'target_model': target_model, 'target_id': part_id}) or []

    def test_the_panel_is_offered_on_a_purchaseable_part(self):
        (panel,) = self.panels(self.part.pk)
        self.assertEqual(panel['key'], PART_FILL_PANEL_KEY)
        self.assertIn('PartFillPanel.js:renderPartFillPanel', panel['source'])

    def test_no_panel_for_other_pages_or_without_part_view(self):
        self.assertEqual(self.panels(self.part.pk, target_model='stockitem'), [])
        self.clearRoles()
        self.assertEqual(self.panels(self.part.pk), [])


class PartFillByManufacturerPartNumberTest(MpnSearchTestCase):
    def test_a_part_with_only_a_manufacturer_part_is_filled_by_its_mpn_and_manufacturer(self):
        existing = self.manufacturer_part(self.acme, TYPED_MPN, 'BG7001 transceiver')
        self.suppliers_answer([digikey_product(TYPED_MPN, 'Acme Semiconductor', 90001)], [mouser_part(TYPED_MPN, 'Acme Semiconductor', ACME_MOUSER_SKU)])
        url = reverse(f'plugin:{PLUGIN_SLUG}:part-fill-preview', kwargs={'part_id': existing.part.pk})
        data = self.post(url, {}, format='json', expected_code=200).data
        self.assertEqual(data['outcome'], 'previewed', data['message'])
        self.assertEqual(data['source']['key'], f'manufacturer_part:{existing.pk}')
        self.assertIn(f'lists Acme Semiconductor {TYPED_MPN}', data['message'])
        plan = data['identify']['check_plan']
        self.assertEqual(plan['part']['part_id'], existing.part.pk)
        self.assertEqual(plan['identified_by'], 'manufacturer_part_number')
        self.assertEqual(data['identify']['mpn_search']['chosen_manufacturer_key'], f'company:{self.acme.pk}')

    def test_no_supplier_listing_under_the_manufacturer_refuses(self):
        existing = self.manufacturer_part(self.acme, TYPED_MPN, 'BG7001 transceiver')
        self.suppliers_answer([digikey_product(TYPED_MPN, 'Globex Devices', 90002)], [])
        url = reverse(f'plugin:{PLUGIN_SLUG}:part-fill-preview', kwargs={'part_id': existing.part.pk})
        data = self.post(url, {}, format='json', expected_code=200).data
        self.assertIn(data['outcome'], ('no_supplier_data', 'not_identified'), data['message'])
        self.assertIsNone(data['identify'] and data['identify']['check_plan'])
