"""Plain records of the InvenTree rows matching reads, and the catalog protocol the Django implementation fulfils.

Keeping the decision logic on these records lets it be tested without a database.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class CompanyRecord:
    company_id: int
    name: str
    description: str = ''
    website: str = ''
    is_manufacturer: bool = False
    is_supplier: bool = False
    active: bool = True
    web_url: str | None = None


@dataclass(frozen=True)
class PartRecord:
    part_id: int
    name: str
    full_name: str
    ipn: str | None = None
    description: str = ''
    active: bool = True
    web_url: str | None = None


@dataclass(frozen=True)
class ManufacturerPartRecord:
    manufacturer_part_id: int
    manufacturer: CompanyRecord
    manufacturer_part_number: str
    part: PartRecord
    web_url: str | None = None


@dataclass(frozen=True)
class SupplierPartRecord:
    """manufacturer_part is None when the supplier part is not linked to any manufacturer part."""

    supplier_part_id: int
    supplier: CompanyRecord
    sku: str
    part: PartRecord
    manufacturer_part: ManufacturerPartRecord | None
    active: bool = True
    web_url: str | None = None


@dataclass(frozen=True)
class RememberedManufacturerChoice:
    """The user's pick of an InvenTree manufacturer for a DigiKey manufacturer whose name matched no company exactly.

    Keyed on DigiKey's manufacturer id, never its name; digikey_manufacturer_name is the name as DigiKey gave it then.
    """

    digikey_manufacturer_id: int
    digikey_manufacturer_name: str
    company_id: int
    chosen_by_username: str | None
    chosen_at_iso8601: str


@dataclass(frozen=True)
class DigiKeySupplierResolution:
    """Which InvenTree company is DigiKey. found_by is 'setting' or 'name'; problem is set when it cannot be decided
    safely (the setting points at a missing or non-supplier company, or several companies are named like DigiKey)."""

    company: CompanyRecord | None
    found_by: str | None
    problem: str | None = None
    unclear_between: tuple[CompanyRecord, ...] = ()


class InventreeCatalog(Protocol):
    def manufacturers(self) -> tuple[CompanyRecord, ...]: ...

    def company(self, company_id: int) -> CompanyRecord | None: ...

    def manufacturer_parts_with_manufacturer_part_number(
        self, manufacturer_part_number: str
    ) -> tuple[ManufacturerPartRecord, ...]:
        """Every manufacturer part, of any manufacturer, whose MPN is exactly this after trimming whitespace."""

    def manufacturer_parts_with_manufacturer_part_number_ignoring_case(
        self, manufacturer_part_number: str
    ) -> tuple[ManufacturerPartRecord, ...]:
        """Every manufacturer part whose MPN is this after trimming whitespace, upper and lower case alike."""

    def supplier_parts_with_skus(
        self, supplier_company_id: int, skus: tuple[str, ...]
    ) -> tuple[SupplierPartRecord, ...]:
        """Supplier parts of that supplier whose SKU is exactly one of skus after trimming whitespace."""

    def digikey_supplier(self) -> DigiKeySupplierResolution: ...

    def remembered_manufacturer_choice(self, digikey_manufacturer_id: int) -> RememberedManufacturerChoice | None: ...

    def remember_manufacturer_choice(self, choice: RememberedManufacturerChoice) -> None: ...

    def forget_manufacturer_choice(self, digikey_manufacturer_id: int) -> bool: ...
