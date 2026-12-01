"""The LCSC lookup for one label, giving the same LabelLookupResult the DigiKey lookup gives.

LCSC is asked only by its part number (the label's pc, or one typed by hand): its public product JSON has no search by
manufacturer part number, so a label LCSC does not know is NOT_FOUND and nothing else is tried. The answer is then
cross-checked exactly like DigiKey's (identity_check.cross_check_sku_lookup): the part number must be LCSC's
productCode and the label's pm must be LCSC's productModel exactly, otherwise the result is CONFLICT and the bag
is blocked until the user resolves every difference explicitly, with the same rules as DigiKey's
(settle_conflicts_with_user_resolutions: the MPN difference is serious and needs the bag-check confirmation; there is
no packaging-variant rule, LCSC part numbers have no packaging suffixes). Follow-up answers that only an MPN search uses (a typed MPN, a candidate pick, a manufacturer filter) are
refused, never used.

A garbled scan makes no request. Every LcscApiError other than not-found propagates to the caller.
"""

from ...scanner.scanned_label import Supplier
from ..digikey_api.identity_check import (
    IdentityCheckOutcome,
    IdentityCheckResult,
    LookupKind,
    cross_check_sku_lookup,
    present_or_none,
)
from ..digikey_api.label_lookup import (
    FollowUpChoiceKind,
    LabelLookupOutcome,
    LabelLookupRequest,
    LabelLookupResult,
    RejectedFollowUpChoice,
    settle_conflicts_with_user_resolutions,
)
from .client import LcscApiClient
from .errors import LcscProductNotFoundError

UNUSED_SEARCH_CHOICE_MESSAGE = 'LCSC parts are looked up by their LCSC part number only, so this was not used.'


def _refused_search_choices(request: LabelLookupRequest) -> tuple[RejectedFollowUpChoice, ...]:
    sent_choices = (
        (FollowUpChoiceKind.TYPED_MANUFACTURER_PART_NUMBER, request.typed_manufacturer_part_number),
        (FollowUpChoiceKind.DIGIKEY_CANDIDATE, request.chosen_candidate_key),
        (FollowUpChoiceKind.MANUFACTURER_NAME_FILTER, request.manufacturer_name_filter),
    )
    return tuple(
        RejectedFollowUpChoice(choice, value, UNUSED_SEARCH_CHOICE_MESSAGE)
        for choice, value in sent_choices
        if present_or_none(value) is not None
    )


def _lcsc_result(
    request: LabelLookupRequest, outcome: LabelLookupOutcome, check: IdentityCheckResult, **fields
) -> LabelLookupResult:
    settled = settle_conflicts_with_user_resolutions(
        outcome, check, request.conflict_resolutions, present_or_none(request.claim.digikey_sku), Supplier.LCSC
    )
    return LabelLookupResult(
        settled.outcome,
        settled.identity_check,
        rejected_choices=(*_refused_search_choices(request), *settled.rejected_choices),
        notices=settled.notices,
        applied_conflict_resolutions=settled.applied_resolutions,
        **fields,
    )


def look_up_label_with_lcsc(request: LabelLookupRequest, client: LcscApiClient) -> LabelLookupResult:
    claim = request.claim
    if claim.scan_is_garbled:
        check = IdentityCheckResult(
            outcome=IdentityCheckOutcome.REFUSED_GARBLED_SCAN,
            looked_up_by=None,
            looked_up_value=None,
            explanation='The scan is garbled, so nothing from it is looked up or verified. Rescan the label.',
        )
        return _lcsc_result(request, LabelLookupOutcome.REFUSED_GARBLED_SCAN, check)
    lcsc_part_number = present_or_none(claim.digikey_sku)
    if lcsc_part_number is None:
        check = IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOTHING_TO_LOOK_UP,
            looked_up_by=None,
            looked_up_value=None,
            explanation='The label carries no LCSC part number, the only thing LCSC can be asked by.',
        )
        return _lcsc_result(request, LabelLookupOutcome.NOTHING_TO_LOOK_UP, check)
    try:
        product = client.product_details(lcsc_part_number)
    except LcscProductNotFoundError:
        check = IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOT_FOUND,
            looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
            looked_up_value=lcsc_part_number,
            explanation=(
                f'LCSC has no part "{lcsc_part_number}". Check the number on the bag; a typo typed by hand is the '
                'usual cause.'
            ),
        )
        return _lcsc_result(
            request, LabelLookupOutcome.NOT_FOUND, check, label_sku_unknown_to_digikey=lcsc_part_number
        )
    check = cross_check_sku_lookup(claim, product, Supplier.LCSC)
    outcome = LabelLookupOutcome.VERIFIED if check.outcome is IdentityCheckOutcome.VERIFIED else LabelLookupOutcome.CONFLICT
    return _lcsc_result(request, outcome, check)
