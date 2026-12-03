"""TI 2D standard labels decode as DigiKey labels without a DigiKey part number, the 1P kept as the MPN letter for letter
and never confused with P. Ship trace code, lot, seal date and L code are dummies (barcode_payloads.ti_label_fields)."""

import unittest

from bingoblin.scanner.country_codes import alpha_2_country_code_or_unchanged
from bingoblin.scanner.identify import decode_scanned_barcode
from bingoblin.scanner.scanned_label import BarcodeFormat, Supplier, UnrecognizedBarcodeError
from bingoblin.scanner.ti import SEPARATORS_LOST_MESSAGE, ti_ship_trace_code_of
from bingoblin.tests import barcode_payloads as payloads


class TiLabelDecodingTest(unittest.TestCase):
    def assert_is_the_tl082idr_label(self, label):
        self.assertEqual(label.supplier, Supplier.DIGIKEY)
        self.assertEqual(label.barcode_format, BarcodeFormat.TI_2D_LABEL)
        self.assertEqual(label.manufacturer_part_number, 'TL082IDR')
        self.assertEqual(label.manufacturer_name, 'Texas Instruments')
        self.assertEqual(label.quantity, 2500)
        self.assertEqual(label.lot_code, payloads.DUMMY_TI_LOT)
        self.assertEqual(label.date_code, '2401+5')
        self.assertEqual(label.country_of_origin, 'MX')
        self.assertIsNone(label.supplier_sku)
        self.assertIsNone(label.customer_part_number)
        self.assertEqual(ti_ship_trace_code_of(label), payloads.DUMMY_TI_SHIP_TRACE_CODE)
        self.assertFalse(label.scan_is_garbled, label.warnings)
        self.assertEqual(label.warnings, ())

    def test_group_separated_label_decodes(self):
        self.assert_is_the_tl082idr_label(decode_scanned_barcode(payloads.TI_TL082IDR))

    def test_backtick_separated_scan_decodes_the_same(self):
        self.assert_is_the_tl082idr_label(decode_scanned_barcode(payloads.TI_TL082IDR_BACKTICK_SEPARATED))

    def test_pre_production_part_number_starting_with_p_is_kept_as_printed(self):
        label = decode_scanned_barcode(payloads.as_backtick_separated(payloads.ti_label_fields(ti_part_number='PTL082IDR')))
        self.assertEqual(label.manufacturer_part_number, 'PTL082IDR')

    def test_scan_whose_record_separator_and_trailer_were_dropped_decodes_the_same(self):
        dropped = '[)>06`' + '`'.join(payloads.ti_label_fields())
        self.assert_is_the_tl082idr_label(decode_scanned_barcode(dropped))

    def test_customer_part_number_in_p_never_becomes_the_mpn(self):
        label = decode_scanned_barcode(
            payloads.as_group_separated(payloads.ti_label_fields(customer_part_number='CUST-0001'))
        )
        self.assertEqual(label.customer_part_number, 'CUST-0001')
        self.assertEqual(label.manufacturer_part_number, 'TL082IDR')
        self.assertIsNone(label.supplier_sku)

    def test_packing_suffixes_are_kept_letter_for_letter(self):
        for ti_part_number in ('LM317T/NOPB', 'TPS7A0233PDBVR', 'SN74LVC1G08DBVT', 'tl082idr'):
            with self.subTest(ti_part_number=ti_part_number):
                label = decode_scanned_barcode(
                    payloads.as_group_separated(payloads.ti_label_fields(ti_part_number=ti_part_number))
                )
                self.assertEqual(label.manufacturer_part_number, ti_part_number)

    def test_engineering_material_and_extended_shelf_life_date_code_decode_without_warning(self):
        label = decode_scanned_barcode(
            payloads.as_group_separated(payloads.ti_label_fields(finish_state='SWR', date_code='2401+2'))
        )
        self.assertEqual(label.date_code, '2401+2')
        self.assertFalse(label.scan_is_garbled, label.warnings)

    def test_date_code_without_extra_shelf_life_and_ex4_decode_without_warning(self):
        label = decode_scanned_barcode(
            payloads.as_backtick_separated(payloads.ti_label_fields(date_code='2401', environmental_category='EX4'))
        )
        self.assertEqual(label.date_code, '2401')
        self.assertFalse(label.scan_is_garbled, label.warnings)
        self.assertEqual(label.warnings, ())

    def test_empty_7k_and_n00_are_known_fields_while_another_unknown_identifier_is_garbled(self):
        label = decode_scanned_barcode(payloads.TI_TL082IDR_BACKTICK_SEPARATED)
        self.assertEqual(
            [each.identifier for each in label.data_identifier_fields if each.identifier in ('7K', 'N')], ['7K', 'N']
        )
        self.assertFalse(label.scan_is_garbled, label.warnings)
        garbled = decode_scanned_barcode(payloads.as_backtick_separated((*payloads.ti_label_fields(), '8K0000')))
        self.assertTrue(garbled.scan_is_garbled)
        self.assertIn('8K', ' '.join(garbled.warnings))

    def test_unknown_assembly_country_is_kept_as_printed(self):
        label = decode_scanned_barcode(payloads.as_group_separated(payloads.ti_label_fields(assembly_country='XQZ')))
        self.assertEqual(label.country_of_origin, 'XQZ')

    def test_label_without_quantity_is_garbled(self):
        fields = tuple(each for each in payloads.ti_label_fields() if not each.startswith('Q'))
        self.assertTrue(decode_scanned_barcode(payloads.as_group_separated(fields)).scan_is_garbled)

    def test_unknown_identifier_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.as_group_separated((*payloads.ti_label_fields(), '9K0000')))
        self.assertTrue(label.scan_is_garbled)

    def test_scan_whose_separators_were_lost_is_refused(self):
        with self.assertRaisesRegex(UnrecognizedBarcodeError, 'without its field separators'):
            decode_scanned_barcode(payloads.without_separators(payloads.TI_TL082IDR))
        self.assertIn('GS', SEPARATORS_LOST_MESSAGE)


class TiRecognitionTest(unittest.TestCase):
    def test_ti_supplier_id_without_ti_only_identifiers_is_not_a_ti_label(self):
        fields = ('1PTL082IDR', 'Q10', 'V0033317', '1T0000000AAA')
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode(payloads.as_group_separated(fields))

    def test_another_supplier_id_is_not_a_ti_label(self):
        fields = tuple('V0000001' if each == 'V0033317' else each for each in payloads.ti_label_fields())
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode(payloads.as_group_separated(fields))

    def test_digikey_and_mouser_labels_still_decode_as_before(self):
        self.assertEqual(decode_scanned_barcode(payloads.MOUSER_TCAN332DR).supplier, Supplier.MOUSER)
        digikey = decode_scanned_barcode(payloads.SITE_DIGIKEY_YAGEO_PREPACK_BACKTICK_SEPARATORS)
        self.assertEqual(digikey.supplier, Supplier.DIGIKEY)
        self.assertIsNot(digikey.barcode_format, BarcodeFormat.TI_2D_LABEL)
        self.assertIsNone(ti_ship_trace_code_of(digikey))


class CountryCodeTest(unittest.TestCase):
    def test_alpha_3_becomes_alpha_2(self):
        for alpha_3, alpha_2 in (('MEX', 'MX'), ('USA', 'US'), ('MYS', 'MY'), ('PHL', 'PH'), ('CHN', 'CN'), ('DEU', 'DE')):
            with self.subTest(alpha_3=alpha_3):
                self.assertEqual(alpha_2_country_code_or_unchanged(alpha_3), alpha_2)

    def test_alpha_2_and_unknown_codes_are_kept(self):
        for code in ('MX', 'XQZ', 'TWN '):
            with self.subTest(code=code):
                self.assertEqual(alpha_2_country_code_or_unchanged(code), code)


if __name__ == '__main__':
    unittest.main()
