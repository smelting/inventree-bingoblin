"""Matching a DigiKey-verified component to InvenTree records (decisions 7 to 10 and 12), without a database."""

import unittest

from inventree_scan_import.receiving.inventree_catalog import (
    CompanyRecord,
    DigiKeySupplierResolution,
    RememberedManufacturerChoice,
)
from inventree_scan_import.receiving.inventree_matching import (
    InventreeConflictKind,
    InventreeMatchOutcome,
    ManufacturerChoice,
    ManufacturerResolution,
    VerifiedComponent,
    match_component_to_inventree,
    remember_choice_for_created_manufacturer,
)
from inventree_scan_import.receiving.manufacturer_similarity import name_similarity
from inventree_scan_import.tests.inventree_catalog_test_support import (
    InMemoryCatalog,
    manufacturer,
    manufacturer_part,
    supplier_part,
)

STACKPOLE_33R0 = VerifiedComponent(
    digikey_manufacturer_id=738,
    digikey_manufacturer_name='Stackpole Electronics Inc',
    manufacturer_part_number='RMCF0805FT33R0',
    digikey_skus=('RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0TR-ND', 'RMCF0805FT33R0DKR-ND'),
)


def match(catalog, component=STACKPOLE_33R0, **choices):
    return match_component_to_inventree(component, catalog, username='alice', now_iso8601='2026-11-29T12:00:00Z', **choices)


def remembered(company_id: int, digikey_id: int = 738, name: str = 'Stackpole Electronics Inc'):
    return RememberedManufacturerChoice(digikey_id, name, company_id, 'bob', '2026-11-01T00:00:00Z')


class ManufacturerResolutionTest(unittest.TestCase):
    def test_exact_name_is_used(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        result = match(InMemoryCatalog([stackpole, manufacturer('Yageo')]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(result.manufacturer_resolution, ManufacturerResolution.EXACT_NAME_MATCH)
        self.assertEqual(result.manufacturer, stackpole)

    def test_surrounding_whitespace_is_trimmed_but_case_is_exact(self):
        padded = manufacturer('  Stackpole Electronics Inc ')
        self.assertEqual(match(InMemoryCatalog([padded])).manufacturer, padded)
        lowercase = manufacturer('stackpole electronics inc')
        result = match(InMemoryCatalog([lowercase]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertTrue(result.manufacturer_options[0].is_similar)
        self.assertFalse(result.manufacturer_options[0].is_exact_name_match)

    def test_similar_names_are_only_offered_most_similar_first(self):
        catalog = InMemoryCatalog(
            [manufacturer('Yageo'), manufacturer('Stackpole'), manufacturer('Stackpole Electronics, Inc.')]
        )
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertIsNone(result.manufacturer)
        self.assertTrue(result.new_manufacturer_allowed)
        names = [each.company.name for each in result.manufacturer_options]
        self.assertEqual(names, ['Stackpole Electronics, Inc.', 'Stackpole', 'Yageo'])
        self.assertEqual([each.is_similar for each in result.manufacturer_options], [True, True, False])
        self.assertEqual(catalog.remembered, {})

    def test_non_manufacturer_companies_are_never_offered_or_matched(self):
        catalog = InMemoryCatalog([manufacturer('Stackpole Electronics Inc', is_manufacturer=False)])
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertEqual(result.manufacturer_options, ())

    def test_two_companies_with_the_exact_name_make_the_user_pick_one_of_them(self):
        first, second = manufacturer('Stackpole Electronics Inc'), manufacturer('Stackpole Electronics Inc')
        catalog = InMemoryCatalog([first, second, manufacturer('Stackpole')])
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertFalse(result.new_manufacturer_allowed)
        self.assertEqual([each.company for each in result.manufacturer_options], [first, second])
        picked = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=second.company_id))
        self.assertEqual((picked.manufacturer_resolution, picked.manufacturer), (ManufacturerResolution.USER_PICK, second))
        self.assertEqual(catalog.remembered, {})

    def test_pick_outside_the_exact_name_duplicates_is_rejected(self):
        first, second, other = (
            manufacturer('Stackpole Electronics Inc'),
            manufacturer('Stackpole Electronics Inc'),
            manufacturer('Stackpole'),
        )
        catalog = InMemoryCatalog([first, second, other])
        for choice in (ManufacturerChoice(company_id=other.company_id), ManufacturerChoice(new_manufacturer=True)):
            with self.subTest(choice=choice):
                result = match(catalog, manufacturer_choice=choice)
                self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
                self.assertEqual(result.rejected_choices[0].choice, 'manufacturer_choice')

    def test_pick_of_an_existing_manufacturer_is_used_and_remembered_by_digikey_id(self):
        stackpole = manufacturer('Stackpole')
        catalog = InMemoryCatalog([stackpole])
        result = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=stackpole.company_id))
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(result.manufacturer_resolution, ManufacturerResolution.USER_PICK)
        self.assertEqual(
            catalog.remembered[738],
            RememberedManufacturerChoice(738, 'Stackpole Electronics Inc', stackpole.company_id, 'alice', '2026-11-29T12:00:00Z'),
        )

    def test_pick_of_a_missing_or_non_manufacturer_company_is_rejected(self):
        supplier_only = manufacturer('Stackpole', is_manufacturer=False)
        catalog = InMemoryCatalog([supplier_only, manufacturer('Yageo')])
        for company_id in (supplier_only.company_id, 99999):
            with self.subTest(company_id=company_id):
                result = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=company_id))
                self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
                self.assertIn('not a manufacturer', result.rejected_choices[0].message)
        self.assertEqual(catalog.remembered, {})

    def test_new_manufacturer_pick_is_a_new_part_and_not_remembered(self):
        catalog = InMemoryCatalog([manufacturer('Stackpole')])
        result = match(catalog, manufacturer_choice=ManufacturerChoice(new_manufacturer=True))
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(result.manufacturer_resolution, ManufacturerResolution.NEW_MANUFACTURER)
        self.assertEqual(catalog.remembered, {})

    def test_milestone_3_seam_remembers_a_created_manufacturer(self):
        catalog = InMemoryCatalog()
        remember_choice_for_created_manufacturer(catalog, STACKPOLE_33R0, 42, 'alice', '2026-11-29T12:00:00Z')
        self.assertEqual(catalog.remembered[738].company_id, 42)

    def test_choice_with_a_single_exact_name_match_is_overruled(self):
        stackpole, other = manufacturer('Stackpole Electronics Inc'), manufacturer('Stackpole')
        result = match(InMemoryCatalog([stackpole, other]), manufacturer_choice=ManufacturerChoice(company_id=other.company_id))
        self.assertEqual(result.manufacturer, stackpole)
        self.assertEqual(len(result.rejected_choices), 1)


class RememberedManufacturerChoiceTest(unittest.TestCase):
    def test_remembered_choice_is_applied_and_marked(self):
        stackpole = manufacturer('Stackpole')
        catalog = InMemoryCatalog([stackpole, manufacturer('Stackpole Electronics')], remembered={738: remembered(stackpole.company_id)})
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(result.manufacturer_resolution, ManufacturerResolution.MATCHED_BY_REMEMBERED_CHOICE)
        self.assertEqual(result.manufacturer, stackpole)
        self.assertEqual(result.remembered_choice.digikey_manufacturer_name, 'Stackpole Electronics Inc')

    def test_remembered_choice_is_keyed_on_digikey_id_not_name(self):
        stackpole = manufacturer('Stackpole')
        catalog = InMemoryCatalog([stackpole], remembered={738: remembered(stackpole.company_id)})
        same_name_other_id = VerifiedComponent(9999, 'Stackpole Electronics Inc', 'RMCF0805FT33R0', ())
        self.assertEqual(match(catalog, same_name_other_id).outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        similar_name_other_id = VerifiedComponent(9998, 'Stackpole Electronic', 'X1', ())
        self.assertEqual(match(catalog, similar_name_other_id).outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)

    def test_stale_remembered_choice_is_dropped_and_the_user_asked_again(self):
        no_longer_manufacturer = manufacturer('Stackpole', is_manufacturer=False)
        for remembered_company_id in (no_longer_manufacturer.company_id, 424242):
            with self.subTest(remembered_company_id=remembered_company_id):
                catalog = InMemoryCatalog(
                    [no_longer_manufacturer, manufacturer('Yageo')], remembered={738: remembered(remembered_company_id)}
                )
                result = match(catalog)
                self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
                self.assertEqual(catalog.remembered, {})
                self.assertIn('was forgotten', result.notices[-1])

    def test_exact_name_match_outranks_a_remembered_choice(self):
        exact, remembered_company = manufacturer('Stackpole Electronics Inc'), manufacturer('Stackpole')
        catalog = InMemoryCatalog([exact, remembered_company], remembered={738: remembered(remembered_company.company_id)})
        result = match(catalog)
        self.assertEqual((result.manufacturer_resolution, result.manufacturer), (ManufacturerResolution.EXACT_NAME_MATCH, exact))

    def test_remembered_choice_outranks_a_differing_pick(self):
        stackpole, other = manufacturer('Stackpole'), manufacturer('Yageo')
        catalog = InMemoryCatalog([stackpole, other], remembered={738: remembered(stackpole.company_id)})
        result = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=other.company_id))
        self.assertEqual(result.manufacturer, stackpole)
        self.assertIn('forget that choice', result.rejected_choices[0].message)


class ExistingPartTest(unittest.TestCase):
    def test_existing_manufacturer_part_means_add_stock(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        existing = manufacturer_part(stackpole, 'RMCF0805FT33R0', '33R 0805')
        result = match(InMemoryCatalog([stackpole], [existing]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.ADD_STOCK_TO_EXISTING_PART)
        self.assertEqual(result.chosen_part, existing)

    def test_same_mpn_of_another_manufacturer_is_not_a_match(self):
        stackpole, yageo = manufacturer('Stackpole Electronics Inc'), manufacturer('Yageo')
        other = manufacturer_part(yageo, 'RMCF0805FT33R0')
        result = match(InMemoryCatalog([stackpole, yageo], [other]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(result.same_manufacturer_part_number_under_other_manufacturers, (other,))

    def test_mpn_is_compared_exactly(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        for stored_mpn in ('rmcf0805ft33r0', 'RMCF0805FT33R0-', 'RMCF0805-FT33R0'):
            with self.subTest(stored_mpn=stored_mpn):
                result = match(InMemoryCatalog([stackpole], [manufacturer_part(stackpole, stored_mpn)]))
                self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)

    def test_two_parts_with_the_same_manufacturer_and_mpn_make_the_user_pick(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        first, second = manufacturer_part(stackpole, 'RMCF0805FT33R0', 'A'), manufacturer_part(stackpole, 'RMCF0805FT33R0', 'B')
        catalog = InMemoryCatalog([stackpole], [first, second])
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_EXISTING_PART)
        self.assertEqual(result.matched_parts, (first, second))
        self.assertIsNone(result.chosen_part)
        picked = match(catalog, manufacturer_part_choice=second.manufacturer_part_id)
        self.assertEqual((picked.outcome, picked.chosen_part), (InventreeMatchOutcome.ADD_STOCK_TO_EXISTING_PART, second))
        wrong = match(catalog, manufacturer_part_choice=123456)
        self.assertEqual(wrong.outcome, InventreeMatchOutcome.CHOOSE_EXISTING_PART)
        self.assertEqual(wrong.rejected_choices[0].choice, 'manufacturer_part_choice')


class SupplierPartConflictTest(unittest.TestCase):
    def test_supplier_part_with_another_mpn_blocks_showing_both_values(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        wrong = manufacturer_part(stackpole, 'RMCF0805FT33R1')
        catalog = InMemoryCatalog([stackpole], [wrong], [supplier_part('RMCF0805FT33R0CT-ND', wrong)])
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.INVENTREE_CONFLICT)
        (conflict,) = result.conflicts
        self.assertEqual(conflict.kind, InventreeConflictKind.SUPPLIER_PART_MANUFACTURER_PART_NUMBER_DIFFERS)
        self.assertEqual(
            (conflict.inventree_manufacturer_part_number, conflict.digikey_manufacturer_part_number),
            ('RMCF0805FT33R1', 'RMCF0805FT33R0'),
        )

    def test_supplier_part_of_another_manufacturer_blocks(self):
        stackpole, yageo = manufacturer('Stackpole Electronics Inc'), manufacturer('Yageo')
        yageo_part = manufacturer_part(yageo, 'RMCF0805FT33R0')
        result = match(InMemoryCatalog([stackpole, yageo], [yageo_part], [supplier_part('RMCF0805FT33R0TR-ND', yageo_part)]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.INVENTREE_CONFLICT)
        self.assertEqual(result.conflicts[0].kind, InventreeConflictKind.SUPPLIER_PART_MANUFACTURER_DIFFERS)
        self.assertEqual(result.conflicts[0].inventree_manufacturer_name, 'Yageo')

    def test_supplier_part_against_a_new_manufacturer_pick_blocks_and_nothing_is_remembered(self):
        stackpole = manufacturer('Stackpole')
        existing = manufacturer_part(stackpole, 'RMCF0805FT33R0')
        catalog = InMemoryCatalog([stackpole, manufacturer('Yageo')], [existing], [supplier_part('RMCF0805FT33R0CT-ND', existing)])
        for choice in (ManufacturerChoice(new_manufacturer=True), ManufacturerChoice(company_id=catalog.companies[1].company_id)):
            with self.subTest(choice=choice):
                result = match(catalog, manufacturer_choice=choice)
                self.assertEqual(result.outcome, InventreeMatchOutcome.INVENTREE_CONFLICT)
                self.assertEqual(catalog.remembered, {})

    def test_supplier_part_without_manufacturer_part_blocks(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        result = match(InMemoryCatalog([stackpole], [], [supplier_part('RMCF0805FT33R0CT-ND', None)]))
        self.assertEqual(result.conflicts[0].kind, InventreeConflictKind.SUPPLIER_PART_HAS_NO_MANUFACTURER_PART)

    def test_consistent_supplier_part_is_reported_with_the_part(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        existing = manufacturer_part(stackpole, 'RMCF0805FT33R0')
        digikey_part = supplier_part('RMCF0805FT33R0CT-ND', existing)
        result = match(InMemoryCatalog([stackpole], [existing], [digikey_part]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.ADD_STOCK_TO_EXISTING_PART)
        self.assertEqual(result.digikey_supplier_parts, (digikey_part,))

    def test_same_sku_under_another_supplier_is_ignored(self):
        stackpole = manufacturer('Stackpole Electronics Inc')
        wrong = manufacturer_part(stackpole, 'OTHER')
        mouser = CompanyRecord(company_id=9001, name='Mouser', is_supplier=True)
        result = match(InMemoryCatalog([stackpole], [wrong], [supplier_part('RMCF0805FT33R0CT-ND', wrong, mouser)]))
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)

    def test_unclear_digikey_supplier_blocks(self):
        catalog = InMemoryCatalog(
            [manufacturer('Stackpole Electronics Inc')],
            digikey_supplier_resolution=DigiKeySupplierResolution(None, None, problem='2 supplier companies are named like DigiKey'),
        )
        self.assertEqual(match(catalog).outcome, InventreeMatchOutcome.DIGIKEY_SUPPLIER_COMPANY_UNCLEAR)

    def test_no_digikey_supplier_skips_the_check_with_a_notice(self):
        catalog = InMemoryCatalog(
            [manufacturer('Stackpole Electronics Inc')], digikey_supplier_resolution=DigiKeySupplierResolution(None, None)
        )
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertIn('no DigiKey supplier company', result.notices[0])


class NameSimilarityTest(unittest.TestCase):
    def test_legal_forms_and_punctuation_do_not_count(self):
        self.assertEqual(name_similarity('Stackpole Electronics Inc', 'Stackpole Electronics, Inc.'), 1.0)
        self.assertEqual(name_similarity('Texas Instruments', 'TEXAS INSTRUMENTS INCORPORATED'), 1.0)

    def test_unrelated_names_score_low(self):
        self.assertLess(name_similarity('Stackpole Electronics Inc', 'Yageo'), 0.6)


if __name__ == '__main__':
    unittest.main()
