"""Mouser bag labels (ISO/IEC 15434 format 06) decode to the manufacturer part number, quantity and manufacturer, with
P and 1P kept apart. Every order, line, sales order and lot is a dummy (barcode_payloads.mouser_label_fields)."""

import unittest

from bingoblin.scanner.identify import decode_scanned_barcode
from bingoblin.scanner.mouser import SEPARATORS_LOST_MESSAGE, mouser_order_line_of
from bingoblin.scanner.scanned_label import BarcodeFormat, Supplier, UnrecognizedBarcodeError
from bingoblin.tests import barcode_payloads as payloads


class EightMouserBagShapesTest(unittest.TestCase):
    def test_each_bag_decodes_to_its_mpn_quantity_and_manufacturer_unflagged(self):
        for barcode, (mpn, quantity, manufacturer, country, date_code, lot) in zip(
            payloads.MOUSER_BAGS_BACKTICK_SEPARATED, payloads.MOUSER_LABEL_SHAPES
        ):
            with self.subTest(mpn=mpn, quantity=quantity):
                label = decode_scanned_barcode(barcode)
                self.assertEqual(label.supplier, Supplier.MOUSER)
                self.assertEqual(label.barcode_format, BarcodeFormat.ISO15434_WITH_SEPARATORS)
                self.assertEqual(label.manufacturer_part_number, mpn)
                self.assertEqual(label.quantity, quantity)
                self.assertEqual(label.manufacturer_name, manufacturer)
                self.assertEqual(label.country_of_origin, country)
                self.assertEqual(label.date_code, date_code)
                self.assertEqual(label.lot_code, lot)
                self.assertFalse(label.scan_is_garbled, label.warnings)
                self.assertEqual(label.warnings, ())
                self.assertIsNone(label.supplier_sku)
                self.assertEqual(label.customer_purchase_order, payloads.DUMMY_MOUSER_PURCHASE_ORDER)
                self.assertEqual(label.supplier_sales_order, payloads.DUMMY_MOUSER_SALES_ORDER)
                self.assertEqual(mouser_order_line_of(label), payloads.DUMMY_MOUSER_ORDER_LINE)

    def test_manufacturer_name_with_spaces_and_period_and_mpn_with_hash_are_kept_verbatim(self):
        label = decode_scanned_barcode(payloads.MOUSER_LTC2865)
        self.assertEqual(label.manufacturer_name, 'Analog Devices Inc.')
        self.assertEqual(label.manufacturer_part_number, 'LTC2865IDE#PBF')
        self.assertFalse(label.scan_is_garbled)

    def test_group_separated_and_backtick_separated_scans_agree(self):
        backtick = decode_scanned_barcode(payloads.MOUSER_BAGS_BACKTICK_SEPARATED[1])
        group = decode_scanned_barcode(payloads.MOUSER_TCAN332DR)
        self.assertEqual(
            (backtick.manufacturer_part_number, backtick.quantity, backtick.manufacturer_name),
            (group.manufacturer_part_number, group.quantity, group.manufacturer_name),
        )

    def test_inventree_sample_mouser_label_decodes(self):
        label = decode_scanned_barcode(payloads.INVENTREE_MOUSER_MC34063)
        self.assertEqual(label.supplier, Supplier.MOUSER)
        self.assertEqual((label.manufacturer_part_number, label.quantity, label.manufacturer_name), ('MC34063ADR', 3, 'TI'))


class MouserPartNumberFieldTest(unittest.TestCase):
    def fields_with(self, *extra):
        fields = payloads.mouser_label_fields(*payloads.MOUSER_LABEL_SHAPES[1])
        return payloads.as_group_separated((*extra, *fields))

    def test_p_in_mouser_form_is_the_mouser_part_number_and_1p_stays_the_mpn(self):
        label = decode_scanned_barcode(self.fields_with('P595-TCAN332DR'))
        self.assertEqual(label.supplier_sku, '595-TCAN332DR')
        self.assertEqual(label.manufacturer_part_number, 'TCAN332DR')
        self.assertIsNone(label.customer_part_number)

    def test_p_in_another_form_is_the_customers_part_number(self):
        label = decode_scanned_barcode(self.fields_with('PMY-CAN-PHY'))
        self.assertIsNone(label.supplier_sku)
        self.assertEqual(label.customer_part_number, 'MY-CAN-PHY')
        self.assertEqual(label.manufacturer_part_number, 'TCAN332DR')


class GarbledMouserScanTest(unittest.TestCase):
    def test_unknown_identifier_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR.replace('\x1dQ2', '\x1dQ2\x1d7QX'))
        self.assertTrue(label.scan_is_garbled)

    def test_missing_quantity_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.MOUSER_TCAN332DR.replace('\x1dQ2', ''))
        self.assertTrue(label.scan_is_garbled)

    def test_scan_without_separators_is_refused(self):
        with self.assertRaisesRegex(UnrecognizedBarcodeError, 'without its field separators'):
            decode_scanned_barcode(payloads.without_separators(payloads.MOUSER_TCAN332DR))
        self.assertIn('GS', SEPARATORS_LOST_MESSAGE)

    def test_a_label_that_is_neither_digikey_nor_mouser_is_refused(self):
        with self.assertRaisesRegex(UnrecognizedBarcodeError, 'neither a DigiKey nor a Mouser label'):
            decode_scanned_barcode(payloads.as_group_separated(('1PTCAN332DR', 'Q2')))


class LegacyHeaderBacktickSeparatedMouserLabelTest(unittest.TestCase):
    """Some Mouser labels start '>[)>' instead of '[)>'; the scanner types every GS as a backtick."""

    def legacy_backtick_scan(self, *label_shape_fields):
        return '>' + payloads.as_backtick_separated(payloads.mouser_label_fields(*label_shape_fields))

    def test_legacy_header_backtick_label_decodes_like_the_plain_header_one(self):
        shape = payloads.MOUSER_LABEL_SHAPES[2]
        legacy = decode_scanned_barcode(self.legacy_backtick_scan(*shape))
        plain = decode_scanned_barcode(payloads.as_backtick_separated(payloads.mouser_label_fields(*shape)))
        self.assertEqual(legacy.supplier, Supplier.MOUSER)
        self.assertEqual(legacy.barcode_format, BarcodeFormat.ISO15434_WITH_SEPARATORS)
        self.assertEqual(
            (legacy.manufacturer_part_number, legacy.quantity, legacy.manufacturer_name, legacy.date_code, legacy.lot_code),
            (plain.manufacturer_part_number, plain.quantity, plain.manufacturer_name, plain.date_code, plain.lot_code),
        )
        self.assertFalse(legacy.scan_is_garbled, legacy.warnings)

    def test_label_with_date_code_and_a_lot_containing_a_dot(self):
        label = decode_scanned_barcode(
            self.legacy_backtick_scan('LTC2865IDE#PBF', 455, 'Analog Devices Inc.', 'MY', '2111', '1234567.8')
        )
        self.assertEqual(label.supplier, Supplier.MOUSER)
        self.assertEqual(label.date_code, '2111')
        self.assertEqual(label.lot_code, '1234567.8')
        self.assertEqual(label.manufacturer_part_number, 'LTC2865IDE#PBF')
        self.assertEqual(label.manufacturer_name, 'Analog Devices Inc.')
        self.assertFalse(label.scan_is_garbled, label.warnings)

    def test_every_dummy_bag_shape_decodes_in_legacy_backtick_form(self):
        for shape in payloads.MOUSER_LABEL_SHAPES:
            with self.subTest(mpn=shape[0]):
                label = decode_scanned_barcode(self.legacy_backtick_scan(*shape))
                self.assertEqual(label.manufacturer_part_number, shape[0])
                self.assertEqual(label.quantity, shape[1])
