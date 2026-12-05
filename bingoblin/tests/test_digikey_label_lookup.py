"""The full DigiKey lookup with follow-up answers (decisions 1, 2, 11), over recorded responses only."""

import unittest

from bingoblin.suppliers.digikey_api.conflict_resolution import RequestedConflictResolution
from bingoblin.suppliers.digikey_api.identity_check import ConflictKind, LabelIdentityClaim
from bingoblin.suppliers.digikey_api.label_lookup import (
    FollowUpChoiceKind,
    LabelLookupOutcome,
    LabelLookupRequest,
    ManufacturerPartNumberSource,
    candidate_key_for_product,
    look_up_label_with_digikey,
    without_trailing_parenthesised_groups,
)
from bingoblin.tests.digikey_api_test_support import (
    client_answering,
    json_response,
    recorded_body,
    recorded_response,
)

BAT54_SEARCH = 'keyword_search_BAT54.limit6.trimmed'
PRODUCT_33R0 = 'product_details_RMCF0805FT33R0CT-ND'
UNKNOWN_SKU_51R0 = 'product_details_RMCF0805FT51R0CT-ND'


def search_response(*products_json: dict, products_count: int | None = None):
    return json_response(
        200,
        {'Products': list(products_json), 'ExactMatches': [], 'ProductsCount': products_count or len(products_json)},
        {'X-RateLimit-Limit': '1000', 'X-RateLimit-Remaining': '900'},
    )


def bat54_exact_products_json() -> list[dict]:
    return recorded_body(BAT54_SEARCH)['ExactMatches']


def look_up(*responses, **request_fields):
    claim = request_fields.pop('claim')
    client, transport = client_answering(*responses)
    return look_up_label_with_digikey(LabelLookupRequest(claim, **request_fields), client), transport


class SkuLookupTest(unittest.TestCase):
    def test_known_sku_is_verified_and_reports_the_rate_limit(self):
        result, _ = look_up(recorded_response(PRODUCT_33R0), claim=LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0'))
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.verified_product.manufacturer_product_number, 'RMCF0805FT33R0')
        self.assertEqual(result.rate_limit.daily_remaining, 963)

    def test_known_sku_refuses_typed_mpn_and_picks(self):
        result, transport = look_up(
            recorded_response(PRODUCT_33R0),
            claim=LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0'),
            typed_manufacturer_part_number='SOMETHING',
            chosen_candidate_key='1|X',
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(
            [each.choice for each in result.rejected_choices],
            [FollowUpChoiceKind.TYPED_MANUFACTURER_PART_NUMBER, FollowUpChoiceKind.DIGIKEY_CANDIDATE],
        )
        self.assertEqual(len(transport.api_requests), 1)

    def test_label_mpn_differing_from_digikey_blocks(self):
        result, _ = look_up(recorded_response(PRODUCT_33R0), claim=LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R1'))
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        self.assertIsNone(result.verified_product)


class UnknownSkuFallbackTest(unittest.TestCase):
    """Decision 1: the old number RMCF0805FT51R0CT-ND is now 738-RMCF0805FT51R0CT-ND."""

    renamed_product_json = recorded_body('product_details_738-RMCF0805FT51R0CT-ND')['Product']

    def test_unknown_sku_falls_back_to_label_mpn_and_says_so(self):
        result, transport = look_up(
            recorded_response(UNKNOWN_SKU_51R0),
            search_response(self.renamed_product_json),
            claim=LabelIdentityClaim('RMCF0805FT51R0CT-ND', 'RMCF0805FT51R0'),
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.label_sku_unknown_to_digikey, 'RMCF0805FT51R0CT-ND')
        self.assertEqual(result.searched_manufacturer_part_number_source, ManufacturerPartNumberSource.LABEL)
        self.assertIn('738-RMCF0805FT51R0CT-ND', result.notices[0])
        self.assertEqual(result.rate_limit.daily_remaining, 900)
        self.assertEqual(len(transport.api_requests), 2)

    def test_unknown_sku_without_label_mpn_asks_for_the_mpn(self):
        result, transport = look_up(recorded_response(UNKNOWN_SKU_51R0), claim=LabelIdentityClaim('RMCF0805FT51R0CT-ND', None))
        self.assertEqual(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertIn('DigiKey part number "RMCF0805FT51R0CT-ND" not found', result.identity_check.explanation)
        self.assertEqual(len(transport.api_requests), 1)

    def test_unknown_sku_and_no_exact_mpn_asks_for_the_mpn(self):
        result, _ = look_up(
            recorded_response(UNKNOWN_SKU_51R0),
            search_response(self.renamed_product_json),
            claim=LabelIdentityClaim('RMCF0805FT51R0CT-ND', 'rmcf0805ft51r0'),
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertEqual(result.exact_match_count, 0)

    def test_typed_mpn_is_searched(self):
        result, transport = look_up(
            recorded_response(UNKNOWN_SKU_51R0),
            search_response(self.renamed_product_json),
            claim=LabelIdentityClaim('RMCF0805FT51R0CT-ND', None),
            typed_manufacturer_part_number=' RMCF0805FT51R0 ',
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.searched_manufacturer_part_number_source, ManufacturerPartNumberSource.TYPED_BY_USER)
        self.assertEqual(transport.api_requests[1].json_body['Keywords'], 'RMCF0805FT51R0')

    def test_typed_mpn_differing_from_the_label_mpn_is_a_conflict(self):
        other_json = dict(self.renamed_product_json, ManufacturerProductNumber='RMCF0805FT51R1')
        result, _ = look_up(
            recorded_response(UNKNOWN_SKU_51R0),
            search_response(other_json),
            claim=LabelIdentityClaim('RMCF0805FT51R0CT-ND', 'RMCF0805FT51R0'),
            typed_manufacturer_part_number='RMCF0805FT51R1',
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        (conflict,) = result.identity_check.conflicts
        self.assertEqual(conflict.kind, ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS)
        self.assertEqual((conflict.label_value, conflict.digikey_values), ('RMCF0805FT51R0', ('RMCF0805FT51R1',)))


class LabelMpnWithTrailingParenthesesTest(unittest.TestCase):
    """DigiKey lists "SM02B-ZESS-TB" while the label says "SM02B-ZESS-TB(LF)(SN)"."""

    claim = LabelIdentityClaim('RMCF0805FT51R0CT-ND', 'SM02B-ZESS-TB(LF)(SN)')
    shortened_product_json = dict(
        recorded_body('product_details_738-RMCF0805FT51R0CT-ND')['Product'], ManufacturerProductNumber='SM02B-ZESS-TB'
    )

    def look_up_label(self, *search_responses, **request_fields):
        return look_up(recorded_response(UNKNOWN_SKU_51R0), *search_responses, claim=self.claim, **request_fields)

    def test_the_shortened_mpn_is_searched_and_its_product_waits_for_the_user(self):
        result, transport = self.look_up_label(search_response(), search_response(self.shortened_product_json))
        self.assertEqual(
            [each.json_body['Keywords'] for each in transport.api_requests[1:]],
            ['SM02B-ZESS-TB(LF)(SN)', 'SM02B-ZESS-TB'],
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        self.assertIsNone(result.verified_product)
        (conflict,) = result.identity_check.conflicts
        self.assertEqual((conflict.label_value, conflict.digikey_values), ('SM02B-ZESS-TB(LF)(SN)', ('SM02B-ZESS-TB',)))
        self.assertEqual(result.searched_manufacturer_part_number, 'SM02B-ZESS-TB')
        self.assertIn('"SM02B-ZESS-TB" was searched', ' '.join(result.notices))

    def test_the_users_resolution_verifies_the_product(self):
        result, _ = self.look_up_label(
            search_response(),
            search_response(self.shortened_product_json),
            conflict_resolutions=(
                RequestedConflictResolution(
                    ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS.value, 'digikey', 'SM02B-ZESS-TB', bag_checked=True
                ),
            ),
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(result.manufacturer_part_number_for_inventree, 'SM02B-ZESS-TB')

    def test_an_exact_match_of_the_whole_mpn_is_never_shortened(self):
        whole = dict(self.shortened_product_json, ManufacturerProductNumber='SM02B-ZESS-TB(LF)(SN)')
        result, transport = self.look_up_label(search_response(whole))
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(len(transport.api_requests), 2)

    def test_neither_found_names_both(self):
        result, _ = self.look_up_label(search_response(), search_response())
        self.assertEqual(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertIn('exactly "SM02B-ZESS-TB(LF)(SN)" or "SM02B-ZESS-TB"', result.identity_check.explanation)

    def test_a_typed_mpn_is_searched_only_as_typed(self):
        result, transport = self.look_up_label(
            search_response(), typed_manufacturer_part_number='SM02B-ZESS-TB(LF)'
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.NOT_FOUND)
        self.assertEqual(len(transport.api_requests), 2)

    def test_only_trailing_complete_groups_are_dropped(self):
        for mpn, shortened in (
            ('ABC(LF)(SN)', 'ABC'),
            ('ABC (LF) (SN)', 'ABC'),
            ('AB(1)C(LF)', 'AB(1)C'),
            ('AB(1)C', None),
            ('ABC(GB-TPL,E', None),
            ('(LF)', None),
            ('ABC-TB', None),
        ):
            with self.subTest(mpn):
                self.assertEqual(without_trailing_parenthesised_groups(mpn), shortened)


class CandidateTest(unittest.TestCase):
    def test_two_to_five_exact_matches_are_offered_for_a_pick(self):
        products = bat54_exact_products_json()[:3]
        result, _ = look_up(search_response(*products), claim=LabelIdentityClaim(None, 'BAT54'))
        self.assertEqual(result.outcome, LabelLookupOutcome.CHOOSE_CANDIDATE)
        self.assertEqual(len(result.candidates), 3)
        self.assertFalse(result.candidate_list_may_be_incomplete)
        self.assertIsNone(result.verified_product)

    def test_a_valid_pick_is_verified_from_the_fresh_lookup(self):
        products = bat54_exact_products_json()[:3]
        first, _ = look_up(search_response(*products), claim=LabelIdentityClaim(None, 'BAT54'))
        key = candidate_key_for_product(first.candidates[1])
        picked, _ = look_up(search_response(*products), claim=LabelIdentityClaim(None, 'BAT54'), chosen_candidate_key=key)
        self.assertEqual(picked.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(picked.verified_product.manufacturer.name, 'SMC Diode Solutions')

    def test_a_pick_not_among_the_fresh_candidates_is_rejected(self):
        products = bat54_exact_products_json()[:3]
        result, _ = look_up(
            search_response(*products), claim=LabelIdentityClaim(None, 'BAT54'), chosen_candidate_key='1|BAT54|FAKE-ND'
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.CHOOSE_CANDIDATE)
        self.assertEqual(result.rejected_choices[0].choice, FollowUpChoiceKind.DIGIKEY_CANDIDATE)

    def test_the_two_diotec_sku_families_get_distinct_keys(self):
        diotec = [each for each in bat54_exact_products_json() if each['Manufacturer']['Id'] == 4878]
        result, _ = look_up(search_response(*diotec), claim=LabelIdentityClaim(None, 'BAT54'))
        self.assertEqual(len({candidate_key_for_product(each) for each in result.candidates}), 2)

    def test_more_than_five_is_too_many_until_narrowed(self):
        result, _ = look_up(recorded_response(BAT54_SEARCH), claim=LabelIdentityClaim(None, 'BAT54'))
        self.assertEqual(result.outcome, LabelLookupOutcome.TOO_MANY_MATCHES)
        self.assertEqual(result.exact_match_count, 6)
        self.assertEqual(result.candidates, ())
        self.assertIn('Diotec Semiconductor', result.exact_match_manufacturer_names)
        self.assertIn('Too many matches', result.identity_check.explanation)

        narrowed, _ = look_up(
            recorded_response(BAT54_SEARCH), claim=LabelIdentityClaim(None, 'BAT54'), manufacturer_name_filter='diotec'
        )
        self.assertEqual(narrowed.outcome, LabelLookupOutcome.CHOOSE_CANDIDATE)
        self.assertEqual({each.manufacturer.name for each in narrowed.candidates}, {'Diotec Semiconductor'})
        self.assertTrue(narrowed.candidate_list_may_be_incomplete)

    def test_a_pick_from_too_many_is_rejected_unless_narrowed_to_it(self):
        key = candidate_key_for_product(
            look_up(recorded_response(BAT54_SEARCH), claim=LabelIdentityClaim(None, 'BAT54'), manufacturer_name_filter='huixin')[0].candidates[0]
        )
        refused, _ = look_up(recorded_response(BAT54_SEARCH), claim=LabelIdentityClaim(None, 'BAT54'), chosen_candidate_key=key)
        self.assertEqual(refused.outcome, LabelLookupOutcome.TOO_MANY_MATCHES)
        accepted, _ = look_up(
            recorded_response(BAT54_SEARCH),
            claim=LabelIdentityClaim(None, 'BAT54'),
            chosen_candidate_key=key,
            manufacturer_name_filter='huixin',
        )
        self.assertEqual(accepted.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(accepted.verified_product.manufacturer.name, 'Huixin')

    def test_one_exact_match_in_a_truncated_search_is_offered_not_chosen(self):
        product = recorded_body(PRODUCT_33R0)['Product']
        result, _ = look_up(search_response(product, products_count=12), claim=LabelIdentityClaim(None, 'RMCF0805FT33R0'))
        self.assertEqual(result.outcome, LabelLookupOutcome.CHOOSE_CANDIDATE)
        self.assertTrue(result.candidate_list_may_be_incomplete)

    def test_garbled_scan_makes_no_call_even_with_follow_up_answers(self):
        result, transport = look_up(
            claim=LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0', scan_is_garbled=True),
            typed_manufacturer_part_number='RMCF0805FT33R0',
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.REFUSED_GARBLED_SCAN)
        self.assertEqual(transport.sent_requests, [])


if __name__ == '__main__':
    unittest.main()
