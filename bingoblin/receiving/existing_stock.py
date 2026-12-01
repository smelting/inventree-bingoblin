"""Where the stock of an existing part already is, for the receive card's "Already in stock" hint.

One grouped query over the part's in-stock stock items (StockItem.IN_STOCK_FILTER: quantity above zero, not sold, not
installed, not consumed, not in production, an available status) gives per location the total quantity and the number
of stock items; the location's pathstring and the location are read in that same query, so the cost does not grow with
the number of locations. Stock without a location is one entry whose location_id, pathstring and web_url are None. The
biggest quantities come first and at most MAXIMUM_LISTED_LOCATIONS entries are listed; more_location_count says how
many were left out.
"""

from dataclasses import dataclass

from django.db.models import Count, Sum
from InvenTree.helpers import pui_url
from stock.models import StockItem

MAXIMUM_LISTED_LOCATIONS = 10


@dataclass(frozen=True)
class ExistingStockLocation:
    location_id: int | None
    pathstring: str | None
    quantity: float
    stock_item_count: int

    @property
    def web_url(self) -> str | None:
        return None if self.location_id is None else pui_url(f'/stock/location/{self.location_id}')


@dataclass(frozen=True)
class ExistingStock:
    locations: tuple[ExistingStockLocation, ...]
    more_location_count: int


def existing_stock_of_part(part_id: int) -> ExistingStock:
    rows = (
        StockItem.objects.filter(StockItem.IN_STOCK_FILTER, part_id=part_id)
        .values('location_id', 'location__pathstring')
        .annotate(total_quantity=Sum('quantity'), stock_item_count=Count('pk'))
        .order_by('-total_quantity', 'location__pathstring')
    )
    every_location = tuple(
        ExistingStockLocation(
            location_id=row['location_id'],
            pathstring=row['location__pathstring'],
            quantity=_whole_when_whole(row['total_quantity']),
            stock_item_count=row['stock_item_count'],
        )
        for row in rows
    )
    return ExistingStock(
        locations=every_location[:MAXIMUM_LISTED_LOCATIONS],
        more_location_count=max(0, len(every_location) - MAXIMUM_LISTED_LOCATIONS),
    )


def _whole_when_whole(quantity) -> int | float:
    return int(quantity) if quantity == int(quantity) else float(quantity)


def existing_stock_json(existing_stock: ExistingStock | None) -> dict | None:
    if existing_stock is None:
        return None
    return {
        'locations': [
            {
                'location_id': each.location_id,
                'pathstring': each.pathstring,
                'web_url': each.web_url,
                'quantity': each.quantity,
                'stock_item_count': each.stock_item_count,
            }
            for each in existing_stock.locations
        ],
        'more_location_count': existing_stock.more_location_count,
    }
