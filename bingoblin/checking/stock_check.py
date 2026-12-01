"""Stock check: count the stock item a scanned bag is, and record the count with InvenTree's own stocktake.

Which stock item (StockCheckPlan.candidates, suggested_stock_item_id):
- The bag's own stock item: previous_receipts_for(label) finds the stock items BinGoblin received from this very bag
  (prepack J license plate, picked DigiKey number + lot + label quantity + sales order, or LCSC number + label
  quantity + sales order and pick batch). When exactly one of them is
  on the identified part and countable, it is suggested ("this bag").
- Otherwise every countable stock item of the part is listed (location, quantity, batch, whether BinGoblin received it
  from this bag) and the user picks one; none is suggested. A bag receipt on another part blocks the check: the
  label and InvenTree disagree about what the bag is.
Countable: in stock (InvenTree's IN_STOCK_FILTER) and not serialized. At most MAXIMUM_LISTED_STOCK_ITEMS are listed,
the bag's own first. A part with serialized stock only, or with no countable stock item, cannot be stock checked.

The count is the pieces the user counted, a whole number >= 0; it is never taken from the label on its own (the label
says what the bag held when it shipped, not what is left). A count of 0 is refused when InvenTree would delete the
stock item on depletion (its delete_on_deplete): deleting stock is left to InvenTree itself.

Writing (apply_stock_count) runs in the caller's locked transaction: StockItem.stocktake(count, user, notes) records
InvenTree's "Stock counted" tracking entry (also when the count equals the quantity) and stamps the stocktake date and
user. The check is then recorded in the stock item's metadata under STOCK_CHECKS_METADATA_KEY as
{check_id: {checked_at, checked_by_username, quantity_before, quantity_after, raw_barcode, plugin_version}}, keeping
the newest MAXIMUM_RECORDED_STOCK_CHECKS, so a retried submission with the same check id is answered from there
(stock_item_counted_by_check_id) and never counted twice.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q

from stock.models import StockItem

from .. import PLUGIN_VERSION
from ..receiving.receive_plan import RECEIPT_METADATA_KEY, previous_receipts_for, stock_item_json
from ..scanner.scanned_label import ScannedLabel
from ..suppliers.digikey_api.conflict_resolution import (
    AppliedConflictResolution,
    conflict_resolutions_note_text,
    recorded_conflict_resolution_json,
)

STOCK_CHECKS_METADATA_KEY = 'bingoblin_stock_checks'
MAXIMUM_RECORDED_STOCK_CHECKS = 20
MAXIMUM_LISTED_STOCK_ITEMS = 50
CHECK_ID_MAXIMUM_LENGTH = 100
TRACKING_NOTE_MAXIMUM_LENGTH = 512


@dataclass(frozen=True)
class StockCheckCandidate:
    stock_item: StockItem
    received_from_this_bag: bool


@dataclass(frozen=True)
class StockCheckPlan:
    """blocked_reason set means nothing can be counted; candidates_truncated says the part has more countable stock
    items than are listed."""

    part_id: int
    candidates: tuple[StockCheckCandidate, ...]
    suggested_stock_item_id: int | None
    label_quantity: int | None
    blocked_reason: str | None = None
    candidates_truncated: bool = False

    def candidate(self, stock_item_id: int | None) -> StockCheckCandidate | None:
        return next((each for each in self.candidates if each.stock_item.pk == stock_item_id), None)


def countable_stock_items_of_part(part_id: int):
    return StockItem.objects.filter(StockItem.IN_STOCK_FILTER, part_id=part_id).filter(
        Q(serial__isnull=True) | Q(serial='')
    )


def stock_check_plan_for(part, label: ScannedLabel) -> StockCheckPlan:
    """Reads only. part is the identified Part."""
    bag_receipts = previous_receipts_for(label)
    on_other_parts = [each for each in bag_receipts if each.part_id != part.pk]
    common = dict(part_id=part.pk, label_quantity=label.quantity)
    if on_other_parts:
        other = on_other_parts[0]
        return StockCheckPlan(
            candidates=(),
            suggested_stock_item_id=None,
            blocked_reason=(
                f'BinGoblin received this bag into stock item {other.pk} of part "{other.part.full_name}", not of '
                f'"{part.full_name}", so it is unclear which stock this bag is. Check the stock item in InvenTree.'
            ),
            **common,
        )
    countable = countable_stock_items_of_part(part.pk).select_related('location', 'part')
    bag_receipt_ids = {each.pk for each in bag_receipts}
    countable_bag_receipts = list(countable.filter(pk__in=bag_receipt_ids).order_by('pk'))
    others = list(
        countable.exclude(pk__in=bag_receipt_ids).order_by('location__pathstring', 'pk')[:MAXIMUM_LISTED_STOCK_ITEMS + 1]
    )
    listed = [StockCheckCandidate(each, True) for each in countable_bag_receipts] + [
        StockCheckCandidate(each, False) for each in others
    ]
    truncated = len(listed) > MAXIMUM_LISTED_STOCK_ITEMS
    listed = listed[:MAXIMUM_LISTED_STOCK_ITEMS]
    if not listed:
        serialized_only = StockItem.objects.filter(StockItem.IN_STOCK_FILTER, part_id=part.pk).exists()
        return StockCheckPlan(
            candidates=(),
            suggested_stock_item_id=None,
            blocked_reason=(
                f'Part "{part.full_name}" has only serialized stock, which is counted per serial number in InvenTree.'
                if serialized_only
                else f'Part "{part.full_name}" has no stock item in stock to count. Receive the bag instead.'
            ),
            **common,
        )
    suggested = countable_bag_receipts[0].pk if len(countable_bag_receipts) == 1 else None
    return StockCheckPlan(
        candidates=tuple(listed), suggested_stock_item_id=suggested, candidates_truncated=truncated, **common
    )


def whole_count_or_none(value: object) -> int | None:
    """Whole numbers >= 0, also as digit-only text; booleans, fractions, negatives and anything else are None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer():
        return int(value) if value >= 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def quantity_number(quantity) -> int | float:
    return int(quantity) if quantity == int(quantity) else float(quantity)


def count_would_delete_stock_item(stock_item: StockItem, count: int) -> bool:
    return count == 0 and bool(stock_item.delete_on_deplete)


def stock_count_tracking_note(
    label: ScannedLabel,
    username: str,
    quantity_before,
    identity_conflict_resolutions: tuple[AppliedConflictResolution, ...] = (),
) -> str:
    details = [
        f'{label.supplier.value} {label.supplier_sku}' if label.supplier_sku else None,
        f'lot {label.lot_code}' if label.lot_code else None,
        f'label quantity {label.quantity}' if label.quantity else None,
        f'quantity before {quantity_number(quantity_before)}',
        conflict_resolutions_note_text(identity_conflict_resolutions),
    ]
    note = f'Counted by the BinGoblin plugin (bingoblin) for {username}: ' + ', '.join(each for each in details if each)
    return note[:TRACKING_NOTE_MAXIMUM_LENGTH]


@dataclass(frozen=True)
class StockCount:
    """quantity_before and quantity_after are the stock item's quantities around this count."""

    stock_item: StockItem
    quantity_before: int | float
    quantity_after: int | float
    checked_at: str | None = None
    checked_by_username: str | None = None
    identity_conflict_resolutions: list[dict] = field(default_factory=list)


def recorded_stock_checks_of(stock_item: StockItem) -> dict:
    return dict((stock_item.metadata or {}).get(STOCK_CHECKS_METADATA_KEY) or {})


def apply_stock_count(
    stock_item: StockItem,
    count: int,
    label: ScannedLabel,
    user,
    check_id: str | None,
    now_iso8601: str,
    identity_conflict_resolutions: tuple[AppliedConflictResolution, ...] = (),
) -> StockCount:
    """Inside the caller's transaction. Raises RuntimeError when InvenTree's stocktake refuses (the row is gone).
    identity_conflict_resolutions, the user's label-versus-DigiKey overrides, go to the tracking note and the record."""
    if not stock_item.lock_quantity():
        raise RuntimeError(f'Stock item {stock_item.pk} no longer exists.')
    quantity_before = stock_item.quantity
    username = user.get_username()
    recorded_resolutions = [
        recorded_conflict_resolution_json(each, username, now_iso8601) for each in identity_conflict_resolutions
    ]
    refused = stock_item.stocktake(
        Decimal(count),
        user,
        notes=stock_count_tracking_note(label, username, quantity_before, identity_conflict_resolutions),
    )
    if refused is False:
        raise RuntimeError(f'InvenTree refused to count stock item {stock_item.pk}.')
    stock_item.refresh_from_db()
    if check_id:
        recorded = recorded_stock_checks_of(stock_item)
        recorded[check_id] = {
            'checked_at': now_iso8601,
            'checked_by_username': username,
            'quantity_before': quantity_number(quantity_before),
            'quantity_after': quantity_number(stock_item.quantity),
            'raw_barcode': label.raw_barcode,
            'plugin_version': PLUGIN_VERSION,
            'identity_conflict_resolutions': recorded_resolutions,
        }
        newest = dict(
            sorted(recorded.items(), key=lambda each: each[1].get('checked_at') or '')[-MAXIMUM_RECORDED_STOCK_CHECKS:]
        )
        metadata = dict(stock_item.metadata or {})
        metadata[STOCK_CHECKS_METADATA_KEY] = newest
        StockItem.objects.filter(pk=stock_item.pk).update(metadata=metadata)
        stock_item.metadata = metadata
    return StockCount(
        stock_item=stock_item,
        quantity_before=quantity_number(quantity_before),
        quantity_after=quantity_number(stock_item.quantity),
        checked_at=now_iso8601,
        checked_by_username=username,
        identity_conflict_resolutions=recorded_resolutions,
    )


def stock_item_counted_by_check_id(check_id: str | None) -> StockItem | None:
    check_id = (check_id or '').strip()
    if not check_id:
        return None
    return (
        StockItem.objects.filter(**{f'metadata__{STOCK_CHECKS_METADATA_KEY}__has_key': check_id})
        .select_related('location', 'part')
        .order_by('pk')
        .first()
    )


def recorded_stock_count(stock_item: StockItem, check_id: str) -> StockCount:
    recorded = recorded_stock_checks_of(stock_item).get(check_id) or {}
    return StockCount(
        stock_item=stock_item,
        quantity_before=recorded.get('quantity_before'),
        quantity_after=recorded.get('quantity_after'),
        checked_at=recorded.get('checked_at'),
        checked_by_username=recorded.get('checked_by_username'),
        identity_conflict_resolutions=list(recorded.get('identity_conflict_resolutions') or []),
    )


def stock_check_candidate_json(candidate: StockCheckCandidate) -> dict:
    recorded = (candidate.stock_item.metadata or {}).get(RECEIPT_METADATA_KEY) or {}
    return {
        'stock_item': stock_item_json(candidate.stock_item),
        'received_from_this_bag': candidate.received_from_this_bag,
        'received_at': recorded.get('received_at') if candidate.received_from_this_bag else None,
        'delete_on_deplete': bool(candidate.stock_item.delete_on_deplete),
    }


def stock_check_plan_json(plan: StockCheckPlan) -> dict:
    return {
        'candidates': [stock_check_candidate_json(each) for each in plan.candidates],
        'suggested_stock_item_id': plan.suggested_stock_item_id,
        'candidates_truncated': plan.candidates_truncated,
        'label_quantity': plan.label_quantity,
        'blocked_reason': plan.blocked_reason,
    }


def stock_count_json(count: StockCount) -> dict:
    return {
        'stock_item': stock_item_json(count.stock_item),
        'quantity_before': count.quantity_before,
        'quantity_after': count.quantity_after,
        'checked_at': count.checked_at,
        'checked_by_username': count.checked_by_username,
        'identity_conflict_resolutions': count.identity_conflict_resolutions,
    }
