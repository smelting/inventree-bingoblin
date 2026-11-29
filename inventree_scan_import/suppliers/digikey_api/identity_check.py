"""Cross-check what a DigiKey label says against what DigiKey's API says, with exact matching only.

The MPN is canonical. Values are compared after stripping surrounding whitespace and nothing else: no case folding,
no punctuation removal, no prefix or suffix tolerance. Any disagreement is a conflict for the user to resolve;
the label is never "corrected" and no candidate is ever chosen on the user's behalf.
"""

from dataclasses import dataclass
from enum import StrEnum

from ...scanner.scanned_label import ScannedLabel, Supplier
from .client import DigiKeyApiClient
from .errors import DigiKeyProductNotFoundError
from .products import DigiKeyProduct, DigiKeyProductVariation, KeywordSearchResult


class IdentityCheckOutcome(StrEnum):
    VERIFIED = 'verified'
    CONFLICT = 'conflict'
    AMBIGUOUS = 'ambiguous'
    NOT_FOUND = 'not_found'
    REFUSED_GARBLED_SCAN = 'refused_garbled_scan'
    NOTHING_TO_LOOK_UP = 'nothing_to_look_up'


class LookupKind(StrEnum):
    DIGIKEY_PART_NUMBER = 'digikey_part_number'
    MANUFACTURER_PART_NUMBER = 'manufacturer_part_number'


class ConflictKind(StrEnum):
    SKU_NOT_AMONG_PRODUCT_VARIATIONS = 'sku_not_among_product_variations'
    MANUFACTURER_PART_NUMBER_DIFFERS = 'manufacturer_part_number_differs'


@dataclass(frozen=True)
class LabelIdentityClaim:
    """digikey_sku comes from 30P (or P in -ND form), manufacturer_part_number from 1P; None when not on the label."""

    digikey_sku: str | None
    manufacturer_part_number: str | None
    scan_is_garbled: bool = False


@dataclass(frozen=True)
class IdentityConflict:
    """Both values verbatim; digikey_values lists every DigiKey value the label value was compared with."""

    kind: ConflictKind
    label_value: str
    digikey_values: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class CandidateProduct:
    manufacturer_name: str
    manufacturer_id: int
    manufacturer_part_number: str
    digikey_product_numbers: tuple[str, ...]


@dataclass(frozen=True)
class VerifiedIdentity:
    """matched_variation is the label's packaging; None after an MPN-only lookup, where the label names none."""

    manufacturer_name: str
    manufacturer_id: int
    manufacturer_part_number: str
    product_description: str | None
    detailed_description: str | None
    datasheet_url: str | None
    matched_variation: DigiKeyProductVariation | None


@dataclass(frozen=True)
class IdentityCheckResult:
    """verified_identity is set only for VERIFIED; digikey_product is whatever DigiKey returned, for display."""

    outcome: IdentityCheckOutcome
    looked_up_by: LookupKind | None
    looked_up_value: str | None
    verified_identity: VerifiedIdentity | None = None
    digikey_product: DigiKeyProduct | None = None
    conflicts: tuple[IdentityConflict, ...] = ()
    candidates: tuple[CandidateProduct, ...] = ()
    lifecycle_notices: tuple[str, ...] = ()
    explanation: str = ''


def _present(value: str | None) -> str | None:
    stripped = value.strip() if value is not None else ''
    return stripped or None


def label_identity_claim_from_scanned_label(label: ScannedLabel) -> LabelIdentityClaim:
    """Only DigiKey labels carry a DigiKey SKU; for other suppliers the SKU is dropped, the MPN kept."""
    return LabelIdentityClaim(
        digikey_sku=label.supplier_sku if label.supplier is Supplier.DIGIKEY else None,
        manufacturer_part_number=label.manufacturer_part_number,
        scan_is_garbled=label.scan_is_garbled,
    )


def lifecycle_notices_for_product(product: DigiKeyProduct) -> tuple[str, ...]:
    """Every non-Active status and each Discontinued / EndOfLife flag, worded with DigiKey's own status text."""
    notices = []
    subject = f'{product.manufacturer.name} {product.manufacturer_product_number}'
    if product.product_status_text is None:
        notices.append(f'DigiKey gave no product status for {subject}.')
    elif product.product_status_text != 'Active':
        notices.append(f'DigiKey lists {subject} as "{product.product_status_text}".')
    if product.is_discontinued:
        notices.append(f'DigiKey has discontinued {subject}: it is no longer sold or stocked by DigiKey.')
    if product.is_end_of_life:
        notices.append(f'{subject} is end of life: no longer manufactured.')
    if product.date_last_buy_chance and (product.is_discontinued or product.is_end_of_life):
        notices.append(f'Last buy date given by DigiKey: {product.date_last_buy_chance}.')
    return tuple(notices)


def _candidate(product: DigiKeyProduct) -> CandidateProduct:
    return CandidateProduct(
        manufacturer_name=product.manufacturer.name,
        manufacturer_id=product.manufacturer.manufacturer_id,
        manufacturer_part_number=product.manufacturer_product_number,
        digikey_product_numbers=product.digikey_product_numbers,
    )


def _verified_identity(
    product: DigiKeyProduct, matched_variation: DigiKeyProductVariation | None
) -> VerifiedIdentity:
    return VerifiedIdentity(
        manufacturer_name=product.manufacturer.name,
        manufacturer_id=product.manufacturer.manufacturer_id,
        manufacturer_part_number=product.manufacturer_product_number,
        product_description=product.product_description,
        detailed_description=product.detailed_description,
        datasheet_url=product.datasheet_url,
        matched_variation=matched_variation,
    )


def _manufacturer_part_number_conflict(label_mpn: str, product: DigiKeyProduct) -> IdentityConflict | None:
    if _present(product.manufacturer_product_number) == label_mpn:
        return None
    return IdentityConflict(
        kind=ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS,
        label_value=label_mpn,
        digikey_values=(product.manufacturer_product_number,),
        message=(
            f'The label says manufacturer part number "{label_mpn}" but DigiKey has '
            f'"{product.manufacturer_product_number}" ({product.manufacturer.name}).'
        ),
    )


def refusal_or_nothing_to_look_up(claim: LabelIdentityClaim) -> IdentityCheckResult | None:
    """The result when no lookup may or can be made; None when a lookup should go ahead."""
    if claim.scan_is_garbled:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.REFUSED_GARBLED_SCAN,
            looked_up_by=None,
            looked_up_value=None,
            explanation='The scan is garbled, so nothing from it is looked up or verified. Rescan the label.',
        )
    if _present(claim.digikey_sku) is None and _present(claim.manufacturer_part_number) is None:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOTHING_TO_LOOK_UP,
            looked_up_by=None,
            looked_up_value=None,
            explanation='The label carries neither a DigiKey part number nor a manufacturer part number.',
        )
    return None


def cross_check_sku_lookup(claim: LabelIdentityClaim, product: DigiKeyProduct | None) -> IdentityCheckResult:
    """product is DigiKey's answer to a lookup by the label's SKU, None when DigiKey found nothing.

    Verified only when the SKU is exactly one of the product's variation numbers and, when the label has an MPN,
    the MPN is exactly DigiKey's ManufacturerProductNumber.
    """
    if (early_result := refusal_or_nothing_to_look_up(claim)) is not None:
        return early_result
    label_sku = _present(claim.digikey_sku)
    if label_sku is None:
        raise ValueError('cross_check_sku_lookup needs a label with a DigiKey part number.')
    label_mpn = _present(claim.manufacturer_part_number)
    if product is None:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOT_FOUND,
            looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
            looked_up_value=label_sku,
            explanation=f'DigiKey has no product with part number "{label_sku}".',
        )

    matched_variation = next(
        (each for each in product.variations if _present(each.digikey_product_number) == label_sku), None
    )
    conflicts = []
    if matched_variation is None:
        conflicts.append(
            IdentityConflict(
                kind=ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS,
                label_value=label_sku,
                digikey_values=product.digikey_product_numbers,
                message=(
                    f'DigiKey answered the lookup of "{label_sku}" with {product.manufacturer.name} '
                    f'{product.manufacturer_product_number}, whose DigiKey part numbers are '
                    f'{", ".join(product.digikey_product_numbers) or "(none)"}; none is exactly "{label_sku}".'
                ),
            )
        )
    if label_mpn is not None and (mpn_conflict := _manufacturer_part_number_conflict(label_mpn, product)):
        conflicts.append(mpn_conflict)

    lifecycle_notices = lifecycle_notices_for_product(product)
    if conflicts:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.CONFLICT,
            looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
            looked_up_value=label_sku,
            digikey_product=product,
            conflicts=tuple(conflicts),
            lifecycle_notices=lifecycle_notices,
            explanation='The label and DigiKey disagree; resolve the conflicts by hand.',
        )
    return IdentityCheckResult(
        outcome=IdentityCheckOutcome.VERIFIED,
        looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
        looked_up_value=label_sku,
        verified_identity=_verified_identity(product, matched_variation),
        digikey_product=product,
        lifecycle_notices=lifecycle_notices,
        explanation=(
            f'DigiKey part number "{label_sku}" is {product.manufacturer.name} {product.manufacturer_product_number}'
            + (', and the label MPN matches exactly.' if label_mpn else '; the label has no MPN to compare.')
        ),
    )


def _distinct_products(products: tuple[DigiKeyProduct, ...]) -> tuple[DigiKeyProduct, ...]:
    """A product listed in both ExactMatches and Products is one product only when manufacturer id, MPN and every
    DigiKey part number agree; DigiKey lists e.g. Diotec BAT54 twice under different SKU families, kept apart."""
    distinct_by_identity: dict[tuple[int, str, tuple[str, ...]], DigiKeyProduct] = {}
    for each in products:
        identity = (
            each.manufacturer.manufacturer_id,
            each.manufacturer_product_number,
            each.digikey_product_numbers,
        )
        distinct_by_identity.setdefault(identity, each)
    return tuple(distinct_by_identity.values())


def cross_check_manufacturer_part_number_search(
    claim: LabelIdentityClaim, search_result: KeywordSearchResult | None
) -> IdentityCheckResult:
    """search_result is DigiKey's keyword search for the label's MPN (the label has no SKU), None when nothing found.

    Verified only when exactly one distinct product has exactly that MPN and the search returned every match.
    """
    if (early_result := refusal_or_nothing_to_look_up(claim)) is not None:
        return early_result
    label_mpn = _present(claim.manufacturer_part_number)
    if label_mpn is None or _present(claim.digikey_sku) is not None:
        raise ValueError('cross_check_manufacturer_part_number_search needs a label with an MPN and no SKU.')

    returned_products = (
        _distinct_products(search_result.exact_matches + search_result.products) if search_result else ()
    )
    exact_products = tuple(
        each for each in returned_products if _present(each.manufacturer_product_number) == label_mpn
    )
    common = dict(looked_up_by=LookupKind.MANUFACTURER_PART_NUMBER, looked_up_value=label_mpn)

    if not exact_products:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOT_FOUND,
            candidates=tuple(_candidate(each) for each in returned_products),
            explanation=(
                f'DigiKey has no product whose manufacturer part number is exactly "{label_mpn}".'
                + (' The similar products it returned are listed; none was chosen.' if returned_products else '')
            ),
            **common,
        )
    if len(exact_products) > 1 or search_result.is_truncated:
        truncation_note = (
            f' DigiKey reported {search_result.products_count} matches but returned {len(search_result.products)}, '
            'so another exact match cannot be ruled out.'
            if search_result.is_truncated
            else ''
        )
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.AMBIGUOUS,
            candidates=tuple(_candidate(each) for each in exact_products),
            explanation=(
                f'{len(exact_products)} DigiKey product(s) have manufacturer part number "{label_mpn}"; '
                f'none was chosen.{truncation_note} Scan the DigiKey part number or choose the manufacturer by hand.'
            ),
            **common,
        )
    product = exact_products[0]
    return IdentityCheckResult(
        outcome=IdentityCheckOutcome.VERIFIED,
        verified_identity=_verified_identity(product, None),
        digikey_product=product,
        lifecycle_notices=lifecycle_notices_for_product(product),
        explanation=(
            f'Exactly one DigiKey product has manufacturer part number "{label_mpn}": {product.manufacturer.name}. '
            'The label names no DigiKey part number, so the packaging is unknown.'
        ),
        **common,
    )


def verify_label_identity_with_digikey(claim: LabelIdentityClaim, client: DigiKeyApiClient) -> IdentityCheckResult:
    """Looks up by SKU when the label has one (never falling back to the MPN), else by MPN.

    A garbled scan makes no API call. Not-found becomes a NOT_FOUND result; every other DigiKeyApiError propagates.
    """
    if (early_result := refusal_or_nothing_to_look_up(claim)) is not None:
        return early_result
    label_sku = _present(claim.digikey_sku)
    if label_sku is not None:
        try:
            product = client.product_details(label_sku).product
        except DigiKeyProductNotFoundError:
            product = None
        return cross_check_sku_lookup(claim, product)
    try:
        search_result = client.keyword_search(_present(claim.manufacturer_part_number)).result
    except DigiKeyProductNotFoundError:
        search_result = None
    return cross_check_manufacturer_part_number_search(claim, search_result)
