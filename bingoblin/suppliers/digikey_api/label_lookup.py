"""The whole DigiKey lookup for one label, including the user's follow-up answers (decisions 1, 2, 6 and 11).

1. A garbled scan makes no API call.
2. A label SKU is looked up first. When DigiKey knows it, the SKU cross-check decides (VERIFIED or CONFLICT) and a
   typed MPN or candidate pick in the request is refused, since the label already names the product.
3. When DigiKey does not know the SKU (404), or the label has none, the MPN is searched: the user's typed MPN when
   given, otherwise the label's. No MPN at all is NOT_FOUND, which invites the user to type one. A label MPN without
   an exact match that ends in parenthesised groups is searched once more without them ("SM02B-ZESS-TB(LF)(SN)" as
   "SM02B-ZESS-TB"); what that finds still differs from the label's MPN, so it is a CONFLICT until the user resolves it.
4. Exactly one exact-MPN product in a complete search is VERIFIED. Several (or one in a truncated search) are
   candidates for the user to pick when there are at most MAXIMUM_CANDIDATES_TO_PICK_FROM, otherwise
   TOO_MANY_MATCHES until a manufacturer-name filter narrows them. A pick is honoured only when its candidate key is
   among the candidates this very lookup offers; the client never supplies product data.
5. A product verified by MPN search is still compared with the label's own MPN (a typed MPN that differs from the
   label's is a conflict). A label SKU DigiKey did not know is reported in label_sku_unknown_to_digikey.
6. A CONFLICT becomes VERIFIED only when the user resolved every one of its conflicts explicitly (conflict_resolution.py);
   the result then keeps the conflicts and lists applied_conflict_resolutions, and DigiKey's product stays the source of
   the product data. Resolutions sent for a lookup without conflicts are rejected.

Every DigiKeyApiError other than not-found propagates to the caller.

Mouser's lookup takes the same flow (LabelLookupFlow with its supplier and not-found error, suppliers/mouser_api/
label_lookup.py): its label's Mouser part number when it has one, else the MPN search, every message naming Mouser.
A Mouser product is exactly one Mouser part number (SUPPLIERS_WHOSE_PRODUCT_IS_ONE_PART_NUMBER), so a product verified
by MPN search names its own part number; several Mouser part numbers for one MPN are candidates for the user to pick.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from ...scanner.scanned_label import Supplier
from .client import DigiKeyApiClient
from .conflict_resolution import (
    AppliedConflictResolution,
    ConflictResolutionChoice,
    RequestedConflictResolution,
    applied_resolution_for,
    resolve_identity_conflicts,
)
from .errors import DigiKeyProductNotFoundError
from .identity_check import (
    IdentityCheckOutcome,
    IdentityCheckResult,
    IdentityConflict,
    ConflictKind,
    LabelIdentityClaim,
    LookupKind,
    candidate_for_product,
    cross_check_sku_lookup,
    exact_manufacturer_part_number_matches,
    lifecycle_notices_for_product,
    manufacturer_part_number_conflict,
    present_or_none,
    verified_identity_for_product,
)
from .products import DigiKeyProduct, KeywordSearchResult
from .rate_limit import RateLimitStatus

MAXIMUM_CANDIDATES_TO_PICK_FROM = 5
SUPPLIERS_WHOSE_PRODUCT_IS_ONE_PART_NUMBER = frozenset({Supplier.MOUSER})
TRAILING_PARENTHESISED_GROUPS = re.compile(r'(?:\s*\([^()]*\))+$')


class LabelLookupOutcome(StrEnum):
    VERIFIED = 'verified'
    CONFLICT = 'conflict'
    NOT_FOUND = 'not_found'
    CHOOSE_CANDIDATE = 'choose_candidate'
    TOO_MANY_MATCHES = 'too_many_matches'
    REFUSED_GARBLED_SCAN = 'refused_garbled_scan'
    NOTHING_TO_LOOK_UP = 'nothing_to_look_up'


class ManufacturerPartNumberSource(StrEnum):
    LABEL = 'label'
    TYPED_BY_USER = 'typed_by_user'


class FollowUpChoiceKind(StrEnum):
    TYPED_MANUFACTURER_PART_NUMBER = 'typed_manufacturer_part_number'
    DIGIKEY_CANDIDATE = 'digikey_candidate_key'
    MANUFACTURER_NAME_FILTER = 'narrow_by_manufacturer_name'
    MANUFACTURER = 'manufacturer_choice'
    MANUFACTURER_PART = 'manufacturer_part_choice'
    IDENTITY_CONFLICT_RESOLUTIONS = 'identity_conflict_resolutions'


@dataclass(frozen=True)
class RejectedFollowUpChoice:
    """A follow-up answer the server did not use, and why; the result is computed as if it had not been sent."""

    choice: FollowUpChoiceKind
    sent_value: str
    message: str


@dataclass(frozen=True)
class LabelLookupRequest:
    """claim comes from the server's own decode of the scan; the other fields are the user's follow-up answers."""

    claim: LabelIdentityClaim
    typed_manufacturer_part_number: str | None = None
    chosen_candidate_key: str | None = None
    manufacturer_name_filter: str | None = None
    conflict_resolutions: tuple[RequestedConflictResolution, ...] = ()


@dataclass(frozen=True)
class LabelLookupResult:
    """identity_check carries the verified identity, DigiKey's product, conflicts and lifecycle notices.

    candidates are the exact-MPN products offered for a pick (CHOOSE_CANDIDATE only); exact_match_count is how many
    exact-MPN products the search returned before any narrowing, exact_match_manufacturer_names their distinct
    manufacturers (to narrow by); rate_limit is from DigiKey's latest answer.
    """

    outcome: LabelLookupOutcome
    identity_check: IdentityCheckResult
    label_sku_unknown_to_digikey: str | None = None
    searched_manufacturer_part_number: str | None = None
    searched_manufacturer_part_number_source: ManufacturerPartNumberSource | None = None
    candidates: tuple[DigiKeyProduct, ...] = ()
    exact_match_count: int | None = None
    exact_match_manufacturer_names: tuple[str, ...] = ()
    candidate_list_may_be_incomplete: bool = False
    rate_limit: RateLimitStatus | None = None
    rejected_choices: tuple[RejectedFollowUpChoice, ...] = ()
    notices: tuple[str, ...] = field(default_factory=tuple)
    applied_conflict_resolutions: tuple[AppliedConflictResolution, ...] = ()

    @property
    def verified_product(self) -> DigiKeyProduct | None:
        return self.identity_check.digikey_product if self.outcome is LabelLookupOutcome.VERIFIED else None

    @property
    def is_resolved_by_user(self) -> bool:
        return self.outcome is LabelLookupOutcome.VERIFIED and bool(self.applied_conflict_resolutions)

    @property
    def digikey_part_number_resolution(self) -> AppliedConflictResolution | None:
        return applied_resolution_for(self.applied_conflict_resolutions, ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS)

    @property
    def manufacturer_part_number_resolution(self) -> AppliedConflictResolution | None:
        return applied_resolution_for(self.applied_conflict_resolutions, ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS)

    @property
    def manufacturer_part_number_for_inventree(self) -> str | None:
        """The MPN the InvenTree part and manufacturer part get: the user's resolution, else DigiKey's."""
        product = self.verified_product
        if product is None:
            return None
        resolution = self.manufacturer_part_number_resolution
        return resolution.chosen_value if resolution is not None else product.manufacturer_product_number


def candidate_key_for_product(product: DigiKeyProduct) -> str:
    """Stable across lookups and distinct for every product distinct_products keeps apart (Diotec BAT54 is listed
    twice under different SKU families): DigiKey manufacturer id, MPN and every DigiKey part number."""
    return '|'.join(
        (str(product.manufacturer.manufacturer_id), product.manufacturer_product_number, *product.digikey_product_numbers)
    )


def without_trailing_parenthesised_groups(manufacturer_part_number: str) -> str | None:
    """None when there is no such group, or nothing is left without them."""
    shortened = present_or_none(TRAILING_PARENTHESISED_GROUPS.sub('', manufacturer_part_number))
    return shortened if shortened != manufacturer_part_number else None


def _manufacturer_name_contains(product: DigiKeyProduct, name_filter: str) -> bool:
    return name_filter.casefold() in product.manufacturer.name.casefold()


def resolution_notices(
    applied_resolutions: tuple[AppliedConflictResolution, ...], product: DigiKeyProduct
) -> tuple[str, ...]:
    """What the user's resolutions mean for the records: whose values go where."""
    supplier_name = product.supplier.value
    notices = []
    for each in applied_resolutions:
        if each.choice is ConflictResolutionChoice.DIGIKEY:
            continue
        if each.conflict.kind is ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS:
            notices.append(
                f'The {supplier_name} supplier part gets the label\'s number "{each.chosen_value}" (what was bought); '
                f'the product data comes from {supplier_name}\'s {product.manufacturer_product_number}.'
            )
        elif each.chosen_value != product.manufacturer_product_number:
            notices.append(
                f'The part and its manufacturer part get the MPN you chose, "{each.chosen_value}"; the description, '
                f'parameters and photo come from {supplier_name}\'s {product.manufacturer_product_number}.'
            )
    return tuple(notices)


@dataclass(frozen=True)
class SettledConflicts:
    """A lookup's outcome after the user's conflict resolutions were applied (settle_conflicts_with_user_resolutions)."""

    outcome: LabelLookupOutcome
    identity_check: IdentityCheckResult
    applied_resolutions: tuple[AppliedConflictResolution, ...]
    rejected_choices: tuple[RejectedFollowUpChoice, ...]
    notices: tuple[str, ...]


def settle_conflicts_with_user_resolutions(
    outcome: LabelLookupOutcome,
    check: IdentityCheckResult,
    requested_resolutions: tuple[RequestedConflictResolution, ...],
    label_sku: str | None,
    supplier: Supplier = Supplier.DIGIKEY,
) -> SettledConflicts:
    """Shared by the DigiKey and LCSC lookups. A CONFLICT becomes VERIFIED when every conflict has a valid
    resolution; otherwise it stays CONFLICT, with the valid ones listed so the card can show them. Resolutions sent for
    any other outcome are rejected. Every message names supplier, whose lookup this was."""
    product = check.digikey_product
    supplier_name = supplier.value
    if outcome is not LabelLookupOutcome.CONFLICT:
        rejected = tuple(
            RejectedFollowUpChoice(
                FollowUpChoiceKind.IDENTITY_CONFLICT_RESOLUTIONS,
                f'{each.conflict_kind}: {each.choice} "{each.value or ""}"',
                f'The label and {supplier_name} do not disagree here, so there is nothing to resolve.',
            )
            for each in requested_resolutions
        )
        return SettledConflicts(outcome, check, (), rejected, ())
    resolved = resolve_identity_conflicts(check.conflicts, requested_resolutions)
    rejected = tuple(
        RejectedFollowUpChoice(FollowUpChoiceKind.IDENTITY_CONFLICT_RESOLUTIONS, each.sent_value, each.message)
        for each in resolved.rejected
    )
    if not resolved.every_conflict_is_resolved or product is None:
        return SettledConflicts(LabelLookupOutcome.CONFLICT, check, resolved.applied, rejected, ())
    sku_resolution = applied_resolution_for(resolved.applied, ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS)
    if sku_resolution is not None and sku_resolution.choice is ConflictResolutionChoice.DIGIKEY:
        matched_variation = next(
            each
            for each in product.variations
            if present_or_none(each.digikey_product_number) == sku_resolution.chosen_value
        )
    elif sku_resolution is not None:
        matched_variation = None
    else:
        matched_variation = next(
            (each for each in product.variations if label_sku and each.digikey_product_number == label_sku),
            None,
        )
    resolved_check = IdentityCheckResult(
        outcome=IdentityCheckOutcome.VERIFIED,
        looked_up_by=check.looked_up_by,
        looked_up_value=check.looked_up_value,
        verified_identity=verified_identity_for_product(product, matched_variation),
        digikey_product=product,
        conflicts=check.conflicts,
        lifecycle_notices=check.lifecycle_notices,
        explanation=(
            f'The label and {supplier_name} disagreed; you chose: '
            + '; '.join(each.description() for each in resolved.applied)
            + f'. The product data comes from {supplier_name}\'s {product.manufacturer.name} '
            f'{product.manufacturer_product_number}.'
        ),
    )
    return SettledConflicts(
        LabelLookupOutcome.VERIFIED,
        resolved_check,
        resolved.applied,
        rejected,
        resolution_notices(resolved.applied, product),
    )


class LabelLookupFlow:
    """client has product_details(sku) and keyword_search(mpn), each answering with .product or .result and
    .rate_limit; not_found_error is what product_details raises when the supplier has no such part number.
    A subclass that never reports a label MPN conflict must not retry with a shortened label MPN."""

    retries_label_mpn_without_trailing_parenthesised_groups = True

    def __init__(
        self,
        request: LabelLookupRequest,
        client,
        supplier: Supplier = Supplier.DIGIKEY,
        not_found_error: type[Exception] = DigiKeyProductNotFoundError,
    ):
        self.request = request
        self.client = client
        self.supplier = supplier
        self.supplier_name = supplier.value
        self.not_found_error = not_found_error
        self.claim = request.claim
        self.label_sku = present_or_none(self.claim.digikey_sku)
        self.label_mpn = present_or_none(self.claim.manufacturer_part_number)
        self.typed_mpn = present_or_none(request.typed_manufacturer_part_number)
        self.candidate_key = present_or_none(request.chosen_candidate_key)
        self.name_filter = present_or_none(request.manufacturer_name_filter)
        self.rate_limit: RateLimitStatus | None = None
        self.rejected_choices: list[RejectedFollowUpChoice] = []
        self.label_sku_unknown_to_digikey: str | None = None
        self.shortened_label_mpn_searched: str | None = None

    def result(self, outcome: LabelLookupOutcome, identity_check: IdentityCheckResult, **fields) -> LabelLookupResult:
        settled = settle_conflicts_with_user_resolutions(
            outcome, identity_check, self.request.conflict_resolutions, self.label_sku, self.supplier
        )
        self.rejected_choices.extend(settled.rejected_choices)
        return LabelLookupResult(
            outcome=settled.outcome,
            identity_check=settled.identity_check,
            label_sku_unknown_to_digikey=self.label_sku_unknown_to_digikey,
            rate_limit=self.rate_limit,
            rejected_choices=tuple(self.rejected_choices),
            applied_conflict_resolutions=settled.applied_resolutions,
            **{**fields, 'notices': (*fields.get('notices', ()), *settled.notices)},
        )

    def reject(self, choice: FollowUpChoiceKind, sent_value: str | None, message: str) -> None:
        if sent_value is not None:
            self.rejected_choices.append(RejectedFollowUpChoice(choice, sent_value, message))

    def reject_unused_search_choices(self, reason: str) -> None:
        self.reject(FollowUpChoiceKind.TYPED_MANUFACTURER_PART_NUMBER, self.typed_mpn, reason)
        self.reject(FollowUpChoiceKind.DIGIKEY_CANDIDATE, self.candidate_key, reason)
        self.reject(FollowUpChoiceKind.MANUFACTURER_NAME_FILTER, self.name_filter, reason)

    def run(self) -> LabelLookupResult:
        if self.claim.scan_is_garbled:
            check = IdentityCheckResult(
                outcome=IdentityCheckOutcome.REFUSED_GARBLED_SCAN,
                looked_up_by=None,
                looked_up_value=None,
                explanation='The scan is garbled, so nothing from it is looked up or verified. Rescan the label.',
            )
            return self.result(LabelLookupOutcome.REFUSED_GARBLED_SCAN, check)
        if self.label_sku is None and self.label_mpn is None and self.typed_mpn is None:
            check = IdentityCheckResult(
                outcome=IdentityCheckOutcome.NOTHING_TO_LOOK_UP,
                looked_up_by=None,
                looked_up_value=None,
                explanation=f'The label carries neither a {self.supplier_name} part number nor a manufacturer part number.',
            )
            return self.result(LabelLookupOutcome.NOTHING_TO_LOOK_UP, check)
        if self.label_sku is not None:
            try:
                lookup = self.client.product_details(self.label_sku)
            except self.not_found_error:
                self.label_sku_unknown_to_digikey = self.label_sku
            else:
                self.rate_limit = lookup.rate_limit
                return self.result_of_sku_lookup(lookup.product)
        return self.search_manufacturer_part_number()

    def result_of_sku_lookup(self, product: DigiKeyProduct) -> LabelLookupResult:
        self.reject_unused_search_choices(
            f'{self.supplier_name} knows the label\'s part number "{self.label_sku}", so the label decides and this was '
            'not used.'
        )
        check = cross_check_sku_lookup(self.claim, product, self.supplier)
        outcome = (
            LabelLookupOutcome.VERIFIED
            if check.outcome is IdentityCheckOutcome.VERIFIED
            else LabelLookupOutcome.CONFLICT
        )
        return self.result(outcome, check)

    def not_found_explanation(self, searched_mpn: str | None) -> str:
        sku_part = (
            f'{self.supplier_name} part number "{self.label_sku}" not found. '
            if self.label_sku_unknown_to_digikey
            else ''
        )
        if searched_mpn is None:
            return sku_part + 'The label has no manufacturer part number to search for; type it from the bag.'
        or_shortened = f' or "{self.shortened_label_mpn_searched}"' if self.shortened_label_mpn_searched else ''
        return (
            sku_part
            + f'{self.supplier_name} has no product whose manufacturer part number is exactly '
            f'"{searched_mpn}"{or_shortened}. '
            'Check it and type the manufacturer part number from the bag.'
        )

    def search_manufacturer_part_number(self) -> LabelLookupResult:
        if self.typed_mpn is not None:
            searched_mpn, source = self.typed_mpn, ManufacturerPartNumberSource.TYPED_BY_USER
        elif self.label_mpn is not None:
            searched_mpn, source = self.label_mpn, ManufacturerPartNumberSource.LABEL
        else:
            searched_mpn, source = None, None
        search_fields = dict(
            searched_manufacturer_part_number=searched_mpn, searched_manufacturer_part_number_source=source
        )
        if searched_mpn is None:
            self.reject_unused_search_choices('There is no manufacturer part number to search for.')
            check = IdentityCheckResult(
                outcome=IdentityCheckOutcome.NOT_FOUND,
                looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
                looked_up_value=self.label_sku,
                explanation=self.not_found_explanation(None),
            )
            return self.result(LabelLookupOutcome.NOT_FOUND, check, **search_fields)

        search_result = self.search_result_for(searched_mpn)
        exact_products = self.exact_products_in(searched_mpn, search_result)
        if (
            not exact_products
            and source is ManufacturerPartNumberSource.LABEL
            and self.retries_label_mpn_without_trailing_parenthesised_groups
            and (shortened_mpn := without_trailing_parenthesised_groups(searched_mpn)) is not None
        ):
            self.shortened_label_mpn_searched = shortened_mpn
            shortened_search_result = self.search_result_for(shortened_mpn)
            if shortened_products := self.exact_products_in(shortened_mpn, shortened_search_result):
                searched_mpn, search_result, exact_products = shortened_mpn, shortened_search_result, shortened_products
                search_fields['searched_manufacturer_part_number'] = shortened_mpn
        search_is_truncated = bool(search_result and search_result.is_truncated)
        common = dict(looked_up_by=LookupKind.MANUFACTURER_PART_NUMBER, looked_up_value=searched_mpn)
        search_fields['exact_match_count'] = len(exact_products)
        search_fields['exact_match_manufacturer_names'] = tuple(
            dict.fromkeys(each.manufacturer.name for each in exact_products)
        )

        if not exact_products:
            no_candidates = f'{self.supplier_name} offered no candidates.'
            self.reject(FollowUpChoiceKind.DIGIKEY_CANDIDATE, self.candidate_key, no_candidates)
            self.reject(FollowUpChoiceKind.MANUFACTURER_NAME_FILTER, self.name_filter, no_candidates)
            check = IdentityCheckResult(
                outcome=IdentityCheckOutcome.NOT_FOUND, explanation=self.not_found_explanation(searched_mpn), **common
            )
            return self.result(LabelLookupOutcome.NOT_FOUND, check, **search_fields)

        if len(exact_products) == 1 and not search_is_truncated:
            self.reject(
                FollowUpChoiceKind.DIGIKEY_CANDIDATE,
                self.candidate_key,
                f'Exactly one {self.supplier_name} product has this manufacturer part number, so there is nothing to '
                'pick.',
            )
            self.reject(
                FollowUpChoiceKind.MANUFACTURER_NAME_FILTER, self.name_filter, 'There is only one match to narrow.'
            )
            return self.verified_by_search(
                exact_products[0], f'Exactly one {self.supplier_name} product has', common, search_fields
            )

        if len(exact_products) <= MAXIMUM_CANDIDATES_TO_PICK_FROM:
            self.reject(
                FollowUpChoiceKind.MANUFACTURER_NAME_FILTER,
                self.name_filter,
                f'There are at most {MAXIMUM_CANDIDATES_TO_PICK_FROM} matches, so all of them are shown.',
            )
            offered = exact_products
        elif self.name_filter is not None:
            offered = tuple(each for each in exact_products if _manufacturer_name_contains(each, self.name_filter))
        else:
            offered = None

        if offered is None or not offered or len(offered) > MAXIMUM_CANDIDATES_TO_PICK_FROM:
            self.reject(
                FollowUpChoiceKind.DIGIKEY_CANDIDATE,
                self.candidate_key,
                f'That pick is not among the {self.supplier_name} products offered; narrow the matches down first.',
            )
            narrowing_note = (
                f' {len(offered)} of them have a manufacturer name containing "{self.name_filter}".'
                if offered is not None
                else ''
            )
            check = IdentityCheckResult(
                outcome=IdentityCheckOutcome.AMBIGUOUS,
                explanation=(
                    f'Too many matches: {len(exact_products)} {self.supplier_name} products have manufacturer part number '
                    f'"{searched_mpn}".{narrowing_note} Narrow them down by manufacturer name '
                    f'to at most {MAXIMUM_CANDIDATES_TO_PICK_FROM}.'
                ),
                **common,
            )
            return self.result(
                LabelLookupOutcome.TOO_MANY_MATCHES,
                check,
                candidate_list_may_be_incomplete=search_is_truncated,
                **search_fields,
            )

        if self.candidate_key is not None:
            picked = next((each for each in offered if candidate_key_for_product(each) == self.candidate_key), None)
            if picked is not None:
                return self.verified_by_search(picked, 'You picked', common, search_fields)
            self.reject(
                FollowUpChoiceKind.DIGIKEY_CANDIDATE,
                self.candidate_key,
                f'That pick is not among the {self.supplier_name} products this lookup offers; pick again from the list.',
            )

        truncation_note = (
            f' {self.supplier_name} reported {search_result.products_count} results but returned {len(search_result.products)}, '
            'so another exact match cannot be ruled out.'
            if search_is_truncated
            else ''
        )
        check = IdentityCheckResult(
            outcome=IdentityCheckOutcome.AMBIGUOUS,
            candidates=tuple(candidate_for_product(each) for each in offered),
            explanation=(
                f'{len(offered)} {self.supplier_name} product(s) have manufacturer part number "{searched_mpn}"; '
                f'none was chosen.{truncation_note} Pick the one on the bag.'
            ),
            **common,
        )
        return self.result(
            LabelLookupOutcome.CHOOSE_CANDIDATE,
            check,
            candidates=offered,
            candidate_list_may_be_incomplete=search_is_truncated,
            **search_fields,
        )

    def search_result_for(self, searched_mpn: str) -> KeywordSearchResult | None:
        try:
            lookup = self.client.keyword_search(searched_mpn)
        except self.not_found_error:
            return None
        self.rate_limit = lookup.rate_limit
        return lookup.result

    def exact_products_in(
        self, searched_mpn: str, search_result: KeywordSearchResult | None
    ) -> tuple[DigiKeyProduct, ...]:
        return exact_manufacturer_part_number_matches(searched_mpn, search_result)

    def verified_product_notices(self, product: DigiKeyProduct) -> tuple[str, ...]:
        return ()

    def label_manufacturer_part_number_conflict(self, product: DigiKeyProduct) -> IdentityConflict | None:
        return manufacturer_part_number_conflict(self.label_mpn, product) if self.label_mpn is not None else None

    def verified_by_search(
        self, product: DigiKeyProduct, how_it_was_chosen: str, common: dict, search_fields: dict
    ) -> LabelLookupResult:
        matched_variation = (
            next((each for each in product.variations if each.digikey_product_number == self.label_sku), None)
            if self.label_sku
            else None
        )
        if matched_variation is None and self.supplier in SUPPLIERS_WHOSE_PRODUCT_IS_ONE_PART_NUMBER:
            matched_variation = product.variations[0]
        notices = []
        if self.label_sku_unknown_to_digikey is not None and self.label_sku not in product.digikey_product_numbers:
            notices.append(
                f'{self.supplier_name} does not know the label\'s part number "{self.label_sku}" (it may be an old '
                f'number). This product\'s current {self.supplier_name} part numbers are '
                f'{", ".join(product.digikey_product_numbers) or "(none)"}.'
            )
        if self.shortened_label_mpn_searched is not None:
            notices.append(
                f'{self.supplier_name} has no "{self.label_mpn}", so "{self.shortened_label_mpn_searched}" was searched.'
            )
        notices.extend(self.verified_product_notices(product))
        lifecycle_notices = lifecycle_notices_for_product(product)
        searched_mpn = common['looked_up_value']
        if conflict := self.label_manufacturer_part_number_conflict(product):
            check = IdentityCheckResult(
                outcome=IdentityCheckOutcome.CONFLICT,
                digikey_product=product,
                conflicts=(conflict,),
                lifecycle_notices=lifecycle_notices,
                explanation=f'The label and {self.supplier_name} disagree; choose for each difference which value is '
                'right.',
                **common,
            )
            return self.result(LabelLookupOutcome.CONFLICT, check, notices=tuple(notices), **search_fields)
        check = IdentityCheckResult(
            outcome=IdentityCheckOutcome.VERIFIED,
            verified_identity=verified_identity_for_product(product, matched_variation),
            digikey_product=product,
            lifecycle_notices=lifecycle_notices,
            explanation=(
                f'{how_it_was_chosen} manufacturer part number "{searched_mpn}": {product.manufacturer.name}.'
                + ('' if matched_variation else f' The label names no {self.supplier_name} packaging it knows.')
            ),
            **common,
        )
        return self.result(LabelLookupOutcome.VERIFIED, check, notices=tuple(notices), **search_fields)


def look_up_label_with_digikey(request: LabelLookupRequest, client: DigiKeyApiClient) -> LabelLookupResult:
    return LabelLookupFlow(request, client).run()


def verify_label_identity_with_digikey(claim: LabelIdentityClaim, client: DigiKeyApiClient) -> IdentityCheckResult:
    """The identity check alone, without follow-up answers: SKU first, the label's MPN when DigiKey does not know the
    SKU (decision 1). A garbled scan makes no API call; every DigiKeyApiError but not-found propagates."""
    return look_up_label_with_digikey(LabelLookupRequest(claim), client).identity_check
