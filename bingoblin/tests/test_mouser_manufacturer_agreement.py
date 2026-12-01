"""A Mouser label's own manufacturer name (1V, "TI") must agree with Mouser's ("Texas Instruments") through a remembered
pick or an exact name, never by similarity; otherwise the user confirms, and the confirmation is remembered."""

import unittest

from bingoblin.receiving.inventree_catalog import CompanyRecord, DigiKeySupplierResolution
from bingoblin.receiving.inventree_matching import (
    InventreeMatchOutcome,
    ManufacturerChoice,
    ManufacturerResolution,
    VerifiedComponent,
    match_component_to_inventree,
    remember_choice_for_created_manufacturer,
)
from bingoblin.scanner.scanned_label import Supplier
from bingoblin.suppliers.mouser_api.products import mouser_name_id
from bingoblin.tests.inventree_catalog_test_support import InMemoryCatalog, manufacturer

MOUSER_SUPPLIER = CompanyRecord(company_id=9100, name='Mouser', is_supplier=True)
TCAN332DR = VerifiedComponent(
    digikey_manufacturer_id=mouser_name_id('Texas Instruments'),
    digikey_manufacturer_name='Texas Instruments',
    manufacturer_part_number='TCAN332DR',
    digikey_skus=('595-TCAN332DR',),
    supplier=Supplier.MOUSER,
    label_manufacturer_name='TI',
    label_manufacturer_id=mouser_name_id('TI'),
)


def mouser_catalog(*companies) -> InMemoryCatalog:
    return InMemoryCatalog(list(companies), digikey_supplier_resolution=DigiKeySupplierResolution(MOUSER_SUPPLIER, 'name'))


def match(catalog, component=TCAN332DR, **choices):
    return match_component_to_inventree(component, catalog, username='alice', now_iso8601='2026-11-30T12:00:00Z', **choices)


class LabelNameAgreementTest(unittest.TestCase):
    def test_both_names_resolving_to_one_company_agree(self):
        texas = manufacturer('Texas Instruments')
        catalog = mouser_catalog(texas)
        match(catalog, manufacturer_choice=ManufacturerChoice(company_id=texas.company_id))
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(result.manufacturer, texas)
        self.assertTrue(any('both are InvenTree manufacturer "Texas Instruments"' in each for each in result.notices))

    def test_unknown_label_name_asks_to_confirm_mouser_s_manufacturer_never_guessing(self):
        texas = manufacturer('Texas Instruments')
        catalog = mouser_catalog(texas, manufacturer('TI Automotive'))
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertEqual([each.company for each in result.manufacturer_options], [texas])
        self.assertFalse(result.new_manufacturer_allowed)
        self.assertIsNone(result.manufacturer)
        self.assertIn('"TI"', result.explanation)
        self.assertEqual(catalog.remembered, {})

    def test_confirmation_is_remembered_for_the_label_name(self):
        texas = manufacturer('Texas Instruments')
        catalog = mouser_catalog(texas)
        result = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=texas.company_id))
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)
        self.assertEqual(catalog.remembered[mouser_name_id('TI')].company_id, texas.company_id)
        self.assertEqual(match(catalog).outcome, InventreeMatchOutcome.NEW_PART)

    def test_label_name_standing_for_another_company_blocks_until_confirmed(self):
        texas, ti = manufacturer('Texas Instruments'), manufacturer('TI')
        catalog = mouser_catalog(texas, ti)
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertEqual([each.company for each in result.manufacturer_options], [texas])
        self.assertIn('"TI" is InvenTree manufacturer "TI"', result.explanation)
        rejected = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=ti.company_id))
        self.assertEqual(rejected.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertTrue(rejected.rejected_choices)
        confirmed = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=texas.company_id))
        self.assertEqual(confirmed.manufacturer, texas)
        self.assertEqual(catalog.remembered[mouser_name_id('TI')].company_id, texas.company_id)

    def test_neither_name_known_offers_the_usual_pick_remembered_for_both(self):
        texas = manufacturer('Texas Instruments Incorporated')
        catalog = mouser_catalog(texas)
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertTrue(result.new_manufacturer_allowed)
        self.assertIn('remembered for both names', result.explanation)
        picked = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=texas.company_id))
        self.assertEqual(picked.manufacturer_resolution, ManufacturerResolution.USER_PICK)
        self.assertEqual(
            {key: value.company_id for key, value in catalog.remembered.items()},
            {mouser_name_id('Texas Instruments'): texas.company_id, mouser_name_id('TI'): texas.company_id},
        )

    def test_label_name_known_while_mouser_s_is_not_offers_only_that_company(self):
        ti = manufacturer('TI')
        catalog = mouser_catalog(ti, manufacturer('Texas Instruments Incorporated'))
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertEqual([each.company for each in result.manufacturer_options], [ti])
        self.assertFalse(result.new_manufacturer_allowed)
        confirmed = match(catalog, manufacturer_choice=ManufacturerChoice(company_id=ti.company_id))
        self.assertEqual(confirmed.manufacturer, ti)
        self.assertEqual(catalog.remembered[mouser_name_id('Texas Instruments')].company_id, ti.company_id)

    def test_new_manufacturer_contradicting_the_label_name_is_rejected(self):
        ti = manufacturer('TI')
        catalog = mouser_catalog(ti)
        result = match(catalog, manufacturer_choice=ManufacturerChoice(new_manufacturer=True))
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertTrue(result.rejected_choices)

    def test_created_manufacturer_is_remembered_for_both_names(self):
        catalog = mouser_catalog()
        result = match(catalog, manufacturer_choice=ManufacturerChoice(new_manufacturer=True))
        self.assertEqual(result.manufacturer_resolution, ManufacturerResolution.NEW_MANUFACTURER)
        remember_choice_for_created_manufacturer(catalog, TCAN332DR, 77, 'alice', '2026-11-30T12:00:00Z')
        self.assertEqual(set(catalog.remembered), {mouser_name_id('Texas Instruments'), mouser_name_id('TI')})

    def test_similar_names_never_agree(self):
        catalog = mouser_catalog(manufacturer('Texas Instruments'), manufacturer('T.I.'))
        result = match(catalog)
        self.assertEqual(result.outcome, InventreeMatchOutcome.CHOOSE_MANUFACTURER)
        self.assertEqual([each.company.name for each in result.manufacturer_options], ['Texas Instruments'])

    def test_a_label_naming_mouser_s_manufacturer_exactly_needs_no_agreement(self):
        texas = manufacturer('Texas Instruments')
        component = VerifiedComponent(
            TCAN332DR.digikey_manufacturer_id, 'Texas Instruments', 'TCAN332DR', ('595-TCAN332DR',), Supplier.MOUSER
        )
        result = match(mouser_catalog(texas), component=component)
        self.assertEqual(result.outcome, InventreeMatchOutcome.NEW_PART)


if __name__ == '__main__':
    unittest.main()
