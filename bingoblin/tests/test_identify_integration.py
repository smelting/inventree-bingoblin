"""Runs only inside InvenTree's test runner: /identify/ and remembered manufacturers against real InvenTree rows.

DigiKey answers come from recorded responses through the live plugin's client provider; nothing reaches DigiKey.
Product photos come from a fake session on the plugin's photo downloader, and media files go to a temporary directory.
"""

import shutil
import tempfile

from django.test import override_settings
from django.urls import reverse

from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part
from plugin import registry
from plugin.models import PluginConfig

from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import (
    FAKE_BEARER_TOKEN,
    FAKE_CLIENT_ID,
    FAKE_CLIENT_SECRET,
    ScriptedTransport,
    json_response,
    recorded_body,
    recorded_response,
    token_response,
)
from bingoblin.tests.product_photo_test_support import FakePhotoSession, photo_response
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG, BinGoblinPluginTestCase

PRODUCT_33R0 = 'product_details_RMCF0805FT33R0CT-ND'
STACKPOLE_DIGIKEY_ID = 738
STACKPOLE_EXACT_NAME = 'Stackpole Electronics Inc'


class IdentifyTestCase(BinGoblinPluginTestCase):
    roles = ['part.view', 'part.add', 'purchase_order.view']

    def setUp(self):
        super().setUp()
        self.plugin = registry.get_plugin(PLUGIN_SLUG)
        self.plugin.set_setting('DIGIKEY_CLIENT_ID', FAKE_CLIENT_ID)
        self.plugin.set_setting('DIGIKEY_CLIENT_SECRET', FAKE_CLIENT_SECRET)
        self.provider = self.plugin.digikey_client_provider()
        self.original_transport_factory = self.provider.transport_factory
        self.provider.forget_client()
        self.transport = ScriptedTransport()
        self.provider.transport_factory = lambda: self.transport
        self.digikey = Company.objects.create(name='DigiKey', is_supplier=True, is_manufacturer=False)
        self.media_root = tempfile.mkdtemp(prefix='bingoblin-test-media-')
        self.media_root_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_root_override.enable()
        self.photo_downloader = self.plugin.product_photo_downloader()
        self.original_photo_session_factory = self.photo_downloader.session_factory
        self.answer_photo_requests_with(default_answer=photo_response())

    def tearDown(self):
        self.provider.transport_factory = self.original_transport_factory
        self.provider.forget_client()
        self.photo_downloader.session_factory = self.original_photo_session_factory
        self.media_root_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)
        super().tearDown()

    def answer_photo_requests_with(self, *answers, default_answer=None) -> FakePhotoSession:
        self.photo_session = FakePhotoSession(*answers, default_answer=default_answer)
        self.photo_downloader.session_factory = self.photo_session.factory()
        return self.photo_session

    def digikey_answers(self, *responses):
        self.transport.remaining_responses.extend((token_response(), *responses))

    def identify(self, expected_code=200, **body):
        if 'supplier_sku' not in body and 'manufacturer_part_number' not in body:
            body.setdefault('barcode', payloads.SITE_DIGIKEY_RMCF_33R0)
        return self.post(reverse(f'plugin:{PLUGIN_SLUG}:identify'), body, format='json', expected_code=expected_code).data

    def manufacturer(self, name):
        return Company.objects.create(name=name, is_manufacturer=True, is_supplier=False)

    def manufacturer_part(self, company, mpn, part_name=None):
        part = Part.objects.create(name=part_name or mpn, description='resistor', purchaseable=True, component=True)
        return ManufacturerPart.objects.create(part=part, manufacturer=company, MPN=mpn)


class IdentifyMatchingTest(IdentifyTestCase):
    def test_url(self):
        self.assertEqual(reverse(f'plugin:{PLUGIN_SLUG}:identify'), f'/plugin/{PLUGIN_SLUG}/identify/')

    def test_exact_manufacturer_and_existing_part_means_add_stock(self):
        existing = self.manufacturer_part(self.manufacturer(STACKPOLE_EXACT_NAME), 'RMCF0805FT33R0')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify()
        self.assertEqual(data['outcome'], 'add_stock_to_existing_part')
        self.assertEqual(data['manufacturer']['resolution'], 'exact_name_match')
        self.assertEqual(data['inventree']['chosen_part']['manufacturer_part_id'], existing.pk)
        self.assertEqual(data['inventree']['chosen_part']['part']['part_id'], existing.part.pk)
        self.assertEqual(data['inventree']['digikey_supplier']['company_id'], self.digikey.pk)

    def test_no_manufacturer_part_means_new_part(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.assertEqual(self.identify()['outcome'], 'new_part')

    def test_similar_names_are_only_offered(self):
        similar = self.manufacturer('Stackpole Electronics')
        self.manufacturer('Vishay Dale')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify()
        self.assertEqual(data['outcome'], 'choose_manufacturer')
        self.assertIsNone(data['manufacturer']['company'])
        options = data['manufacturer']['options']
        self.assertEqual(options[0]['company']['company_id'], similar.pk)
        self.assertTrue(options[0]['is_similar'])
        self.assertFalse(options[0]['is_exact_name_match'])
        self.assertTrue(data['manufacturer']['new_manufacturer_allowed'])

    def test_two_companies_with_the_exact_name_make_the_user_pick(self):
        first = self.manufacturer(STACKPOLE_EXACT_NAME)
        second = self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        data = self.identify()
        self.assertEqual(data['outcome'], 'choose_manufacturer')
        self.assertEqual({each['company']['company_id'] for each in data['manufacturer']['options']}, {first.pk, second.pk})
        self.assertFalse(data['manufacturer']['new_manufacturer_allowed'])
        picked = self.identify(manufacturer_choice={'company_id': second.pk})
        self.assertEqual(picked['outcome'], 'new_part')
        self.assertEqual(picked['manufacturer']['company']['company_id'], second.pk)

    def test_two_manufacturer_parts_make_the_user_pick(self):
        stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        first = self.manufacturer_part(stackpole, 'RMCF0805FT33R0', 'R 33 ohm A')
        second = self.manufacturer_part(stackpole, 'RMCF0805FT33R0', 'R 33 ohm B')
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        data = self.identify()
        self.assertEqual(data['outcome'], 'choose_existing_part')
        self.assertEqual(
            {each['manufacturer_part_id'] for each in data['inventree']['matched_parts']}, {first.pk, second.pk}
        )
        picked = self.identify(manufacturer_part_choice=second.pk)
        self.assertEqual(picked['outcome'], 'add_stock_to_existing_part')
        self.assertEqual(picked['inventree']['chosen_part']['manufacturer_part_id'], second.pk)

    def test_case_differing_mpn_in_inventree_is_not_a_match(self):
        self.manufacturer_part(self.manufacturer(STACKPOLE_EXACT_NAME), 'rmcf0805ft33r0')
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        self.assertEqual(self.identify()['outcome'], 'new_part')

    def test_digikey_sku_linked_to_another_mpn_blocks_and_shows_both(self):
        stackpole = self.manufacturer(STACKPOLE_EXACT_NAME)
        wrong = self.manufacturer_part(stackpole, 'RMCF0805FT33R1')
        SupplierPart.objects.create(
            part=wrong.part, supplier=self.digikey, SKU='RMCF0805FT33R0CT-ND', manufacturer_part=wrong
        )
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify()
        self.assertEqual(data['outcome'], 'inventree_conflict')
        (conflict,) = data['inventree_conflicts']
        self.assertEqual(conflict['kind'], 'supplier_part_manufacturer_part_number_differs')
        self.assertIn('RMCF0805FT33R1', str(conflict))
        self.assertIn('RMCF0805FT33R0', str(conflict))

    def test_two_digikey_like_suppliers_block_until_the_setting_names_one(self):
        Company.objects.create(name='Digi-Key Electronics', is_supplier=True)
        self.manufacturer(STACKPOLE_EXACT_NAME)
        self.digikey_answers(recorded_response(PRODUCT_33R0), recorded_response(PRODUCT_33R0))
        self.assertEqual(self.identify()['outcome'], 'digikey_supplier_company_unclear')
        self.plugin.set_setting('DIGIKEY_SUPPLIER_COMPANY', self.digikey.pk)
        data = self.identify()
        self.assertEqual(data['outcome'], 'new_part')
        self.assertEqual(data['inventree']['digikey_supplier']['company_id'], self.digikey.pk)


class IdentifyDigiKeyTest(IdentifyTestCase):
    def test_garbled_scan_is_refused_without_a_lookup(self):
        data = self.identify(barcode=payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL)
        self.assertEqual(data['outcome'], 'refused_garbled_scan')
        self.assertEqual(self.transport.sent_requests, [])

    def test_unset_credentials_say_where_to_set_them(self):
        self.plugin.set_setting('DIGIKEY_CLIENT_SECRET', '')
        data = self.identify()
        self.assertEqual(data['outcome'], 'credentials_not_set')
        self.assertEqual(
            data['message'], 'DigiKey API credentials are not set — add them in Admin Center > Plugins > BinGoblin'
        )

    def test_typed_sku_unknown_to_digikey_asks_for_the_mpn(self):
        self.digikey_answers(recorded_response('product_details_RMCF0805FT51R0CT-ND'))
        data = self.identify(supplier='DigiKey', supplier_sku='RMCF0805FT51R0CT-ND')
        self.assertEqual(data['outcome'], 'digikey_not_found')
        self.assertTrue(data['digikey']['manual_mpn_entry_offered'])

    def test_typed_mpn_after_not_found(self):
        self.manufacturer(STACKPOLE_EXACT_NAME)
        renamed = recorded_body('product_details_738-RMCF0805FT51R0CT-ND')['Product']
        self.digikey_answers(
            recorded_response('product_details_RMCF0805FT51R0CT-ND'),
            json_response(200, {'Products': [renamed], 'ExactMatches': [], 'ProductsCount': 1}),
        )
        data = self.identify(
            supplier='DigiKey',
            supplier_sku='RMCF0805FT51R0CT-ND',
            typed_manufacturer_part_number='RMCF0805FT51R0',
        )
        self.assertEqual(data['outcome'], 'new_part')
        self.assertEqual(data['digikey']['label_sku_unknown_to_digikey'], 'RMCF0805FT51R0CT-ND')
        self.assertEqual(data['digikey']['searched_manufacturer_part_number_source'], 'typed_by_user')

    def test_typed_mpn_with_impossible_characters_is_a_bad_request(self):
        self.identify(expected_code=400, typed_manufacturer_part_number='RMCF\x1d0805')

    def test_candidates_and_a_validated_pick(self):
        products = recorded_body('keyword_search_BAT54.limit6.trimmed')['ExactMatches'][:3]
        search = json_response(200, {'Products': products, 'ExactMatches': [], 'ProductsCount': 3})
        not_found = recorded_response('product_details_NOSUCHPART-XYZ123-ND')
        self.digikey_answers(not_found, search, not_found, search, not_found, search)
        body = {'supplier': 'DigiKey', 'supplier_sku': 'NOSUCHPART-XYZ123-ND'}
        data = self.identify(**body, typed_manufacturer_part_number='BAT54')
        self.assertEqual(data['outcome'], 'choose_digikey_candidate')
        self.assertEqual(len(data['digikey']['candidates']), 3)
        key = data['digikey']['candidates'][2]['candidate_key']

        refused = self.identify(**body, typed_manufacturer_part_number='BAT54', digikey_candidate_key='forged')
        self.assertEqual(refused['outcome'], 'choose_digikey_candidate')
        self.assertEqual(refused['rejected_choices'][0]['choice'], 'digikey_candidate_key')

        picked = self.identify(**body, typed_manufacturer_part_number='BAT54', digikey_candidate_key=key)
        self.assertTrue(picked['digikey']['verified'])
        self.assertEqual(picked['outcome'], 'choose_manufacturer')

    def test_too_many_matches(self):
        self.digikey_answers(
            recorded_response('product_details_NOSUCHPART-XYZ123-ND'),
            recorded_response('keyword_search_BAT54.limit6.trimmed'),
        )
        data = self.identify(supplier='DigiKey', supplier_sku='NOSUCHPART-XYZ123-ND', typed_manufacturer_part_number='BAT54')
        self.assertEqual(data['outcome'], 'too_many_matches')
        self.assertEqual(data['digikey']['exact_match_count'], 6)

    def test_digikey_failures_are_outcomes_without_secrets(self):
        cases = (
            ([json_response(401, {'ErrorMessage': 'Invalid client'})], 'digikey_authentication_failed', False),
            ([json_response(500, {'ErrorMessage': 'x'})], 'digikey_server_error', True),
            ([json_response(429, {'ErrorMessage': 'x'}, {'Retry-After': '7'})], 'digikey_rate_limited', True),
            ([json_response(200, {'Product': []})], 'digikey_malformed_response', True),
        )
        for responses, expected_outcome, needs_token in cases:
            with self.subTest(expected_outcome):
                self.provider.forget_client()
                self.transport.remaining_responses[:] = [*([token_response()] if needs_token else []), *responses]
                response = self.post(
                    reverse(f'plugin:{PLUGIN_SLUG}:identify'),
                    {'barcode': payloads.SITE_DIGIKEY_RMCF_33R0},
                    format='json',
                    expected_code=200,
                )
                self.assertEqual(response.data['outcome'], expected_outcome)
                for secret in (FAKE_CLIENT_ID, FAKE_CLIENT_SECRET, FAKE_BEARER_TOKEN):
                    self.assertNotIn(secret, response.content.decode())

    def test_anonymous_requests_are_refused(self):
        self.client.logout()
        self.post(reverse(f'plugin:{PLUGIN_SLUG}:identify'), {'barcode': 'x'}, expected_code=401)

    def test_credentials_are_masked_in_the_settings_api(self):
        response = self.get(reverse('api-plugin-settings', kwargs={'plugin': PLUGIN_SLUG}), expected_code=200)
        values = {each['key']: each['value'] for each in response.data}
        self.assertEqual(values['DIGIKEY_CLIENT_SECRET'], '***')
        self.assertEqual(values['DIGIKEY_CLIENT_ID'], '***')
        self.assertNotIn(FAKE_CLIENT_SECRET, response.content.decode())

    def test_scan_endpoint_is_unchanged(self):
        response = self.post(
            reverse(f'plugin:{PLUGIN_SLUG}:scan'), {'barcode': payloads.SITE_DIGIKEY_RMCF_33R0}, expected_code=200
        )
        self.assertEqual(response.data['label']['supplier_sku'], 'RMCF0805FT33R0CT-ND')
        self.assertEqual(self.transport.sent_requests, [])


class RememberedManufacturerTest(IdentifyTestCase):
    def list_url(self):
        return reverse(f'plugin:{PLUGIN_SLUG}:remembered-manufacturers')

    def detail_url(self, digikey_manufacturer_id):
        return reverse(f'plugin:{PLUGIN_SLUG}:remembered-manufacturer', kwargs={'digikey_manufacturer_id': digikey_manufacturer_id})

    def test_a_pick_is_remembered_applied_listed_and_deleted(self):
        stackpole = self.manufacturer('Stackpole')
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(4)))
        self.assertEqual(self.identify()['outcome'], 'choose_manufacturer')
        self.assertEqual(self.identify(manufacturer_choice={'company_id': stackpole.pk})['outcome'], 'new_part')

        stored = PluginConfig.objects.get(key=PLUGIN_SLUG).get_metadata('remembered_manufacturer_choices')
        self.assertEqual(set(stored), {str(STACKPOLE_DIGIKEY_ID)})

        applied = self.identify()
        self.assertEqual(applied['outcome'], 'new_part')
        self.assertEqual(applied['manufacturer']['resolution'], 'matched_by_remembered_choice')
        remembered = applied['manufacturer']['remembered_choice']
        self.assertEqual(remembered['digikey_manufacturer_name'], STACKPOLE_EXACT_NAME)
        self.assertEqual(remembered['digikey_manufacturer_id'], STACKPOLE_DIGIKEY_ID)
        self.assertEqual(remembered['chosen_by_username'], self.user.get_username())

        (listed,) = self.get(self.list_url(), expected_code=200).data['remembered_manufacturer_choices']
        self.assertEqual(listed['company']['company_id'], stackpole.pk)
        self.assertTrue(listed['company_is_usable_manufacturer'])

        self.delete(self.detail_url(STACKPOLE_DIGIKEY_ID), expected_code=204)
        self.delete(self.detail_url(STACKPOLE_DIGIKEY_ID), expected_code=404)
        self.assertEqual(self.get(self.list_url()).data['remembered_manufacturer_choices'], [])
        self.assertEqual(self.identify()['outcome'], 'choose_manufacturer')

    def test_a_mapping_whose_company_is_no_longer_a_manufacturer_is_dropped(self):
        stackpole = self.manufacturer('Stackpole')
        self.digikey_answers(*(recorded_response(PRODUCT_33R0) for _ in range(2)))
        self.identify(manufacturer_choice={'company_id': stackpole.pk})
        Company.objects.filter(pk=stackpole.pk).update(is_manufacturer=False)
        (listed,) = self.get(self.list_url()).data['remembered_manufacturer_choices']
        self.assertFalse(listed['company_is_usable_manufacturer'])

        data = self.identify()
        self.assertEqual(data['outcome'], 'choose_manufacturer')
        self.assertTrue(data['notices'])
        self.assertEqual(self.get(self.list_url()).data['remembered_manufacturer_choices'], [])

    def test_new_manufacturer_pick_is_not_remembered(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.identify(manufacturer_choice={'new_manufacturer': True})
        self.assertEqual(data['outcome'], 'new_part')
        self.assertEqual(data['manufacturer']['resolution'], 'new_manufacturer')
        self.assertEqual(self.get(self.list_url()).data['remembered_manufacturer_choices'], [])

    def test_anonymous_listing_is_refused(self):
        self.client.logout()
        self.get(self.list_url(), expected_code=401)
