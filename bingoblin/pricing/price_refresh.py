"""The periodic price refresh: one short, budgeted batch of supplier parts per run, oldest-asked first.

InvenTree's scheduler (ScheduleMixin) calls run_price_refresh every PRICE_REFRESH_WAKE_MINUTES; the Pricing tab's
"Refresh now" runs the same batch at once. A run does nothing while PRICE_REFRESH_ENABLED is off.

Which supplier parts: those of each included supplier's own supplier company (the one BinGoblin receives into), active,
whose SKU names one orderable product exactly, so the refresh asks the supplier for that SKU and nothing else; nothing
is ever looked up by manufacturer part number and nothing about the supplier part's identity is changed.
- DigiKey: any SKU; DigiKey's answer must list that exact SKU among the product's packagings.
- Mouser: any SKU but "N/A"; Mouser's answer must be that exact Mouser part number.
- LCSC: a C number (C25804); LCSC's answer must be that exact part.
A supplier part is due when it was never asked (refresh, receive or check) or last asked longer ago than
PRICE_REFRESH_INTERVAL_DAYS. Due parts go never-asked first (by id), then oldest-asked first, and suppliers take turns,
so a large catalogue is spread over several runs and every part comes round.

The budget, per supplier (SUPPLIER_QUOTAS), counts only the refresh's own requests, kept with their times in this
plugin's PluginConfig metadata (PRICE_REFRESH_STATE_KEY) so the worker and the web server share it:
- per run, so one run stays well inside the background worker's 90 s timeout (RUN_WALL_CLOCK_SECONDS also stops
  starting new requests);
- per minute, below each supplier's burst limit;
- per day: 1,000 minus a 100-request reserve for identifying bags. For DigiKey the quota DigiKey itself reports
  (X-RateLimit-Remaining, which also counts bag lookups) stops the refresh once at most
  DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE remain that day.
A supplier answering "too many requests", refusing the credentials or having no key set stops that supplier for the run.

Each answer (pricing/supplier_part_prices.py): prices replace the old ones; no answer, an error or no prices keeps them;
obsolete, discontinued, end of life or not found sets the flag, keeps the prices and is counted as flagged. The run's
summary (counts per supplier and in total) is kept as last_run, logged, and shown on the Pricing tab.

One run at a time: a run takes running_since under a row lock and gives it back when done; a run left behind by a
killed worker is taken over after RUN_LOCK_EXPIRY_SECONDS. No database transaction is held open across a request.
"""

import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.db import transaction
from django.utils import timezone

from company.models import SupplierPart
from plugin.models import PluginConfig

from ..receiving.django_catalog import web_url_or_none
from ..receiving.digikey_parameter_fallback import DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE
from ..scanner.scanned_label import Supplier
from ..suppliers.digikey_api.products import DigiKeyProduct
from ..suppliers.digikey_api.errors import (
    DigiKeyApiError,
    DigiKeyAuthenticationError,
    DigiKeyProductNotFoundError,
    DigiKeyRateLimitedError,
)
from ..suppliers.lcsc_api.errors import LcscApiError, LcscProductNotFoundError, LcscRateLimitedError
from ..suppliers.mouser_api.errors import (
    MouserApiError,
    MouserApiKeyNotSetError,
    MouserAuthenticationError,
    MouserProductNotFoundError,
    MouserRateLimitedError,
)
from .supplier_part_prices import (
    SUPPLIER_PART_PRICING_METADATA_KEY,
    FlagReason,
    PriceStoreOutcome,
    SupplierFlag,
    lifecycle_flag_for,
    not_found_flag,
    record_pricing_metadata,
    replace_supplier_price_breaks,
)

logger = logging.getLogger('bingoblin')

PRICE_REFRESH_ENABLED_SETTING = 'PRICE_REFRESH_ENABLED'
PRICE_REFRESH_INTERVAL_DAYS_SETTING = 'PRICE_REFRESH_INTERVAL_DAYS'
PRICE_REFRESH_SUPPLIER_SETTINGS = {
    Supplier.DIGIKEY: 'PRICE_REFRESH_DIGIKEY',
    Supplier.MOUSER: 'PRICE_REFRESH_MOUSER',
    Supplier.LCSC: 'PRICE_REFRESH_LCSC',
}
PRICE_REFRESH_INTERVAL_CHOICES = [('1', 'Daily'), ('7', 'Weekly'), ('30', 'Monthly')]
PRICE_REFRESH_TASK_KEY = 'refresh_supplier_prices'
PRICE_REFRESH_TASK_FUNCTION = 'refresh_supplier_prices_on_schedule'
PRICE_REFRESH_WAKE_MINUTES = 30
PRICE_REFRESH_STATE_KEY = 'price_refresh'
RUN_WALL_CLOCK_SECONDS = 45
RUN_LOCK_EXPIRY_SECONDS = 300
FLAGGED_SUPPLIER_PARTS_LISTED = 200
SUPPLIER_DAILY_QUOTA = 1000
SUPPLIER_DAILY_RESERVE = 100
LCSC_PART_NUMBER_PATTERN = re.compile(r'C\d+')
MOUSER_NO_PART_NUMBER = 'N/A'


class RefreshTrigger:
    SCHEDULE = 'schedule'
    MANUAL = 'manual'


@dataclass(frozen=True)
class SupplierQuota:
    per_run: int
    per_minute: int
    per_day: int


SUPPLIER_QUOTAS = {
    Supplier.DIGIKEY: SupplierQuota(per_run=50, per_minute=60, per_day=SUPPLIER_DAILY_QUOTA - SUPPLIER_DAILY_RESERVE),
    Supplier.MOUSER: SupplierQuota(per_run=25, per_minute=25, per_day=SUPPLIER_DAILY_QUOTA - SUPPLIER_DAILY_RESERVE),
    Supplier.LCSC: SupplierQuota(per_run=25, per_minute=25, per_day=SUPPLIER_DAILY_QUOTA - SUPPLIER_DAILY_RESERVE),
}
COUNT_NAMES = ('refreshed', 'unchanged', 'no_prices', 'failed', 'flagged', 'skipped_for_quota')


class _SupplierStopped(Exception):
    """The supplier cannot be asked again in this run (rate limited, credentials refused, no key)."""


class _ProductNotFound(Exception):
    pass


@dataclass
class _SupplierRun:
    supplier: Supplier
    fetch_product: Callable[[str], object]
    quota: SupplierQuota
    due: list[int]
    requests_this_run: int = 0
    stopped_because: str | None = None
    counts: Counter = field(default_factory=Counter)


def sku_names_one_product(supplier: Supplier, sku: str | None) -> bool:
    text = (sku or '').strip()
    if supplier is Supplier.LCSC:
        return bool(LCSC_PART_NUMBER_PATTERN.fullmatch(text))
    if supplier is Supplier.MOUSER:
        return bool(text) and text.upper() != MOUSER_NO_PART_NUMBER
    return bool(text)


def _parsed_time_or_none(text: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        return None
    if parsed is None or parsed.tzinfo is not None:
        return parsed
    return timezone.make_aware(parsed, timezone.get_default_timezone())


def utc_now() -> datetime:
    """Always timezone-aware, whatever USE_TZ is, so it compares with every stored time (see _parsed_time_or_none)."""
    return datetime.now(dt_timezone.utc)


def refresh_interval_days(plugin) -> int:
    text = str(plugin.get_setting(PRICE_REFRESH_INTERVAL_DAYS_SETTING) or '1').strip()
    return int(text) if text.isdigit() and int(text) >= 1 else 1


def included_suppliers(plugin) -> tuple[Supplier, ...]:
    return tuple(each for each, key in PRICE_REFRESH_SUPPLIER_SETTINGS.items() if bool(plugin.get_setting(key)))


def supplier_company_id_or_problem(plugin, supplier: Supplier) -> tuple[int | None, str | None]:
    from ..api.identify_views import inventree_catalog_for

    resolution = inventree_catalog_for(plugin, supplier).digikey_supplier()
    if resolution.company is None:
        return None, resolution.problem or f'InvenTree has no {supplier.value} supplier company yet.'
    return resolution.company.company_id, None


def due_supplier_part_ids(supplier: Supplier, supplier_company_id: int, now: datetime, interval_days: int) -> list[int]:
    """Never-asked first (by id), then oldest last_attempt_at; parts asked within interval_days are not due."""
    asked_before = now - timedelta(days=interval_days)
    due = []
    rows = SupplierPart.objects.filter(supplier_id=supplier_company_id, active=True).values_list('pk', 'SKU', 'metadata')
    for pk, sku, metadata in rows:
        if not sku_names_one_product(supplier, sku):
            continue
        recorded = (metadata or {}).get(SUPPLIER_PART_PRICING_METADATA_KEY)
        last_attempt = _parsed_time_or_none(recorded.get('last_attempt_at')) if isinstance(recorded, dict) else None
        if last_attempt is None or last_attempt <= asked_before:
            due.append((last_attempt is not None, last_attempt or now, pk))
    return [pk for _, _, pk in sorted(due)]


def _plugin_config_for_update(plugin) -> PluginConfig | None:
    return PluginConfig.objects.select_for_update().filter(key=plugin.SLUG).first()


def price_refresh_state(plugin) -> dict:
    config = PluginConfig.objects.filter(key=plugin.SLUG).first()
    stored = (config.metadata or {}).get(PRICE_REFRESH_STATE_KEY) if config is not None else None
    return dict(stored) if isinstance(stored, dict) else {}


def _write_state(config: PluginConfig, state: dict) -> None:
    metadata = dict(config.metadata or {})
    metadata[PRICE_REFRESH_STATE_KEY] = state
    PluginConfig.objects.filter(pk=config.pk).update(metadata=metadata)


def _taken_run_lock_or_none(plugin, now: datetime) -> dict | None:
    """The state with running_since set to now, or None while another run holds it (or there is no PluginConfig)."""
    with transaction.atomic():
        config = _plugin_config_for_update(plugin)
        if config is None:
            return None
        stored = (config.metadata or {}).get(PRICE_REFRESH_STATE_KEY)
        state = dict(stored) if isinstance(stored, dict) else {}
        running_since = _parsed_time_or_none(state.get('running_since'))
        if running_since is not None and now - running_since < timedelta(seconds=RUN_LOCK_EXPIRY_SECONDS):
            return None
        state['running_since'] = now.isoformat()
        _write_state(config, state)
        return state


def _given_back_run_lock(plugin, request_log: dict, digikey_reported: dict | None, last_run: dict) -> None:
    with transaction.atomic():
        config = _plugin_config_for_update(plugin)
        if config is None:
            return
        stored = (config.metadata or {}).get(PRICE_REFRESH_STATE_KEY)
        state = dict(stored) if isinstance(stored, dict) else {}
        state.update(running_since=None, request_log=request_log, last_run=last_run)
        if digikey_reported is not None:
            state['digikey_daily_remaining'] = digikey_reported
        _write_state(config, state)


def _request_log_within_a_day(state: dict, now: datetime) -> dict[str, list[str]]:
    stored = state.get('request_log') if isinstance(state.get('request_log'), dict) else {}
    a_day_ago = now - timedelta(days=1)
    kept = {}
    for supplier in Supplier:
        times = stored.get(supplier.value) if isinstance(stored.get(supplier.value), list) else []
        kept[supplier.value] = [each for each in times if (_parsed_time_or_none(each) or a_day_ago) > a_day_ago]
    return kept


def _digikey_remaining_today(reported: object, now: datetime) -> int | None:
    """DigiKey's last reported daily remaining, if it was reported on today's (UTC) date."""
    if not isinstance(reported, dict) or reported.get('reported_on') != now.date().isoformat():
        return None
    remaining = reported.get('remaining')
    return remaining if isinstance(remaining, int) and not isinstance(remaining, bool) else None


def _quota_refusal(run: _SupplierRun, sent_times: list[str], now: datetime, digikey_remaining: int | None) -> str | None:
    in_last_minute = sum(1 for each in sent_times if now - _parsed_time_or_none(each) < timedelta(minutes=1))
    if run.requests_this_run >= run.quota.per_run:
        return f'{run.quota.per_run} requests per run'
    if in_last_minute >= run.quota.per_minute:
        return f'{run.quota.per_minute} requests per minute'
    if len(sent_times) >= run.quota.per_day:
        return f'{run.quota.per_day} refresh requests per day'
    if run.supplier is Supplier.DIGIKEY and digikey_remaining is not None:
        if digikey_remaining <= DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE:
            return f'DigiKey reports {digikey_remaining} requests left today, kept for identifying bags'
    return None


def _digikey_fetcher(plugin, report_remaining: Callable[[int | None], None]) -> Callable[[str], object] | str:
    credentials = plugin.digikey_credentials()
    if credentials is None:
        return 'no DigiKey client ID and secret are set'
    client = plugin.digikey_client_provider().client_for(credentials)

    def fetch(sku: str):
        try:
            lookup = client.product_details(sku)
        except DigiKeyProductNotFoundError:
            raise _ProductNotFound() from None
        except DigiKeyRateLimitedError as error:
            report_remaining(error.rate_limit.daily_remaining if error.rate_limit else None)
            raise _SupplierStopped(str(error)) from None
        except DigiKeyAuthenticationError as error:
            raise _SupplierStopped(str(error)) from None
        report_remaining(lookup.rate_limit.daily_remaining if lookup.rate_limit else None)
        return lookup.product

    return fetch


def _mouser_fetcher(plugin) -> Callable[[str], object] | str:
    client = plugin.mouser_client()
    if client is None:
        return 'Mouser lookups are off'

    def fetch(sku: str):
        try:
            return client.product_details(sku).product
        except MouserProductNotFoundError:
            raise _ProductNotFound() from None
        except (MouserRateLimitedError, MouserAuthenticationError, MouserApiKeyNotSetError) as error:
            raise _SupplierStopped(str(error)) from None

    return fetch


def _lcsc_fetcher(plugin) -> Callable[[str], object] | str:
    client = plugin.lcsc_client()
    if client is None:
        return 'LCSC lookups are off'

    def fetch(sku: str):
        try:
            return client.product_details(sku)
        except LcscProductNotFoundError:
            raise _ProductNotFound() from None
        except LcscRateLimitedError as error:
            raise _SupplierStopped(str(error)) from None

    return fetch


SUPPLIER_API_ERRORS = (DigiKeyApiError, MouserApiError, LcscApiError)


def _sku_moved_flag(supplier: Supplier, sku: str, product: DigiKeyProduct) -> SupplierFlag:
    """The supplier answered for the SKU with a product that no longer lists it (DigiKey sends an obsolete cut tape
    number to the reel that replaced it): 'obsolete' when the product is, else 'not_found'; the old prices stay."""
    listed = ', '.join(sorted(each.strip() for each in product.digikey_product_numbers if each.strip()))
    moved = f'{supplier.value} no longer lists "{sku}"' + (f'; it sells the product as {listed}.' if listed else '.')
    lifecycle = lifecycle_flag_for(product)
    if lifecycle is None:
        return not_found_flag(supplier, sku, moved)
    return SupplierFlag(lifecycle.reason, f'{lifecycle.text} {moved}')


def _record_sku_not_listed(run: _SupplierRun, record: dict, flag: SupplierFlag) -> None:
    record_pricing_metadata(**record, outcome='not_found', message=flag.text, prices_confirmed=False, flag=flag)
    run.counts.update(['flagged'])


def _refreshed_supplier_part(run: _SupplierRun, supplier_part: SupplierPart, now: datetime) -> None:
    """Asks the supplier for the supplier part's SKU and records the answer; _SupplierStopped passes through."""
    sku = supplier_part.SKU.strip()
    record = {'supplier_part': supplier_part, 'now_iso8601': now.isoformat(), 'source': 'refresh'}
    try:
        product = run.fetch_product(sku)
    except _ProductNotFound:
        _record_sku_not_listed(run, record, not_found_flag(run.supplier, sku))
        return
    except _SupplierStopped as stopped:
        record_pricing_metadata(
            **record, outcome='failed', message=str(stopped), prices_confirmed=False, flag_known=False
        )
        run.counts.update(['failed'])
        raise
    except SUPPLIER_API_ERRORS as error:
        record_pricing_metadata(**record, outcome='failed', message=str(error), prices_confirmed=False, flag_known=False)
        run.counts.update(['failed'])
        return
    if sku not in {each.strip() for each in product.digikey_product_numbers}:
        _record_sku_not_listed(run, record, _sku_moved_flag(run.supplier, sku, product))
        return
    result = replace_supplier_price_breaks(supplier_part, product.prices_of_sku(sku))
    flag = lifecycle_flag_for(product)
    record_pricing_metadata(
        **record,
        outcome=result.outcome.value,
        message=result.message,
        prices_confirmed=result.outcome.confirms_prices,
        currency=result.prices.currency if result.prices else None,
        flag=flag,
    )
    count_name = {
        PriceStoreOutcome.REPLACED: 'refreshed',
        PriceStoreOutcome.UNCHANGED: 'unchanged',
        PriceStoreOutcome.NO_PRICES: 'no_prices',
    }.get(result.outcome, 'failed')
    run.counts.update([count_name] + (['flagged'] if flag is not None else []))


def _turns(runs: list[_SupplierRun]) -> Iterator[_SupplierRun]:
    """Suppliers take turns, one supplier part each, until every supplier is out of due parts or stopped."""
    while True:
        waiting = [each for each in runs if each.due and each.stopped_because is None]
        if not waiting:
            return
        yield from waiting


def run_price_refresh(
    plugin,
    trigger: str = RefreshTrigger.SCHEDULE,
    now: Callable[[], datetime] = utc_now,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict:
    """One budgeted batch; returns the run's summary (also kept as last_run), or why nothing ran."""
    if not bool(plugin.get_setting(PRICE_REFRESH_ENABLED_SETTING)):
        return {'ran': False, 'message': 'The price refresh is off (Admin Center > Plugins > BinGoblin).'}
    started = now()
    state = _taken_run_lock_or_none(plugin, started)
    if state is None:
        return {'ran': False, 'message': 'A price refresh is already running.'}
    request_log = _request_log_within_a_day(state, started)
    digikey_reported = state.get('digikey_daily_remaining')
    digikey_seen: dict = {}

    def report_digikey_remaining(remaining: int | None) -> None:
        if remaining is not None:
            digikey_seen.update(remaining=remaining, reported_on=now().date().isoformat())

    runs, supplier_problems = [], {}
    try:
        interval_days = refresh_interval_days(plugin)
        for supplier in included_suppliers(plugin):
            company_id, problem = supplier_company_id_or_problem(plugin, supplier)
            fetcher = None
            if problem is None:
                fetcher = {
                    Supplier.DIGIKEY: lambda: _digikey_fetcher(plugin, report_digikey_remaining),
                    Supplier.MOUSER: lambda: _mouser_fetcher(plugin),
                    Supplier.LCSC: lambda: _lcsc_fetcher(plugin),
                }[supplier]()
                problem = fetcher if isinstance(fetcher, str) else None
            if problem is not None:
                supplier_problems[supplier.value] = problem
                continue
            due = due_supplier_part_ids(supplier, company_id, started, interval_days)
            runs.append(_SupplierRun(supplier, fetcher, SUPPLIER_QUOTAS[supplier], due))

        wall_clock_started = monotonic()
        for run in _turns(runs):
            if run.stopped_because is not None or not run.due:
                continue
            if monotonic() - wall_clock_started >= RUN_WALL_CLOCK_SECONDS:
                for each in runs:
                    each.stopped_because = each.stopped_because or f'the run\'s {RUN_WALL_CLOCK_SECONDS} s were up'
                break
            asked_at = now()
            sent_times = request_log[run.supplier.value]
            refusal = _quota_refusal(
                run, sent_times, asked_at, _digikey_remaining_today(digikey_seen or digikey_reported, asked_at)
            )
            if refusal is not None:
                run.stopped_because = f'the budget of {refusal} was reached'
                continue
            supplier_part = SupplierPart.objects.filter(pk=run.due.pop(0)).select_related('supplier').first()
            if supplier_part is None:
                continue
            sent_times.append(asked_at.isoformat())
            run.requests_this_run += 1
            try:
                _refreshed_supplier_part(run, supplier_part, asked_at)
            except _SupplierStopped as stopped:
                run.stopped_because = str(stopped)
    except Exception:
        logger.exception('bingoblin: the price refresh failed')
        supplier_problems['run'] = 'The run stopped on an unexpected error; see the InvenTree log.'
    finally:
        for run in runs:
            run.counts['skipped_for_quota'] += len(run.due)
        last_run = _run_summary(trigger, started, now(), runs, supplier_problems)
        _given_back_run_lock(plugin, request_log, digikey_seen or None, last_run)
    logger.info('bingoblin: price refresh (%s): %s', trigger, last_run['message'])
    return {'ran': True, **last_run}


def _run_summary(trigger: str, started: datetime, finished: datetime, runs: list[_SupplierRun], problems: dict) -> dict:
    total = Counter()
    per_supplier = {}
    for run in runs:
        total.update(run.counts)
        per_supplier[run.supplier.value] = {
            **{name: run.counts[name] for name in COUNT_NAMES},
            'requests': run.requests_this_run,
            'stopped_because': run.stopped_because,
        }
    for supplier, problem in problems.items():
        per_supplier[supplier] = {**{name: 0 for name in COUNT_NAMES}, 'requests': 0, 'stopped_because': problem}
    counts = {name: total[name] for name in COUNT_NAMES}
    message = (
        f'{counts["refreshed"]} refreshed, {counts["unchanged"]} unchanged, {counts["no_prices"]} without prices, '
        f'{counts["failed"]} failed, {counts["flagged"]} flagged, {counts["skipped_for_quota"]} left for later runs'
    )
    return {
        'trigger': trigger,
        'started_at': started.isoformat(),
        'finished_at': finished.isoformat(),
        'counts': counts,
        'per_supplier': per_supplier,
        'message': message,
    }


def flagged_supplier_parts_json(limit: int = FLAGGED_SUPPLIER_PARTS_LISTED) -> list[dict]:
    """Supplier parts whose supplier last said obsolete, discontinued, end of life or not found, newest flag first."""
    flagged = []
    rows = SupplierPart.objects.filter(
        **{f'metadata__{SUPPLIER_PART_PRICING_METADATA_KEY}__flag__reason__in': [each.value for each in FlagReason]}
    ).select_related('supplier', 'part')
    for each in rows:
        flag = each.metadata[SUPPLIER_PART_PRICING_METADATA_KEY]['flag']
        flagged.append(
            {
                'supplier_part_id': each.pk,
                'sku': each.SKU,
                'supplier': each.supplier.name if each.supplier_id else '',
                'part_id': each.part_id,
                'part_name': each.part.full_name if each.part_id else '',
                'reason': flag.get('reason'),
                'text': flag.get('text') or '',
                'flagged_at': flag.get('flagged_at'),
                'web_url': web_url_or_none(each),
            }
        )
    flagged.sort(key=lambda each: (str(each['flagged_at'] or ''), each['supplier_part_id']), reverse=True)
    return flagged[:limit]


def price_refresh_status_json(plugin, now: datetime | None = None) -> dict:
    """What the Pricing tab shows: the settings, the scheduler, the last run, what is due, and the flagged parts."""
    from django_q.models import Schedule

    from common.settings import get_global_setting

    now = now or utc_now()
    state = price_refresh_state(plugin)
    schedule = Schedule.objects.filter(name=f'plugin.{plugin.SLUG}.{PRICE_REFRESH_TASK_KEY}').first()
    interval_days = refresh_interval_days(plugin)
    suppliers = []
    for supplier, setting_key in PRICE_REFRESH_SUPPLIER_SETTINGS.items():
        company_id, problem = supplier_company_id_or_problem(plugin, supplier)
        due = due_supplier_part_ids(supplier, company_id, now, interval_days) if company_id is not None else []
        suppliers.append(
            {
                'supplier': supplier.value,
                'included': bool(plugin.get_setting(setting_key)),
                'problem': problem,
                'due': len(due),
            }
        )
    running_since = _parsed_time_or_none(state.get('running_since'))
    is_running = running_since is not None and now - running_since < timedelta(seconds=RUN_LOCK_EXPIRY_SECONDS)
    return {
        'enabled': bool(plugin.get_setting(PRICE_REFRESH_ENABLED_SETTING)),
        'interval_days': interval_days,
        'scheduler_enabled': bool(get_global_setting('ENABLE_PLUGINS_SCHEDULE')),
        'next_run': schedule.next_run.isoformat() if schedule is not None and schedule.next_run else None,
        'running_since': running_since.isoformat() if is_running else None,
        'last_run': state.get('last_run'),
        'suppliers': suppliers,
        'flagged': flagged_supplier_parts_json(),
    }
