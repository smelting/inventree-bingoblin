"""receiving/mpn_search.py without Django: the identity rule, each supplier's answer as a source status, the grouping
by manufacturer and the decisions of the report, with fake clients and an in-memory catalog. Every name and number is
a dummy."""

import unittest
from types import SimpleNamespace

from bingoblin.receiving.identify_label import IdentifyRequest
from bingoblin.receiving.mpn_search import (
    MpnSearchSuppliers,
    counted,
    mpn_search_report_for,
    plan_supplier_part_options,
    search_digikey,
    search_every_supplier,
    search_mouser,
)
from bingoblin.receiving.mpn_search_report import (
    MpnSourceSearch,
    MpnSourceStatus,
    PlannedSupplierPartStatus,
    data_source_key_for,
    same_manufacturer_part_number,
    supplier_part_option_key,
)
from bingoblin.scanner.identify import UnrecognizedBarcodeError, label_for_manufacturer_part_number_search
from bingoblin.scanner.scanned_label import BarcodeFormat, Supplier
from bingoblin.suppliers.digikey_api.errors import DigiKeyTransportError
from bingoblin.suppliers.digikey_api.products import (
    DigiKeyManufacturer,
    DigiKeyProduct,
    DigiKeyProductVariation,
    KeywordSearchResult,
)
from bingoblin.suppliers.mouser_api.errors import MouserApiKeyNotSetError
from bingoblin.tests.inventree_catalog_test_support import (
    InMemoryCatalog,
    manufacturer,
    manufacturer_part,
    supplier_part,
)

TYPED = 'BG7001IDE#PBF'


def product(mpn=TYPED, manufacturer_name='Acme Semiconductor', manufacturer_id=1, skus=('BG7001-ND',), supplier=Supplier.DIGIKEY):
    return DigiKeyProduct(
        manufacturer=DigiKeyManufacturer(manufacturer_id, manufacturer_name),
        manufacturer_product_number=mpn,
        product_description=f'TEST {mpn}',
        detailed_description=None,
        datasheet_url=None,
        product_url=None,
        product_status_id=None,
        product_status_text=None,
        is_discontinued=False,
        is_end_of_life=False,
        date_last_buy_chance=None,
        variations=tuple(DigiKeyProductVariation(sku, 1, 'Cut Tape (CT)') for sku in skus),
        other_names=(),
        parameters=(),
        supplier=supplier,
    )


class FakeDigiKeyClient:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.searched = result, error, []

    def cached_keyword_search(self, keyword):
        self.searched.append(keyword)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(result=self.result)


class FakeMouserClient:
    def __init__(self, products=(), error=None):
        self.products, self.error = products, error

    def keyword_search(self, keyword):
        if self.error is not None:
            raise self.error
        return SimpleNamespace(result=KeywordSearchResult(tuple(self.products), (), len(self.products)))


def matched(*products, supplier=Supplier.DIGIKEY, every=True):
    return MpnSourceSearch(supplier, MpnSourceStatus.MATCHED, 'matched', tuple(products), every)


def request(**answers):
    return IdentifyRequest(label=label_for_manufacturer_part_number_search(TYPED), **answers)


class IdentityRuleTest(unittest.TestCase):
    def test_only_case_and_surrounding_spaces_are_ignored(self):
        self.assertTrue(same_manufacturer_part_number(' bg7001ide#pbf ', TYPED))
        for near_miss in ('BG7001IDE', 'BG7001IDE#PBF-TR', 'BG7001IDE #PBF', 'BG7001IDE#TRPBF'):
            self.assertFalse(same_manufacturer_part_number(near_miss, TYPED), near_miss)
        self.assertFalse(same_manufacturer_part_number('  ', ''))

    def test_the_typed_mpn_becomes_a_search_label(self):
        label = label_for_manufacturer_part_number_search(f'  {TYPED} ')
        self.assertEqual((label.barcode_format, label.manufacturer_part_number), (BarcodeFormat.MPN_SEARCH, TYPED))
        self.assertIsNone(label.supplier_sku)
        for refused in ('', '   ', 'BG7001\x00'):
            with self.assertRaises(UnrecognizedBarcodeError):
                label_for_manufacturer_part_number_search(refused)


class SourceSearchTest(unittest.TestCase):
    def test_digikey_keeps_only_exact_mpns(self):
        result = KeywordSearchResult((product(), product('BG7001IDE'), product(TYPED.lower(), skus=('X-ND',))), (), 3)
        source = search_digikey(TYPED, FakeDigiKeyClient(result))
        self.assertEqual(source.status, MpnSourceStatus.MATCHED)
        self.assertEqual(len(source.products), 2)
        self.assertTrue(source.returned_every_match)

    def test_the_source_message_counts_in_proper_english(self):
        one = search_digikey(TYPED, FakeDigiKeyClient(KeywordSearchResult((product(),), (), 1)))
        self.assertIn('lists 1 product with', one.message)
        self.assertEqual((counted(1, 'manufacturer'), counted(2, 'manufacturer')), ('1 manufacturer', '2 manufacturers'))

    def test_a_cut_short_digikey_list_leaves_doubt(self):
        source = search_digikey(TYPED, FakeDigiKeyClient(KeywordSearchResult((product(),), (), 40)))
        self.assertTrue(source.leaves_doubt)

    def test_each_supplier_fails_safe(self):
        self.assertEqual(search_digikey(TYPED, None).status, MpnSourceStatus.NOT_CONFIGURED)
        self.assertEqual(
            search_digikey(TYPED, FakeDigiKeyClient(error=DigiKeyTransportError('down'))).status, MpnSourceStatus.FAILED
        )
        self.assertEqual(search_mouser(TYPED, None).status, MpnSourceStatus.NOT_CONFIGURED)
        self.assertEqual(
            search_mouser(TYPED, FakeMouserClient(error=MouserApiKeyNotSetError('no key'))).status, MpnSourceStatus.NOT_CONFIGURED
        )

    def test_every_supplier_answers_once_and_lcsc_is_never_searched(self):
        crashing = FakeDigiKeyClient(error=RuntimeError('unexpected'))
        sources = search_every_supplier(
            TYPED, MpnSearchSuppliers(crashing, FakeMouserClient([product(supplier=Supplier.MOUSER, skus=('999-BG',))]))
        )
        self.assertEqual([each.supplier for each in sources], [Supplier.DIGIKEY, Supplier.MOUSER, Supplier.LCSC])
        self.assertEqual(
            [each.status for each in sources],
            [MpnSourceStatus.FAILED, MpnSourceStatus.MATCHED, MpnSourceStatus.NOT_SEARCHABLE],
        )


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.acme = manufacturer('Acme Semiconductor')
        self.globex = manufacturer('Globex Devices')
        self.catalog = InMemoryCatalog(companies=[self.acme, self.globex])

    def report(self, sources, **answers):
        return mpn_search_report_for(request(**answers), tuple(sources), lambda supplier: self.catalog)

    def test_one_manufacturer_at_two_suppliers_is_one_group_and_digikey_is_the_source(self):
        mouser = product(supplier=Supplier.MOUSER, skus=('999-BG',))
        report = self.report([matched(product()), matched(mouser, supplier=Supplier.MOUSER)])
        self.assertEqual([each.key for each in report.groups], [f'company:{self.acme.company_id}'])
        self.assertFalse(report.group_chosen_by_user)
        self.assertEqual(report.chosen_group.key, f'company:{self.acme.company_id}')
        self.assertEqual(report.data_source_supplier, Supplier.DIGIKEY)
        self.assertEqual([each.sku for each in report.supplier_part_options], ['BG7001-ND', '999-BG'])
        self.assertFalse(any(each.ticked for each in report.supplier_part_options))

    def test_two_manufacturers_are_never_chosen_for_the_user(self):
        report = self.report([matched(product(), product(manufacturer_name='Globex Devices', manufacturer_id=2))])
        self.assertEqual(len(report.groups), 2)
        self.assertIsNone(report.chosen_group)
        picked = self.report(
            [matched(product(), product(manufacturer_name='Globex Devices', manufacturer_id=2))],
            mpn_manufacturer_key=f'company:{self.globex.company_id}',
        )
        self.assertEqual(picked.chosen_group.company, self.globex)
        self.assertTrue(picked.group_chosen_by_user)

    def test_doubt_stops_the_automatic_choice_of_one_manufacturer(self):
        failed = MpnSourceSearch(Supplier.MOUSER, MpnSourceStatus.FAILED, 'down', returned_every_match=False)
        self.assertIsNone(self.report([matched(product()), failed]).chosen_group)

    def test_an_inventree_part_of_another_manufacturer_is_a_group_too(self):
        initech = manufacturer('Initech')
        self.catalog.companies.append(initech)
        self.catalog.manufacturer_parts.append(manufacturer_part(initech, TYPED.lower()))
        report = self.report([matched(product())])
        self.assertEqual(len(report.groups), 2)
        self.assertIsNone(report.chosen_group)

    def test_the_user_may_pick_the_data_source(self):
        mouser = product(supplier=Supplier.MOUSER, skus=('999-BG',))
        report = self.report(
            [matched(product()), matched(mouser, supplier=Supplier.MOUSER)], mpn_data_source_key=data_source_key_for(mouser)
        )
        self.assertEqual(report.data_source_product, mouser)

    def test_a_typed_manufacturer_only_when_no_supplier_knows_the_mpn(self):
        no_match = MpnSourceSearch(Supplier.DIGIKEY, MpnSourceStatus.NO_MATCH, 'none')
        by_hand = self.report([no_match], mpn_typed_manufacturer_name='Initech')
        self.assertTrue(by_hand.identified_by_hand)
        self.assertEqual(by_hand.typed_manufacturer_name, 'Initech')
        refused = self.report([matched(product())], mpn_typed_manufacturer_name='Initech')
        self.assertIsNone(refused.typed_manufacturer_name)
        self.assertEqual([each.choice for each in refused.rejected_choices], ['mpn_typed_manufacturer_name'])

    def test_ticked_options_are_planned_against_inventree(self):
        mouser = product(supplier=Supplier.MOUSER, skus=('999-BG',))
        other = manufacturer_part(self.globex, 'OTHER-1')
        self.catalog.supplier_parts.append(supplier_part('BG7001-ND', other))
        report = self.report(
            [matched(product()), matched(mouser, supplier=Supplier.MOUSER)],
            mpn_supplier_part_keys=(
                supplier_part_option_key(Supplier.DIGIKEY, 'BG7001-ND'),
                supplier_part_option_key(Supplier.MOUSER, '999-BG'),
                'Mouser|NOT-OFFERED',
            ),
        )
        self.assertEqual([each.choice for each in report.rejected_choices], ['mpn_supplier_part_keys'])
        planned = {each.option.sku: each for each in plan_supplier_part_options(report, None, lambda s: self.catalog)}
        self.assertEqual(planned['BG7001-ND'].status, PlannedSupplierPartStatus.BLOCKED)
        self.assertTrue(planned['999-BG'].will_be_created)


if __name__ == '__main__':
    unittest.main()
