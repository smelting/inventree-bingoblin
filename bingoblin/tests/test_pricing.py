"""Supplier prices: reading each supplier's price breaks, storing them as InvenTree SupplierPriceBreak rows on receive
and check, and the periodic refresh (budget, order, flags, scheduler, Pricing tab endpoints).

DigiKey answers are the scrubbed recordings, Mouser's the hand-written answers, LCSC's the trimmed recordings with the
synthetic productPriceList of lcsc_api_test_support; nothing reaches a supplier.
"""

import importlib
import unittest
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.urls import reverse

from common.models import InvenTreeSetting
from company.models import Company, SupplierPart, SupplierPriceBreak
from django_q.models import Schedule
from djmoney.money import Money
from plugin.models import PluginConfig

from bingoblin.pricing.price_refresh import PRICE_REFRESH_STATE_KEY, sku_names_one_product
from bingoblin.pricing.supplier_part_prices import (
    SUPPLIER_PART_PRICING_METADATA_KEY,
    PriceStoreOutcome,
    replace_supplier_price_breaks,
)
from bingoblin.scanner.scanned_label import Supplier
from bingoblin.suppliers.price_breaks import (
    SupplierPriceBreak as ParsedBreak,
    SupplierPrices,
    digikey_standard_pricing,
    displayed_price_or_none,
    lcsc_price_list,
    mouser_price_breaks,
)
from bingoblin.tests.digikey_api_test_support import (
    ScriptedTransport,
    json_response,
    recorded_body,
    recorded_fixture,
    recorded_response,
)
from bingoblin.tests.lcsc_api_test_support import SYNTHETIC_LCSC_PRICE_LIST, lcsc_response_with_prices
from bingoblin.tests.mouser_api_test_support import TEST_MOUSER_API_KEY, mouser_response
from bingoblin.tests.test_check_integration import LABEL_DIGIKEY_NUMBER, CheckTestCase
from bingoblin.tests.test_identify_integration import PRODUCT_33R0
from bingoblin.tests.test_plugin_integration import PLUGIN_SLUG

DIGIKEY_33R0_PRICES = SupplierPrices('USD', (ParsedBreak(1, Decimal('0.1')), ParsedBreak(10, Decimal('0.027'))))
START = datetime(2026, 12, 2, 6, 0, tzinfo=dt_timezone.utc)


def digikey_33r0_answer(remaining: int | None = None, status: str | None = None, prices: list | None = None):
    body = recorded_body(PRODUCT_33R0)
    if status is not None:
        body['Product']['ProductStatus']['Status'] = status
    if prices is not None:
        for each in body['Product']['ProductVariations']:
            if each['DigiKeyProductNumber'] == LABEL_DIGIKEY_NUMBER:
                each['StandardPricing'] = prices
    headers = dict(recorded_fixture(PRODUCT_33R0)['rate_limit_headers'])
    if remaining is not None:
        headers['X-RateLimit-Remaining'] = str(remaining)
    return json_response(200, body, headers)


def price_refresh():
    """The module as the plugin uses it now: the registry reload in setUpTestData imports the plugin's modules again, so
    supplier errors raised by the plugin's clients are the new module's classes, not the ones this file imported."""
    return importlib.import_module('bingoblin.pricing.price_refresh')


class Clock:
    def __init__(self, now: datetime = START):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


class PriceBreakReadingTest(unittest.TestCase):
    def test_digikey_standard_pricing_in_the_answers_currency(self):
        body = recorded_body(PRODUCT_33R0)
        (cut_tape,) = [
            each for each in body['Product']['ProductVariations'] if each['DigiKeyProductNumber'] == LABEL_DIGIKEY_NUMBER
        ]
        prices = digikey_standard_pricing(cut_tape['StandardPricing'], body['SearchLocaleUsed']['Currency'])
        self.assertEqual(prices.currency, 'USD')
        self.assertEqual(prices.breaks[:2], DIGIKEY_33R0_PRICES.breaks)
        self.assertIsNone(digikey_standard_pricing(cut_tape['StandardPricing'], None))

    def test_mouser_displayed_prices(self):
        prices = mouser_price_breaks(
            [
                {'Quantity': 10, 'Price': '$0.152', 'Currency': 'USD'},
                {'Quantity': 1, 'Price': '$0.21', 'Currency': 'USD'},
            ]
        )
        self.assertEqual(prices, SupplierPrices('USD', (ParsedBreak(1, Decimal('0.21')), ParsedBreak(10, Decimal('0.152')))))
        self.assertEqual(
            mouser_price_breaks([{'Quantity': 1, 'Price': '0,123 €', 'Currency': 'EUR'}]).breaks[0].unit_price,
            Decimal('0.123'),
        )

    def test_mouser_breaks_that_cannot_be_read_give_no_prices_at_all(self):
        self.assertIsNone(
            mouser_price_breaks(
                [{'Quantity': 1, 'Price': '$0.21', 'Currency': 'USD'}, {'Quantity': 10, 'Price': 'Quote', 'Currency': 'USD'}]
            )
        )
        self.assertIsNone(
            mouser_price_breaks(
                [{'Quantity': 1, 'Price': '$0.21', 'Currency': 'USD'}, {'Quantity': 10, 'Price': '0,10 €', 'Currency': 'EUR'}]
            )
        )
        self.assertIsNone(mouser_price_breaks([]))

    def test_displayed_price_separators(self):
        self.assertEqual(displayed_price_or_none('$1,234.50'), Decimal('1234.50'))
        self.assertEqual(displayed_price_or_none('1.234,50 €'), Decimal('1234.50'))
        self.assertEqual(displayed_price_or_none('0,123'), Decimal('0.123'))
        self.assertIsNone(displayed_price_or_none('1,234'))
        self.assertIsNone(displayed_price_or_none('Quote'))

    def test_lcsc_usd_price_list(self):
        prices = lcsc_price_list(SYNTHETIC_LCSC_PRICE_LIST)
        self.assertEqual(prices.currency, 'USD')
        self.assertEqual([each.quantity for each in prices.breaks], [1, 100, 5000])
        self.assertEqual(prices.breaks[0].unit_price, Decimal('0.0076'))
        self.assertIsNone(lcsc_price_list([{'ladder': 1}]))

    def test_a_quantity_listed_twice_is_unreadable(self):
        self.assertIsNone(lcsc_price_list([{'ladder': 1, 'usdPrice': 0.1}, {'ladder': 1, 'usdPrice': 0.2}]))

    def test_which_skus_name_one_product(self):
        self.assertTrue(sku_names_one_product(Supplier.LCSC, 'C25804'))
        self.assertFalse(sku_names_one_product(Supplier.LCSC, '0603WAF1002T5E'))
        self.assertFalse(sku_names_one_product(Supplier.MOUSER, 'N/A'))
        self.assertTrue(sku_names_one_product(Supplier.MOUSER, '810-NTCG103JF103JTDS'))
        self.assertFalse(sku_names_one_product(Supplier.DIGIKEY, '  '))


class PricingTestCase(CheckTestCase):
    roles = CheckTestCase.roles + ['purchase_order.delete']

    def supplier_part(self, sku=LABEL_DIGIKEY_NUMBER, supplier=None, **fields) -> SupplierPart:
        return SupplierPart.objects.create(
            part=self.part, supplier=supplier or self.digikey, SKU=sku, manufacturer_part=self.existing, **fields
        )

    def breaks_of(self, supplier_part) -> list[tuple[int, Decimal, str]]:
        return [
            (int(each.quantity), Decimal(each.price.amount).normalize(), str(each.price.currency))
            for each in SupplierPriceBreak.objects.filter(part=supplier_part).order_by('quantity')
        ]

    def give_breaks(self, supplier_part, *rows):
        for quantity, price in rows:
            SupplierPriceBreak.objects.create(part=supplier_part, quantity=quantity, price=Money(price, 'USD'))

    def pricing_of(self, supplier_part) -> dict:
        supplier_part.refresh_from_db()
        return supplier_part.metadata[SUPPLIER_PART_PRICING_METADATA_KEY]


class ReplacePriceBreaksTest(PricingTestCase):
    def test_breaks_are_replaced_never_merged(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'), (25, '0.30'), (500, '0.20'))
        result = replace_supplier_price_breaks(supplier_part, DIGIKEY_33R0_PRICES)
        self.assertEqual(result.outcome, PriceStoreOutcome.REPLACED)
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.1'), 'USD'), (10, Decimal('0.027'), 'USD')])

    def test_the_same_prices_are_unchanged_and_not_rewritten(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.1'), (10, '0.027'))
        ids_before = list(SupplierPriceBreak.objects.filter(part=supplier_part).values_list('pk', flat=True))
        self.assertEqual(replace_supplier_price_breaks(supplier_part, DIGIKEY_33R0_PRICES).outcome, PriceStoreOutcome.UNCHANGED)
        self.assertEqual(list(SupplierPriceBreak.objects.filter(part=supplier_part).values_list('pk', flat=True)), ids_before)

    def test_no_prices_keep_the_old_ones(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'))
        self.assertEqual(replace_supplier_price_breaks(supplier_part, None).outcome, PriceStoreOutcome.NO_PRICES)
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.5'), 'USD')])

    def test_a_currency_inventree_does_not_have_keeps_the_old_prices(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'))
        result = replace_supplier_price_breaks(supplier_part, SupplierPrices('XAU', DIGIKEY_33R0_PRICES.breaks))
        self.assertEqual(result.outcome, PriceStoreOutcome.CURRENCY_NOT_ENABLED)
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.5'), 'USD')])


class PricesOnReceiveAndCheckTest(PricingTestCase):
    def test_a_receive_stores_the_new_supplier_parts_prices(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.receive()
        self.assertEqual(data['outcome'], 'received', data['message'])
        supplier_part = SupplierPart.objects.get(SKU=LABEL_DIGIKEY_NUMBER)
        (stored,) = data['supplier_prices']
        self.assertEqual(stored['outcome'], 'replaced')
        self.assertEqual(stored['prices']['currency'], 'USD')
        self.assertEqual(self.breaks_of(supplier_part)[:2], [(1, Decimal('0.1'), 'USD'), (10, Decimal('0.027'), 'USD')])
        self.assertEqual(self.pricing_of(supplier_part)['source'], 'receive')
        self.assertEqual((supplier_part.packaging, supplier_part.SKU), ('Cut Tape (CT)', LABEL_DIGIKEY_NUMBER))



class PricesNeedPermissionTest(CheckTestCase):
    def test_a_user_who_may_not_delete_price_breaks_receives_without_prices(self):
        self.digikey_answers(recorded_response(PRODUCT_33R0))
        data = self.receive()
        self.assertEqual(data['outcome'], 'received', data['message'])
        self.assertEqual(data['supplier_prices'][0]['outcome'], 'not_permitted')
        self.assertEqual(SupplierPriceBreak.objects.count(), 0)


class PricesOnCheckTest(PricingTestCase):
    def test_a_stock_check_refreshes_the_existing_supplier_parts_prices(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'))
        item = self.stock_item(quantity=40, supplier_part=supplier_part)
        data = self.stock_check(stock_item_id=item.pk, counted_quantity=30)
        self.assertEqual(data['outcome'], 'counted', data['message'])
        self.assertEqual(data['supplier_prices'][0]['outcome'], 'replaced')
        self.assertEqual(self.breaks_of(supplier_part)[0], (1, Decimal('0.1'), 'USD'))
        self.assertEqual(self.pricing_of(supplier_part)['source'], 'check')

    def test_the_identify_answer_shows_the_price_table(self):
        data = self.identify_with(recorded_response(PRODUCT_33R0))
        prices = data['digikey']['supplier_prices']
        self.assertEqual(prices['currency'], 'USD')
        self.assertEqual(prices['breaks'][:2], [{'quantity': 1, 'unit_price': '0.1'}, {'quantity': 10, 'unit_price': '0.027'}])

    def identify_with(self, response) -> dict:
        self.digikey_answers(response)
        return self.identify()


class PriceRefreshTestCase(PricingTestCase):
    def setUp(self):
        super().setUp()
        self.plugin.set_setting('PRICE_REFRESH_ENABLED', True)
        self.plugin.set_setting('PRICE_REFRESH_MOUSER', False)
        self.plugin.set_setting('PRICE_REFRESH_LCSC', False)
        self.clock = Clock()

    def refresh(self, **kwargs) -> dict:
        return price_refresh().run_price_refresh(self.plugin, now=self.clock, **kwargs)

    def state(self) -> dict:
        return PluginConfig.objects.get(key=PLUGIN_SLUG).metadata[PRICE_REFRESH_STATE_KEY]

    def digikey_parts(self, count: int) -> list[SupplierPart]:
        return [self.supplier_part(sku=f'{LABEL_DIGIKEY_NUMBER}' if i == 0 else f'TEST-{i}-ND') for i in range(count)]


class PriceRefreshSettingsTest(PricingTestCase):
    def test_the_refresh_is_off_by_default_and_then_asks_nobody(self):
        self.assertFalse(self.plugin.get_setting('PRICE_REFRESH_ENABLED'))
        self.assertEqual(self.plugin.get_setting('PRICE_REFRESH_INTERVAL_DAYS'), '1')
        for key in ('PRICE_REFRESH_DIGIKEY', 'PRICE_REFRESH_MOUSER', 'PRICE_REFRESH_LCSC'):
            self.assertTrue(self.plugin.get_setting(key))
        self.supplier_part()
        self.assertFalse(price_refresh().run_price_refresh(self.plugin)['ran'])
        self.assertEqual(self.transport.sent_requests, [])

    def test_the_task_is_registered_with_inventrees_scheduler(self):
        self.assertEqual(
            self.plugin.get_scheduled_tasks(),
            {'refresh_supplier_prices': {'func': 'refresh_supplier_prices_on_schedule', 'schedule': 'I', 'minutes': 30}},
        )
        self.plugin.register_tasks()
        schedule = Schedule.objects.get(name=f'plugin.{PLUGIN_SLUG}.refresh_supplier_prices')
        self.assertEqual((schedule.schedule_type, schedule.minutes), ('I', 30))
        self.assertEqual(schedule.args, f"'{PLUGIN_SLUG}', 'refresh_supplier_prices_on_schedule'")


class PriceRefreshRunTest(PriceRefreshTestCase):
    def test_a_run_replaces_prices_and_records_the_time(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'))
        self.digikey_answers(digikey_33r0_answer())
        run = self.refresh()
        self.assertEqual(run['counts']['refreshed'], 1, run)
        self.assertEqual(self.breaks_of(supplier_part)[0], (1, Decimal('0.1'), 'USD'))
        recorded = self.pricing_of(supplier_part)
        self.assertEqual(recorded['last_refreshed_at'], START.isoformat())
        self.assertEqual((recorded['source'], recorded['currency'], recorded['flag']), ('refresh', 'USD', None))
        self.assertEqual(self.state()['last_run']['counts']['refreshed'], 1)
        self.assertIsNone(self.state()['running_since'])

    def test_an_error_keeps_the_old_prices_and_the_flag(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'))
        self.digikey_answers(json_response(500, {'detail': 'down'}))
        run = self.refresh()
        self.assertEqual(run['counts']['failed'], 1, run)
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.5'), 'USD')])
        recorded = self.pricing_of(supplier_part)
        self.assertEqual(recorded['last_outcome'], 'failed')
        self.assertNotIn('last_refreshed_at', recorded)

    def test_an_answer_without_prices_keeps_the_old_ones(self):
        supplier_part = self.supplier_part()
        self.give_breaks(supplier_part, (1, '0.50'))
        self.digikey_answers(digikey_33r0_answer(prices=[]))
        self.assertEqual(self.refresh()['counts']['no_prices'], 1)
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.5'), 'USD')])

    def test_an_obsolete_product_is_flagged_with_a_note_and_keeps_its_prices_until_it_clears(self):
        supplier_part = self.supplier_part()
        self.digikey_answers(digikey_33r0_answer(status='Obsolete', prices=[]))
        self.assertEqual(self.refresh()['counts']['flagged'], 1)
        flag = self.pricing_of(supplier_part)['flag']
        self.assertEqual((flag['reason'], flag['text']), ('obsolete', 'DigiKey lists it as "Obsolete".'))
        self.assertEqual(supplier_part.note, 'BinGoblin: DigiKey lists it as "Obsolete".')
        status = self.get(reverse(f'plugin:{PLUGIN_SLUG}:pricing-status')).data
        self.assertEqual([each['supplier_part_id'] for each in status['flagged']], [supplier_part.pk])
        self.clock.advance(days=1, minutes=1)
        self.transport.remaining_responses.append(digikey_33r0_answer())
        self.refresh()
        self.assertIsNone(self.pricing_of(supplier_part)['flag'])
        self.assertEqual(supplier_part.note, '')

    def test_a_note_someone_typed_is_never_replaced(self):
        supplier_part = self.supplier_part(note='Use the reel')
        self.digikey_answers(digikey_33r0_answer(status='Obsolete'))
        self.refresh()
        self.assertEqual(self.pricing_of(supplier_part)['flag']['reason'], 'obsolete')
        self.assertEqual(supplier_part.note, 'Use the reel')

    def test_a_sku_the_supplier_no_longer_knows_is_flagged_not_found(self):
        supplier_part = self.supplier_part(sku='NOSUCHPART-XYZ123-ND')
        self.give_breaks(supplier_part, (1, '0.50'))
        self.digikey_answers(recorded_response('product_details_NOSUCHPART-XYZ123-ND'))
        self.assertEqual(self.refresh()['counts']['flagged'], 1)
        self.assertEqual(self.pricing_of(supplier_part)['flag']['reason'], 'not_found')
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.5'), 'USD')])

    def test_a_product_that_does_not_list_the_exact_sku_is_not_found_and_never_reidentified(self):
        supplier_part = self.supplier_part(sku='RMCF0805FT33R0-ND')
        self.digikey_answers(digikey_33r0_answer())
        self.refresh()
        self.assertEqual(self.pricing_of(supplier_part)['flag']['reason'], 'not_found')
        self.assertEqual(self.breaks_of(supplier_part), [])
        supplier_part.refresh_from_db()
        self.assertEqual(supplier_part.SKU, 'RMCF0805FT33R0-ND')

    def test_an_obsolete_cut_tape_number_digikey_moved_to_the_reel_is_flagged_obsolete_naming_the_reel(self):
        supplier_part = self.supplier_part(sku='296-15799-1-ND')
        self.give_breaks(supplier_part, (1, '0.50'))
        self.digikey_answers(recorded_response('product_details_296-15799-1-ND'))
        self.assertEqual(self.refresh()['counts']['flagged'], 1)
        flag = self.pricing_of(supplier_part)['flag']
        self.assertEqual(flag['reason'], 'obsolete')
        self.assertEqual(
            flag['text'],
            'DigiKey lists it as "Obsolete". DigiKey no longer lists "296-15799-1-ND"; it sells the product as '
            '296-15799-2-ND.',
        )
        self.assertEqual(self.breaks_of(supplier_part), [(1, Decimal('0.5'), 'USD')])

    def test_inactive_parts_and_other_suppliers_parts_are_not_asked(self):
        self.supplier_part(active=False)
        other = Company.objects.create(name='Local shop', is_supplier=True)
        self.supplier_part(supplier=other)
        self.digikey_answers()
        run = self.refresh()
        self.assertEqual(run['per_supplier']['DigiKey']['requests'], 0)
        self.assertEqual(self.transport.api_requests, [])


class PriceRefreshOrderAndBudgetTest(PriceRefreshTestCase):
    def test_never_asked_parts_come_first_then_the_oldest_asked(self):
        first, second, third = self.digikey_parts(3)
        for supplier_part, asked in ((first, START - timedelta(days=2)), (second, START - timedelta(days=5))):
            supplier_part.metadata = {SUPPLIER_PART_PRICING_METADATA_KEY: {'last_attempt_at': asked.isoformat()}}
            supplier_part.save()
        self.assertEqual(
            price_refresh().due_supplier_part_ids(Supplier.DIGIKEY, self.digikey.pk, START, 1), [third.pk, second.pk, first.pk]
        )
        self.assertEqual(price_refresh().due_supplier_part_ids(Supplier.DIGIKEY, self.digikey.pk, START, 7), [third.pk])

    def test_the_per_run_budget_spreads_the_catalogue_over_runs(self):
        parts = self.digikey_parts(3)
        quota = price_refresh().SupplierQuota(per_run=2, per_minute=60, per_day=900)
        with mock.patch.dict(price_refresh().SUPPLIER_QUOTAS, {Supplier.DIGIKEY: quota}):
            self.digikey_answers(digikey_33r0_answer(), digikey_33r0_answer())
            first = self.refresh()
            self.assertEqual(first['per_supplier']['DigiKey']['requests'], 2)
            self.assertEqual(first['counts']['skipped_for_quota'], 1)
            self.clock.advance(minutes=30)
            self.transport.remaining_responses.append(digikey_33r0_answer())
            second = self.refresh()
        self.assertEqual(second['per_supplier']['DigiKey']['requests'], 1)
        self.assertEqual(second['counts']['skipped_for_quota'], 0)
        asked = [each.api_requests for each in [self.transport]][0]
        self.assertEqual([each.url.rsplit('/', 2)[-2] for each in asked], [each.SKU for each in parts])

    def test_the_daily_budget_holds_across_runs_and_frees_up_a_day_later(self):
        self.plugin.set_setting('PRICE_REFRESH_INTERVAL_DAYS', '7')
        self.digikey_parts(3)
        quota = price_refresh().SupplierQuota(per_run=50, per_minute=60, per_day=2)
        with mock.patch.dict(price_refresh().SUPPLIER_QUOTAS, {Supplier.DIGIKEY: quota}):
            self.digikey_answers(digikey_33r0_answer(), digikey_33r0_answer())
            self.assertEqual(self.refresh()['per_supplier']['DigiKey']['requests'], 2)
            self.clock.advance(hours=6)
            blocked = self.refresh()
            self.assertEqual(blocked['per_supplier']['DigiKey']['requests'], 0)
            self.assertIn('per day', blocked['per_supplier']['DigiKey']['stopped_because'])
            self.clock.advance(hours=18, minutes=1)
            self.transport.remaining_responses.append(digikey_33r0_answer())
            self.assertEqual(self.refresh()['per_supplier']['DigiKey']['requests'], 1)

    def test_digikeys_reported_quota_keeps_the_reserve_for_identifying_bags(self):
        self.digikey_parts(3)
        self.digikey_answers(digikey_33r0_answer(remaining=100))
        run = self.refresh()
        self.assertEqual(run['per_supplier']['DigiKey']['requests'], 1)
        self.assertIn('kept for identifying bags', run['per_supplier']['DigiKey']['stopped_because'])
        self.clock.advance(minutes=30)
        self.assertEqual(self.refresh()['per_supplier']['DigiKey']['requests'], 0)
        self.assertEqual(self.state()['digikey_daily_remaining'], {'remaining': 100, 'reported_on': '2026-12-02'})

    def test_a_rate_limited_answer_stops_the_supplier_for_the_run(self):
        self.digikey_parts(3)
        self.digikey_answers(json_response(429, {'detail': 'limit'}, {'Retry-After': '42'}))
        run = self.refresh()
        self.assertEqual(run['per_supplier']['DigiKey']['requests'], 1)
        self.assertEqual(run['counts']['skipped_for_quota'], 2)

    def test_a_run_never_starts_while_another_holds_the_lock(self):
        self.supplier_part()
        config = PluginConfig.objects.get(key=PLUGIN_SLUG)
        config.metadata = {**(config.metadata or {}), PRICE_REFRESH_STATE_KEY: {'running_since': START.isoformat()}}
        config.save()
        self.assertEqual(self.refresh()['message'], 'A price refresh is already running.')
        self.clock.advance(minutes=6)
        self.digikey_answers(digikey_33r0_answer())
        self.assertTrue(self.refresh()['ran'])

    def test_the_wall_clock_stops_new_requests(self):
        self.digikey_parts(2)
        ticks = iter([0.0, 0.0, 60.0, 60.0])
        self.digikey_answers(digikey_33r0_answer())
        run = self.refresh(monotonic=lambda: next(ticks))
        self.assertEqual(run['per_supplier']['DigiKey']['requests'], 1)
        self.assertEqual(run['counts']['skipped_for_quota'], 1)


class MouserAndLcscRefreshTest(PriceRefreshTestCase):
    def setUp(self):
        super().setUp()
        self.plugin.set_setting('PRICE_REFRESH_DIGIKEY', False)
        self.plugin.set_setting('MOUSER_SEARCH_API_KEY', TEST_MOUSER_API_KEY)
        self.scripted = {}
        self.providers = []
        for supplier, provider in (
            (Supplier.MOUSER, self.plugin.mouser_client_provider()),
            (Supplier.LCSC, self.plugin.lcsc_client_provider()),
        ):
            transport = ScriptedTransport()
            self.providers.append((provider, provider.transport_factory))
            provider.forget_client()
            provider.transport_factory = lambda transport=transport: transport
            self.scripted[supplier] = transport

    def tearDown(self):
        for provider, factory in self.providers:
            provider.transport_factory = factory
            provider.forget_client()
        super().tearDown()

    def test_mouser_prices_are_refreshed_by_the_exact_mouser_part_number(self):
        self.plugin.set_setting('PRICE_REFRESH_MOUSER', True)
        mouser = Company.objects.create(name='Mouser Electronics', is_supplier=True)
        supplier_part = self.supplier_part(sku='810-NTCG103JF103JTDS', supplier=mouser)
        self.supplier_part(sku='N/A', supplier=mouser)
        self.scripted[Supplier.MOUSER].remaining_responses.append(mouser_response('NTCG103JF103JTDS'))
        run = self.refresh()
        self.assertEqual(run['counts']['refreshed'], 1, run)
        self.assertEqual(self.breaks_of(supplier_part)[0], (1, Decimal('0.21'), 'USD'))
        self.assertEqual(len(self.scripted[Supplier.MOUSER].sent_requests), 1)

    def test_lcsc_prices_are_refreshed_in_us_dollars(self):
        self.plugin.set_setting('PRICE_REFRESH_LCSC', True)
        lcsc = Company.objects.create(name='LCSC', is_supplier=True)
        supplier_part = self.supplier_part(sku='C25804', supplier=lcsc)
        self.scripted[Supplier.LCSC].remaining_responses.append(lcsc_response_with_prices('C25804'))
        run = self.refresh()
        self.assertEqual(run['counts']['refreshed'], 1, run)
        self.assertEqual(
            self.breaks_of(supplier_part),
            [(1, Decimal('0.0076'), 'USD'), (100, Decimal('0.0034'), 'USD'), (5000, Decimal('0.0017'), 'USD')],
        )


class PricingEndpointsTest(PriceRefreshTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_staff = False
        self.user.is_superuser = False
        self.user.save()
    def test_the_status_shows_settings_schedule_and_what_is_due(self):
        self.supplier_part()
        status = self.get(reverse(f'plugin:{PLUGIN_SLUG}:pricing-status')).data
        self.assertTrue(status['enabled'])
        self.assertEqual(status['interval_days'], 1)
        self.assertFalse(status['may_refresh_now'])
        digikey = next(each for each in status['suppliers'] if each['supplier'] == 'DigiKey')
        self.assertEqual((digikey['included'], digikey['due']), (True, 1))
        self.assertIsNone(status['last_run'])

    def test_refresh_now_needs_a_staff_user(self):
        data = self.post(reverse(f'plugin:{PLUGIN_SLUG}:pricing-refresh'), {}, expected_code=200).data
        self.assertEqual(data['outcome'], 'permission_denied')

    def test_refresh_now_runs_one_batch(self):
        self.user.is_staff = True
        self.user.save()
        self.supplier_part()
        self.digikey_answers(digikey_33r0_answer())
        data = self.post(reverse(f'plugin:{PLUGIN_SLUG}:pricing-refresh'), {}, expected_code=200).data
        self.assertEqual(data['outcome'], 'refreshed', data)
        self.assertEqual(data['run']['trigger'], 'manual')
        self.assertEqual(data['status']['last_run']['counts']['refreshed'], 1)
        self.assertTrue(data['status']['may_refresh_now'])

    def test_the_scheduler_setting_is_reported(self):
        InvenTreeSetting.set_setting('ENABLE_PLUGINS_SCHEDULE', False, change_user=None)
        self.assertFalse(self.get(reverse(f'plugin:{PLUGIN_SLUG}:pricing-status')).data['scheduler_enabled'])
