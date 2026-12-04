"""A TI 2D label's DigiKey lookup: the label names no supplier part, so DigiKey is searched for exactly its 1P (the TI
orderable part number, suffixes such as R, T and /NOPB kept) and only products made by Texas Instruments count.

The LabelLookupFlow of label_lookup.py with three differences:

1. The search follows the DigiKey fallback's quota rule (receiving/digikey_parameter_fallback.py): an answer DigiKey
   gave recently is reused, and a new search is refused with TiLookupKeptInReserveError while fewer than
   DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE requests are left today.
2. An exact match is the MPN search's identity rule (letter for letter, case and surrounding whitespace aside) with
   DigiKey's manufacturer named exactly Texas Instruments. A product whose MPN differs only in case is not a
   conflict; the card says so and DigiKey's spelling is stored.
3. A typed MPN is refused: the label's 1P is the identity. No exact match explains that DigiKey has no exact match
   for the TI part number, naming any other manufacturer DigiKey lists it by; the caller receives nothing.

One match in a complete search is VERIFIED without a DigiKey part number: the receive plan asks the user which
DigiKey packaging (Cut Tape, Tape & Reel, Digi-Reel) the bag is, never guessing. Several matches, or one in a
truncated search, are candidates to pick.
"""

from .client import DigiKeyApiClient
from .errors import DigiKeyProductNotFoundError
from .identity_check import IdentityConflict, present_or_none, returned_distinct_products
from .label_lookup import FollowUpChoiceKind, LabelLookupFlow, LabelLookupRequest, LabelLookupResult
from .products import DigiKeyProduct, KeywordSearchResult
from .rate_limit import DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE

TEXAS_INSTRUMENTS = 'Texas Instruments'
TI_LABEL_MATCH_NOTICE = (
    'TI label, matched to DigiKey by the TI part number (1P) with manufacturer Texas Instruments: a TI label names no '
    'supplier part, so it is received as a DigiKey part.'
)


class TiLookupKeptInReserveError(Exception):
    def __init__(self, daily_remaining: int):
        self.daily_remaining = daily_remaining
        super().__init__(
            f'DigiKey was not asked about this TI label: only {daily_remaining} DigiKey requests are left today, kept '
            'for identifying DigiKey bags. Try again tomorrow.'
        )


def same_part_number_case_aside(first: str | None, second: str | None) -> bool:
    return (first or '').strip().lower() == (second or '').strip().lower() and bool((first or '').strip())


def is_made_by_texas_instruments(product: DigiKeyProduct) -> bool:
    return (product.manufacturer.name or '').strip() == TEXAS_INSTRUMENTS


class TiLabelLookupFlow(LabelLookupFlow):
    retries_label_mpn_without_trailing_parenthesised_groups = False

    def __init__(self, request: LabelLookupRequest, client: DigiKeyApiClient):
        super().__init__(request, client)
        self.reject(
            FollowUpChoiceKind.TYPED_MANUFACTURER_PART_NUMBER,
            self.typed_mpn,
            'A TI label is looked up by its own TI part number (1P) only.',
        )
        self.typed_mpn = None
        self.other_manufacturer_names: tuple[str, ...] = ()

    def search_result_for(self, searched_mpn: str) -> KeywordSearchResult | None:
        lookup = self.client.cached_keyword_search_or_none(searched_mpn)
        if lookup is None:
            last_rate_limit = self.client.last_rate_limit
            daily_remaining = last_rate_limit.daily_remaining if last_rate_limit else None
            if daily_remaining is not None and daily_remaining < DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE:
                raise TiLookupKeptInReserveError(daily_remaining)
            try:
                lookup = self.client.cached_keyword_search(searched_mpn)
            except DigiKeyProductNotFoundError:
                return None
        self.rate_limit = lookup.rate_limit
        return lookup.result

    def exact_products_in(
        self, searched_mpn: str, search_result: KeywordSearchResult | None
    ) -> tuple[DigiKeyProduct, ...]:
        same_part_number = tuple(
            each
            for each in returned_distinct_products(search_result)
            if same_part_number_case_aside(each.manufacturer_product_number, searched_mpn)
        )
        self.other_manufacturer_names = tuple(
            sorted(
                {each.manufacturer.name.strip() for each in same_part_number if not is_made_by_texas_instruments(each)}
            )
        )
        return tuple(each for each in same_part_number if is_made_by_texas_instruments(each))

    def not_found_explanation(self, searched_mpn: str | None) -> str:
        if searched_mpn is None:
            return 'This TI label has no TI part number (1P), so DigiKey cannot be searched. Nothing is received.'
        other_manufacturers = (
            f' DigiKey lists "{searched_mpn}" only by {", ".join(self.other_manufacturer_names)}, which is not the '
            'manufacturer on this label.'
            if self.other_manufacturer_names
            else ''
        )
        return (
            f'DigiKey has no exact match for TI part number "{searched_mpn}" made by Texas Instruments.'
            f'{other_manufacturers} BinGoblin does not guess a similar part, so nothing is received; the lot, date '
            'code and ship trace code are shown as printed.'
        )

    def verified_product_notices(self, product: DigiKeyProduct) -> tuple[str, ...]:
        if present_or_none(product.manufacturer_product_number) == self.label_mpn:
            return (TI_LABEL_MATCH_NOTICE,)
        return (
            TI_LABEL_MATCH_NOTICE,
            f'DigiKey spells the TI part number "{product.manufacturer_product_number}" (the label: "{self.label_mpn}"); '
            'they differ only in letter case, and DigiKey\'s spelling is stored.',
        )

    def label_manufacturer_part_number_conflict(self, product: DigiKeyProduct) -> IdentityConflict | None:
        return None


def look_up_ti_label_with_digikey(request: LabelLookupRequest, client: DigiKeyApiClient) -> LabelLookupResult:
    """Raises TiLookupKeptInReserveError when the daily reserve stops the search; every DigiKeyApiError but
    not-found propagates."""
    return TiLabelLookupFlow(request, client).run()
