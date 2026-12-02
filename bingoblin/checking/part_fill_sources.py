"""Where the part page's "Fill from supplier" panel takes an existing part's data from: which supplier product the part
is, decided from InvenTree's own records of the part, never guessed.

Sources (FillSource), read from the part:
- supplier_part: each DigiKey, Mouser or LCSC supplier part of the part with a part number (SKU). The supplier company
  is the one BinGoblin resolves for that supplier (the plugin setting, else the only supplier named like it); when that
  is unclear, the supplier's supplier parts are not offered and the panel says why. Several supplier parts of one
  supplier with the same SKU are one source. An LCSC SKU that is not C followed by digits is not offered.
- manufacturer_part_number: each manufacturer part of the part with an MPN, searched at DigiKey and Mouser by the
  manufacturer part number search (receiving/mpn_search.py), with its InvenTree manufacturer as the manufacturer pick.

The default (default_fill_source), first rule that applies:
1. The DigiKey supplier part, when the part has exactly one DigiKey SKU.
2. Else the Mouser one, else the LCSC one, each only when exactly one.
3. Else the manufacturer part number and manufacturer, when the part has exactly one.
A rule that finds several (two DigiKey SKUs, two manufacturer parts) stops there with no default: the user picks.
With no source at all there is nothing to fill from. Every source can be picked instead of the default.

A source becomes the same request a scan card sends (scan_attributes_of): a supplier part is a hand-typed supplier part
number, a manufacturer part a typed MPN with its manufacturer group answered. The part check endpoint then identifies
the product again and refuses unless it names this very part (expected_part_id), so the panel and a scanned bag follow
one rule set.
"""

from dataclasses import dataclass
from enum import StrEnum

from company.models import ManufacturerPart, SupplierPart
from part.models import Part

from ..receiving.django_catalog import manufacturer_part_record, supplier_part_record
from ..receiving.identify_response_json import manufacturer_part_json, supplier_part_json
from ..receiving.inventree_catalog import ManufacturerPartRecord, SupplierPartRecord
from ..scanner.identify import label_from_manually_entered_sku
from ..scanner.scanned_label import Supplier, UnrecognizedBarcodeError

SUPPLIERS_IN_FILL_ORDER = (Supplier.DIGIKEY, Supplier.MOUSER, Supplier.LCSC)
MPN_SEARCH_SUPPLIER_NAMES = 'DigiKey and Mouser'


class FillSourceKind(StrEnum):
    SUPPLIER_PART = 'supplier_part'
    MANUFACTURER_PART_NUMBER = 'manufacturer_part_number'


@dataclass(frozen=True)
class FillSource:
    """supplier_part is set for kind supplier_part, manufacturer_part for kind manufacturer_part_number."""

    kind: FillSourceKind
    supplier_part: SupplierPartRecord | None = None
    supplier: Supplier | None = None
    manufacturer_part: ManufacturerPartRecord | None = None

    @property
    def key(self) -> str:
        if self.kind is FillSourceKind.SUPPLIER_PART:
            return f'supplier_part:{self.supplier_part.supplier_part_id}'
        return f'manufacturer_part:{self.manufacturer_part.manufacturer_part_id}'

    @property
    def sku(self) -> str:
        return (self.supplier_part.sku or '').strip() if self.supplier_part is not None else ''

    @property
    def asks_digikey(self) -> bool:
        return self.kind is FillSourceKind.MANUFACTURER_PART_NUMBER or self.supplier is Supplier.DIGIKEY

    @property
    def title(self) -> str:
        if self.kind is FillSourceKind.SUPPLIER_PART:
            return f'{self.supplier.value} {self.sku}'
        manufacturer_part = self.manufacturer_part
        return (
            f'{manufacturer_part.manufacturer_part_number} by {manufacturer_part.manufacturer.name} '
            f'(searched at {MPN_SEARCH_SUPPLIER_NAMES})'
        )


@dataclass(frozen=True)
class PartFillSources:
    """default is None when the user must pick (default_reason says why) or there is nothing to fill from."""

    sources: tuple[FillSource, ...]
    default: FillSource | None
    default_reason: str
    notices: tuple[str, ...] = ()

    def source_with_key(self, key: str | None) -> FillSource | None:
        wanted = (key or '').strip()
        return next((each for each in self.sources if each.key == wanted), None)


def _trimmed(value: str | None) -> str:
    return (value or '').strip()


def _listed(values) -> str:
    return ', '.join(f'"{each}"' for each in values)


def default_fill_source(sources: tuple[FillSource, ...]) -> tuple[FillSource | None, str]:
    """The default source and why it is the default, or None and why the user picks (or why there is nothing)."""
    for supplier in SUPPLIERS_IN_FILL_ORDER:
        of_supplier = [each for each in sources if each.kind is FillSourceKind.SUPPLIER_PART and each.supplier is supplier]
        if len(of_supplier) == 1:
            return of_supplier[0], f'The part\'s {supplier.value} supplier part is {of_supplier[0].sku}.'
        if len(of_supplier) > 1:
            return None, (
                f'The part has {len(of_supplier)} {supplier.value} supplier parts '
                f'({_listed(each.sku for each in of_supplier)}), so BinGoblin does not choose one. Pick the one to fill '
                'from.'
            )
    by_mpn = [each for each in sources if each.kind is FillSourceKind.MANUFACTURER_PART_NUMBER]
    if len(by_mpn) == 1:
        manufacturer_part = by_mpn[0].manufacturer_part
        return by_mpn[0], (
            'The part has no DigiKey, Mouser or LCSC supplier part, so its manufacturer part number '
            f'{manufacturer_part.manufacturer_part_number} by {manufacturer_part.manufacturer.name} is searched at '
            f'{MPN_SEARCH_SUPPLIER_NAMES}.'
        )
    if len(by_mpn) > 1:
        return None, (
            f'The part has no DigiKey, Mouser or LCSC supplier part and {len(by_mpn)} manufacturer parts '
            f'({_listed(each.manufacturer_part.manufacturer_part_number for each in by_mpn)}), so BinGoblin does not '
            'choose one. Pick the one to fill from.'
        )
    return None, (
        'The part has no DigiKey, Mouser or LCSC supplier part and no manufacturer part number, so there is nothing to '
        'fill it from. Add a supplier part or a manufacturer part in InvenTree first.'
    )


def _supplier_part_sources(
    supplier_parts: tuple[SupplierPartRecord, ...], supplier: Supplier
) -> tuple[tuple[FillSource, ...], tuple[str, ...]]:
    sources: dict[str, FillSource] = {}
    notices = []
    for each in supplier_parts:
        sku = _trimmed(each.sku)
        if not sku or sku in sources:
            continue
        try:
            label_from_manually_entered_sku(supplier, sku)
        except UnrecognizedBarcodeError as error:
            notices.append(f'{supplier.value} supplier part "{sku}" is not offered: {error}')
            continue
        sources[sku] = FillSource(FillSourceKind.SUPPLIER_PART, supplier_part=each, supplier=supplier)
    return tuple(sources.values()), tuple(notices)


def _manufacturer_part_sources(manufacturer_parts: tuple[ManufacturerPartRecord, ...]) -> tuple[FillSource, ...]:
    sources: dict[tuple[str, int], FillSource] = {}
    for each in manufacturer_parts:
        identity = (_trimmed(each.manufacturer_part_number), each.manufacturer.company_id)
        if identity[0] and identity not in sources:
            sources[identity] = FillSource(FillSourceKind.MANUFACTURER_PART_NUMBER, manufacturer_part=each)
    return tuple(sources.values())


def part_fill_sources_from_records(
    supplier_parts_by_supplier: dict[Supplier, tuple[SupplierPartRecord, ...]],
    manufacturer_parts: tuple[ManufacturerPartRecord, ...],
    supplier_company_problems: tuple[str, ...] = (),
) -> PartFillSources:
    sources: list[FillSource] = []
    notices = list(supplier_company_problems)
    for supplier in SUPPLIERS_IN_FILL_ORDER:
        found, problems = _supplier_part_sources(supplier_parts_by_supplier.get(supplier, ()), supplier)
        sources.extend(found)
        notices.extend(problems)
    sources.extend(_manufacturer_part_sources(manufacturer_parts))
    default, reason = default_fill_source(tuple(sources))
    return PartFillSources(tuple(sources), default, reason, tuple(notices))


def part_fill_sources_of_part(part: Part, supplier_company_of) -> PartFillSources:
    """supplier_company_of(supplier) is that supplier's DigiKeySupplierResolution (the catalog's digikey_supplier)."""
    supplier_parts_by_supplier = {}
    problems = []
    for supplier in SUPPLIERS_IN_FILL_ORDER:
        resolution = supplier_company_of(supplier)
        if resolution.problem:
            problems.append(f'{supplier.value} supplier parts are not offered: {resolution.problem}')
            continue
        if resolution.company is None:
            continue
        rows = (
            SupplierPart.objects.filter(part=part, supplier_id=resolution.company.company_id)
            .select_related('supplier', 'part', 'manufacturer_part__manufacturer', 'manufacturer_part__part')
            .order_by('pk')
        )
        supplier_parts_by_supplier[supplier] = tuple(supplier_part_record(each) for each in rows)
    manufacturer_parts = tuple(
        manufacturer_part_record(each)
        for each in ManufacturerPart.objects.filter(part=part, manufacturer__isnull=False)
        .select_related('manufacturer', 'part')
        .order_by('pk')
    )
    return part_fill_sources_from_records(supplier_parts_by_supplier, manufacturer_parts, tuple(problems))


def scan_attributes_of(source: FillSource) -> dict:
    """The scan fields a scan card would send for this source: a hand-typed supplier part number, or a typed MPN with
    its manufacturer group (key company:<id>, as the MPN search names a group resolved to an InvenTree company)."""
    if source.kind is FillSourceKind.SUPPLIER_PART:
        return {'supplier': source.supplier.value, 'supplier_sku': source.sku}
    manufacturer_part = source.manufacturer_part
    return {
        'manufacturer_part_number': _trimmed(manufacturer_part.manufacturer_part_number),
        'mpn_manufacturer_key': f'company:{manufacturer_part.manufacturer.company_id}',
    }


def fill_source_json(source: FillSource | None) -> dict | None:
    if source is None:
        return None
    return {
        'key': source.key,
        'kind': source.kind.value,
        'title': source.title,
        'supplier': source.supplier.value if source.supplier is not None else None,
        'sku': source.sku or None,
        'supplier_part': supplier_part_json(source.supplier_part) if source.supplier_part is not None else None,
        'manufacturer_part': manufacturer_part_json(source.manufacturer_part),
        'asks_digikey': source.asks_digikey,
    }


def part_fill_sources_json(sources: PartFillSources) -> dict:
    return {
        'sources': [fill_source_json(each) for each in sources.sources],
        'default_source_key': sources.default.key if sources.default is not None else None,
        'default_reason': sources.default_reason,
        'notices': list(sources.notices),
    }

