"""An in-memory InventreeCatalog, so matching decisions are tested without a database."""

from dataclasses import dataclass, field
from itertools import count

from bingoblin.receiving.inventree_catalog import (
    CompanyRecord,
    DigiKeySupplierResolution,
    ManufacturerPartRecord,
    PartRecord,
    RememberedManufacturerChoice,
    SupplierPartRecord,
)

_next_id = count(1)


def manufacturer(name: str, company_id: int | None = None, is_manufacturer: bool = True) -> CompanyRecord:
    return CompanyRecord(company_id=company_id or next(_next_id), name=name, is_manufacturer=is_manufacturer)


def part(name: str) -> PartRecord:
    return PartRecord(part_id=next(_next_id), name=name, full_name=name)


def manufacturer_part(company: CompanyRecord, mpn: str, part_name: str | None = None) -> ManufacturerPartRecord:
    return ManufacturerPartRecord(next(_next_id), company, mpn, part(part_name or mpn))


DIGIKEY_SUPPLIER = CompanyRecord(company_id=9000, name='DigiKey', is_supplier=True)


def supplier_part(sku: str, linked: ManufacturerPartRecord | None, supplier: CompanyRecord = DIGIKEY_SUPPLIER):
    return SupplierPartRecord(
        next(_next_id), supplier, sku, linked.part if linked else part(f'part for {sku}'), linked
    )


@dataclass
class InMemoryCatalog:
    companies: list[CompanyRecord] = field(default_factory=list)
    manufacturer_parts: list[ManufacturerPartRecord] = field(default_factory=list)
    supplier_parts: list[SupplierPartRecord] = field(default_factory=list)
    digikey_supplier_resolution: DigiKeySupplierResolution = field(
        default_factory=lambda: DigiKeySupplierResolution(DIGIKEY_SUPPLIER, 'name')
    )
    remembered: dict[int, RememberedManufacturerChoice] = field(default_factory=dict)
    forgotten_ids: list[int] = field(default_factory=list)

    def manufacturers(self):
        return tuple(each for each in self.companies if each.is_manufacturer)

    def company(self, company_id):
        return next((each for each in self.companies if each.company_id == company_id), None)

    def manufacturer_parts_with_manufacturer_part_number(self, manufacturer_part_number):
        wanted = manufacturer_part_number.strip()
        return tuple(each for each in self.manufacturer_parts if each.manufacturer_part_number.strip() == wanted)

    def manufacturer_parts_with_manufacturer_part_number_ignoring_case(self, manufacturer_part_number):
        wanted = manufacturer_part_number.strip().lower()
        return tuple(each for each in self.manufacturer_parts if each.manufacturer_part_number.strip().lower() == wanted)

    def supplier_parts_with_skus(self, supplier_company_id, skus):
        wanted = {each.strip() for each in skus}
        return tuple(
            each
            for each in self.supplier_parts
            if each.supplier.company_id == supplier_company_id and each.sku.strip() in wanted
        )

    def digikey_supplier(self):
        return self.digikey_supplier_resolution

    def remembered_manufacturer_choice(self, digikey_manufacturer_id):
        return self.remembered.get(digikey_manufacturer_id)

    def remember_manufacturer_choice(self, choice):
        self.remembered[choice.digikey_manufacturer_id] = choice

    def forget_manufacturer_choice(self, digikey_manufacturer_id):
        self.forgotten_ids.append(digikey_manufacturer_id)
        return self.remembered.pop(digikey_manufacturer_id, None) is not None
