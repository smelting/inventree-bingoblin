"""Which existing InvenTree part a scanned bag is, for a stock check or a part check; the same identity rules as Receive.

Checks never create anything, so they need an existing part, decided for certain or not at all:
1. The DigiKey supplier part: exactly one DigiKey supplier part whose SKU is the label's DigiKey part number (trimmed,
   exact; DigiKey's listed number instead when the user resolved a label-versus-DigiKey conflict that way) and that is
   linked to a manufacturer part names the part (identified_by "digikey_supplier_part"). Matching
   has already refused a supplier part whose manufacturer part has another MPN (inventree_conflict), so this needs no
   manufacturer question: it also settles choose_manufacturer and choose_existing_part.
2. Otherwise MPN + manufacturer: the identify outcome add_stock_to_existing_part names the part
   (identified_by "manufacturer_part_number"), also after the user picked the manufacturer or the part.
Not checkable, with a reason and never a guess:
- new_part: InvenTree has no such part yet; the card offers switching to Receive (offer_receive).
- The user picked another part than the one the label's supplier part names.
Several DigiKey supplier parts with the label's number do not name a part; rule 2 then decides, or the user answers
the manufacturer or part question first, as for Receive.
Every other outcome (DigiKey errors, conflicts, open questions) returns None: there is no check plan yet and the card
shows the identify outcome as it does for Receive.
An LCSC bag is checked the same way with LCSC's supplier part; identified_by keeps the value "digikey_supplier_part",
which means the label's supplier's part.
"""

from dataclasses import dataclass
from enum import StrEnum

from ..receiving.identify_label import IdentifyOutcome, IdentifyResult
from ..scanner.scanned_label import Supplier
from ..receiving.inventree_catalog import ManufacturerPartRecord, SupplierPartRecord

CHECKABLE_OR_ANSWERABLE_OUTCOMES = (
    IdentifyOutcome.ADD_STOCK_TO_EXISTING_PART,
    IdentifyOutcome.NEW_PART,
    IdentifyOutcome.CHOOSE_MANUFACTURER,
    IdentifyOutcome.CHOOSE_EXISTING_PART,
)


class CheckMode(StrEnum):
    STOCK_CHECK = 'stock_check'
    PART_CHECK = 'part_check'


class PartIdentifiedBy(StrEnum):
    DIGIKEY_SUPPLIER_PART = 'digikey_supplier_part'
    MANUFACTURER_PART_NUMBER = 'manufacturer_part_number'


@dataclass(frozen=True)
class CheckedPartIdentification:
    """manufacturer_part is the identified part's manufacturer part (its part_id is the part); supplier_part is the
    DigiKey supplier part with the label's number when one exists. When the part cannot be checked, manufacturer_part
    is None and not_checkable_reason says why; offer_receive is true when the part simply does not exist yet."""

    manufacturer_part: ManufacturerPartRecord | None
    identified_by: PartIdentifiedBy | None
    supplier_part: SupplierPartRecord | None
    not_checkable_reason: str | None = None
    offer_receive: bool = False

    @property
    def part_id(self) -> int | None:
        return self.manufacturer_part.part.part_id if self.manufacturer_part is not None else None


def _trimmed(value: str | None) -> str:
    return (value or '').strip()


def _not_checkable(reason: str, *, offer_receive: bool = False) -> CheckedPartIdentification:
    return CheckedPartIdentification(None, None, None, not_checkable_reason=reason, offer_receive=offer_receive)


def digikey_part_number_naming_the_part(result: IdentifyResult) -> str:
    """The label's DigiKey part number, or DigiKey's listed one when the user resolved a conflict in DigiKey's favour.
    A Mouser label usually names no Mouser part number; the one Mouser's lookup verified stands in for it."""
    resolution = result.lookup.digikey_part_number_resolution if result.lookup is not None else None
    if resolution is not None:
        return resolution.chosen_value
    label_number = _trimmed(result.label.supplier_sku)
    if label_number or result.label.supplier is not Supplier.MOUSER or result.lookup is None:
        return label_number
    verified_identity = result.lookup.identity_check.verified_identity
    matched_variation = verified_identity.matched_variation if verified_identity is not None else None
    return _trimmed(matched_variation.digikey_product_number) if matched_variation is not None else ''


def digikey_supplier_parts_with_label_number(result: IdentifyResult) -> tuple[SupplierPartRecord, ...]:
    label_number = digikey_part_number_naming_the_part(result)
    if not label_number or result.match is None:
        return ()
    return tuple(each for each in result.match.digikey_supplier_parts if _trimmed(each.sku) == label_number)


def checked_part_identification(result: IdentifyResult) -> CheckedPartIdentification | None:
    """None while the identify outcome still stops or asks; otherwise the part, or why there is none to check."""
    if result.outcome not in CHECKABLE_OR_ANSWERABLE_OUTCOMES or result.match is None:
        return None
    match = result.match
    with_label_number = digikey_supplier_parts_with_label_number(result)
    linked = [each for each in with_label_number if each.manufacturer_part is not None]
    supplier_part = linked[0] if len(linked) == 1 and len(with_label_number) == 1 else None

    if supplier_part is not None:
        chosen = match.chosen_part
        if chosen is not None and chosen.part.part_id != supplier_part.part.part_id:
            return _not_checkable(
                f'{result.label.supplier.value} supplier part "{supplier_part.sku}" belongs to InvenTree part '
                f'"{supplier_part.part.full_name}", not to the part picked ("{chosen.part.full_name}"), so it is '
                'unclear which part this bag is. Correct the supplier part in InvenTree, then scan again.'
            )
        return CheckedPartIdentification(
            supplier_part.manufacturer_part, PartIdentifiedBy.DIGIKEY_SUPPLIER_PART, supplier_part
        )

    if result.outcome is IdentifyOutcome.ADD_STOCK_TO_EXISTING_PART and match.chosen_part is not None:
        return CheckedPartIdentification(match.chosen_part, PartIdentifiedBy.MANUFACTURER_PART_NUMBER, None)
    if result.outcome is IdentifyOutcome.NEW_PART:
        return _not_checkable(
            f'InvenTree has no part for {result.lookup.manufacturer_part_number_for_inventree} yet, so there '
            'is nothing to check. Switch this card to Receive to add it.',
            offer_receive=True,
        )
    return None
