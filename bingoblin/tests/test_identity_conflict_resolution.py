"""Per-row resolution of label-versus-DigiKey conflicts, without InvenTree: the packaging-variant rule, the rules a
resolution must pass against the server's own conflicts, and the lookup that becomes usable only when every row has a
valid choice."""

import unittest

from bingoblin.suppliers.digikey_api.conflict_resolution import (
    ConflictResolutionChoice,
    RequestedConflictResolution,
    conflict_resolutions_note_text,
    recorded_conflict_resolution_json,
    resolve_identity_conflicts,
)
from bingoblin.suppliers.digikey_api.identity_check import (
    ConflictField,
    ConflictKind,
    LabelIdentityClaim,
    cross_check_sku_lookup,
    digikey_packaging_of,
    packaging_variant_difference,
)
from bingoblin.suppliers.digikey_api.label_lookup import (
    FollowUpChoiceKind,
    LabelLookupOutcome,
    LabelLookupRequest,
    look_up_label_with_digikey,
)
from bingoblin.suppliers.digikey_api.products import digikey_product_from_json
from bingoblin.tests.digikey_api_test_support import client_answering, recorded_body, recorded_response

OBSOLETE_CUT_TAPE_FIXTURE = 'product_details_296-15799-1-ND'
LABEL_CUT_TAPE_NUMBER = '296-15799-1-ND'
DIGIKEY_TAPE_AND_REEL_NUMBER = '296-15799-2-ND'
TPS72325DBVT = 'TPS72325DBVT'
SKU_KIND = ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS.value
MPN_KIND = ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS.value


def obsolete_cut_tape_product(**product_json_changes):
    product_json = recorded_body(OBSOLETE_CUT_TAPE_FIXTURE)['Product']
    product_json.update(product_json_changes)
    return digikey_product_from_json(product_json)


def label_sku_choice(value=LABEL_CUT_TAPE_NUMBER):
    return RequestedConflictResolution(SKU_KIND, ConflictResolutionChoice.LABEL.value, value)


def digikey_sku_choice(value=DIGIKEY_TAPE_AND_REEL_NUMBER):
    return RequestedConflictResolution(SKU_KIND, ConflictResolutionChoice.DIGIKEY.value, value)


def look_up_cut_tape_label(*resolutions, label_mpn=TPS72325DBVT):
    client, _ = client_answering(recorded_response(OBSOLETE_CUT_TAPE_FIXTURE))
    return look_up_label_with_digikey(
        LabelLookupRequest(LabelIdentityClaim(LABEL_CUT_TAPE_NUMBER, label_mpn), conflict_resolutions=resolutions),
        client,
    )


class PackagingSuffixTest(unittest.TestCase):
    def test_the_known_suffixes_are_parsed_into_base_and_packaging(self):
        self.assertEqual(
            [(base, each.short_name) for base, each in map(digikey_packaging_of, ('296-1-1-ND', '296-1-2-ND', '296-1-6-ND'))],
            [('296-1', 'Cut Tape'), ('296-1', 'Tape & Reel'), ('296-1', 'Digi-Reel')],
        )

    def test_numbers_without_a_known_suffix_are_not_parsed(self):
        for number in ('RMCF0805FT33R0CT-ND', '296-15799-3-ND', '296-15799-1', '-1-ND', '311-1.00KCRCT-ND'):
            with self.subTest(number=number):
                self.assertIsNone(digikey_packaging_of(number))

    def test_the_obsolete_cut_tape_label_is_a_packaging_variant_of_the_tape_and_reel(self):
        difference = packaging_variant_difference(LABEL_CUT_TAPE_NUMBER, TPS72325DBVT, obsolete_cut_tape_product())
        self.assertEqual(
            (difference.label_packaging.code, difference.digikey_part_number, difference.digikey_packaging.code),
            ('1', DIGIKEY_TAPE_AND_REEL_NUMBER, '2'),
        )
        self.assertEqual(
            difference.explanation,
            'Same part in a different packaging (Cut Tape vs Tape & Reel). DigiKey no longer lists the label\'s '
            'packaging.',
        )

    def test_a_digi_reel_listing_is_a_packaging_variant_too(self):
        product = obsolete_cut_tape_product(
            ProductVariations=[{'DigiKeyProductNumber': '296-15799-6-ND', 'PackageType': {'Id': 243, 'Name': 'Digi-Reel®'}}]
        )
        difference = packaging_variant_difference(LABEL_CUT_TAPE_NUMBER, TPS72325DBVT, product)
        self.assertEqual(difference.digikey_packaging.short_name, 'Digi-Reel')

    def test_no_packaging_variant_without_an_exactly_equal_mpn_a_shared_base_or_a_known_suffix(self):
        product = obsolete_cut_tape_product()
        other_base = obsolete_cut_tape_product(
            ProductVariations=[{'DigiKeyProductNumber': '296-15800-2-ND', 'PackageType': {'Id': 1, 'Name': 'Tape & Reel (TR)'}}]
        )
        for label_sku, label_mpn, listed in (
            (LABEL_CUT_TAPE_NUMBER, 'TPS72325DBVR', product),
            (LABEL_CUT_TAPE_NUMBER, 'tps72325dbvt', product),
            (LABEL_CUT_TAPE_NUMBER, None, product),
            (LABEL_CUT_TAPE_NUMBER, TPS72325DBVT, other_base),
            ('296-15799-ND', TPS72325DBVT, product),
            ('296-15799-2-ND', TPS72325DBVT, product),
        ):
            with self.subTest(label_sku=label_sku, label_mpn=label_mpn):
                self.assertIsNone(packaging_variant_difference(label_sku, label_mpn, listed))

    def test_the_sku_conflict_of_the_cut_tape_label_carries_the_packaging_variant(self):
        check = cross_check_sku_lookup(LabelIdentityClaim(LABEL_CUT_TAPE_NUMBER, TPS72325DBVT), obsolete_cut_tape_product())
        (conflict,) = check.conflicts
        self.assertEqual(conflict.field, ConflictField.DIGIKEY_PART_NUMBER)
        self.assertEqual(conflict.packaging_variant.digikey_part_number, DIGIKEY_TAPE_AND_REEL_NUMBER)
        self.assertFalse(conflict.is_serious)
        self.assertFalse(conflict.allows_typed_value)


class ResolutionRulesTest(unittest.TestCase):
    def setUp(self):
        claim = LabelIdentityClaim(LABEL_CUT_TAPE_NUMBER, 'TPS72325DBVR')
        self.conflicts = cross_check_sku_lookup(claim, obsolete_cut_tape_product()).conflicts

    def test_both_conflicts_are_found_and_only_the_mpn_is_serious_and_typeable(self):
        self.assertEqual([each.kind.value for each in self.conflicts], [SKU_KIND, MPN_KIND])
        sku_conflict, mpn_conflict = self.conflicts
        self.assertIsNone(sku_conflict.packaging_variant)
        self.assertTrue(mpn_conflict.is_serious)
        self.assertTrue(mpn_conflict.needs_bag_check_confirmation)
        self.assertTrue(mpn_conflict.allows_typed_value)
        self.assertIn('check the bag', mpn_conflict.message)

    def test_every_row_resolved_validly(self):
        outcome = resolve_identity_conflicts(
            self.conflicts,
            (
                digikey_sku_choice(),
                RequestedConflictResolution(MPN_KIND, 'typed', 'TPS72325DBVT', bag_checked=True),
            ),
        )
        self.assertTrue(outcome.every_conflict_is_resolved)
        self.assertEqual([each.chosen_value for each in outcome.applied], [DIGIKEY_TAPE_AND_REEL_NUMBER, 'TPS72325DBVT'])
        self.assertEqual(outcome.rejected, ())

    def test_one_row_left_open_stays_unresolved(self):
        outcome = resolve_identity_conflicts(self.conflicts, (label_sku_choice(),))
        self.assertFalse(outcome.every_conflict_is_resolved)
        self.assertEqual([each.kind.value for each in outcome.unresolved], [MPN_KIND])

    def test_forged_and_malformed_resolutions_are_rejected_with_a_reason(self):
        cases = {
            'label value that is not the label\'s': label_sku_choice('296-99999-1-ND'),
            'digikey value DigiKey did not list': digikey_sku_choice('296-15799-6-ND'),
            'typed digikey part number': RequestedConflictResolution(SKU_KIND, 'typed', '296-15799-1-ND'),
            'unknown choice': RequestedConflictResolution(SKU_KIND, 'both', LABEL_CUT_TAPE_NUMBER),
            'blank value': RequestedConflictResolution(SKU_KIND, 'label', '  '),
            'mpn without the bag check': RequestedConflictResolution(MPN_KIND, 'label', 'TPS72325DBVR'),
            'conflict that is not there': RequestedConflictResolution('manufacturer_differs', 'label', 'TI'),
        }
        for name, requested in cases.items():
            with self.subTest(name):
                outcome = resolve_identity_conflicts(self.conflicts, (requested,))
                (rejected,) = outcome.rejected
                self.assertTrue(rejected.message)
                self.assertEqual(outcome.applied, ())

    def test_a_second_resolution_of_the_same_row_is_rejected_and_the_first_kept(self):
        outcome = resolve_identity_conflicts(self.conflicts, (label_sku_choice(), digikey_sku_choice()))
        self.assertEqual([each.choice for each in outcome.applied], [ConflictResolutionChoice.LABEL])
        self.assertIn('already resolved', outcome.rejected[0].message)

    def test_the_record_and_the_note_name_both_values_the_choice_and_the_user(self):
        (applied,) = resolve_identity_conflicts(self.conflicts, (label_sku_choice(),)).applied
        self.assertEqual(
            recorded_conflict_resolution_json(applied, 'alice', '2026-11-30T10:00:00+00:00'),
            {
                'field': 'digikey_part_number',
                'conflict_kind': SKU_KIND,
                'label_value': LABEL_CUT_TAPE_NUMBER,
                'digikey_values': [DIGIKEY_TAPE_AND_REEL_NUMBER],
                'choice': 'label',
                'chosen_value': LABEL_CUT_TAPE_NUMBER,
                'bag_checked': False,
                'resolved_by_username': 'alice',
                'resolved_at': '2026-11-30T10:00:00+00:00',
            },
        )
        self.assertEqual(
            conflict_resolutions_note_text((applied,)),
            'label and DigiKey disagreed, chosen: DigiKey part number the label\'s "296-15799-1-ND" '
            '(DigiKey: 296-15799-2-ND)',
        )
        self.assertIsNone(conflict_resolutions_note_text(()))


class ResolvedLookupTest(unittest.TestCase):
    def test_without_resolutions_the_cut_tape_label_is_a_conflict(self):
        result = look_up_cut_tape_label()
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        self.assertIsNone(result.verified_product)
        self.assertIn('choose for each difference', result.identity_check.explanation)

    def test_the_label_sku_choice_verifies_with_digikeys_product_and_no_matched_variation(self):
        result = look_up_cut_tape_label(label_sku_choice())
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertTrue(result.is_resolved_by_user)
        self.assertEqual(result.digikey_part_number_resolution.chosen_value, LABEL_CUT_TAPE_NUMBER)
        self.assertIsNone(result.identity_check.verified_identity.matched_variation)
        self.assertEqual(result.manufacturer_part_number_for_inventree, TPS72325DBVT)
        self.assertEqual(len(result.identity_check.conflicts), 1)
        self.assertIn('you chose: DigiKey part number the label\'s "296-15799-1-ND"', result.identity_check.explanation)
        self.assertTrue(any('gets the label\'s number "296-15799-1-ND"' in each for each in result.notices))
        self.assertTrue(any('Obsolete' in each for each in result.identity_check.lifecycle_notices))

    def test_the_digikey_sku_choice_matches_the_listed_variation(self):
        result = look_up_cut_tape_label(digikey_sku_choice())
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(
            result.identity_check.verified_identity.matched_variation.digikey_product_number, DIGIKEY_TAPE_AND_REEL_NUMBER
        )
        self.assertEqual(result.notices, ())

    def test_a_forged_resolution_keeps_the_conflict_and_is_listed_as_rejected(self):
        result = look_up_cut_tape_label(label_sku_choice('296-15799-6-ND'))
        self.assertEqual(result.outcome, LabelLookupOutcome.CONFLICT)
        (rejected,) = result.rejected_choices
        self.assertEqual(rejected.choice, FollowUpChoiceKind.IDENTITY_CONFLICT_RESOLUTIONS)

    def test_an_mpn_conflict_needs_the_bag_check_and_then_uses_the_chosen_mpn(self):
        without_check = look_up_cut_tape_label(
            digikey_sku_choice(), RequestedConflictResolution(MPN_KIND, 'label', 'TPS72325DBVR'), label_mpn='TPS72325DBVR'
        )
        self.assertEqual(without_check.outcome, LabelLookupOutcome.CONFLICT)
        self.assertEqual([each.conflict.kind.value for each in without_check.applied_conflict_resolutions], [SKU_KIND])

        with_check = look_up_cut_tape_label(
            digikey_sku_choice(),
            RequestedConflictResolution(MPN_KIND, 'label', 'TPS72325DBVR', bag_checked=True),
            label_mpn='TPS72325DBVR',
        )
        self.assertEqual(with_check.outcome, LabelLookupOutcome.VERIFIED)
        self.assertEqual(with_check.manufacturer_part_number_for_inventree, 'TPS72325DBVR')
        self.assertTrue(any('the MPN you chose, "TPS72325DBVR"' in each for each in with_check.notices))

    def test_resolutions_sent_when_nothing_disagrees_are_rejected(self):
        client, _ = client_answering(recorded_response('product_details_RMCF0805FT33R0CT-ND'))
        result = look_up_label_with_digikey(
            LabelLookupRequest(
                LabelIdentityClaim('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0'), conflict_resolutions=(label_sku_choice(),)
            ),
            client,
        )
        self.assertEqual(result.outcome, LabelLookupOutcome.VERIFIED)
        self.assertFalse(result.is_resolved_by_user)
        self.assertIn('nothing to resolve', result.rejected_choices[0].message)


if __name__ == '__main__':
    unittest.main()
