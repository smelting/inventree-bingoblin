"""The user's explicit, per-row resolution of the label-versus-supplier conflicts of one lookup.

The supplier is the label's, DigiKey or LCSC (IdentityConflict.supplier); every message names it. DIGIKEY means "the
supplier's value" for both, as the JSON digikey_* fields do.

Each conflict of the lookup (identity_check.py) needs one RequestedConflictResolution with the same conflict kind:
- LABEL: the value is exactly the conflict's label value;
- DIGIKEY: the value is exactly one of the conflict's DigiKey values;
- TYPED: only where the conflict allows a typed value (the MPN); a non-blank value that already passed the same
  character rule as a typed MPN (the request serializer checks it).
A serious conflict (the MPN) also needs bag_checked: the user ticked "I checked the bag and the part is <value>".

Resolutions are checked against the conflicts the server's own fresh lookup found, never against anything the client
says the conflicts are. A resolution that fails a rule, or names a conflict the lookup does not have, is rejected with
a reason and its conflict stays open. Only when every conflict has a valid resolution is the identity usable, with
DigiKey's product as the source of the product data and the chosen values for the DigiKey part number and the MPN.
Nothing is ever chosen for the user, including the packaging-variant case.

What was chosen is recorded where the scan is written (the receipt metadata and tracking note of a received stock
item, the record of a stock or part check): recorded_conflict_resolution_json and conflict_resolutions_note_text.
"""

from dataclasses import dataclass
from enum import StrEnum

from .identity_check import ConflictField, ConflictKind, IdentityConflict, present_or_none


class ConflictResolutionChoice(StrEnum):
    LABEL = 'label'
    DIGIKEY = 'digikey'
    TYPED = 'typed'


@dataclass(frozen=True)
class RequestedConflictResolution:
    """As sent by the client: conflict_kind names the row, value the chosen text, bag_checked the confirmation."""

    conflict_kind: str
    choice: str
    value: str | None
    bag_checked: bool = False


@dataclass(frozen=True)
class AppliedConflictResolution:
    """A resolution that passed every rule, for the conflict the server found; chosen_value is exactly what is used."""

    conflict: IdentityConflict
    choice: ConflictResolutionChoice
    chosen_value: str
    bag_checked: bool

    @property
    def field(self) -> ConflictField:
        return self.conflict.field

    def description(self) -> str:
        supplier_name = self.conflict.supplier.value
        source = {
            ConflictResolutionChoice.LABEL: "the label's",
            ConflictResolutionChoice.DIGIKEY: f"{supplier_name}'s",
            ConflictResolutionChoice.TYPED: 'typed',
        }[self.choice]
        field_name = f'{supplier_name} part number' if self.field is ConflictField.DIGIKEY_PART_NUMBER else 'MPN'
        return f'{field_name} {source} "{self.chosen_value}"'


@dataclass(frozen=True)
class RejectedConflictResolution:
    requested: RequestedConflictResolution
    message: str

    @property
    def sent_value(self) -> str:
        return f'{self.requested.conflict_kind}: {self.requested.choice} "{self.requested.value or ""}"'


@dataclass(frozen=True)
class ConflictResolutionOutcome:
    applied: tuple[AppliedConflictResolution, ...]
    rejected: tuple[RejectedConflictResolution, ...]
    unresolved: tuple[IdentityConflict, ...]

    @property
    def every_conflict_is_resolved(self) -> bool:
        return not self.unresolved


def _rejection_reason(conflict: IdentityConflict, requested: RequestedConflictResolution) -> str | None:
    """None when requested resolves conflict under the module's rules, else why not."""
    value = present_or_none(requested.value)
    supplier_name = conflict.supplier.value
    try:
        choice = ConflictResolutionChoice(requested.choice)
    except ValueError:
        return f'"{requested.choice}" is not a choice; choose the label\'s value, {supplier_name}\'s, or type it.'
    if value is None:
        return 'No value was chosen.'
    if choice is ConflictResolutionChoice.LABEL and value != conflict.label_value:
        return f'"{value}" is not the label\'s value "{conflict.label_value}".'
    if choice is ConflictResolutionChoice.DIGIKEY and value not in conflict.digikey_values:
        return f'"{value}" is not one of {supplier_name}\'s values ({", ".join(conflict.digikey_values) or "none"}).'
    if choice is ConflictResolutionChoice.TYPED and not conflict.allows_typed_value:
        return f'This difference cannot be resolved with a typed value; choose the label\'s or {supplier_name}\'s.'
    if conflict.needs_bag_check_confirmation and not requested.bag_checked:
        return f'Confirm that you checked the bag and the part is "{value}".'
    return None


def resolve_identity_conflicts(
    conflicts: tuple[IdentityConflict, ...], requested_resolutions: tuple[RequestedConflictResolution, ...]
) -> ConflictResolutionOutcome:
    """Matches each requested resolution to the conflict of the same kind; a second one for the same conflict, or one
    for a conflict that is not there, is rejected."""
    conflicts_by_kind = {each.kind.value: each for each in conflicts}
    supplier_name = conflicts[0].supplier.value if conflicts else 'its supplier'
    applied: dict[str, AppliedConflictResolution] = {}
    rejected = []
    for requested in requested_resolutions:
        conflict = conflicts_by_kind.get(requested.conflict_kind)
        if conflict is None:
            rejected.append(
                RejectedConflictResolution(
                    requested, f'The label and {supplier_name} do not disagree about this (any more).'
                )
            )
            continue
        if requested.conflict_kind in applied:
            rejected.append(RejectedConflictResolution(requested, 'This difference was already resolved once.'))
            continue
        reason = _rejection_reason(conflict, requested)
        if reason is not None:
            rejected.append(RejectedConflictResolution(requested, reason))
            continue
        applied[requested.conflict_kind] = AppliedConflictResolution(
            conflict=conflict,
            choice=ConflictResolutionChoice(requested.choice),
            chosen_value=present_or_none(requested.value),
            bag_checked=bool(requested.bag_checked),
        )
    return ConflictResolutionOutcome(
        applied=tuple(applied[each.kind.value] for each in conflicts if each.kind.value in applied),
        rejected=tuple(rejected),
        unresolved=tuple(each for each in conflicts if each.kind.value not in applied),
    )


def applied_resolution_for(
    applied: tuple[AppliedConflictResolution, ...], kind: ConflictKind
) -> AppliedConflictResolution | None:
    return next((each for each in applied if each.conflict.kind is kind), None)


def recorded_conflict_resolution_json(
    resolution: AppliedConflictResolution, username: str, resolved_at_iso8601: str
) -> dict:
    """One override as stored with the written record: both sides of the disagreement, the choice and who made it."""
    return {
        'field': resolution.field.value,
        'conflict_kind': resolution.conflict.kind.value,
        'label_value': resolution.conflict.label_value,
        'digikey_values': list(resolution.conflict.digikey_values),
        'choice': resolution.choice.value,
        'chosen_value': resolution.chosen_value,
        'bag_checked': resolution.bag_checked,
        'resolved_by_username': username,
        'resolved_at': resolved_at_iso8601,
    }


def conflict_resolutions_note_text(resolutions: tuple[AppliedConflictResolution, ...]) -> str | None:
    """The overrides for a tracking note, e.g. 'label and DigiKey disagreed, chosen: DigiKey part number the
    label's "296-15799-1-ND" (DigiKey: 296-15799-2-ND)'; LCSC's read 'label and LCSC disagreed'. None when there
    were none."""
    if not resolutions:
        return None
    supplier_name = resolutions[0].conflict.supplier.value
    return f'label and {supplier_name} disagreed, chosen: ' + '; '.join(
        f'{each.description()} ({each.conflict.supplier.value}: {", ".join(each.conflict.digikey_values) or "none"}'
        + (', bag checked' if each.bag_checked else '')
        + ')'
        for each in resolutions
    )
