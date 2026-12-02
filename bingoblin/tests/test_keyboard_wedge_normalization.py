"""Keyboard-wedge normalisation undoes Alt-code glyphs, the shift-stuck '{)>' header and GS-to-backtick replacement,
including behind Mouser's legacy '>' header prefix. Every value is a dummy."""

import unittest

from bingoblin.scanner.keyboard_wedge_normalization import normalize_keyboard_wedge_scan, restore_backtick_separators

GS = '\x1d'
RS = '\x1e'
BODY_WITH_BACKTICKS = '06`K00000001`14K001`1PABC123`Q5`11K000000001`10D2111`1T1234567.8`4LMY`1VDummy Maker Inc.'
BODY_WITH_GROUP_SEPARATORS = '06' + BODY_WITH_BACKTICKS[2:].replace('`', GS)


class LegacyHeaderBacktickRestorationTest(unittest.TestCase):
    def test_plain_header_backticks_become_group_separators(self):
        self.assertEqual(
            restore_backtick_separators('[)>' + BODY_WITH_BACKTICKS), '[)>' + BODY_WITH_GROUP_SEPARATORS
        )

    def test_legacy_header_is_kept_and_backticks_become_group_separators(self):
        self.assertEqual(
            restore_backtick_separators('>[)>' + BODY_WITH_BACKTICKS), '>[)>' + BODY_WITH_GROUP_SEPARATORS
        )

    def test_legacy_header_with_a_backtick_for_the_record_separator(self):
        restored = restore_backtick_separators('>[)>`' + BODY_WITH_BACKTICKS)
        self.assertTrue(restored.startswith('>[)>' + RS + '06' + GS))

    def test_backticks_stay_outside_an_envelope(self):
        for typed in ('>PABC`123', '>[)>05`PX`Q1', 'x>[)>06`PX'):
            with self.subTest(typed=typed):
                self.assertEqual(restore_backtick_separators(typed), typed)


class NormalizeLegacyHeaderScanTest(unittest.TestCase):
    def test_enter_is_trimmed_and_legacy_backtick_label_restored(self):
        self.assertEqual(
            normalize_keyboard_wedge_scan('>[)>' + BODY_WITH_BACKTICKS + '\r'), '>[)>' + BODY_WITH_GROUP_SEPARATORS
        )

    def test_shifted_header_behind_the_legacy_prefix_is_repaired(self):
        self.assertEqual(
            normalize_keyboard_wedge_scan('>{)>' + BODY_WITH_BACKTICKS), '>[)>' + BODY_WITH_GROUP_SEPARATORS
        )

    def test_shifted_header_without_the_prefix_is_still_repaired(self):
        self.assertEqual(normalize_keyboard_wedge_scan('{)>' + BODY_WITH_BACKTICKS), '[)>' + BODY_WITH_GROUP_SEPARATORS)

    def test_alt_code_glyphs_behind_the_legacy_prefix_become_control_characters(self):
        typed = '>[)>▲06↔K00000001↔1PABC123↔Q5▲♦'
        self.assertEqual(normalize_keyboard_wedge_scan(typed), '>[)>' + RS + '06' + GS + 'K00000001' + GS + '1PABC123' + GS + 'Q5' + RS + '\x04')
