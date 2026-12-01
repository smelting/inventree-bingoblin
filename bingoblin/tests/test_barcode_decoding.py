"""Barcode decoding tests; plain unittest so they run with or without the InvenTree test runner."""

import unittest

from bingoblin.scanner.garbled_scan_detection import recognized_date_code_form
from bingoblin.scanner.identify import (
    decode_scanned_barcode,
    label_from_manually_entered_sku,
)
from bingoblin.scanner.scanned_label import (
    BarcodeFormat,
    Supplier,
    UnrecognizedBarcodeError,
)
from bingoblin.tests import barcode_payloads as payloads


class SiteCapturedDigiKeyScansTest(unittest.TestCase):
    """Every intact site capture, as typed by the keyboard-wedge scanner with all separators lost."""

    EXPECTED_FIELDS_BY_PAYLOAD = {
        payloads.SITE_DIGIKEY_ROHM_ESR10: (
            '846-ESR10EZPF1R20CT-ND', 'ESR10EZPF1R20', 100, '2231', '12508H', 'PH'
        ),
        payloads.SITE_DIGIKEY_RNCP_75R0: (
            'RNCP0805FTD75R0CT-ND', 'RNCP0805FTD75R0', 100, '2418', 'E2210102255R1', 'TW'
        ),
        payloads.SITE_DIGIKEY_RMCF_120R: (
            '738-RMCF0805FT120RCT-ND', 'RMCF0805FT120R', 27, '2228', 'T2281B01TP', 'TW'
        ),
        payloads.SITE_DIGIKEY_RMCF_27R0: (
            '738-RMCF0805FT27R0CT-ND', 'RMCF0805FT27R0', 100, '2405', 'E2248100727R', 'TW'
        ),
        payloads.SITE_DIGIKEY_RMCF_22R0: (
            'RMCF0805FT22R0CT-ND', 'RMCF0805FT22R0', 100, '2411', 'E2407100801', 'TW'
        ),
        payloads.SITE_DIGIKEY_RMCF_33R0: (
            'RMCF0805FT33R0CT-ND', 'RMCF0805FT33R0', 100, '2250', 'E2243101460', 'TW'
        ),
        payloads.SITE_DIGIKEY_KEMET_C1206: (
            '399-16441-1-ND', 'C1206X224K1RACAUTO', 40, '2423', '242302065', 'MX'
        ),
        payloads.SITE_DIGIKEY_RMCF_51R0_AS_CHROME_TYPED: (
            '738-RMCF0805FT51R0CT-ND', 'RMCF0805FT51R0', 100, '2222', 'R182005010R', 'CN'
        ),
    }

    def test_every_intact_capture(self):
        for payload, expected in self.EXPECTED_FIELDS_BY_PAYLOAD.items():
            sku, manufacturer_part_number, quantity, date_code, lot_code, country = expected
            with self.subTest(sku=sku):
                label = decode_scanned_barcode(payload)
                self.assertEqual(label.supplier, Supplier.DIGIKEY)
                self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_SEPARATORS_LOST)
                self.assertEqual(label.supplier_sku, sku)
                self.assertEqual(label.manufacturer_part_number, manufacturer_part_number)
                self.assertEqual(label.quantity, quantity)
                self.assertEqual(label.date_code, date_code)
                self.assertEqual(label.lot_code, lot_code)
                self.assertEqual(label.country_of_origin, country)
                self.assertIsNone(label.manufacturer_name)

    def test_empty_customer_po_field_k_is_not_glued_onto_the_manufacturer_part_number(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_ROHM_ESR10)
        self.assertEqual(label.manufacturer_part_number, 'ESR10EZPF1R20')
        self.assertNotEqual(label.manufacturer_part_number, 'ESR10EZPF1R20K')

    def test_truncated_scan_with_shifted_tail_keeps_part_numbers_and_reports_missing_quantity(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL)
        self.assertEqual(label.supplier_sku, 'RNCP0805FTD180RCT-ND')
        self.assertEqual(label.manufacturer_part_number, 'RNCP0805FTD180R')
        self.assertEqual(label.date_code, '2220')
        self.assertIsNone(label.quantity)
        self.assertIsNone(label.lot_code)
        self.assertIsNone(label.country_of_origin)
        self.assertTrue(any('quantity' in warning for warning in label.warnings))

    def test_scan_with_dropped_characters_and_shifted_header_reports_missing_date_code(self):
        label = decode_scanned_barcode(
            payloads.SITE_DIGIKEY_RMCF_120R_SHIFTED_HEADER_DROPPED_CHARACTERS
        )
        self.assertEqual(label.supplier_sku, '738-RMCF0805FT120RCT-ND')
        self.assertEqual(label.manufacturer_part_number, 'RMCF0805FT120R')
        self.assertEqual(label.quantity, 13)
        self.assertIsNone(label.date_code)
        self.assertIsNone(label.lot_code)
        self.assertTrue(any('date code' in warning for warning in label.warnings))

    def test_mismatched_p_and_30p_is_refused_rather_than_split_at_a_guess(self):
        corrupted = payloads.SITE_DIGIKEY_ROHM_ESR10.replace(
            '30P846-ESR10EZPF1R20CT-ND', '30P846-ESR10EZPF1R2CT-ND'
        )
        label = decode_scanned_barcode(corrupted)
        self.assertEqual(label.supplier_sku, '846-ESR10EZPF1R20CT-ND')
        self.assertIsNone(label.manufacturer_part_number)

    def test_quantities_ending_in_ones_are_not_cut_short(self):
        for quantity in ('1', '11', '110', '511', '1111'):
            with self.subTest(quantity=quantity):
                typed = payloads.SITE_DIGIKEY_ROHM_ESR10.replace('4LPHQ100', f'4LPHQ{quantity}')
                self.assertEqual(decode_scanned_barcode(typed).quantity, int(quantity))

    def test_manufacturer_part_number_containing_30p(self):
        typed = payloads.SITE_DIGIKEY_ROHM_ESR10.replace('1PESR10EZPF1R20', '1PRC0603FR-0730PL')
        self.assertEqual(decode_scanned_barcode(typed).manufacturer_part_number, 'RC0603FR-0730PL')

    def test_customer_part_number_without_separators_is_refused(self):
        typed = payloads.SITE_DIGIKEY_ROHM_ESR10.replace(
            'P846-ESR10EZPF1R20CT-ND1P', 'PMY-RES-1R21P', 1
        )
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode(typed)


class DigiKeyDataMatrixWithSeparatorsTest(unittest.TestCase):
    def test_restored_separators_give_the_same_fields_with_no_warnings(self):
        label = decode_scanned_barcode(payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED)
        self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_WITH_SEPARATORS)
        self.assertEqual(label.supplier_sku, '846-ESR10EZPF1R20CT-ND')
        self.assertEqual(label.manufacturer_part_number, 'ESR10EZPF1R20')
        self.assertIsNone(label.customer_part_number)
        self.assertEqual(label.quantity, 100)
        self.assertEqual(label.lot_code, '12508H')
        self.assertEqual(label.date_code, '2231')
        self.assertEqual(label.country_of_origin, 'PH')
        self.assertEqual(label.supplier_sales_order, '10000005')
        self.assertEqual(label.supplier_invoice, '200000006')
        self.assertIsNone(label.customer_purchase_order)
        self.assertEqual(label.warnings, ())

    def test_raw_scanner_capture_with_alt_code_separators(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS + '\r')
        self.assertEqual(label.supplier, Supplier.DIGIKEY)
        self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_WITH_SEPARATORS)
        self.assertEqual(label.supplier_sku, '738-RMCF0805FT51R0CT-ND')
        self.assertEqual(label.manufacturer_part_number, 'RMCF0805FT51R0')
        self.assertIsNone(label.customer_part_number)
        self.assertEqual(label.quantity, 100)
        self.assertEqual(label.date_code, '2222')
        self.assertEqual(label.lot_code, 'R182005010R')
        self.assertEqual(label.country_of_origin, 'CN')
        self.assertEqual(label.supplier_sales_order, '10000001')
        self.assertEqual(label.supplier_invoice, '200000002')
        self.assertEqual(label.data_identifier_fields[-1].value, '0' * 63)
        self.assertEqual(label.warnings, ())

    def test_inventree_capture_with_p_and_1p(self):
        label = decode_scanned_barcode(payloads.INVENTREE_DIGIKEY_LM358)
        self.assertEqual(label.supplier_sku, '296-LM358BIDDFRCT-ND')
        self.assertEqual(label.manufacturer_part_number, 'LM358BIDDFR')
        self.assertEqual(label.quantity, 10)

    def test_inventree_capture_with_only_30p_has_sku_but_no_manufacturer_part_number(self):
        label = decode_scanned_barcode(payloads.INVENTREE_DIGIKEY_LM358_30P_ONLY)
        self.assertEqual(label.supplier_sku, '296-LM358BIDDFRCT-ND')
        self.assertIsNone(label.manufacturer_part_number)

    def test_customer_part_number_in_p_does_not_become_the_sku(self):
        fields = list(payloads.SITE_ROHM_ESR10_FIELDS)
        fields[0] = 'PMY-RES-1R2'
        label = decode_scanned_barcode('[)>\x1e06\x1d' + '\x1d'.join(fields))
        self.assertEqual(label.supplier_sku, '846-ESR10EZPF1R20CT-ND')
        self.assertEqual(label.customer_part_number, 'MY-RES-1R2')

    def test_customer_part_number_without_30p_leaves_sku_unknown(self):
        label = decode_scanned_barcode('[)>\x1e06\x1dPMY-RES-1R2\x1d1PESR10EZPF1R20\x1dQ5\x1d11ZPICK')
        self.assertIsNone(label.supplier_sku)
        self.assertEqual(label.customer_part_number, 'MY-RES-1R2')
        self.assertTrue(any('customer part number' in warning for warning in label.warnings))

    def test_non_numeric_quantity_is_reported_not_guessed(self):
        label = decode_scanned_barcode(
            payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED.replace('Q100', 'Q1O0')
        )
        self.assertIsNone(label.quantity)
        self.assertTrue(any('Quantity' in warning for warning in label.warnings))

    def test_trailing_enter_does_not_strip_the_record_separator_trailer(self):
        label = decode_scanned_barcode(payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED + '\r\n')
        self.assertEqual(label.data_identifier_fields[-1].identifier, '20Z')

    def test_windows_alt_code_glyphs_are_read_as_separators(self):
        typed = payloads.as_windows_alt_code_glyphs(payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED)
        label = decode_scanned_barcode(typed)
        self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_WITH_SEPARATORS)
        self.assertEqual(label.manufacturer_part_number, 'ESR10EZPF1R20')


class GarbledScanSafetyNetTest(unittest.TestCase):
    """Scans a desynchronized Shift/Alt key garbled: wrong fields become None and the scan is flagged."""

    INTACT = payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS
    SEPARATOR_MODES = {
        'with_separators': lambda payload: payload,
        'separators_lost': payloads.without_separators,
    }

    def decode_in_every_separator_mode(self, garbled_payload):
        return [
            decode_scanned_barcode(typed_as(garbled_payload))
            for typed_as in self.SEPARATOR_MODES.values()
        ]

    def assert_flagged_with_warning(self, label, warning_fragment):
        self.assertTrue(label.scan_is_garbled)
        self.assertTrue(any(warning_fragment in warning for warning in label.warnings), label.warnings)
        self.assertTrue(any('looks garbled' in warning for warning in label.warnings))
        self.assertTrue(label.as_json_dict()['scan_is_garbled'])

    def test_intact_fixtures_are_not_garbled(self):
        intact_payloads = [
            *SiteCapturedDigiKeyScansTest.EXPECTED_FIELDS_BY_PAYLOAD,
            payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED,
            payloads.SITE_DIGIKEY_RMCF_51R0_WITH_SEPARATORS,
            payloads.INVENTREE_DIGIKEY_LM358,
            payloads.INVENTREE_DIGIKEY_LM358_30P_ONLY,
        ]
        for payload in intact_payloads:
            with self.subTest(payload=payload[:40]):
                label = decode_scanned_barcode(payload)
                self.assertFalse(label.scan_is_garbled)
                self.assertFalse(any('looks garbled' in warning for warning in label.warnings))

    def test_truncated_and_character_dropped_site_captures_are_garbled(self):
        for payload in (
            payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL,
            payloads.SITE_DIGIKEY_RMCF_120R_SHIFTED_HEADER_DROPPED_CHARACTERS,
        ):
            self.assertTrue(decode_scanned_barcode(payload).scan_is_garbled)

    def test_shifted_digits_in_lot_code(self):
        for label in self.decode_in_every_separator_mode(self.INTACT.replace('1TR182005010R', '1TR182005010!@Z511*)!')):
            self.assertIsNone(label.lot_code)
            self.assertEqual(label.manufacturer_part_number, 'RMCF0805FT51R0')
            self.assert_flagged_with_warning(label, 'lot code')

    def test_closing_parenthesis_in_manufacturer_part_number_is_not_shown(self):
        for label in self.decode_in_every_separator_mode(self.INTACT.replace('1PRMCF0805FT51R0', '1PR)CF080D')):
            self.assertIsNone(label.manufacturer_part_number)
            self.assert_flagged_with_warning(label, 'manufacturer part number')

    def test_shifted_digit_symbols_at_end_of_manufacturer_part_number(self):
        garbled = self.INTACT.replace('1PRMCF0805FT51R0', '1PRMCF0805FT33RK8830P^$')
        for label in self.decode_in_every_separator_mode(garbled):
            self.assertIsNone(label.manufacturer_part_number)
            self.assert_flagged_with_warning(label, '^')

    def test_balanced_parentheses_in_manufacturer_part_number_are_kept(self):
        typed = self.INTACT.replace('1PRMCF0805FT51R0', '1PRMCF0805FT51R0(A)')
        self.assertEqual(decode_scanned_barcode(typed).manufacturer_part_number, 'RMCF0805FT51R0(A)')

    def test_legitimate_punctuation_in_manufacturer_part_number_is_kept(self):
        typed = payloads.SITE_ROHM_ESR10_WITH_SEPARATORS_RESTORED.replace('1PESR10EZPF1R20', '1PLT1763CS8#PBF')
        label = decode_scanned_barcode(typed)
        self.assertEqual(label.manufacturer_part_number, 'LT1763CS8#PBF')
        self.assertFalse(label.scan_is_garbled)

    def test_sku_with_duplicated_tail(self):
        sku = '738-RMCF0805FT51R0CT-ND'
        garbled = self.INTACT.replace(f'P{sku}', f'P{sku}05FTR0CT-ND')
        for label in self.decode_in_every_separator_mode(garbled):
            self.assertIsNone(label.supplier_sku)
            self.assertTrue(label.scan_is_garbled)

    def test_lowercase_in_sku_is_refused(self):
        garbled = self.INTACT.replace('P738-RMCF0805FT51R0CT-ND', 'P738-RMCF0805FT51r0CT-ND')
        for label in self.decode_in_every_separator_mode(garbled):
            self.assertIsNone(label.supplier_sku)
            self.assert_flagged_with_warning(label, 'DigiKey part number')

    def test_p_and_30p_disagreeing_with_separators(self):
        garbled = self.INTACT.replace('30P738-RMCF0805FT51R0CT-ND', '30P738-RMCF0805FT51R0DKR-ND')
        label = decode_scanned_barcode(garbled)
        self.assertIsNone(label.supplier_sku)
        self.assertIsNone(label.customer_part_number)
        self.assert_flagged_with_warning(label, 'disagree')

    def test_unknown_data_identifier(self):
        label = decode_scanned_barcode(self.INTACT.replace('1K10000001', '7K10000001'))
        self.assert_flagged_with_warning(label, 'unknown data identifiers 7K')

    def test_identifier_repeated_with_different_value_drops_it(self):
        label = decode_scanned_barcode(self.INTACT.replace('Q100', 'Q100' + payloads.GS + 'Q200'))
        self.assertIsNone(label.quantity)
        self.assert_flagged_with_warning(label, 'appears twice')

    def test_truncated_after_manufacturer_part_number(self):
        cut = self.INTACT[: self.INTACT.index(payloads.GS + '30P')]
        for label in self.decode_in_every_separator_mode(cut):
            self.assertIsNone(label.quantity)
            self.assertTrue(label.scan_is_garbled)

    def test_missing_quantity(self):
        for label in self.decode_in_every_separator_mode(self.INTACT.replace(payloads.GS + 'Q100', '')):
            self.assertIsNone(label.quantity)
            self.assertTrue(label.scan_is_garbled)

    def test_non_numeric_quantity_marks_scan_garbled(self):
        label = decode_scanned_barcode(self.INTACT.replace('Q100', 'Q1O0'))
        self.assertIsNone(label.quantity)
        self.assert_flagged_with_warning(label, 'Quantity')

    def test_malformed_date_code_and_country(self):
        label = decode_scanned_barcode(self.INTACT.replace('9D2222', '9D22!2').replace('4LCN', '4Lc9'))
        self.assertIsNone(label.date_code)
        self.assertIsNone(label.country_of_origin)
        self.assert_flagged_with_warning(label, 'date code')
        self.assert_flagged_with_warning(label, 'country of origin')

    def test_manufacturer_part_number_missing_from_sku_is_only_informational(self):
        label = decode_scanned_barcode(self.INTACT.replace('1PRMCF0805FT51R0', '1PRMCN0805FK'))
        self.assertEqual(label.manufacturer_part_number, 'RMCN0805FK')
        self.assertFalse(label.scan_is_garbled)
        self.assertTrue(any('does not appear inside' in warning for warning in label.warnings))

    def test_sku_without_embedded_manufacturer_part_number_gets_no_warning(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_KEMET_C1206)
        self.assertFalse(any('does not appear inside' in warning for warning in label.warnings))


class BacktickSeparatedScanTest(unittest.TestCase):
    """NETUM C750 configured never to press Alt: control characters dropped, every GS typed as a backtick."""

    CAPTURE = payloads.SITE_DIGIKEY_RMCF_33R0_BACKTICK_SEPARATORS

    def test_capture_decodes_with_no_warnings(self):
        label = decode_scanned_barcode(self.CAPTURE + '\r')
        self.assertEqual(label.supplier, Supplier.DIGIKEY)
        self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_WITH_SEPARATORS)
        self.assertEqual(label.supplier_sku, 'RMCF0805FT33R0CT-ND')
        self.assertEqual(label.manufacturer_part_number, 'RMCF0805FT33R0')
        self.assertEqual(label.quantity, 100)
        self.assertEqual(label.lot_code, 'E2243101460')
        self.assertEqual(label.date_code, '2250')
        self.assertEqual(label.country_of_origin, 'TW')
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.warnings, ())

    def test_other_site_label_in_backtick_form(self):
        label = decode_scanned_barcode(payloads.SITE_DIGIKEY_RMCF_51R0_BACKTICK_SEPARATORS)
        self.assertEqual(label.supplier_sku, '738-RMCF0805FT51R0CT-ND')
        self.assertEqual(label.lot_code, 'R182005010R')
        self.assertEqual(label.warnings, ())

    def test_backtick_standing_in_for_the_record_separator_is_accepted(self):
        label = decode_scanned_barcode(self.CAPTURE.replace('[)>06', '[)>`06', 1))
        self.assertEqual(label.manufacturer_part_number, 'RMCF0805FT33R0')
        self.assertEqual(label.warnings, ())

    def test_garbled_backtick_capture_is_still_caught(self):
        label = decode_scanned_barcode(self.CAPTURE.replace('`1TE2243101460', '`1TE22431!@Z511*)!'))
        self.assertIsNone(label.lot_code)
        self.assertTrue(label.scan_is_garbled)
        self.assertTrue(any('looks garbled' in warning for warning in label.warnings))

    def test_backtick_is_not_a_separator_outside_such_an_envelope(self):
        for typed in ('[)>06PRMCF0805FT33R0CT-ND`1PRMCF0805FT33R0', 'PRMCF`0805', '[)>05`PX`Q1'):
            with self.subTest(typed=typed):
                try:
                    label = decode_scanned_barcode(typed)
                except UnrecognizedBarcodeError:
                    continue
                self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_SEPARATORS_LOST)
                self.assertIn('`', label.raw_barcode)

    def test_manual_entry_with_backtick_is_not_reinterpreted(self):
        label = label_from_manually_entered_sku(Supplier.DIGIKEY, '[)>06`ABC`DEF-ND')
        self.assertEqual(label.supplier_sku, '[)>06`ABC`DEF-ND')


class DigiKeyYymmddDateCodeTest(unittest.TestCase):
    """Picked labels whose manufacturer date code in 9D is six-digit YYMMDD, not YYWW, once refused as garbled."""

    EXPECTED_FIELDS_BY_LABEL_FIELDS = {
        payloads.SITE_DIGIKEY_PANASONIC_ERJ_6DQFR82V_FIELDS: (
            'P19306CT-ND', 'ERJ-6DQFR82V', '230928', '5484688639', 'JP'
        ),
        payloads.SITE_DIGIKEY_SAMSUNG_CL21C101_FIELDS: (
            '1276-1261-1-ND', 'CL21C101JCANNNC', '240613', 'BK3ST1X', 'CN'
        ),
        payloads.SITE_DIGIKEY_SAMSUNG_CL21C102_FIELDS: (
            '1276-2981-1-ND', 'CL21C102JCFNNNE', '240419', 'AK3UP4Y', 'PH'
        ),
    }
    SEPARATOR_MODES = {
        'backtick': (payloads.as_backtick_separated, BarcodeFormat.ISO15434_WITH_SEPARATORS),
        'group_separator': (payloads.as_group_separated, BarcodeFormat.ISO15434_WITH_SEPARATORS),
        'separators_lost': (
            lambda fields: payloads.without_separators(payloads.as_group_separated(fields)),
            BarcodeFormat.ISO15434_SEPARATORS_LOST,
        ),
    }

    def test_every_label_decodes_in_every_separator_mode_and_is_not_garbled(self):
        for label_fields, expected in self.EXPECTED_FIELDS_BY_LABEL_FIELDS.items():
            sku, manufacturer_part_number, date_code, lot_code, country = expected
            for mode_name, (typed_as, expected_format) in self.SEPARATOR_MODES.items():
                with self.subTest(sku=sku, mode=mode_name):
                    label = decode_scanned_barcode(typed_as(label_fields))
                    self.assertEqual(label.barcode_format, expected_format)
                    self.assertEqual(label.supplier_sku, sku)
                    self.assertEqual(label.manufacturer_part_number, manufacturer_part_number)
                    self.assertEqual(label.quantity, 100)
                    self.assertEqual(label.date_code, date_code)
                    self.assertEqual(label.lot_code, lot_code)
                    self.assertEqual(label.country_of_origin, country)
                    self.assertFalse(label.scan_is_garbled, label.warnings)
                    self.assertFalse(any('date code' in warning for warning in label.warnings), label.warnings)

    def test_backtick_labels_have_only_the_expected_soft_warning(self):
        panasonic = decode_scanned_barcode(
            payloads.as_backtick_separated(payloads.SITE_DIGIKEY_PANASONIC_ERJ_6DQFR82V_FIELDS)
        )
        self.assertEqual(len(panasonic.warnings), 1)
        self.assertIn('does not appear inside the DigiKey part number', panasonic.warnings[0])
        for samsung_fields in (
            payloads.SITE_DIGIKEY_SAMSUNG_CL21C101_FIELDS,
            payloads.SITE_DIGIKEY_SAMSUNG_CL21C102_FIELDS,
        ):
            self.assertEqual(decode_scanned_barcode(payloads.as_backtick_separated(samsung_fields)).warnings, ())

    def test_date_code_is_kept_as_raw_text_in_the_json(self):
        label = decode_scanned_barcode(
            payloads.as_backtick_separated(payloads.SITE_DIGIKEY_SAMSUNG_CL21C101_FIELDS)
        )
        self.assertEqual(label.as_json_dict()['date_code'], '240613')

    def test_digit_shifted_to_a_symbol_inside_the_date_code_is_still_garbled(self):
        garbled_fields = tuple(
            each.replace('9D230928', '9D23)(28') for each in payloads.SITE_DIGIKEY_PANASONIC_ERJ_6DQFR82V_FIELDS
        )
        for mode_name, (typed_as, _) in self.SEPARATOR_MODES.items():
            with self.subTest(mode=mode_name):
                label = decode_scanned_barcode(typed_as(garbled_fields))
                self.assertIsNone(label.date_code)
                self.assertTrue(label.scan_is_garbled)
                self.assertTrue(any('looks garbled' in warning for warning in label.warnings))
                self.assertTrue(any('date code (9D)' in warning and ')(' in warning for warning in label.warnings))


class TiPlusSuffixDateCodeTest(unittest.TestCase):
    """A TI date code like 2325+5 (YYWW, then + and a digit) once marked the whole scan garbled."""

    SEPARATOR_MODES = DigiKeyYymmddDateCodeTest.SEPARATOR_MODES

    def test_the_label_decodes_in_every_separator_mode_and_is_not_garbled(self):
        for mode_name, (typed_as, expected_format) in self.SEPARATOR_MODES.items():
            with self.subTest(mode=mode_name):
                label = decode_scanned_barcode(typed_as(payloads.TI_PLUS_SUFFIX_DATE_CODE_TCAN332DR_FIELDS))
                self.assertEqual(label.barcode_format, expected_format)
                self.assertEqual(
                    (label.supplier_sku, label.manufacturer_part_number, label.quantity, label.date_code),
                    ('296-43711-1-ND', 'TCAN332DR', 10, '2325+5'),
                )
                self.assertFalse(label.scan_is_garbled, label.warnings)
                self.assertFalse(any('date code' in warning for warning in label.warnings), label.warnings)

    def test_a_shifted_digit_symbol_in_the_date_code_is_still_garbled(self):
        for date_code in ('23#5', '2325+%', '2325!5', '2325\x075'):
            with self.subTest(date_code=date_code):
                fields = tuple(
                    '9D' + date_code if each.startswith('9D') else each
                    for each in payloads.TI_PLUS_SUFFIX_DATE_CODE_TCAN332DR_FIELDS
                )
                label = decode_scanned_barcode(payloads.as_backtick_separated(fields))
                self.assertTrue(label.scan_is_garbled)
                self.assertIsNone(label.date_code)


class UnderscoreDigiKeyPartNumberTest(unittest.TestCase):
    """Panjit's 3757-P4SMAJ70A_R1_00001CT-ND has DigiKey's real underscores, and the label has no date code or lot."""

    SEPARATOR_MODES = DigiKeyYymmddDateCodeTest.SEPARATOR_MODES
    FIELDS = payloads.PANJIT_UNDERSCORE_SKU_WITHOUT_DATE_AND_LOT_FIELDS

    def fields_with(self, identifier_prefix, value):
        return tuple(identifier_prefix + value if each.startswith(identifier_prefix) else each for each in self.FIELDS)

    def test_the_label_decodes_in_every_separator_mode_and_is_not_garbled(self):
        for mode_name, (typed_as, expected_format) in self.SEPARATOR_MODES.items():
            with self.subTest(mode=mode_name):
                label = decode_scanned_barcode(typed_as(self.FIELDS))
                self.assertEqual(label.barcode_format, expected_format)
                self.assertEqual(
                    (label.supplier_sku, label.manufacturer_part_number, label.quantity),
                    ('3757-P4SMAJ70A_R1_00001CT-ND', 'P4SMAJ70A_R1_00001', 5),
                )
                self.assertIsNone(label.date_code)
                self.assertIsNone(label.lot_code)
                self.assertFalse(label.scan_is_garbled, label.warnings)
                self.assertFalse(any('"_"' in warning for warning in label.warnings), label.warnings)

    def test_an_underscore_the_mpn_does_not_account_for_is_a_soft_warning(self):
        fields = tuple(
            '30P3757-P4SMAJ70A_R1-00001CT-ND' if each.startswith('30P') else
            'P3757-P4SMAJ70A_R1-00001CT-ND' if each.startswith('P') else each
            for each in self.fields_with('1P', 'P4SMAJ70A-R1-00001')
        )
        label = decode_scanned_barcode(payloads.as_backtick_separated(fields))
        self.assertEqual(label.supplier_sku, '3757-P4SMAJ70A_R1-00001CT-ND')
        self.assertFalse(label.scan_is_garbled, label.warnings)
        self.assertTrue(any('"_"' in warning for warning in label.warnings), label.warnings)

    def test_a_shift_desync_elsewhere_is_still_garbled(self):
        for identifier_prefix, desynchronized_value in (('Q', '%'), ('4L', 'C^'), ('1P', 'P$SMAJ70A_R1_00001')):
            with self.subTest(field=identifier_prefix, value=desynchronized_value):
                label = decode_scanned_barcode(
                    payloads.as_backtick_separated(self.fields_with(identifier_prefix, desynchronized_value))
                )
                self.assertTrue(label.scan_is_garbled, label.warnings)

    def test_a_shifted_symbol_in_the_digikey_part_number_is_still_garbled(self):
        fields = tuple(
            each.replace('3757-', '3757_').replace('70A', '7)A') if each.startswith(('P', '30P')) else each
            for each in self.FIELDS
        )
        label = decode_scanned_barcode(payloads.as_backtick_separated(fields))
        self.assertTrue(label.scan_is_garbled, label.warnings)
        self.assertIsNone(label.supplier_sku)


class DateCodeFormTest(unittest.TestCase):
    """Manufacturer date codes vary; only unprintable characters mark a scan garbled."""

    INTACT_FIELDS = payloads.SITE_DIGIKEY_SAMSUNG_CL21C101_FIELDS

    def decoded_with_date_code(self, date_code):
        fields = tuple('9D' + date_code if each.startswith('9D') else each for each in self.INTACT_FIELDS)
        return decode_scanned_barcode(payloads.as_backtick_separated(fields))

    def test_recognized_forms(self):
        expected_form_by_date_code = {
            '2250': 'YYWW',
            '2401': 'YYWW',
            '2453': 'YYWW',
            '230928': 'YYMMDD',
            '240229': 'YYMMDD',
            '202415': 'YYYYWW',
            '20240613': 'YYYYMMDD',
            '2345A': 'YYWW followed by a letter',
            '2325+5': 'YYWW followed by + and one or two digits',
            '2325+12': 'YYWW followed by + and one or two digits',
        }
        for date_code, form_name in expected_form_by_date_code.items():
            with self.subTest(date_code=date_code):
                self.assertEqual(recognized_date_code_form(date_code), form_name)
                label = self.decoded_with_date_code(date_code)
                self.assertEqual(label.date_code, date_code)
                self.assertFalse(label.scan_is_garbled)
                self.assertFalse(any('date code' in warning for warning in label.warnings), label.warnings)

    def test_unusual_printable_codes_are_kept_with_a_soft_warning(self):
        for date_code in ('2460', '2400', '230230', '23092', 'AK3UP4Y', 'B2-45', '2024/06', '2360+5', '2325+123', '+2325'):
            with self.subTest(date_code=date_code):
                self.assertIsNone(recognized_date_code_form(date_code))
                label = self.decoded_with_date_code(date_code)
                self.assertEqual(label.date_code, date_code)
                self.assertFalse(label.scan_is_garbled)
                self.assertTrue(
                    any(f'"{date_code}" is not in a common form' in warning for warning in label.warnings),
                    label.warnings,
                )

    def test_unprintable_characters_mark_the_scan_garbled(self):
        for date_code in ('24@6', '2#0613', '24^%', '2406\x0713', '24 06'):
            with self.subTest(date_code=date_code):
                label = self.decoded_with_date_code(date_code)
                self.assertIsNone(label.date_code)
                self.assertTrue(label.scan_is_garbled)

    def test_ten_d_date_code_is_read_when_nine_d_is_absent(self):
        fields = tuple('10D240613' if each.startswith('9D') else each for each in self.INTACT_FIELDS)
        label = decode_scanned_barcode(payloads.as_backtick_separated(fields))
        self.assertEqual(label.date_code, '240613')
        self.assertFalse(label.scan_is_garbled)


class DigiKeyPartNumberOnlyTest(unittest.TestCase):
    def test_one_dimensional_part_number_barcode(self):
        label = decode_scanned_barcode('846-ESR10EZPF1R20CT-ND\r')
        self.assertEqual(label.barcode_format, BarcodeFormat.SUPPLIER_SKU_ONLY)
        self.assertEqual(label.supplier_sku, '846-ESR10EZPF1R20CT-ND')
        self.assertIsNone(label.manufacturer_part_number)
        self.assertIsNone(label.quantity)


class NotYetSupportedScanTest(unittest.TestCase):
    def test_empty_scan(self):
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode('\r\n')

    def test_mouser_2d_label(self):
        with self.assertRaisesRegex(UnrecognizedBarcodeError, 'not a DigiKey label'):
            decode_scanned_barcode(payloads.INVENTREE_MOUSER_MC34063)

    def test_mouser_part_number_barcode(self):
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode(payloads.SITE_MOUSER_PART_NUMBER_ONLY)

    def test_lcsc_label(self):
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode(payloads.SITE_LCSC)

    def test_unsupported_iso15434_format(self):
        with self.assertRaisesRegex(UnrecognizedBarcodeError, 'format "05"'):
            decode_scanned_barcode('[)>\x1e05\x1dP123')

    def test_bare_quantity_barcode(self):
        with self.assertRaises(UnrecognizedBarcodeError):
            decode_scanned_barcode('100')


class ManualEntryTest(unittest.TestCase):
    def test_manual_digikey_sku(self):
        label = label_from_manually_entered_sku(Supplier.DIGIKEY, '  846-ESR10EZPF1R20CT-ND ')
        self.assertEqual(label.supplier_sku, '846-ESR10EZPF1R20CT-ND')
        self.assertEqual(label.barcode_format, BarcodeFormat.MANUAL_ENTRY)
        self.assertEqual(label.warnings, ())

    def test_manual_mouser_sku_is_accepted_ahead_of_mouser_barcode_support(self):
        label = label_from_manually_entered_sku(Supplier.MOUSER, '595-TCAN332DR')
        self.assertEqual(label.supplier, Supplier.MOUSER)
        self.assertEqual(label.supplier_sku, '595-TCAN332DR')

    def test_manual_digikey_sku_without_nd_suffix_warns(self):
        label = label_from_manually_entered_sku(Supplier.DIGIKEY, 'ESR10EZPF1R20')
        self.assertTrue(label.warnings)

    def test_manual_blank_sku(self):
        with self.assertRaises(UnrecognizedBarcodeError):
            label_from_manually_entered_sku(Supplier.LCSC, '   ')


if __name__ == '__main__':
    unittest.main()


class DigiKeyPrepackLabelTest(unittest.TestCase):
    """Prepack bags: 11Z is PREPACK, J/14Z/15Z appear, and P is the DigiKey part number because 30P is absent."""

    CAPTURE = payloads.SITE_DIGIKEY_YAGEO_PREPACK_BACKTICK_SEPARATORS

    def test_prepack_label_decodes_and_is_not_garbled(self):
        label = decode_scanned_barcode(self.CAPTURE + '\r')
        self.assertEqual(label.supplier, Supplier.DIGIKEY)
        self.assertEqual(label.supplier_sku, 'YAG4099CT-ND')
        self.assertEqual(label.manufacturer_part_number, 'PU5931FKNPA0U5L')
        self.assertEqual(label.quantity, 5)
        self.assertEqual(label.lot_code, '18K2430282')
        self.assertEqual(label.date_code, '2135')
        self.assertEqual(label.country_of_origin, 'TW')
        self.assertIsNone(label.customer_part_number)
        self.assertIsNone(label.supplier_sales_order)
        self.assertIsNone(label.supplier_invoice)
        self.assertFalse(label.scan_is_garbled)
        self.assertFalse(any('garbled' in warning for warning in label.warnings))

    def test_unknown_pick_marker_value_is_still_garbled(self):
        label = decode_scanned_barcode(self.CAPTURE.replace('11ZPREPACK', '11ZPREPA%K'))
        self.assertTrue(label.scan_is_garbled)

    def test_unknown_identifier_is_still_garbled(self):
        label = decode_scanned_barcode(self.CAPTURE.replace('`15Z1.0.1', '`16Z1.0.1'))
        self.assertTrue(label.scan_is_garbled)
