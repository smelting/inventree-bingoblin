"""A supplier's quantity price breaks for one orderable SKU, read from its own answer, values and currency verbatim.

Each supplier says it differently, and each reader below takes only what that supplier states, never a guess:

- DigiKey Product Information v4: ProductVariations[].StandardPricing [{BreakQuantity, UnitPrice, TotalPrice}] per
  packaging (each variation is its own SKU), in the currency of the answer's SearchLocaleUsed.Currency.
- Mouser Search API v1: Parts[].PriceBreaks [{Quantity, Price, Currency}], Price being text formatted for display
  ("$0.10", "0,123 €"). Every break must name the same Currency; Price is read only when its decimal separator is
  certain (displayed_price_or_none says when it is).
- LCSC product JSON: result.productPriceList [{ladder, usdPrice, ...}]. usdPrice is LCSC's price in US dollars
  whatever currency the website shows, so the currency is USD; the other price fields follow the visitor's chosen
  currency, which an anonymous request does not state.

A list that is missing, empty, or has any break that cannot be read gives no price breaks at all: a partial table is
never stored. Quantities are whole numbers >= 1, unit prices decimals >= 0; breaks are sorted by quantity and a
quantity listed twice makes the list unreadable.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

CURRENCY_CODE_PATTERN = re.compile(r'[A-Z]{3}')
DISPLAYED_PRICE_CHARACTERS_KEPT = re.compile(r'[^0-9.,]')
LCSC_PRICE_CURRENCY = 'USD'


@dataclass(frozen=True)
class SupplierPriceBreak:
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True)
class SupplierPrices:
    """currency is an ISO 4217 code as the supplier gave it; breaks are sorted by quantity and never empty."""

    currency: str
    breaks: tuple[SupplierPriceBreak, ...]

    def as_json(self) -> dict:
        return {
            'currency': self.currency,
            'breaks': [{'quantity': each.quantity, 'unit_price': str(each.unit_price)} for each in self.breaks],
        }


def currency_code_or_none(value: object) -> str | None:
    text = value.strip().upper() if isinstance(value, str) else ''
    return text if CURRENCY_CODE_PATTERN.fullmatch(text) else None


def _whole_quantity_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if isinstance(value, int) and value >= 1 else None


def decimal_price_or_none(value: object) -> Decimal | None:
    """A JSON number or plain numeric text ("0.0045"); a float is read through its shortest text, so 0.1 is 0.1."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        price = Decimal(str(value).strip()) if isinstance(value, (int, float, str)) else None
    except InvalidOperation:
        return None
    return price if price is not None and price.is_finite() and price >= 0 else None


def displayed_price_or_none(text: object) -> Decimal | None:
    """A price formatted for display, as Mouser sends it: currency symbols and spaces are dropped, then
    - with both "." and ",", the last one is the decimal separator ("1,234.50", "1.234,50");
    - with "," only, it is the decimal separator when exactly one "," is followed by anything but three digits
      ("0,123" is ambiguous only by its digit count, so a leading "0" also decides: "0,123" is 0.123);
    - with "." only, "." is the decimal separator.
    Anything else ("1,234" with no leading zero, several commas with no point) is not read."""
    if not isinstance(text, str):
        return None
    kept = DISPLAYED_PRICE_CHARACTERS_KEPT.sub('', text)
    if not kept or not any(each.isdigit() for each in kept):
        return None
    if '.' in kept and ',' in kept:
        decimal_separator = '.' if kept.rfind('.') > kept.rfind(',') else ','
        thousands_separator = ',' if decimal_separator == '.' else '.'
        normalized = kept.replace(thousands_separator, '').replace(decimal_separator, '.')
    elif ',' in kept:
        whole, _, fraction = kept.partition(',')
        if ',' in fraction or (len(fraction) == 3 and whole != '0'):
            return None
        normalized = f'{whole}.{fraction}'
    else:
        normalized = kept
    if normalized.count('.') > 1:
        return None
    return decimal_price_or_none(normalized)


def _sorted_breaks_or_none(breaks: list[SupplierPriceBreak]) -> tuple[SupplierPriceBreak, ...] | None:
    quantities = [each.quantity for each in breaks]
    if not breaks or len(set(quantities)) != len(quantities):
        return None
    return tuple(sorted(breaks, key=lambda each: each.quantity))


def digikey_standard_pricing(standard_pricing: object, currency: str | None) -> SupplierPrices | None:
    if currency_code_or_none(currency) is None or not isinstance(standard_pricing, list):
        return None
    breaks = []
    for each in standard_pricing:
        if not isinstance(each, dict):
            return None
        quantity = _whole_quantity_or_none(each.get('BreakQuantity'))
        unit_price = decimal_price_or_none(each.get('UnitPrice'))
        if quantity is None or unit_price is None:
            return None
        breaks.append(SupplierPriceBreak(quantity, unit_price))
    sorted_breaks = _sorted_breaks_or_none(breaks)
    return SupplierPrices(currency_code_or_none(currency), sorted_breaks) if sorted_breaks else None


def mouser_price_breaks(price_breaks: object) -> SupplierPrices | None:
    if not isinstance(price_breaks, list):
        return None
    breaks, currencies = [], set()
    for each in price_breaks:
        if not isinstance(each, dict):
            return None
        quantity = _whole_quantity_or_none(each.get('Quantity'))
        unit_price = displayed_price_or_none(each.get('Price'))
        currency = currency_code_or_none(each.get('Currency'))
        if quantity is None or unit_price is None or currency is None:
            return None
        breaks.append(SupplierPriceBreak(quantity, unit_price))
        currencies.add(currency)
    sorted_breaks = _sorted_breaks_or_none(breaks)
    return SupplierPrices(currencies.pop(), sorted_breaks) if sorted_breaks and len(currencies) == 1 else None


def lcsc_price_list(product_price_list: object) -> SupplierPrices | None:
    if not isinstance(product_price_list, list):
        return None
    breaks = []
    for each in product_price_list:
        if not isinstance(each, dict):
            return None
        quantity = _whole_quantity_or_none(each.get('ladder'))
        unit_price = decimal_price_or_none(each.get('usdPrice'))
        if quantity is None or unit_price is None:
            return None
        breaks.append(SupplierPriceBreak(quantity, unit_price))
    sorted_breaks = _sorted_breaks_or_none(breaks)
    return SupplierPrices(LCSC_PRICE_CURRENCY, sorted_breaks) if sorted_breaks else None
