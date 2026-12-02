"""Match a DigiKey-verified component to InvenTree (milestone 2 decisions 7 to 10 and 12), deciding nothing uncertain.

Order, each step only when the previous one let the scan through:

1. The DigiKey supplier company must be decidable (DigiKeySupplierResolution.problem blocks).
2. A DigiKey supplier part with one of the component's DigiKey SKUs whose manufacturer part has another MPN, or no
   manufacturer part at all, is a conflict (decision 9). MPNs and names are compared exactly after trimming
   whitespace; case, punctuation and suffixes all count.
3. The manufacturer: a company with is_manufacturer whose trimmed name equals DigiKey's trimmed name exactly is used
   when it is the only one; several such companies make the user pick one of them. With no exact name, a remembered
   choice for DigiKey's manufacturer id is used (decision 12) unless its company is gone or no longer a manufacturer,
   in which case it is forgotten. Otherwise the user's manufacturer_choice (an existing manufacturer, or a new one)
   is used, and else every manufacturer is offered, most similar names first, plus "new manufacturer".
4. A DigiKey supplier part whose manufacturer differs from the resolved manufacturer is a conflict (decision 9).
5. Manufacturer parts of the resolved manufacturer with exactly this MPN: one is "add stock", several make the user
   pick (decision 8), none is "new part" (decision 10).

A user's pick of an existing manufacturer, made when no name matched exactly, is remembered for DigiKey's
manufacturer id unless the scan ends in a conflict. A "new manufacturer" pick is not remembered here: the company
does not exist yet. Milestone 3 records it with remember_choice_for_created_manufacturer once it creates the company.

An LCSC-verified component takes the same steps against the LCSC supplier company, with LCSC's part numbers and
manufacturer ids; the catalog it is matched in is the LCSC one (remembered manufacturers by LCSC's brand id). The
"digikey_" names stand for the verifying supplier, and every message names it.

A Mouser label also names the manufacturer itself (1V, often short: "TI"); Mouser's own name ("Texas Instruments") is
the one resolved above, and label_manufacturer_name is set only when the two differ. They must then agree, never by
similarity: the label's name stands for the company its remembered pick names (Mouser's store, keyed by mouser_name_id
of the label's name), else the only manufacturer named exactly so. Same company: agreed. Otherwise the user is asked
to confirm, with only the company the other name resolved to on offer and no new manufacturer, and the confirmation is
remembered for the label's name (or, through the usual pick, for Mouser's). When neither name resolves, the usual
question is asked and its answer is remembered for both names; a new manufacturer is named as Mouser names it and is
remembered for both once created. A pick or a new manufacturer contradicting what the label's name stands for is
rejected.

A component found by manufacturer part number search (receiving/mpn_search.py) has no supplier origin: its
found_by_manufacturer_part_number_search is True, so steps 1, 2 and 4 are skipped and no supplier company or supplier
part is looked at, and an existing manufacturer part's MPN counts as the same ignoring case (the search's identity
rule).
"""

from dataclasses import dataclass, replace
from enum import StrEnum

from ..scanner.scanned_label import Supplier

from .inventree_catalog import (
    CompanyRecord,
    InventreeCatalog,
    ManufacturerPartRecord,
    RememberedManufacturerChoice,
    SupplierPartRecord,
)
from .manufacturer_similarity import SIMILAR_NAME_SCORE_THRESHOLD, manufacturers_ranked_by_similarity


class InventreeMatchOutcome(StrEnum):
    DIGIKEY_SUPPLIER_COMPANY_UNCLEAR = 'digikey_supplier_company_unclear'
    INVENTREE_CONFLICT = 'inventree_conflict'
    CHOOSE_MANUFACTURER = 'choose_manufacturer'
    CHOOSE_EXISTING_PART = 'choose_existing_part'
    ADD_STOCK_TO_EXISTING_PART = 'add_stock_to_existing_part'
    NEW_PART = 'new_part'


class ManufacturerResolution(StrEnum):
    EXACT_NAME_MATCH = 'exact_name_match'
    MATCHED_BY_REMEMBERED_CHOICE = 'matched_by_remembered_choice'
    USER_PICK = 'user_pick'
    NEW_MANUFACTURER = 'new_manufacturer'
    UNRESOLVED = 'unresolved'


class InventreeConflictKind(StrEnum):
    SUPPLIER_PART_MANUFACTURER_PART_NUMBER_DIFFERS = 'supplier_part_manufacturer_part_number_differs'
    SUPPLIER_PART_MANUFACTURER_DIFFERS = 'supplier_part_manufacturer_differs'
    SUPPLIER_PART_HAS_NO_MANUFACTURER_PART = 'supplier_part_has_no_manufacturer_part'


@dataclass(frozen=True)
class VerifiedComponent:
    """What the supplier verified; digikey_skus are the label's SKU (when any) and every supplier part number of the
    product, and the manufacturer id is in the supplier's numbering. found_by_manufacturer_part_number_search marks a
    bag with no supplier origin, whose stock gets no supplier part."""

    digikey_manufacturer_id: int
    digikey_manufacturer_name: str
    manufacturer_part_number: str
    digikey_skus: tuple[str, ...]
    supplier: Supplier = Supplier.DIGIKEY
    label_manufacturer_name: str | None = None
    label_manufacturer_id: int | None = None
    found_by_manufacturer_part_number_search: bool = False

    @property
    def supplier_name(self) -> str:
        return self.supplier.value


@dataclass(frozen=True)
class ManufacturerChoice:
    """Exactly one of: company_id of an existing manufacturer, or new_manufacturer=True."""

    company_id: int | None = None
    new_manufacturer: bool = False

    def describe(self) -> str:
        return 'new manufacturer' if self.new_manufacturer else f'company {self.company_id}'


@dataclass(frozen=True)
class ManufacturerOption:
    company: CompanyRecord
    similarity: float
    is_similar: bool
    is_exact_name_match: bool


@dataclass(frozen=True)
class InventreeConflict:
    """Both sides verbatim: what the InvenTree supplier part says and what DigiKey verified."""

    kind: InventreeConflictKind
    supplier_part: SupplierPartRecord
    inventree_manufacturer_name: str | None
    inventree_manufacturer_part_number: str | None
    digikey_manufacturer_name: str
    digikey_manufacturer_part_number: str
    message: str


@dataclass(frozen=True)
class MatchRejectedChoice:
    choice: str
    sent_value: str
    message: str


@dataclass(frozen=True)
class InventreeMatch:
    """manufacturer is set for EXACT_NAME_MATCH, MATCHED_BY_REMEMBERED_CHOICE and USER_PICK.

    matched_parts lists the resolved manufacturer's parts with this MPN; chosen_part is the one stock goes to.
    new_manufacturer_allowed is False when several companies carry DigiKey's name exactly: the user picks among them.
    label_manufacturer_name_to_confirm is the label's manufacturer name (Mouser's 1V) when the one option is a company
    the user confirms for both that name and the supplier's; the confirmation is remembered for both.
    """

    outcome: InventreeMatchOutcome
    explanation: str
    manufacturer_resolution: ManufacturerResolution = ManufacturerResolution.UNRESOLVED
    manufacturer: CompanyRecord | None = None
    remembered_choice: RememberedManufacturerChoice | None = None
    manufacturer_options: tuple[ManufacturerOption, ...] = ()
    new_manufacturer_allowed: bool = True
    matched_parts: tuple[ManufacturerPartRecord, ...] = ()
    chosen_part: ManufacturerPartRecord | None = None
    conflicts: tuple[InventreeConflict, ...] = ()
    digikey_supplier: CompanyRecord | None = None
    digikey_supplier_parts: tuple[SupplierPartRecord, ...] = ()
    unclear_digikey_suppliers: tuple[CompanyRecord, ...] = ()
    same_manufacturer_part_number_under_other_manufacturers: tuple[ManufacturerPartRecord, ...] = ()
    rejected_choices: tuple[MatchRejectedChoice, ...] = ()
    notices: tuple[str, ...] = ()
    label_manufacturer_name_to_confirm: str | None = None


def _trimmed(value: str | None) -> str:
    return (value or '').strip()


def remember_choice_for_created_manufacturer(
    catalog: InventreeCatalog,
    component: VerifiedComponent,
    created_company_id: int,
    username: str | None,
    now_iso8601: str,
) -> None:
    """After creating a company for a "new manufacturer" pick, remember it for the supplier's manufacturer id, and for
    the label's own manufacturer name when a Mouser label's differs."""
    names = [(component.digikey_manufacturer_id, component.digikey_manufacturer_name)]
    if component.label_manufacturer_name is not None and component.label_manufacturer_id is not None:
        names.append((component.label_manufacturer_id, component.label_manufacturer_name))
    for manufacturer_id, manufacturer_name in names:
        catalog.remember_manufacturer_choice(
            RememberedManufacturerChoice(
                digikey_manufacturer_id=manufacturer_id,
                digikey_manufacturer_name=manufacturer_name,
                company_id=created_company_id,
                chosen_by_username=username,
                chosen_at_iso8601=now_iso8601,
            )
        )


class _Matcher:
    def __init__(
        self,
        component: VerifiedComponent,
        catalog: InventreeCatalog,
        manufacturer_choice: ManufacturerChoice | None,
        manufacturer_part_choice: int | None,
        username: str | None,
        now_iso8601: str,
    ):
        self.component = component
        self.catalog = catalog
        self.manufacturer_choice = manufacturer_choice
        self.manufacturer_part_choice = manufacturer_part_choice
        self.username = username
        self.now_iso8601 = now_iso8601
        self.rejected_choices: list[MatchRejectedChoice] = []
        self.notices: list[str] = []
        self.digikey_supplier: CompanyRecord | None = None
        self.digikey_supplier_parts: tuple[SupplierPartRecord, ...] = ()
        self.manufacturer_resolution = ManufacturerResolution.UNRESOLVED
        self.manufacturer: CompanyRecord | None = None
        self.remembered_choice: RememberedManufacturerChoice | None = None
        self.choice_to_remember: RememberedManufacturerChoice | None = None
        self.label_name_choice_to_remember: RememberedManufacturerChoice | None = None

    def match(self, outcome: InventreeMatchOutcome, explanation: str, **fields) -> InventreeMatch:
        return InventreeMatch(
            outcome=outcome,
            explanation=explanation,
            manufacturer_resolution=self.manufacturer_resolution,
            manufacturer=self.manufacturer,
            remembered_choice=self.remembered_choice,
            digikey_supplier=self.digikey_supplier,
            digikey_supplier_parts=self.digikey_supplier_parts,
            rejected_choices=tuple(self.rejected_choices),
            notices=tuple(self.notices),
            **fields,
        )

    def reject_manufacturer_choice(self, message: str) -> None:
        if self.manufacturer_choice is not None:
            self.rejected_choices.append(
                MatchRejectedChoice('manufacturer_choice', self.manufacturer_choice.describe(), message)
            )

    def run(self) -> InventreeMatch:
        if not self.component.found_by_manufacturer_part_number_search and (unclear_supplier := self.look_up_supplier_parts()) is not None:
            return unclear_supplier

        if conflicts := self.supplier_part_number_conflicts():
            return self.conflict_match(conflicts)

        if (unresolved_match := self.resolve_manufacturer()) is not None:
            return self.unresolved_match_with_label_manufacturer_name(unresolved_match)

        if (label_name_question := self.agree_with_label_manufacturer_name()) is not None:
            return label_name_question

        if conflicts := self.supplier_part_manufacturer_conflicts():
            return self.conflict_match(conflicts)

        match = self.part_match()
        for choice in (self.choice_to_remember, self.label_name_choice_to_remember):
            if choice is not None:
                self.catalog.remember_manufacturer_choice(choice)
        return match

    def look_up_supplier_parts(self) -> InventreeMatch | None:
        """Sets the supplier company and its supplier parts with the component's SKUs; the blocking match when the
        supplier company cannot be decided."""
        supplier_resolution = self.catalog.digikey_supplier()
        if supplier_resolution.problem:
            return self.match(
                InventreeMatchOutcome.DIGIKEY_SUPPLIER_COMPANY_UNCLEAR,
                supplier_resolution.problem,
                unclear_digikey_suppliers=supplier_resolution.unclear_between,
            )
        self.digikey_supplier = supplier_resolution.company
        if self.digikey_supplier is None:
            self.notices.append(
                f'InvenTree has no {self.component.supplier_name} supplier company, so no '
                f'{self.component.supplier_name} supplier part was checked for conflicts.'
            )
        else:
            self.digikey_supplier_parts = self.catalog.supplier_parts_with_skus(
                self.digikey_supplier.company_id, self.component.digikey_skus
            )
        return None

    def conflict_match(self, conflicts: list[InventreeConflict]) -> InventreeMatch:
        return self.match(
            InventreeMatchOutcome.INVENTREE_CONFLICT,
            f'An InvenTree {self.component.supplier_name} supplier part disagrees with {self.component.supplier_name}. '
            f'Manufacturer and MPN outrank the {self.component.supplier_name} '
            'part number, so receiving is blocked until the supplier part is corrected.',
            conflicts=tuple(conflicts),
        )

    def supplier_part_number_conflicts(self) -> list[InventreeConflict]:
        component = self.component
        conflicts = []
        for supplier_part in self.digikey_supplier_parts:
            manufacturer_part = supplier_part.manufacturer_part
            if manufacturer_part is None:
                conflicts.append(
                    InventreeConflict(
                        kind=InventreeConflictKind.SUPPLIER_PART_HAS_NO_MANUFACTURER_PART,
                        supplier_part=supplier_part,
                        inventree_manufacturer_name=None,
                        inventree_manufacturer_part_number=None,
                        digikey_manufacturer_name=component.digikey_manufacturer_name,
                        digikey_manufacturer_part_number=component.manufacturer_part_number,
                        message=(
                            f'InvenTree supplier part "{supplier_part.sku}" (part "{supplier_part.part.full_name}") '
                            'has no manufacturer part, so it cannot be confirmed to be '
                            f'{component.digikey_manufacturer_name} {component.manufacturer_part_number}.'
                        ),
                    )
                )
            elif _trimmed(manufacturer_part.manufacturer_part_number) != _trimmed(component.manufacturer_part_number):
                conflicts.append(
                    InventreeConflict(
                        kind=InventreeConflictKind.SUPPLIER_PART_MANUFACTURER_PART_NUMBER_DIFFERS,
                        supplier_part=supplier_part,
                        inventree_manufacturer_name=manufacturer_part.manufacturer.name,
                        inventree_manufacturer_part_number=manufacturer_part.manufacturer_part_number,
                        digikey_manufacturer_name=component.digikey_manufacturer_name,
                        digikey_manufacturer_part_number=component.manufacturer_part_number,
                        message=(
                            f'InvenTree supplier part "{supplier_part.sku}" is manufacturer part number '
                            f'"{manufacturer_part.manufacturer_part_number}" ({manufacturer_part.manufacturer.name}), '
                            f'but {component.supplier_name} says "{component.manufacturer_part_number}" '
                            f'({component.digikey_manufacturer_name}).'
                        ),
                    )
                )
        return conflicts

    def supplier_part_manufacturer_conflicts(self) -> list[InventreeConflict]:
        conflicts = []
        resolved_name = 'a new manufacturer' if self.manufacturer is None else f'"{self.manufacturer.name}"'
        for supplier_part in self.digikey_supplier_parts:
            manufacturer_part = supplier_part.manufacturer_part
            if self.manufacturer is not None and manufacturer_part.manufacturer.company_id == self.manufacturer.company_id:
                continue
            conflicts.append(
                InventreeConflict(
                    kind=InventreeConflictKind.SUPPLIER_PART_MANUFACTURER_DIFFERS,
                    supplier_part=supplier_part,
                    inventree_manufacturer_name=manufacturer_part.manufacturer.name,
                    inventree_manufacturer_part_number=manufacturer_part.manufacturer_part_number,
                    digikey_manufacturer_name=self.component.digikey_manufacturer_name,
                    digikey_manufacturer_part_number=self.component.manufacturer_part_number,
                    message=(
                        f'InvenTree supplier part "{supplier_part.sku}" belongs to manufacturer '
                        f'"{manufacturer_part.manufacturer.name}", but this scan resolved the manufacturer to '
                        f'{resolved_name} ({self.component.supplier_name}: "{self.component.digikey_manufacturer_name}").'
                    ),
                )
            )
        return conflicts

    def valid_chosen_manufacturer(self) -> CompanyRecord | None:
        """The chosen existing company when it is a manufacturer; records a rejection otherwise."""
        choice = self.manufacturer_choice
        if choice is None or choice.new_manufacturer:
            return None
        company = self.catalog.company(choice.company_id)
        if company is None or not company.is_manufacturer:
            self.reject_manufacturer_choice(
                f'Company {choice.company_id} does not exist or is not a manufacturer; pick again.'
            )
            return None
        return company

    def resolve_manufacturer(self) -> InventreeMatch | None:
        """Sets the resolution and returns None, or returns the CHOOSE_MANUFACTURER match."""
        digikey_name = _trimmed(self.component.digikey_manufacturer_name)
        manufacturers = self.catalog.manufacturers()
        exact_name_matches = tuple(each for each in manufacturers if _trimmed(each.name) == digikey_name)

        if len(exact_name_matches) == 1:
            self.manufacturer_resolution = ManufacturerResolution.EXACT_NAME_MATCH
            self.manufacturer = exact_name_matches[0]
            if self.manufacturer_choice is not None and self.manufacturer_choice.company_id != self.manufacturer.company_id:
                self.reject_manufacturer_choice(
                    f'InvenTree manufacturer "{self.manufacturer.name}" has {self.component.supplier_name}\'s name exactly, so it is used.'
                )
            return None

        if len(exact_name_matches) > 1:
            chosen = self.valid_chosen_manufacturer()
            if chosen is not None and chosen in exact_name_matches:
                self.manufacturer_resolution = ManufacturerResolution.USER_PICK
                self.manufacturer = chosen
                return None
            if self.manufacturer_choice is not None and (chosen is not None or self.manufacturer_choice.new_manufacturer):
                self.reject_manufacturer_choice(
                    f'{len(exact_name_matches)} InvenTree manufacturers are named "{digikey_name}" exactly; '
                    'pick one of them.'
                )
            return self.match(
                InventreeMatchOutcome.CHOOSE_MANUFACTURER,
                f'{len(exact_name_matches)} InvenTree manufacturers are named "{digikey_name}" exactly. '
                'Pick the right one.',
                manufacturer_options=tuple(
                    ManufacturerOption(each, 1.0, True, True)
                    for each in sorted(exact_name_matches, key=lambda company: company.company_id)
                ),
                new_manufacturer_allowed=False,
            )

        remembered = self.catalog.remembered_manufacturer_choice(self.component.digikey_manufacturer_id)
        if remembered is not None:
            remembered_company = self.catalog.company(remembered.company_id)
            if remembered_company is not None and remembered_company.is_manufacturer:
                self.manufacturer_resolution = ManufacturerResolution.MATCHED_BY_REMEMBERED_CHOICE
                self.manufacturer = remembered_company
                self.remembered_choice = remembered
                if (
                    self.manufacturer_choice is not None
                    and self.manufacturer_choice.company_id != remembered_company.company_id
                ):
                    self.reject_manufacturer_choice(
                        f'{self.component.supplier_name} manufacturer "{remembered.digikey_manufacturer_name}" is remembered as InvenTree '
                        f'manufacturer "{remembered_company.name}"; forget that choice to pick another.'
                    )
                return None
            self.catalog.forget_manufacturer_choice(self.component.digikey_manufacturer_id)
            self.notices.append(
                f'The remembered manufacturer for {self.component.supplier_name}\'s "{remembered.digikey_manufacturer_name}" '
                f'(company {remembered.company_id}) no longer exists or is no longer a manufacturer; '
                'the choice was forgotten. Pick the manufacturer again.'
            )

        if self.manufacturer_choice is not None and self.manufacturer_choice.new_manufacturer:
            self.manufacturer_resolution = ManufacturerResolution.NEW_MANUFACTURER
            return None
        chosen = self.valid_chosen_manufacturer()
        if chosen is not None:
            self.manufacturer_resolution = ManufacturerResolution.USER_PICK
            self.manufacturer = chosen
            self.choice_to_remember = RememberedManufacturerChoice(
                digikey_manufacturer_id=self.component.digikey_manufacturer_id,
                digikey_manufacturer_name=self.component.digikey_manufacturer_name,
                company_id=chosen.company_id,
                chosen_by_username=self.username,
                chosen_at_iso8601=self.now_iso8601,
            )
            return None

        ranked = manufacturers_ranked_by_similarity(digikey_name, manufacturers)
        return self.match(
            InventreeMatchOutcome.CHOOSE_MANUFACTURER,
            f'No InvenTree manufacturer is named "{digikey_name}" exactly. Pick the manufacturer, or choose '
            'a new one. Similar names are listed first; none was chosen.',
            manufacturer_options=tuple(
                ManufacturerOption(company, score, score >= SIMILAR_NAME_SCORE_THRESHOLD, False)
                for company, score in ranked
            ),
        )

    def label_name_company(self) -> CompanyRecord | None:
        """The manufacturer the label's own name stands for: its remembered pick, else the only one named so exactly."""
        component = self.component
        remembered = self.catalog.remembered_manufacturer_choice(component.label_manufacturer_id)
        if remembered is not None:
            company = self.catalog.company(remembered.company_id)
            if company is not None and company.is_manufacturer:
                return company
        label_name = _trimmed(component.label_manufacturer_name)
        exact = [each for each in self.catalog.manufacturers() if _trimmed(each.name) == label_name]
        return exact[0] if len(exact) == 1 else None

    def remember_label_name_as(self, company: CompanyRecord) -> None:
        self.label_name_choice_to_remember = RememberedManufacturerChoice(
            digikey_manufacturer_id=self.component.label_manufacturer_id,
            digikey_manufacturer_name=self.component.label_manufacturer_name,
            company_id=company.company_id,
            chosen_by_username=self.username,
            chosen_at_iso8601=self.now_iso8601,
        )

    def both_names_text(self) -> str:
        component = self.component
        return (
            f'The label names the manufacturer "{component.label_manufacturer_name}", {component.supplier_name} '
            f'"{component.digikey_manufacturer_name}"'
        )

    def confirmation_match(self, company: CompanyRecord, explanation: str) -> InventreeMatch:
        self.manufacturer_resolution = ManufacturerResolution.UNRESOLVED
        self.manufacturer = None
        self.remembered_choice = None
        self.choice_to_remember = None
        return replace(
            self.match(
                InventreeMatchOutcome.CHOOSE_MANUFACTURER,
                explanation,
                manufacturer_options=(ManufacturerOption(company, 1.0, True, False),),
                new_manufacturer_allowed=False,
            ),
            label_manufacturer_name_to_confirm=self.component.label_manufacturer_name,
        )

    def label_company_confirmation(self, label_company: CompanyRecord) -> InventreeMatch:
        component = self.component
        return self.confirmation_match(
            label_company,
            f'{self.both_names_text()}. "{component.label_manufacturer_name}" is InvenTree manufacturer '
            f'"{label_company.name}"; confirm that it is also {component.supplier_name}\'s '
            f'"{component.digikey_manufacturer_name}". The confirmation is remembered.',
        )

    def unresolved_match_with_label_manufacturer_name(self, match: InventreeMatch) -> InventreeMatch:
        if self.component.label_manufacturer_name is None:
            return match
        label_company = self.label_name_company()
        if label_company is not None and match.new_manufacturer_allowed:
            return self.label_company_confirmation(label_company)
        return replace(
            match, explanation=f'{match.explanation} {self.both_names_text()}; the pick is remembered for both names.'
        )

    def agree_with_label_manufacturer_name(self) -> InventreeMatch | None:
        """None when the label's 1V name agrees with the resolved manufacturer, or a pick just made it agree; the
        confirmation question otherwise."""
        component = self.component
        if component.label_manufacturer_name is None:
            return None
        label_company = self.label_name_company()
        if self.manufacturer_resolution is ManufacturerResolution.NEW_MANUFACTURER:
            if label_company is None:
                return None
            self.reject_manufacturer_choice(
                f'"{component.label_manufacturer_name}" is already InvenTree manufacturer "{label_company.name}", '
                'so a new manufacturer would contradict the label.'
            )
            return self.label_company_confirmation(label_company)
        resolved = self.manufacturer
        if label_company is not None and label_company.company_id == resolved.company_id:
            self.notices.append(f'{self.both_names_text()}: both are InvenTree manufacturer "{resolved.name}".')
            return None
        if self.choice_to_remember is not None:
            if label_company is None:
                self.remember_label_name_as(resolved)
                return None
            self.reject_manufacturer_choice(
                f'"{component.label_manufacturer_name}" is InvenTree manufacturer "{label_company.name}", not the '
                'one picked.'
            )
            return self.label_company_confirmation(label_company)
        choice = self.manufacturer_choice
        if choice is not None and choice.company_id == resolved.company_id:
            self.remember_label_name_as(resolved)
            self.notices.append(
                f'{self.both_names_text()}; you confirmed both are InvenTree manufacturer "{resolved.name}".'
            )
            return None
        label_side = (
            f'"{component.label_manufacturer_name}" is InvenTree manufacturer "{label_company.name}", but'
            if label_company is not None
            else f'"{component.label_manufacturer_name}" is not yet known to be any InvenTree manufacturer;'
        )
        return self.confirmation_match(
            resolved,
            f'{self.both_names_text()}. {label_side} {component.supplier_name}\'s '
            f'"{component.digikey_manufacturer_name}" is InvenTree manufacturer "{resolved.name}". Confirm that the '
            f'bag is "{resolved.name}"; the confirmation is remembered for "{component.label_manufacturer_name}".',
        )

    def part_match(self) -> InventreeMatch:
        component = self.component
        same_mpn_parts = (
            self.catalog.manufacturer_parts_with_manufacturer_part_number_ignoring_case(component.manufacturer_part_number)
            if component.found_by_manufacturer_part_number_search
            else self.catalog.manufacturer_parts_with_manufacturer_part_number(component.manufacturer_part_number)
        )
        if self.manufacturer is None:
            matched_parts, other_manufacturer_parts = (), same_mpn_parts
        else:
            matched_parts = tuple(
                each for each in same_mpn_parts if each.manufacturer.company_id == self.manufacturer.company_id
            )
            other_manufacturer_parts = tuple(each for each in same_mpn_parts if each not in matched_parts)
        common = dict(
            matched_parts=matched_parts,
            same_manufacturer_part_number_under_other_manufacturers=other_manufacturer_parts,
        )
        manufacturer_text = (
            f'{self.manufacturer.name} ' if self.manufacturer is not None else 'a new manufacturer, '
        )

        if self.manufacturer_part_choice is not None and len(matched_parts) <= 1:
            self.rejected_choices.append(
                MatchRejectedChoice(
                    'manufacturer_part_choice', str(self.manufacturer_part_choice), 'There is no part to pick from.'
                )
            )
        if not matched_parts:
            return self.match(
                InventreeMatchOutcome.NEW_PART,
                f'InvenTree has no part for {manufacturer_text}{component.manufacturer_part_number}: this is a new part.',
                **common,
            )
        if len(matched_parts) == 1:
            return self.match(
                InventreeMatchOutcome.ADD_STOCK_TO_EXISTING_PART,
                f'{manufacturer_text}{component.manufacturer_part_number} is InvenTree part '
                f'"{matched_parts[0].part.full_name}": the stock is added to it.',
                chosen_part=matched_parts[0],
                **common,
            )
        chosen_part = next(
            (each for each in matched_parts if each.manufacturer_part_id == self.manufacturer_part_choice), None
        )
        if chosen_part is not None:
            return self.match(
                InventreeMatchOutcome.ADD_STOCK_TO_EXISTING_PART,
                f'You picked InvenTree part "{chosen_part.part.full_name}" for {manufacturer_text}'
                f'{component.manufacturer_part_number}: the stock is added to it.',
                chosen_part=chosen_part,
                **common,
            )
        if self.manufacturer_part_choice is not None:
            self.rejected_choices.append(
                MatchRejectedChoice(
                    'manufacturer_part_choice',
                    str(self.manufacturer_part_choice),
                    'That manufacturer part is not one of the matching parts; pick again.',
                )
            )
        return self.match(
            InventreeMatchOutcome.CHOOSE_EXISTING_PART,
            f'{len(matched_parts)} InvenTree parts are {manufacturer_text}{component.manufacturer_part_number}. '
            'Pick the one the stock goes to.',
            **common,
        )


def match_component_to_inventree(
    component: VerifiedComponent,
    catalog: InventreeCatalog,
    manufacturer_choice: ManufacturerChoice | None = None,
    manufacturer_part_choice: int | None = None,
    username: str | None = None,
    now_iso8601: str = '',
) -> InventreeMatch:
    return _Matcher(component, catalog, manufacturer_choice, manufacturer_part_choice, username, now_iso8601).run()
