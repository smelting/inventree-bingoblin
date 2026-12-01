"""Runs only inside InvenTree's test runner: a scan blocked because the label and DigiKey disagree, resolved row by
row through /identify/, /receive/, /stock-check/ and /part-check/ against real InvenTree rows.

The case is the obsolete cut-tape bag: the label says 296-15799-1-ND, DigiKey lists TPS72325DBVT only as the
tape-and-reel 296-15799-2-ND (the hand-written fixture product_details_296-15799-1-ND). Nothing reaches DigiKey.
"""

from company.models import ManufacturerPart, SupplierPart
from part.models import Part
from stock.models import StockItem
from stock.status_codes import StockHistoryCode

from bingoblin.checking.part_check import PART_CHECKS_METADATA_KEY
from bingoblin.checking.stock_check import STOCK_CHECKS_METADATA_KEY
from bingoblin.tests import barcode_payloads as payloads
from bingoblin.tests.digikey_api_test_support import recorded_response
from bingoblin.tests.test_check_integration import CHECK_ID, CheckTestCase

OBSOLETE_CUT_TAPE_FIXTURE = 'product_details_296-15799-1-ND'
LABEL_CUT_TAPE_NUMBER = '296-15799-1-ND'
DIGIKEY_TAPE_AND_REEL_NUMBER = '296-15799-2-ND'
TPS72325DBVT = 'TPS72325DBVT'
SKU_KIND = 'sku_not_among_product_variations'
MPN_KIND = 'manufacturer_part_number_differs'
RECEIVE_ID = '7a3c1e9b-2d4f-4b6a-8e0c-5f1d3b7a9c2e'
ANOTHER_LABEL_MPN = 'TPS72325DBVR'


def label_sku_resolution():
    return {'conflict_kind': SKU_KIND, 'choice': 'label', 'value': LABEL_CUT_TAPE_NUMBER}


def digikey_sku_resolution():
    return {'conflict_kind': SKU_KIND, 'choice': 'digikey', 'value': DIGIKEY_TAPE_AND_REEL_NUMBER}


def label_with_mpn(manufacturer_part_number: str) -> str:
    return payloads.as_backtick_separated(
        tuple(
            f'1P{manufacturer_part_number}' if each.startswith('1P') else each
            for each in payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT_FIELDS
        )
    )


class ConflictResolutionTestCase(CheckTestCase):
    def setUp(self):
        super().setUp()
        self.texas_instruments = self.manufacturer('Texas Instruments')

    def cut_tape_product(self):
        return recorded_response(OBSOLETE_CUT_TAPE_FIXTURE)

    def identify_cut_tape(self, **body):
        self.digikey_answers(self.cut_tape_product())
        body.setdefault('barcode', payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT)
        return self.identify(**body)

    def receive_cut_tape(self, digikey_answers=True, **body):
        if digikey_answers:
            self.digikey_answers(self.cut_tape_product())
        body.setdefault('barcode', payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT)
        body.setdefault('quantity', 1)
        body.setdefault('part_category_id', self.resistors.pk)
        return self.receive(**body)


class IdentifyConflictResolutionTest(ConflictResolutionTestCase):
    def test_without_resolutions_the_scan_is_blocked_with_one_unresolved_packaging_row(self):
        data = self.identify_cut_tape()
        self.assertEqual(data['outcome'], 'identity_conflict')
        self.assertIsNone(data['receive_plan'])
        (conflict,) = data['identity_conflicts']
        self.assertEqual(conflict['kind'], SKU_KIND)
        self.assertEqual(conflict['field'], 'digikey_part_number')
        self.assertEqual(conflict['label_value'], LABEL_CUT_TAPE_NUMBER)
        self.assertEqual(conflict['digikey_values'], [DIGIKEY_TAPE_AND_REEL_NUMBER])
        self.assertFalse(conflict['is_serious'])
        self.assertFalse(conflict['allows_typed_value'])
        self.assertIsNone(conflict['resolution'])
        self.assertEqual(
            conflict['packaging_variant'],
            {
                'explanation': 'Same part in a different packaging (Cut Tape vs Tape & Reel). DigiKey no longer lists '
                'the label\'s packaging.',
                'label_packaging': 'Cut Tape',
                'digikey_part_number': DIGIKEY_TAPE_AND_REEL_NUMBER,
                'digikey_packaging': 'Tape & Reel',
                'usual_choice': 'label',
            },
        )
        self.assertFalse(data['digikey']['verified'])
        self.assertFalse(data['digikey']['resolved_by_user'])

    def test_the_label_sku_choice_gives_the_normal_receive_plan_with_the_label_sku(self):
        data = self.identify_cut_tape(identity_conflict_resolutions=[label_sku_resolution()])
        self.assertEqual(data['outcome'], 'new_part', data['message'])
        self.assertTrue(data['digikey']['verified'])
        self.assertTrue(data['digikey']['resolved_by_user'])
        self.assertEqual(data['identity_conflicts'][0]['resolution']['choice'], 'label')
        plan = data['receive_plan']
        self.assertEqual(plan['supplier_part']['sku'], LABEL_CUT_TAPE_NUMBER)
        self.assertFalse(plan['variant_choice_needed'])
        self.assertTrue(any('gets the label\'s number' in each for each in data['notices']))

    def test_a_forged_resolution_stays_blocked_and_is_listed_as_rejected(self):
        data = self.identify_cut_tape(
            identity_conflict_resolutions=[{'conflict_kind': SKU_KIND, 'choice': 'digikey', 'value': '296-15799-6-ND'}]
        )
        self.assertEqual(data['outcome'], 'identity_conflict')
        self.assertEqual(data['rejected_choices'][-1]['choice'], 'identity_conflict_resolutions')

    def test_a_typed_value_with_impossible_characters_is_a_bad_request(self):
        self.identify(
            expected_code=400,
            barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT,
            identity_conflict_resolutions=[{'conflict_kind': MPN_KIND, 'choice': 'typed', 'value': 'TPS\x07723'}],
        )


class ReceiveConflictResolutionTest(ConflictResolutionTestCase):
    def test_receive_is_refused_without_resolutions_and_writes_nothing(self):
        before = self.counts()
        data = self.receive_cut_tape()
        self.assertEqual(data['outcome'], 'not_receivable')
        self.assertEqual(data['identify']['outcome'], 'identity_conflict')
        self.assertEqual(self.counts(), before)

    def test_the_label_sku_choice_receives_the_obsolete_cut_tape_bag_and_records_the_override(self):
        data = self.receive_cut_tape(identity_conflict_resolutions=[label_sku_resolution()], receive_id=RECEIVE_ID)
        self.assertEqual(data['outcome'], 'received', data['message'])

        part = Part.objects.get(name=TPS72325DBVT)
        manufacturer_part = ManufacturerPart.objects.get(part=part)
        self.assertEqual((manufacturer_part.manufacturer, manufacturer_part.MPN), (self.texas_instruments, TPS72325DBVT))
        supplier_part = SupplierPart.objects.get(part=part)
        self.assertEqual(supplier_part.SKU, LABEL_CUT_TAPE_NUMBER)
        self.assertEqual(supplier_part.packaging, 'Cut Tape (CT)')
        self.assertEqual(supplier_part.description, 'IC REG LINEAR 2.5V 150MA SOT23-5')

        stock_item = StockItem.objects.get(part=part)
        self.assertEqual(stock_item.quantity, 1)
        (recorded,) = stock_item.metadata['bingoblin']['identity_conflict_resolutions']
        self.assertEqual(recorded['field'], 'digikey_part_number')
        self.assertEqual(recorded['label_value'], LABEL_CUT_TAPE_NUMBER)
        self.assertEqual(recorded['digikey_values'], [DIGIKEY_TAPE_AND_REEL_NUMBER])
        self.assertEqual((recorded['choice'], recorded['chosen_value']), ('label', LABEL_CUT_TAPE_NUMBER))
        self.assertEqual(recorded['resolved_by_username'], self.user.get_username())
        self.assertEqual(recorded['resolved_at'], stock_item.metadata['bingoblin']['received_at'])
        self.assertEqual(data['identity_conflict_resolutions'], [recorded])
        (entry,) = self.stock_tracking_entries(stock_item)
        self.assertIn('label and DigiKey disagreed, chosen: DigiKey part number the label\'s "296-15799-1-ND"', entry.notes)

        before = self.counts()
        replay = self.receive_cut_tape(
            digikey_answers=False, identity_conflict_resolutions=[label_sku_resolution()], receive_id=RECEIVE_ID
        )
        self.assertEqual(replay['outcome'], 'received')
        self.assertEqual(replay['identity_conflict_resolutions'], [recorded])
        self.assertIn('nothing was written again', replay['notices'][0])
        self.assertEqual(self.counts(), before)

    def test_a_second_bag_reuses_the_supplier_part_with_the_label_sku(self):
        self.receive_cut_tape(identity_conflict_resolutions=[label_sku_resolution()])
        second = self.receive_cut_tape(
            barcode=payloads.as_backtick_separated(
                tuple(
                    '1TLOT0000002' if each.startswith('1T') else each
                    for each in payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT_FIELDS
                )
            ),
            identity_conflict_resolutions=[label_sku_resolution()],
        )
        self.assertEqual(second['outcome'], 'received', second['message'])
        self.assertEqual(SupplierPart.objects.filter(SKU=LABEL_CUT_TAPE_NUMBER).count(), 1)
        self.assertEqual(StockItem.objects.filter(supplier_part__SKU=LABEL_CUT_TAPE_NUMBER).count(), 2)

    def test_the_digikey_sku_choice_uses_the_listed_tape_and_reel_number(self):
        data = self.receive_cut_tape(identity_conflict_resolutions=[digikey_sku_resolution()])
        self.assertEqual(data['outcome'], 'received', data['message'])
        supplier_part = SupplierPart.objects.get()
        self.assertEqual((supplier_part.SKU, supplier_part.packaging), (DIGIKEY_TAPE_AND_REEL_NUMBER, 'Tape & Reel (TR)'))
        self.assertEqual(data['identity_conflict_resolutions'][0]['choice'], 'digikey')

    def test_an_mpn_mismatch_needs_the_bag_check_confirmation(self):
        barcode = label_with_mpn(ANOTHER_LABEL_MPN)
        mpn_from_label = {'conflict_kind': MPN_KIND, 'choice': 'label', 'value': ANOTHER_LABEL_MPN}
        unconfirmed = self.receive_cut_tape(
            barcode=barcode, identity_conflict_resolutions=[digikey_sku_resolution(), mpn_from_label]
        )
        self.assertEqual(unconfirmed['outcome'], 'not_receivable')
        self.assertEqual(unconfirmed['identify']['outcome'], 'identity_conflict')
        rejected = unconfirmed['identify']['rejected_choices'][-1]
        self.assertIn('checked the bag', rejected['message'])
        self.assertFalse(Part.objects.filter(name__startswith='TPS').exists())

        confirmed = self.receive_cut_tape(
            barcode=barcode,
            identity_conflict_resolutions=[digikey_sku_resolution(), {**mpn_from_label, 'bag_checked': True}],
        )
        self.assertEqual(confirmed['outcome'], 'received', confirmed['message'])
        part = Part.objects.get(name=ANOTHER_LABEL_MPN)
        self.assertEqual(ManufacturerPart.objects.get(part=part).MPN, ANOTHER_LABEL_MPN)
        recorded_mpn = confirmed['identity_conflict_resolutions'][1]
        self.assertEqual((recorded_mpn['field'], recorded_mpn['bag_checked']), ('manufacturer_part_number', True))

    def test_a_typed_mpn_resolves_the_mpn_row(self):
        data = self.receive_cut_tape(
            barcode=label_with_mpn(ANOTHER_LABEL_MPN),
            identity_conflict_resolutions=[
                digikey_sku_resolution(),
                {'conflict_kind': MPN_KIND, 'choice': 'typed', 'value': ' TPS72325DBVT ', 'bag_checked': True},
            ],
        )
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertTrue(Part.objects.filter(name=TPS72325DBVT).exists())
        self.assertEqual(data['identity_conflict_resolutions'][1]['chosen_value'], TPS72325DBVT)


class CheckConflictResolutionTest(ConflictResolutionTestCase):
    def setUp(self):
        super().setUp()
        self.regulator = self.manufacturer_part(self.texas_instruments, TPS72325DBVT)
        self.digikey_supplier_part(self.regulator, sku=LABEL_CUT_TAPE_NUMBER)

    def test_the_check_plan_is_offered_only_after_the_conflict_is_resolved(self):
        blocked = self.check_plan('stock_check', product=self.cut_tape_product(), barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT)
        self.assertEqual(blocked['outcome'], 'identity_conflict')
        self.assertIsNone(blocked['check_plan'])
        resolved = self.check_plan(
            'stock_check',
            product=self.cut_tape_product(),
            barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT,
            identity_conflict_resolutions=[label_sku_resolution()],
        )
        self.assertEqual(resolved['check_plan']['part']['part_id'], self.regulator.part.pk)

    def test_a_stock_check_with_the_label_sku_choice_counts_and_records_the_override(self):
        item = self.stock_item(quantity=3, part=self.regulator.part)
        data = self.stock_check(
            product=self.cut_tape_product(),
            barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT,
            identity_conflict_resolutions=[label_sku_resolution()],
            stock_item_id=item.pk,
            counted_quantity=2,
            check_id=CHECK_ID,
        )
        self.assertEqual(data['outcome'], 'counted', data['message'])
        (recorded,) = data['count']['identity_conflict_resolutions']
        self.assertEqual((recorded['choice'], recorded['chosen_value']), ('label', LABEL_CUT_TAPE_NUMBER))
        item.refresh_from_db()
        self.assertEqual(item.metadata[STOCK_CHECKS_METADATA_KEY][CHECK_ID]['identity_conflict_resolutions'], [recorded])
        (entry,) = self.stock_tracking_entries(item).filter(event_type=StockHistoryCode.STOCK_COUNT)
        self.assertIn('label and DigiKey disagreed', entry.notes)

        replay = self.stock_check(
            product=False,
            barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT,
            stock_item_id=item.pk,
            counted_quantity=2,
            check_id=CHECK_ID,
        )
        self.assertEqual(replay['count']['identity_conflict_resolutions'], [recorded])

    def test_a_stock_check_without_resolutions_is_not_checkable(self):
        item = self.stock_item(quantity=3, part=self.regulator.part)
        data = self.stock_check(
            product=self.cut_tape_product(),
            barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT,
            stock_item_id=item.pk,
            counted_quantity=2,
        )
        self.assertEqual(data['outcome'], 'not_checkable')
        item.refresh_from_db()
        self.assertEqual(item.quantity, 3)

    def test_a_part_check_with_the_label_sku_choice_records_the_override(self):
        data = self.part_check(
            product=self.cut_tape_product(),
            barcode=payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT,
            identity_conflict_resolutions=[label_sku_resolution()],
            check_id=CHECK_ID,
        )
        self.assertEqual(data['outcome'], 'checked', data['message'])
        (recorded,) = data['identity_conflict_resolutions']
        self.assertEqual(recorded['chosen_value'], LABEL_CUT_TAPE_NUMBER)
        part = Part.objects.get(pk=self.regulator.part.pk)
        self.assertEqual(part.metadata[PART_CHECKS_METADATA_KEY][CHECK_ID]['identity_conflict_resolutions'], [recorded])

