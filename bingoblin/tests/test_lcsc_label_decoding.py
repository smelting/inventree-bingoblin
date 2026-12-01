"""LCSC QR label decoding, including the shapes a keyboard-wedge scanner with Shift out of step produces.

Every order and pick number here is a dummy; real labels carry the customer's own.
"""

import unittest

from bingoblin.scanner.identify import decode_scanned_barcode, label_from_manually_entered_sku
from bingoblin.scanner.lcsc import lcsc_bag_id_of, lcsc_pick_batch_of
from bingoblin.scanner.scanned_label import BarcodeFormat, Supplier, UnrecognizedBarcodeError
from bingoblin.tests import barcode_payloads as payloads

LABEL_WITH_EVERY_KNOWN_KEY = (
    '{pbn:PICK0000000002,on:SO00000000002,pc:C1525,pm:CL05B104KO5NNNC,qty:100,mc:,cc:1,pdi:10000002,'
    'hp:0,wc:ZH}'
)


class IntactLcscLabelTest(unittest.TestCase):
    def test_site_label_fields(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC + '\r\n')
        self.assertEqual(label.supplier, Supplier.LCSC)
        self.assertEqual(label.barcode_format, BarcodeFormat.LCSC_QR_CODE)
        self.assertEqual(label.supplier_sku, 'C17168')
        self.assertEqual(label.manufacturer_part_number, '0402WGF0000TCE')
        self.assertEqual(label.quantity, 10000)
        self.assertEqual(label.supplier_sales_order, 'SO00000000001')
        self.assertEqual(lcsc_pick_batch_of(label), 'PICK0000000001')
        self.assertIsNone(label.lot_code)
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.warnings, ())
        self.assertEqual(
            [(each.identifier, each.value) for each in label.data_identifier_fields],
            [
                ('pbn', 'PICK0000000001'),
                ('on', 'SO00000000001'),
                ('pc', 'C17168'),
                ('pm', '0402WGF0000TCE'),
                ('qty', '10000'),
                ('mc', ''),
                ('cc', '1'),
                ('pdi', '10000001'),
            ],
        )

    def test_hp_and_wc_keys_are_known(self):
        label = decode_scanned_barcode(LABEL_WITH_EVERY_KNOWN_KEY)
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.warnings, ())
        self.assertEqual(label.supplier_sku, 'C1525')

    def test_only_the_part_number_is_required(self):
        label = decode_scanned_barcode('{pc:C17168}')
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.supplier_sku, 'C17168')
        self.assertIsNone(label.manufacturer_part_number)
        self.assertIsNone(label.quantity)
        self.assertIsNone(lcsc_pick_batch_of(label))

    def test_comma_inside_a_manufacturer_part_number_survives(self):
        label = decode_scanned_barcode('{pc:C17168,pm:AB-12,5X,qty:10}')
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.manufacturer_part_number, 'AB-12,5X')
        self.assertEqual(label.quantity, 10)

    def test_unknown_key_is_kept_with_a_warning(self):
        label = decode_scanned_barcode('{pc:C17168,pm:0402WGF0000TCE,qty:10,zz:7}')
        self.assertFalse(label.scan_is_garbled)
        self.assertIn('zz', label.warnings[0])
        self.assertIn(('zz', '7'), [(each.identifier, each.value) for each in label.data_identifier_fields])

    def test_same_key_twice_with_the_same_value_is_fine(self):
        label = decode_scanned_barcode('{pc:C17168,qty:10,pc:C17168}')
        self.assertFalse(label.scan_is_garbled)


class RealLcscLabelTest(unittest.TestCase):
    """The bench's real LCSC labels (order, pick and bag numbers replaced by dummies)."""

    EXPECTED_PART_NUMBER_MPN_AND_QUANTITY = [
        ('C25105', '0402WGF330JTCE', 10000),
        ('C17168', '0402WGF0000TCE', 10000),
        ('C1592', 'CL10A105KO8NNNC', 1000),
        ('C15195', 'CL05B103KB5NNNC', 2000),
        ('C307331', 'CL05B104KB54PNC', 1500),
        ('C307342', 'CL05C220JB51PNC', 500),
        ('C307339', 'CL05B473KB5VPNC', 1000),
        ('C17819', '0805W8F7502T5E', 1000),
    ]

    def test_every_real_label_decodes_clean(self):
        labels = [decode_scanned_barcode(each + '\r\n') for each in payloads.SITE_LCSC_BAGS]
        self.assertEqual(
            [(each.supplier_sku, each.manufacturer_part_number, each.quantity) for each in labels],
            self.EXPECTED_PART_NUMBER_MPN_AND_QUANTITY,
        )
        for label in labels:
            self.assertEqual(label.barcode_format, BarcodeFormat.LCSC_QR_CODE, label.raw_barcode)
            self.assertFalse(label.scan_is_garbled, label.raw_barcode)
            self.assertEqual(label.warnings, (), label.raw_barcode)

    def test_sales_orders_of_both_prefixes_and_pick_batches_are_read(self):
        labels = [decode_scanned_barcode(each) for each in payloads.SITE_LCSC_BAGS]
        self.assertEqual(labels[0].supplier_sales_order, 'GB0000000011')
        self.assertEqual(labels[1].supplier_sales_order, 'SO00000000012')
        self.assertEqual(lcsc_pick_batch_of(labels[5]), 'PICK0000000016')

    def test_bags_sharing_an_order_and_pick_batch_have_their_own_bag_id(self):
        labels = [decode_scanned_barcode(each) for each in payloads.SITE_LCSC_BAGS]
        self.assertEqual(
            (labels[1].supplier_sales_order, lcsc_pick_batch_of(labels[1])),
            (labels[3].supplier_sales_order, lcsc_pick_batch_of(labels[3])),
        )
        self.assertEqual([lcsc_bag_id_of(each) for each in labels], [f'1000000{n}' for n in range(11, 19)])

    def test_hp_null_is_kept_verbatim_and_is_no_error(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC_BAGS[5])
        fields = {each.identifier: each.value for each in label.data_identifier_fields}
        self.assertEqual(fields['hp'], 'null')
        self.assertEqual(fields['wc'], 'ZH')
        self.assertEqual(fields['mc'], '')
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.warnings, ())

    def test_older_labels_without_hp_and_wc_are_complete(self):
        fields = {each.identifier for each in decode_scanned_barcode(payloads.SITE_LCSC_BAGS[1]).data_identifier_fields}
        self.assertNotIn('hp', fields)
        self.assertNotIn('wc', fields)

    def test_a_label_without_pdi_has_no_bag_id(self):
        self.assertIsNone(lcsc_bag_id_of(decode_scanned_barcode('{pbn:PICK0000000001,pc:C17168,qty:10}')))

    def test_shifted_characters_in_the_bag_id_mark_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('pdi:10000001', 'pdi:!))))))!'))
        self.assertTrue(label.scan_is_garbled)


class ReelOneDimensionalCodeTest(unittest.TestCase):
    """The X and AL codes on an LCSC reel without a QR code are reel codes, never part numbers."""

    def test_reel_codes_are_refused_as_not_a_supplier_label_with_lcsc_suggested(self):
        for code in (payloads.LCSC_REEL_X_CODE, payloads.LCSC_REEL_AL_CODE):
            with self.assertRaises(UnrecognizedBarcodeError) as raised:
                decode_scanned_barcode(code + '\r\n')
            self.assertIn('This barcode is not a supplier label; type the part number', str(raised.exception))
            self.assertTrue(raised.exception.not_a_supplier_label)
            self.assertIs(raised.exception.suggested_manual_supplier, Supplier.LCSC)

    def test_other_short_codes_suggest_no_supplier(self):
        for code in ('100', 'X1234', 'AL1000001', 'C17168', '595-TCAN332DR'):
            with self.assertRaises(UnrecognizedBarcodeError) as raised:
                decode_scanned_barcode(code)
            self.assertTrue(raised.exception.not_a_supplier_label, code)
            self.assertIsNone(raised.exception.suggested_manual_supplier, code)

    def test_a_digikey_part_number_barcode_is_still_read(self):
        self.assertEqual(decode_scanned_barcode('296-1395-5-ND').supplier, Supplier.DIGIKEY)


class ShiftOutOfStepLcscLabelTest(unittest.TestCase):
    """Structure characters are mapped back only when that reading is unambiguous; values are never repaired."""

    def test_square_brackets_are_read_as_braces_with_a_warning(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('{', '[').replace('}', ']'))
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.supplier_sku, 'C17168')
        self.assertIn('square brackets', label.warnings[0])

    def test_semicolons_are_read_as_colons_with_a_warning(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace(':', ';'))
        self.assertFalse(label.scan_is_garbled)
        self.assertEqual(label.supplier_sku, 'C17168')
        self.assertEqual(label.manufacturer_part_number, '0402WGF0000TCE')
        self.assertEqual(label.quantity, 10000)
        self.assertEqual(len(label.warnings), 1)
        self.assertIn('semicolon', label.warnings[0])

    def test_upper_case_keys_mark_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('pc:', 'PC:').replace('pm:', 'PM:'))
        self.assertTrue(label.scan_is_garbled)
        self.assertIn('garbled', label.warnings[0])

    def test_less_than_sign_for_a_comma_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace(',pm:', '<pm:'))
        self.assertTrue(label.scan_is_garbled)

    def test_lower_case_part_number_letter_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('pc:C17168', 'pc:c17168'))
        self.assertTrue(label.scan_is_garbled)
        self.assertIsNone(label.supplier_sku)

    def test_shifted_digits_in_the_part_number_mark_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('pc:C17168', 'pc:C!&!^*'))
        self.assertTrue(label.scan_is_garbled)
        self.assertIsNone(label.supplier_sku)

    def test_shifted_characters_in_the_manufacturer_part_number_mark_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('0402WGF0000TCE', ')$)@WGF0000TCE'))
        self.assertTrue(label.scan_is_garbled)
        self.assertIsNone(label.manufacturer_part_number)

    def test_shifted_quantity_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC.replace('qty:10000', 'qty:!0000'))
        self.assertTrue(label.scan_is_garbled)
        self.assertIsNone(label.quantity)

    def test_zero_quantity_marks_the_scan_garbled(self):
        label = decode_scanned_barcode('{pc:C17168,qty:0}')
        self.assertTrue(label.scan_is_garbled)

    def test_missing_closing_brace_marks_the_scan_garbled(self):
        label = decode_scanned_barcode(payloads.SITE_LCSC[:-1])
        self.assertTrue(label.scan_is_garbled)
        self.assertIsNone(label.supplier_sku)

    def test_truncated_code_without_a_part_number_is_garbled(self):
        label = decode_scanned_barcode('{pbn:PICK0000000001,on:SO00000000001}')
        self.assertTrue(label.scan_is_garbled)
        self.assertIn('no LCSC part number', label.warnings[0])

    def test_key_repeated_with_another_value_is_garbled(self):
        label = decode_scanned_barcode('{pc:C17168,qty:10,pc:C17169}')
        self.assertTrue(label.scan_is_garbled)

    def test_text_that_is_not_a_pair_is_garbled(self):
        label = decode_scanned_barcode('{pc:C17168,???}')
        self.assertTrue(label.scan_is_garbled)

    def test_digikey_shifted_header_is_not_taken_for_an_lcsc_code(self):
        self.assertEqual(
            decode_scanned_barcode(payloads.SITE_DIGIKEY_ROHM_ESR10.replace('[)>', '{)>', 1)).supplier,
            Supplier.DIGIKEY,
        )


class ManualLcscPartNumberTest(unittest.TestCase):
    def test_c_number_is_accepted(self):
        label = label_from_manually_entered_sku(Supplier.LCSC, ' C17168 ')
        self.assertEqual(label.supplier_sku, 'C17168')
        self.assertEqual(label.barcode_format, BarcodeFormat.MANUAL_ENTRY)

    def test_lower_case_c_typed_by_hand_is_read_as_upper_case(self):
        self.assertEqual(label_from_manually_entered_sku(Supplier.LCSC, 'c17168').supplier_sku, 'C17168')

    def test_anything_else_is_refused(self):
        for typed in ('17168', 'C17168A', 'C-17168', 'CC17168', '0402WGF0000TCE', 'C'):
            with self.subTest(typed=typed), self.assertRaisesRegex(UnrecognizedBarcodeError, 'C followed by digits'):
                label_from_manually_entered_sku(Supplier.LCSC, typed)


if __name__ == '__main__':
    unittest.main()
