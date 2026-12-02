"""A supplier's answer for one supplier part, written to InvenTree: its price breaks, the time and the lifecycle flag.

Price breaks are InvenTree's own SupplierPriceBreak rows (quantity, unit price as Money in the supplier's currency) on
the supplier part, so InvenTree's pricing tab, part pricing and BOM costing use them; InvenTree's own save signals
schedule the part's pricing update. Replace, never merge: when the supplier answered with prices, the supplier part's
breaks become exactly those (unchanged rows are left alone and counted as unchanged); when it answered without
prices, with an error or not at all, the old breaks stay. A currency InvenTree does not have enabled (CURRENCY_CODES)
is not stored either, since InvenTree could not convert it: the old breaks stay and the answer says why. InvenTree
refusing a break (its validation) rolls back the whole replacement, never half of it.

Nothing else of the supplier part changes: no SKU, part, supplier, manufacturer part, packaging or pack quantity.

The supplier part's metadata keeps SUPPLIER_PART_PRICING_METADATA_KEY:
  {last_attempt_at, last_refreshed_at, last_outcome, last_message, source, currency, flag}
- last_attempt_at: when BinGoblin last asked the supplier for it (refresh, receive or check); the refresh orders by it.
- last_refreshed_at: when the supplier last answered with prices (replaced or unchanged).
- source: 'refresh', 'receive' or 'check'.
- flag: None, or {reason, text, flagged_at} while the supplier reports the product obsolete, discontinued or end of
  life (reason 'obsolete') or does not know its SKU any more (reason 'not_found'). The old prices stay. A later answer
  with the SKU and no such status clears it. A failed or rate-limited request leaves the flag as it was.
- note_written: the text BinGoblin put in the supplier part's own Note field (shown in InvenTree's supplier part
  tables) while it is flagged. The Note is only written when it is empty or still holds BinGoblin's earlier text, and
  is emptied again when the flag clears and the Note is still BinGoblin's: a note someone typed is never touched.
The metadata and Note are written with a queryset update, so recording a refresh does not run the supplier part's
save signals or its audit history.
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from django.core.exceptions import ValidationError
from django.db import transaction

from common.currency import currency_codes
from company.models import SupplierPart, SupplierPriceBreak
from djmoney.money import Money
from users.permissions import check_user_role

from ..scanner.scanned_label import Supplier
from ..suppliers.digikey_api.products import DigiKeyProduct
from ..suppliers.price_breaks import SupplierPrices

SUPPLIER_PART_PRICING_METADATA_KEY = 'bingoblin_pricing'
STORED_UNIT_PRICE_STEP = Decimal('0.000001')
OBSOLETE_LIFECYCLE_WORDS = ('obsolete', 'discontinu', 'end of life', 'end-of-life', 'eol')
FLAG_NOTE_PREFIX = 'BinGoblin: '
SUPPLIER_PART_NOTE_MAXIMUM_LENGTH = 100
PRICE_BREAK_PERMISSIONS = (('purchase_order', 'add'), ('purchase_order', 'delete'))


class PriceStoreOutcome(StrEnum):
    REPLACED = 'replaced'
    UNCHANGED = 'unchanged'
    NO_PRICES = 'no_prices'
    CURRENCY_NOT_ENABLED = 'currency_not_enabled'
    REFUSED = 'refused'
    NOT_PERMITTED = 'not_permitted'

    @property
    def confirms_prices(self) -> bool:
        return self in (PriceStoreOutcome.REPLACED, PriceStoreOutcome.UNCHANGED)


class FlagReason(StrEnum):
    OBSOLETE = 'obsolete'
    NOT_FOUND = 'not_found'


@dataclass(frozen=True)
class PriceStoreResult:
    outcome: PriceStoreOutcome
    message: str
    prices: SupplierPrices | None = None

    def as_json(self, supplier_part: SupplierPart) -> dict:
        return {
            'supplier_part_id': supplier_part.pk,
            'sku': supplier_part.SKU,
            'outcome': self.outcome.value,
            'message': self.message,
            'prices': self.prices.as_json() if self.prices is not None else None,
        }


@dataclass(frozen=True)
class SupplierFlag:
    reason: FlagReason
    text: str


def lifecycle_flag_for(product: DigiKeyProduct) -> SupplierFlag | None:
    """'obsolete' when the supplier's own flags say discontinued or end of life, or its status text says obsolete,
    discontinued or end of life (DigiKey "Obsolete", Mouser "End of Life", LCSC's product cycle); quoted verbatim."""
    supplier = product.supplier.value
    status = (product.product_status_text or '').strip()
    if any(word in status.casefold() for word in OBSOLETE_LIFECYCLE_WORDS):
        return SupplierFlag(FlagReason.OBSOLETE, f'{supplier} lists it as "{status}".')
    if product.is_discontinued:
        return SupplierFlag(FlagReason.OBSOLETE, f'{supplier} reports it discontinued.')
    if product.is_end_of_life:
        return SupplierFlag(FlagReason.OBSOLETE, f'{supplier} reports it end of life.')
    return None


def not_found_flag(supplier: Supplier, sku: str, detail: str | None = None) -> SupplierFlag:
    return SupplierFlag(FlagReason.NOT_FOUND, detail or f'{supplier.value} does not list "{sku}" any more.')


def user_may_store_price_breaks(user) -> bool:
    return user is None or all(check_user_role(user, ruleset, action) for ruleset, action in PRICE_BREAK_PERMISSIONS)


def _stored_rows(supplier_part: SupplierPart) -> set[tuple[int, Decimal, str]]:
    return {
        (int(each.quantity), Decimal(each.price.amount).quantize(STORED_UNIT_PRICE_STEP), str(each.price.currency))
        for each in supplier_part.pricebreaks.all()
        if each.price is not None
    }


def _wanted_rows(prices: SupplierPrices) -> set[tuple[int, Decimal, str]]:
    return {(each.quantity, each.unit_price.quantize(STORED_UNIT_PRICE_STEP), prices.currency) for each in prices.breaks}


def _rows_text(prices: SupplierPrices) -> str:
    return f'{len(prices.breaks)} price break{"s" if len(prices.breaks) != 1 else ""} in {prices.currency}'


def replace_supplier_price_breaks(supplier_part: SupplierPart, prices: SupplierPrices | None) -> PriceStoreResult:
    """Replace the supplier part's breaks with prices, all or nothing, in its own savepoint."""
    supplier_name = supplier_part.supplier.name if supplier_part.supplier_id else 'The supplier'
    if prices is None or not prices.breaks:
        return PriceStoreResult(
            PriceStoreOutcome.NO_PRICES, f'{supplier_name} gave no prices for {supplier_part.SKU}; the old ones stay.'
        )
    if prices.currency not in currency_codes():
        return PriceStoreResult(
            PriceStoreOutcome.CURRENCY_NOT_ENABLED,
            f'{supplier_name} prices {supplier_part.SKU} in {prices.currency}, which is not one of InvenTree\'s '
            'currencies (Admin Center > Pricing > currency codes); the old prices stay.',
            prices,
        )
    if _stored_rows(supplier_part) == _wanted_rows(prices):
        return PriceStoreResult(
            PriceStoreOutcome.UNCHANGED, f'{supplier_part.SKU}: {_rows_text(prices)}, unchanged.', prices
        )
    try:
        with transaction.atomic():
            supplier_part.pricebreaks.all().delete()
            for each in prices.breaks:
                price_break = SupplierPriceBreak(
                    part=supplier_part, quantity=each.quantity, price=Money(each.unit_price, prices.currency)
                )
                price_break.full_clean()
                price_break.save()
    except ValidationError as error:
        return PriceStoreResult(
            PriceStoreOutcome.REFUSED,
            f'InvenTree refused the prices of {supplier_part.SKU}, so the old ones stay: {"; ".join(error.messages)}',
            prices,
        )
    return PriceStoreResult(PriceStoreOutcome.REPLACED, f'{supplier_part.SKU}: {_rows_text(prices)} saved.', prices)


def pricing_metadata_of(supplier_part: SupplierPart) -> dict:
    recorded = (supplier_part.metadata or {}).get(SUPPLIER_PART_PRICING_METADATA_KEY)
    return recorded if isinstance(recorded, dict) else {}


def record_pricing_metadata(
    supplier_part: SupplierPart,
    *,
    now_iso8601: str,
    source: str,
    outcome: str,
    message: str,
    prices_confirmed: bool,
    currency: str | None = None,
    flag: SupplierFlag | None = None,
    flag_known: bool = True,
) -> dict:
    """flag_known False keeps the recorded flag (the supplier could not be asked); True sets it to flag (None clears)."""
    stored_metadata, stored_note = SupplierPart.objects.filter(pk=supplier_part.pk).values_list('metadata', 'note').first()
    metadata = dict(stored_metadata or {})
    recorded = dict(metadata.get(SUPPLIER_PART_PRICING_METADATA_KEY) or {})
    previous_flag = recorded.get('flag') if isinstance(recorded.get('flag'), dict) else None
    recorded.update(last_attempt_at=now_iso8601, last_outcome=outcome, last_message=message, source=source)
    if prices_confirmed:
        recorded['last_refreshed_at'] = now_iso8601
        recorded['currency'] = currency
    if flag_known:
        if flag is None:
            recorded['flag'] = None
        elif previous_flag and previous_flag.get('reason') == flag.reason.value:
            recorded['flag'] = {**previous_flag, 'text': flag.text}
        else:
            recorded['flag'] = {'reason': flag.reason.value, 'text': flag.text, 'flagged_at': now_iso8601}
    note = _note_after_flag(stored_note or '', recorded)
    metadata[SUPPLIER_PART_PRICING_METADATA_KEY] = recorded
    changed_note = {'note': note} if note != (stored_note or '') else {}
    SupplierPart.objects.filter(pk=supplier_part.pk).update(metadata=metadata, **changed_note)
    supplier_part.metadata = metadata
    if changed_note:
        supplier_part.note = note
    return recorded


def _note_after_flag(note: str, recorded: dict) -> str:
    """Updates recorded['note_written'] and returns the supplier part's Note (see the module docstring)."""
    ours = recorded.get('note_written') or ''
    note_is_ours = not note.strip() or note == ours
    flag = recorded.get('flag')
    if flag and note_is_ours:
        recorded['note_written'] = f'{FLAG_NOTE_PREFIX}{flag["text"]}'[:SUPPLIER_PART_NOTE_MAXIMUM_LENGTH]
        return recorded['note_written']
    if not flag and ours and note == ours:
        recorded['note_written'] = None
        return ''
    if not note_is_ours:
        recorded['note_written'] = None
    return note


def store_prices_from_product(
    supplier_part: SupplierPart, product: DigiKeyProduct, *, user, now_iso8601: str, source: str
) -> PriceStoreResult:
    """On receive and check: the verified product's prices for the supplier part's own SKU, when the user may change
    supplier price breaks (InvenTree's purchase_order add and delete); the product's lifecycle sets or clears the flag.
    A product that does not list the supplier part's SKU stores nothing and records nothing."""
    if not user_may_store_price_breaks(user):
        return PriceStoreResult(
            PriceStoreOutcome.NOT_PERMITTED,
            'Prices were not saved: that needs the InvenTree permissions purchase_order.add and purchase_order.delete.',
        )
    if (supplier_part.SKU or '').strip() not in {each.strip() for each in product.digikey_product_numbers}:
        return PriceStoreResult(PriceStoreOutcome.NO_PRICES, f'{product.supplier.value} gave no prices for this SKU.')
    result = replace_supplier_price_breaks(supplier_part, product.prices_of_sku(supplier_part.SKU))
    record_pricing_metadata(
        supplier_part,
        now_iso8601=now_iso8601,
        source=source,
        outcome=result.outcome.value,
        message=result.message,
        prices_confirmed=result.outcome.confirms_prices,
        currency=result.prices.currency if result.prices else None,
        flag=lifecycle_flag_for(product),
    )
    return result
