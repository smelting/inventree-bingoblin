"""What one manufacturer part number search found (receiving/mpn_search.py decides it; this module only holds it).

Kept apart from the search so identify_label.py can carry a report without importing the search and its clients.
"""

from dataclasses import dataclass
from enum import StrEnum

from ..scanner.scanned_label import Supplier
from ..suppliers.digikey_api.label_lookup import candidate_key_for_product
from ..suppliers.digikey_api.products import DigiKeyProduct
from .inventree_catalog import CompanyRecord, ManufacturerPartRecord, SupplierPartRecord
from .inventree_matching import MatchRejectedChoice

DATA_SOURCE_PREFERENCE = (Supplier.DIGIKEY, Supplier.MOUSER, Supplier.LCSC)


class MpnSourceStatus(StrEnum):
    MATCHED = 'matched'
    NO_MATCH = 'no_match'
    NOT_CONFIGURED = 'not_configured'
    NOT_SEARCHABLE = 'not_searchable'
    FAILED = 'failed'


@dataclass(frozen=True)
class MpnSourceSearch:
    """One supplier's answer. products are only those whose MPN equals the typed one (case and surrounding spaces
    aside); returned_every_match is False when the supplier said it found more than it returned."""

    supplier: Supplier
    status: MpnSourceStatus
    message: str
    products: tuple[DigiKeyProduct, ...] = ()
    returned_every_match: bool = True

    @property
    def answered_completely(self) -> bool:
        return self.status in (MpnSourceStatus.MATCHED, MpnSourceStatus.NO_MATCH) and self.returned_every_match

    @property
    def leaves_doubt(self) -> bool:
        """A source that should have answered but did not answer fully: a failure or a cut-short list."""
        return self.status is MpnSourceStatus.FAILED or (
            self.status is MpnSourceStatus.MATCHED and not self.returned_every_match
        )


@dataclass(frozen=True)
class MpnManufacturerGroup:
    """One manufacturer the typed MPN belongs to: an InvenTree company (key "company:<id>") or, while no company is
    known for it, the supplier's trimmed name (key "name:<name>"). inventree_parts are InvenTree manufacturer parts of
    that company whose MPN equals the typed one, case aside."""

    key: str
    manufacturer_name: str
    company: CompanyRecord | None
    products: tuple[DigiKeyProduct, ...]
    inventree_parts: tuple[ManufacturerPartRecord, ...] = ()

    @property
    def products_in_data_source_order(self) -> tuple[DigiKeyProduct, ...]:
        return tuple(
            product for supplier in DATA_SOURCE_PREFERENCE for product in self.products if product.supplier is supplier
        )


@dataclass(frozen=True)
class MpnSupplierPartOption:
    """"Also add <supplier> <sku> as a supplier part": one per supplier part number of the chosen manufacturer's
    products. ticked is the user's answer; nothing is ticked unless the user ticks it."""

    key: str
    supplier: Supplier
    sku: str
    packaging: str | None
    product: DigiKeyProduct
    ticked: bool


class PlannedSupplierPartStatus(StrEnum):
    WILL_CREATE = 'will_create'
    EXISTS = 'exists'
    BLOCKED = 'blocked'


@dataclass(frozen=True)
class PlannedSupplierPartOption:
    """What receiving would do with one option: create it (and its supplier company when supplier_company is None),
    leave the existing one on the part as it is, or refuse (message says why)."""

    option: MpnSupplierPartOption
    status: PlannedSupplierPartStatus
    supplier_company: CompanyRecord | None
    existing: SupplierPartRecord | None
    message: str

    @property
    def will_be_created(self) -> bool:
        return self.option.ticked and self.status is PlannedSupplierPartStatus.WILL_CREATE


@dataclass(frozen=True)
class MpnSearchReport:
    """chosen_group is None until a manufacturer is decided; data_source_product is the product whose data fills the
    card, None when the user types the manufacturer by hand (no supplier knows the MPN) or picked a manufacturer
    known only from InvenTree."""

    typed_manufacturer_part_number: str
    sources: tuple[MpnSourceSearch, ...]
    groups: tuple[MpnManufacturerGroup, ...]
    chosen_group: MpnManufacturerGroup | None = None
    group_chosen_by_user: bool = False
    data_source_product: DigiKeyProduct | None = None
    typed_manufacturer_name: str | None = None
    supplier_part_options: tuple[MpnSupplierPartOption, ...] = ()
    rejected_choices: tuple[MatchRejectedChoice, ...] = ()

    @property
    def every_source_answered_without_doubt(self) -> bool:
        return not any(each.leaves_doubt for each in self.sources)

    @property
    def any_supplier_matched(self) -> bool:
        return any(each.products for each in self.sources)

    @property
    def identified_by_hand(self) -> bool:
        return self.data_source_product is None and (self.chosen_group is not None or bool(self.typed_manufacturer_name))

    @property
    def data_source_supplier(self) -> Supplier | None:
        return self.data_source_product.supplier if self.data_source_product is not None else None


def data_source_key_for(product: DigiKeyProduct) -> str:
    return f'{product.supplier.value}|{candidate_key_for_product(product)}'


def supplier_part_option_key(supplier: Supplier, sku: str) -> str:
    return f'{supplier.value}|{sku}'


def same_manufacturer_part_number(first: str | None, second: str | None) -> bool:
    """The identity rule: letter for letter, ignoring only case and surrounding whitespace. "LTC2865IDE#PBF" and
    "LTC2865IDE", or "TCAN332DR" and "TCAN332DR-TR", are different parts."""
    return (first or '').strip().lower() == (second or '').strip().lower() and bool((first or '').strip())
