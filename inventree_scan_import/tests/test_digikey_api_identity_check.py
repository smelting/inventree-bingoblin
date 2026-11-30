"""Label-versus-DigiKey identity cross-check: exact matching only, conflicts reported, nothing chosen or corrected."""

import dataclasses
import unittest

from inventree_scan_import.scanner.identify import decode_scanned_barcode
from inventree_scan_import.suppliers.digikey_api.errors import DigiKeyRateLimitedError
from inventree_scan_import.suppliers.digikey_api.identity_check import (
    ConflictKind,
    IdentityCheckOutcome,
    LabelIdentityClaim,
    LookupKind,
    cross_check_manufacturer_part_number_search,
    cross_check_sku_lookup,
    label_identity_claim_from_scanned_label,
)
from inventree_scan_import.suppliers.digikey_api.label_lookup import verify_label_identity_with_digikey
from inventree_scan_import.suppliers.digikey_api.products import (
    KeywordSearchResult,
    digikey_product_from_json,
    keyword_search_result_from_json,
)
from inventree_scan_import.tests import barcode_payloads as payloads
from inventree_scan_import.tests.digikey_api_test_support import (
    client_answering,
    json_response,
    recorded_body,
    recorded_response,
)

PRODUCT_33R0_FIXTURE = 'product_details_RMCF0805FT33R0CT-ND'


def recorded_product(fixture_stem: str = PRODUCT_33R0_FIXTURE, **product_json_changes):
    product_json = recorded_body(fixture_stem)['Product']
    product_json.update(product_json_changes)
    return digikey_product_from_json(product_json)


def recorded_search(fixture_stem: str) -> KeywordSearchResult:
    return keyword_search_result_from_json(recorded_body(fixture_stem))


def search_of(*products_json: dict, products_count: int | None = None) -> KeywordSearchResult:
    return keyword_search_result_from_json(
        {
            'Products': list(products_json),
            'ExactMatches': [],
            'ProductsCount': products_count or len(products_json),
        }
    )


class SkuLookupCrossCheckTest(unittest.TestCase):
    def test_sku_and_mpn_both_exact_is_verified_with_matched_packaging(self):
        result = cross_check_sku_lookup(
            LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0'), recorded_product()
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(
            (result.looked_up_by, result.looked_up_value), (LookupKind.DIGIKEY_PART_NUMBER, 'RMCF0805FT33R0CT-ND')
        )
        identity = result.verified_identity
        self.assertEqual(
            (identity.manufacturer_name, identity.manufacturer_id, identity.manufacturer_part_number),
            ('Stackpole Electronics Inc', 738, 'RMCF0805FT33R0'),
        )
        self.assertEqual(identity.product_description, 'RES 33 OHM 1% 1/8W 0805')
        self.assertEqual(identity.datasheet_url, 'https://www.seielect.com/catalog/SEI-RMCF_RMCP.pdf')
        self.assertEqual(identity.matched_variation.digikey_product_number, 'RMCF0805FT33R0CT-ND')
        self.assertEqual(identity.matched_variation.package_type_name, 'Cut Tape (CT)')
        self.assertEqual((result.conflicts, result.lifecycle_notices), ((), ()))

    def test_sku_of_another_variation_of_the_same_product_matches_that_packaging(self):
        result = cross_check_sku_lookup(
            LabelIdentityClaim('RMCF0805FT33R0TR-ND', 'RMCF0805FT33R0'), recorded_product()
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(result.verified_identity.matched_variation.package_type_name, 'Tape & Reel (TR)')

    def test_sku_only_label_is_verified_without_mpn_comparison(self):
        result = cross_check_sku_lookup(LabelIdentityClaim('RMCF0805FT33R0DKR-ND', None), recorded_product())
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(result.verified_identity.manufacturer_part_number, 'RMCF0805FT33R0')

    def test_surrounding_whitespace_is_ignored_and_nothing_else(self):
        result = cross_check_sku_lookup(
            LabelIdentityClaim(' RMCF0805FT33R0CT-ND\t', ' RMCF0805FT33R0 '), recorded_product()
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)

    def test_sku_not_among_variations_is_a_conflict_listing_digikey_numbers(self):
        renamed_product = recorded_product('product_details_738-RMCF0805FT51R0CT-ND')
        result = cross_check_sku_lookup(
            LabelIdentityClaim('RMCF0805FT51R0CT-ND', 'RMCF0805FT51R0'), renamed_product
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.CONFLICT)
        self.assertIsNone(result.verified_identity)
        (conflict,) = result.conflicts
        self.assertEqual(conflict.kind, ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS)
        self.assertEqual(conflict.label_value, 'RMCF0805FT51R0CT-ND')
        self.assertEqual(
            conflict.digikey_values,
            ('738-RMCF0805FT51R0TR-ND', '738-RMCF0805FT51R0CT-ND', '738-RMCF0805FT51R0DKR-ND'),
        )
        self.assertIs(result.digikey_product, renamed_product)

    def test_sku_case_difference_is_a_conflict(self):
        result = cross_check_sku_lookup(
            LabelIdentityClaim('rmcf0805ft33r0ct-nd', 'RMCF0805FT33R0'), recorded_product()
        )
        self.assertEqual([each.kind for each in result.conflicts], [ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS])

    def test_mpn_case_difference_is_a_conflict_reporting_both_values(self):
        result = cross_check_sku_lookup(
            LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'rmcf0805ft33r0'), recorded_product()
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.CONFLICT)
        (conflict,) = result.conflicts
        self.assertEqual(conflict.kind, ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS)
        self.assertEqual((conflict.label_value, conflict.digikey_values), ('rmcf0805ft33r0', ('RMCF0805FT33R0',)))
        self.assertIn('"rmcf0805ft33r0"', conflict.message)
        self.assertIn('"RMCF0805FT33R0"', conflict.message)

    def test_pbf_suffix_differences_are_conflicts_in_both_directions(self):
        for label_mpn, digikey_mpn in (
            ('IRLML6344TR#PBF', 'IRLML6344TRPBF'),
            ('IRLML6344TRPBF', 'IRLML6344TR#PBF'),
            ('IRLML6344TR', 'IRLML6344TRPBF'),
            ('IRLML6344TRPBF', 'IRLML6344TR'),
        ):
            with self.subTest(label_mpn=label_mpn, digikey_mpn=digikey_mpn):
                product = recorded_product(ManufacturerProductNumber=digikey_mpn)
                result = cross_check_sku_lookup(LabelIdentityClaim('RMCF0805FT33R0CT-ND', label_mpn), product)
                self.assertEqual(result.outcome, IdentityCheckOutcome.CONFLICT)
                self.assertEqual(
                    (result.conflicts[0].label_value, result.conflicts[0].digikey_values),
                    (label_mpn, (digikey_mpn,)),
                )

    def test_mpn_punctuation_difference_is_a_conflict(self):
        product = recorded_product(ManufacturerProductNumber='BAT54C,215')
        result = cross_check_sku_lookup(LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'BAT54C215'), product)
        self.assertEqual(result.outcome, IdentityCheckOutcome.CONFLICT)

    def test_both_disagreements_are_reported_together(self):
        result = cross_check_sku_lookup(LabelIdentityClaim('OTHER-ND', 'RMCF0805FT33R1'), recorded_product())
        self.assertEqual(
            [each.kind for each in result.conflicts],
            [ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS, ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS],
        )

    def test_not_found_is_reported(self):
        result = cross_check_sku_lookup(LabelIdentityClaim('NOSUCHPART-XYZ123-ND', 'X'), None)
        self.assertEqual(result.outcome, IdentityCheckOutcome.NOT_FOUND)
        self.assertIn('NOSUCHPART-XYZ123-ND', result.explanation)

    def test_obsolete_and_discontinued_status_is_reported_not_hidden(self):
        product = recorded_product(
            ProductStatus={'Id': 4, 'Status': 'Obsolete'},
            Discontinued=True,
            EndOfLife=True,
            DateLastBuyChance='2025-01-31T00:00:00Z',
        )
        result = cross_check_sku_lookup(LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0'), product)
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        notices = ' '.join(result.lifecycle_notices)
        for expected in ('"Obsolete"', 'discontinued', 'end of life', '2025-01-31T00:00:00Z'):
            self.assertIn(expected, notices)

    def test_lifecycle_notices_accompany_conflicts(self):
        product = recorded_product(ProductStatus={'Id': 7, 'Status': 'Last Time Buy'})
        result = cross_check_sku_lookup(LabelIdentityClaim('OTHER-ND', None), product)
        self.assertEqual(result.outcome, IdentityCheckOutcome.CONFLICT)
        self.assertEqual(
            result.lifecycle_notices,
            ('DigiKey lists Stackpole Electronics Inc RMCF0805FT33R0 as "Last Time Buy".',),
        )

    def test_result_is_frozen(self):
        result = cross_check_sku_lookup(LabelIdentityClaim('RMCF0805FT33R0CT-ND', None), recorded_product())
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.outcome = IdentityCheckOutcome.CONFLICT
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.verified_identity.manufacturer_part_number = 'X'


class ManufacturerPartNumberSearchCrossCheckTest(unittest.TestCase):
    def test_single_exact_product_is_verified_without_packaging(self):
        result = cross_check_manufacturer_part_number_search(
            LabelIdentityClaim(None, 'RMCF0805FT33R0'), recorded_search('keyword_search_RMCF0805FT33R0')
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(result.looked_up_by, LookupKind.MANUFACTURER_PART_NUMBER)
        self.assertEqual(
            (result.verified_identity.manufacturer_name, result.verified_identity.manufacturer_part_number),
            ('Stackpole Electronics Inc', 'RMCF0805FT33R0'),
        )
        self.assertIsNone(result.verified_identity.matched_variation)

    def test_same_mpn_from_several_manufacturers_is_ambiguous_and_nothing_chosen(self):
        result = cross_check_manufacturer_part_number_search(
            LabelIdentityClaim(None, 'BAT54'), recorded_search('keyword_search_BAT54.limit6.trimmed')
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.AMBIGUOUS)
        self.assertIsNone(result.verified_identity)
        self.assertIsNone(result.digikey_product)
        self.assertEqual({each.manufacturer_part_number for each in result.candidates}, {'BAT54'})
        self.assertEqual(
            [each.manufacturer_name for each in result.candidates],
            [
                'Diotec Semiconductor',
                'SMC Diode Solutions',
                'Good-Ark Semiconductor',
                'Huixin',
                'Diotec Semiconductor',
                'GOODWORK',
            ],
        )

    def test_same_manufacturer_and_mpn_under_two_sku_families_is_ambiguous(self):
        diotec_products = [
            each
            for each in recorded_body('keyword_search_BAT54.limit6.trimmed')['ExactMatches']
            if each['Manufacturer']['Id'] == 4878
        ]
        self.assertEqual(len(diotec_products), 2)
        result = cross_check_manufacturer_part_number_search(
            LabelIdentityClaim(None, 'BAT54'), search_of(*diotec_products)
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.AMBIGUOUS)
        self.assertEqual(
            [each.digikey_product_numbers[0] for each in result.candidates], ['4878-BAT54TR-ND', '5245-BAT54TR-ND']
        )

    def test_only_one_exact_but_search_truncated_is_ambiguous(self):
        stackpole_json = recorded_body(PRODUCT_33R0_FIXTURE)['Product']
        result = cross_check_manufacturer_part_number_search(
            LabelIdentityClaim(None, 'RMCF0805FT33R0'), search_of(stackpole_json, products_count=12)
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.AMBIGUOUS)
        self.assertIn('reported 12 matches but returned 1', result.explanation)

    def test_no_exact_match_is_not_found_listing_similar_candidates(self):
        result = cross_check_manufacturer_part_number_search(
            LabelIdentityClaim(None, 'bat54'), recorded_search('keyword_search_BAT54.limit6.trimmed')
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.NOT_FOUND)
        self.assertIsNone(result.verified_identity)
        self.assertIn('BAT54C,215', {each.manufacturer_part_number for each in result.candidates})

    def test_mpn_differing_only_by_pbf_is_not_an_exact_match(self):
        product_json = recorded_body(PRODUCT_33R0_FIXTURE)['Product']
        product_json['ManufacturerProductNumber'] = 'IRLML6344TRPBF'
        result = cross_check_manufacturer_part_number_search(
            LabelIdentityClaim(None, 'IRLML6344TR#PBF'), search_of(product_json)
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.NOT_FOUND)

    def test_empty_search_is_not_found(self):
        for search in (None, search_of()):
            with self.subTest(search=search):
                result = cross_check_manufacturer_part_number_search(LabelIdentityClaim(None, 'XYZ'), search)
                self.assertEqual((result.outcome, result.candidates), (IdentityCheckOutcome.NOT_FOUND, ()))


class RefusalTest(unittest.TestCase):
    def test_garbled_scan_is_refused_before_any_check(self):
        claim = LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0', scan_is_garbled=True)
        for result in (
            cross_check_sku_lookup(claim, recorded_product()),
            cross_check_manufacturer_part_number_search(claim, recorded_search('keyword_search_RMCF0805FT33R0')),
        ):
            self.assertEqual(result.outcome, IdentityCheckOutcome.REFUSED_GARBLED_SCAN)
            self.assertIsNone(result.verified_identity)

    def test_label_without_sku_or_mpn_has_nothing_to_look_up(self):
        for claim in (LabelIdentityClaim(None, None), LabelIdentityClaim('  ', '')):
            self.assertEqual(cross_check_sku_lookup(claim, None).outcome, IdentityCheckOutcome.NOTHING_TO_LOOK_UP)


class VerifyThroughClientTest(unittest.TestCase):
    """verify_label_identity_with_digikey decides the lookup; the scripted transport proves which calls it made."""

    def test_garbled_scan_makes_no_api_call(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL)
        self.assertTrue(label.scan_is_garbled)
        client, transport = client_answering()
        result = verify_label_identity_with_digikey(label_identity_claim_from_scanned_label(label), client)
        self.assertEqual(result.outcome, IdentityCheckOutcome.REFUSED_GARBLED_SCAN)
        self.assertEqual(transport.sent_requests, [])

    def test_scanned_33r0_label_is_verified_by_sku_lookup(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_RMCF_33R0)
        client, transport = client_answering(recorded_response(PRODUCT_33R0_FIXTURE))
        result = verify_label_identity_with_digikey(label_identity_claim_from_scanned_label(label), client)
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(result.verified_identity.matched_variation.digikey_product_number, 'RMCF0805FT33R0CT-ND')
        self.assertTrue(transport.api_requests[0].url.endswith('/RMCF0805FT33R0CT-ND/productdetails'))

    def test_scanned_51r0_label_with_prefixed_sku_is_verified(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_RMCF_51R0_AS_CHROME_TYPED)
        client, _ = client_answering(recorded_response('product_details_738-RMCF0805FT51R0CT-ND'))
        result = verify_label_identity_with_digikey(label_identity_claim_from_scanned_label(label), client)
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(result.verified_identity.manufacturer_part_number, 'RMCF0805FT51R0')

    def test_sku_not_found_falls_back_to_the_label_mpn(self):
        renamed_product_json = recorded_body('product_details_738-RMCF0805FT51R0CT-ND')['Product']
        client, transport = client_answering(
            recorded_response('product_details_RMCF0805FT51R0CT-ND'),
            json_response(200, {'Products': [renamed_product_json], 'ExactMatches': [], 'ProductsCount': 1}),
        )
        result = verify_label_identity_with_digikey(
            LabelIdentityClaim('RMCF0805FT51R0CT-ND', 'RMCF0805FT51R0'), client
        )
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(result.looked_up_by, LookupKind.MANUFACTURER_PART_NUMBER)
        self.assertIsNone(result.verified_identity.matched_variation)
        self.assertEqual(transport.api_requests[1].json_body['Keywords'], 'RMCF0805FT51R0')

    def test_sku_not_found_without_label_mpn_is_not_found(self):
        client, transport = client_answering(recorded_response('product_details_RMCF0805FT51R0CT-ND'))
        result = verify_label_identity_with_digikey(LabelIdentityClaim('RMCF0805FT51R0CT-ND', None), client)
        self.assertEqual(result.outcome, IdentityCheckOutcome.NOT_FOUND)
        self.assertIn('DigiKey part number "RMCF0805FT51R0CT-ND" not found', result.explanation)
        self.assertEqual(len(transport.api_requests), 1)

    def test_mpn_only_label_uses_keyword_search(self):
        client, transport = client_answering(recorded_response('keyword_search_RMCF0805FT33R0'))
        result = verify_label_identity_with_digikey(LabelIdentityClaim(None, 'RMCF0805FT33R0'), client)
        self.assertEqual(result.outcome, IdentityCheckOutcome.VERIFIED)
        self.assertEqual(transport.api_requests[0].json_body['Keywords'], 'RMCF0805FT33R0')

    def test_mpn_only_404_is_not_found(self):
        client, _ = client_answering(json_response(404, {'title': 'Not Found'}))
        result = verify_label_identity_with_digikey(LabelIdentityClaim(None, 'XYZ'), client)
        self.assertEqual(result.outcome, IdentityCheckOutcome.NOT_FOUND)

    def test_rate_limit_propagates_rather_than_becoming_a_verdict(self):
        client, _ = client_answering(json_response(429, {}, {'Retry-After': '3'}))
        with self.assertRaises(DigiKeyRateLimitedError):
            verify_label_identity_with_digikey(LabelIdentityClaim('RMCF0805FT33R0CT-ND', None), client)


if __name__ == '__main__':
    unittest.main()
