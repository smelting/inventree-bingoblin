"""Cross-check what a DigiKey label says against what DigiKey's API says, with exact matching only.

The MPN is canonical. Values are compared after stripping surrounding whitespace and nothing else: no case folding,
no punctuation removal, no prefix or suffix tolerance. Any disagreement is a conflict for the user to resolve;
the label is never "corrected" and no candidate is ever chosen on the user's behalf.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from ...scanner.scanned_label import ScannedLabel, Supplier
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


class ConflictField(StrEnum):
    """The label field a conflict is about, as the card names its row."""

    DIGIKEY_PART_NUMBER = 'digikey_part_number'
    MANUFACTURER_PART_NUMBER = 'manufacturer_part_number'


CONFLICT_FIELD_BY_KIND = {
    ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS: ConflictField.DIGIKEY_PART_NUMBER,
    ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS: ConflictField.MANUFACTURER_PART_NUMBER,
}


@dataclass(frozen=True)
class DigiKeyPackagingSuffix:
    """One of DigiKey's packaging suffixes "-<code>-ND" on a part number; package_type_name is DigiKey's own name for it
    (as in ProductVariations PackageType.Name), short_name the card's wording."""

    code: str
    short_name: str
    package_type_name: str


DIGIKEY_PACKAGING_SUFFIXES = {
    each.code: each
    for each in (
        DigiKeyPackagingSuffix('1', 'Cut Tape', 'Cut Tape (CT)'),
        DigiKeyPackagingSuffix('2', 'Tape & Reel', 'Tape & Reel (TR)'),
        DigiKeyPackagingSuffix('6', 'Digi-Reel', 'Digi-Reel®'),
    )
}
DIGIKEY_PACKAGING_SUFFIXED_PART_NUMBER = re.compile(r'^(?P<base>.+)-(?P<code>[0-9]+)-ND$')


@dataclass(frozen=True)
class LabelIdentityClaim:
    """digikey_sku comes from 30P (or P in -ND form), manufacturer_part_number from 1P; None when not on the label."""

    digikey_sku: str | None
    manufacturer_part_number: str | None
    scan_is_garbled: bool = False


@dataclass(frozen=True)
class PackagingVariantDifference:
    """The label's DigiKey part number and DigiKey's listed one name the same product in two packagings: same base,
    each with a known packaging suffix, and the label MPN exactly DigiKey's. usual_choice is the label's number, the
    packaging that was actually bought."""

    label_packaging: DigiKeyPackagingSuffix
    digikey_part_number: str
    digikey_packaging: DigiKeyPackagingSuffix

    @property
    def explanation(self) -> str:
        return (
            f'Same part in a different packaging ({self.label_packaging.short_name} vs '
            f'{self.digikey_packaging.short_name}). DigiKey no longer lists the label\'s packaging.'
        )


@dataclass(frozen=True)
class IdentityConflict:
    """Both values verbatim; digikey_values lists every value of the label's supplier (DigiKey or LCSC, named by
    supplier) the label value was compared with.

    packaging_variant is set only for a DigiKey part number conflict that is just another packaging of the same part
    (packaging_variant_difference); LCSC part numbers have no packaging suffixes. An MPN conflict is serious for every
    supplier: resolving it needs the user to confirm they checked the bag, and it alone may be resolved with a typed
    value.
    """

    kind: ConflictKind
    label_value: str
    digikey_values: tuple[str, ...]
    message: str
    packaging_variant: PackagingVariantDifference | None = None
    supplier: Supplier = Supplier.DIGIKEY

    @property
    def field(self) -> ConflictField:
        return CONFLICT_FIELD_BY_KIND[self.kind]

    @property
    def is_serious(self) -> bool:
        return self.kind is ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS

    @property
    def needs_bag_check_confirmation(self) -> bool:
        return self.is_serious

    @property
    def allows_typed_value(self) -> bool:
        return self.kind is ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS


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


def present_or_none(value: str | None) -> str | None:
    stripped = value.strip() if value is not None else ''
    return stripped or None


SUPPLIERS_LOOKED_UP_BY_THEIR_OWN_PART_NUMBER = frozenset({Supplier.DIGIKEY, Supplier.LCSC, Supplier.MOUSER})
LCSC_PRODUCT_CYCLE_OF_A_PART_SOLD_AS_USUAL = 'normal'
MOUSER_LIFECYCLE_STATUSES_SOLD_AS_USUAL = frozenset({'New Product', 'New at Mouser'})


def label_identity_claim_from_scanned_label(label: ScannedLabel) -> LabelIdentityClaim:
    """The SKU is kept for the suppliers whose own lookup takes it (DigiKey, LCSC, Mouser), each by its own lookup;
    for any other supplier it is dropped and the MPN kept. A Mouser label's SKU is its P field in Mouser's form, usually
    absent."""
    return LabelIdentityClaim(
        digikey_sku=label.supplier_sku if label.supplier in SUPPLIERS_LOOKED_UP_BY_THEIR_OWN_PART_NUMBER else None,
        manufacturer_part_number=label.manufacturer_part_number,
        scan_is_garbled=label.scan_is_garbled,
    )


def _lcsc_lifecycle_notices(product: DigiKeyProduct, subject: str) -> tuple[str, ...]:
    if product.product_status_text is None:
        return (f'LCSC gave no product status for {subject}.',)
    if product.product_status_text != LCSC_PRODUCT_CYCLE_OF_A_PART_SOLD_AS_USUAL:
        return (f'LCSC lists {subject} as "{product.product_status_text}".',)
    return ()


def _mouser_lifecycle_notices(product: DigiKeyProduct, subject: str) -> tuple[str, ...]:
    notices = []
    if product.product_status_text is not None and product.product_status_text not in MOUSER_LIFECYCLE_STATUSES_SOLD_AS_USUAL:
        notices.append(f'Mouser lists {subject} as "{product.product_status_text}".')
    if product.is_discontinued:
        notices.append(f'Mouser has discontinued {subject}: it is no longer sold by Mouser.')
    return tuple(notices)


def lifecycle_notices_for_product(product: DigiKeyProduct) -> tuple[str, ...]:
    """Every non-Active status and each Discontinued / EndOfLife flag, worded with DigiKey's own status text; for an
    LCSC product, a product cycle other than "normal", worded with LCSC's; for a Mouser product, a LifecycleStatus
    other than none or "New Product", and IsDiscontinued, worded with Mouser's (Mouser leaves the status empty for a
    part sold as usual)."""
    subject = f'{product.manufacturer.name} {product.manufacturer_product_number}'
    if product.supplier is Supplier.LCSC:
        return _lcsc_lifecycle_notices(product, subject)
    if product.supplier is Supplier.MOUSER:
        return _mouser_lifecycle_notices(product, subject)
    notices = []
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


def candidate_for_product(product: DigiKeyProduct) -> CandidateProduct:
    return CandidateProduct(
        manufacturer_name=product.manufacturer.name,
        manufacturer_id=product.manufacturer.manufacturer_id,
        manufacturer_part_number=product.manufacturer_product_number,
        digikey_product_numbers=product.digikey_product_numbers,
    )


def verified_identity_for_product(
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


def manufacturer_part_number_conflict(label_mpn: str, product: DigiKeyProduct) -> IdentityConflict | None:
    if present_or_none(product.manufacturer_product_number) == label_mpn:
        return None
    return IdentityConflict(
        kind=ConflictKind.MANUFACTURER_PART_NUMBER_DIFFERS,
        label_value=label_mpn,
        digikey_values=(product.manufacturer_product_number,),
        supplier=product.supplier,
        message=(
            f'The label says manufacturer part number "{label_mpn}" but {product.supplier.value} has '
            f'"{product.manufacturer_product_number}" ({product.manufacturer.name}). These may be different '
            'components: check the bag.'
        ),
    )


def digikey_packaging_of(digikey_part_number: str) -> tuple[str, DigiKeyPackagingSuffix] | None:
    """(base, packaging) when the part number ends in one of DIGIKEY_PACKAGING_SUFFIXES, else None."""
    parsed = DIGIKEY_PACKAGING_SUFFIXED_PART_NUMBER.match(digikey_part_number.strip())
    if parsed is None or parsed['code'] not in DIGIKEY_PACKAGING_SUFFIXES:
        return None
    return parsed['base'], DIGIKEY_PACKAGING_SUFFIXES[parsed['code']]


def packaging_variant_difference(
    label_sku: str, label_mpn: str | None, product: DigiKeyProduct
) -> PackagingVariantDifference | None:
    """Conservative: the label MPN must be present and exactly DigiKey's, the label number must carry a known
    packaging suffix, and one of DigiKey's numbers must have the same base with another known suffix. DigiKey only."""
    if product.supplier is not Supplier.DIGIKEY:
        return None
    if label_mpn is None or present_or_none(product.manufacturer_product_number) != label_mpn:
        return None
    label_parsed = digikey_packaging_of(label_sku)
    if label_parsed is None:
        return None
    label_base, label_packaging = label_parsed
    for each in product.digikey_product_numbers:
        listed_parsed = digikey_packaging_of(each)
        if listed_parsed is None:
            continue
        listed_base, listed_packaging = listed_parsed
        if listed_base == label_base and listed_packaging.code != label_packaging.code:
            return PackagingVariantDifference(label_packaging, each.strip(), listed_packaging)
    return None


def refusal_or_nothing_to_look_up(claim: LabelIdentityClaim) -> IdentityCheckResult | None:
    """The result when no lookup may or can be made; None when a lookup should go ahead."""
    if claim.scan_is_garbled:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.REFUSED_GARBLED_SCAN,
            looked_up_by=None,
            looked_up_value=None,
            explanation='The scan is garbled, so nothing from it is looked up or verified. Rescan the label.',
        )
    if present_or_none(claim.digikey_sku) is None and present_or_none(claim.manufacturer_part_number) is None:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOTHING_TO_LOOK_UP,
            looked_up_by=None,
            looked_up_value=None,
            explanation='The label carries neither a DigiKey part number nor a manufacturer part number.',
        )
    return None


def cross_check_sku_lookup(
    claim: LabelIdentityClaim, product: DigiKeyProduct | None, supplier: Supplier = Supplier.DIGIKEY
) -> IdentityCheckResult:
    """product is the supplier's answer to a lookup by the label's SKU, None when the supplier found nothing.

    Verified only when the SKU is exactly one of the product's variation numbers and, when the label has an MPN,
    the MPN is exactly the supplier's manufacturer part number (DigiKey's ManufacturerProductNumber, LCSC's
    productModel).
    """
    supplier_name = supplier.value
    if (early_result := refusal_or_nothing_to_look_up(claim)) is not None:
        return early_result
    label_sku = present_or_none(claim.digikey_sku)
    if label_sku is None:
        raise ValueError('cross_check_sku_lookup needs a label with a DigiKey part number.')
    label_mpn = present_or_none(claim.manufacturer_part_number)
    if product is None:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOT_FOUND,
            looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
            looked_up_value=label_sku,
            explanation=f'{supplier_name} has no product with part number "{label_sku}".',
        )

    matched_variation = next(
        (each for each in product.variations if present_or_none(each.digikey_product_number) == label_sku), None
    )
    conflicts = []
    if matched_variation is None:
        conflicts.append(
            IdentityConflict(
                kind=ConflictKind.SKU_NOT_AMONG_PRODUCT_VARIATIONS,
                label_value=label_sku,
                digikey_values=product.digikey_product_numbers,
                supplier=product.supplier,
                message=(
                    f'{supplier_name} answered the lookup of "{label_sku}" with {product.manufacturer.name} '
                    f'{product.manufacturer_product_number}, whose {supplier_name} part numbers are '
                    f'{", ".join(product.digikey_product_numbers) or "(none)"}; none is exactly "{label_sku}".'
                ),
                packaging_variant=packaging_variant_difference(label_sku, label_mpn, product),
            )
        )
    if label_mpn is not None and (mpn_conflict := manufacturer_part_number_conflict(label_mpn, product)):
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
            explanation=f'The label and {supplier_name} disagree; choose for each difference which value is right.',
        )
    return IdentityCheckResult(
        outcome=IdentityCheckOutcome.VERIFIED,
        looked_up_by=LookupKind.DIGIKEY_PART_NUMBER,
        looked_up_value=label_sku,
        verified_identity=verified_identity_for_product(product, matched_variation),
        digikey_product=product,
        lifecycle_notices=lifecycle_notices,
        explanation=(
            f'{supplier_name} part number "{label_sku}" is {product.manufacturer.name} {product.manufacturer_product_number}'
            + (', and the label MPN matches exactly.' if label_mpn else '; the label has no MPN to compare.')
        ),
    )


def distinct_products(products: tuple[DigiKeyProduct, ...]) -> tuple[DigiKeyProduct, ...]:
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


def returned_distinct_products(search_result: KeywordSearchResult | None) -> tuple[DigiKeyProduct, ...]:
    if search_result is None:
        return ()
    return distinct_products(search_result.exact_matches + search_result.products)


def exact_manufacturer_part_number_matches(
    manufacturer_part_number: str, search_result: KeywordSearchResult | None
) -> tuple[DigiKeyProduct, ...]:
    """Distinct returned products whose ManufacturerProductNumber is exactly the (whitespace-trimmed) MPN."""
    wanted = present_or_none(manufacturer_part_number)
    return tuple(
        each
        for each in returned_distinct_products(search_result)
        if present_or_none(each.manufacturer_product_number) == wanted
    )


def cross_check_manufacturer_part_number_search(
    claim: LabelIdentityClaim, search_result: KeywordSearchResult | None
) -> IdentityCheckResult:
    """search_result is DigiKey's keyword search for the label's MPN (the label has no SKU), None when nothing found.

    Verified only when exactly one distinct product has exactly that MPN and the search returned every match.
    """
    if (early_result := refusal_or_nothing_to_look_up(claim)) is not None:
        return early_result
    label_mpn = present_or_none(claim.manufacturer_part_number)
    if label_mpn is None or present_or_none(claim.digikey_sku) is not None:
        raise ValueError('cross_check_manufacturer_part_number_search needs a label with an MPN and no SKU.')

    returned_products = returned_distinct_products(search_result)
    exact_products = exact_manufacturer_part_number_matches(label_mpn, search_result)
    common = dict(looked_up_by=LookupKind.MANUFACTURER_PART_NUMBER, looked_up_value=label_mpn)

    if not exact_products:
        return IdentityCheckResult(
            outcome=IdentityCheckOutcome.NOT_FOUND,
            candidates=tuple(candidate_for_product(each) for each in returned_products),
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
            candidates=tuple(candidate_for_product(each) for each in exact_products),
            explanation=(
                f'{len(exact_products)} DigiKey product(s) have manufacturer part number "{label_mpn}"; '
                f'none was chosen.{truncation_note} Scan the DigiKey part number or choose the manufacturer by hand.'
            ),
            **common,
        )
    product = exact_products[0]
    return IdentityCheckResult(
        outcome=IdentityCheckOutcome.VERIFIED,
        verified_identity=verified_identity_for_product(product, None),
        digikey_product=product,
        lifecycle_notices=lifecycle_notices_for_product(product),
        explanation=(
            f'Exactly one DigiKey product has manufacturer part number "{label_mpn}": {product.manufacturer.name}. '
            'The label names no DigiKey part number, so the packaging is unknown.'
        ),
        **common,
    )

