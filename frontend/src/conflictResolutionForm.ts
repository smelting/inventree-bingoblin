/**
 * The blocked card's per-row resolution of label-versus-DigiKey conflicts, as pure functions so the rules are unit
 * tested. Each conflict row needs one pick: the label's value, one of DigiKey's values, or (only where the server
 * allows it, the MPN) a typed value that passes the same character rule as a typed MPN. A serious row (the MPN) also
 * needs the "I checked the bag" confirmation. Nothing is preselected; the answer is sent only once every row is
 * complete, and the server checks every rule again against its own fresh lookup.
 */
import type { ConflictResolutionChoice, IdentityConflict, IdentityConflictResolution } from './identifyEndpoint.ts';

export type ConflictRowPick = {
  choice: ConflictResolutionChoice;
  /** The label's or a DigiKey value for those choices; the text as typed for 'typed'. */
  value: string;
  bagChecked: boolean;
};

export type ConflictRowPicks = Readonly<Record<string, ConflictRowPick | undefined>>;

const MANUFACTURER_PART_NUMBER_CHARACTERS = /^[A-Za-z0-9\-./#+,()_ ]+$/;

function parenthesesBalance(text: string): boolean {
  let depth = 0;
  for (const character of text) {
    if (character === '(') depth++;
    if (character === ')' && --depth < 0) return false;
  }
  return depth === 0;
}

/** Why the typed MPN would be refused by the server (the same rule), or null when it is fine. */
export function typedManufacturerPartNumberProblem(typedText: string): string | null {
  const trimmed = typedText.trim();
  if (trimmed === '') return 'Type the manufacturer part number printed on the bag.';
  if (!MANUFACTURER_PART_NUMBER_CHARACTERS.test(trimmed) || !parenthesesBalance(trimmed)) {
    return `"${trimmed}" contains characters a manufacturer part number cannot have; type it again.`;
  }
  return null;
}

/** The value a complete pick resolves the row to, or null while the pick is missing, invalid or unconfirmed. */
export function chosenValueOfRow(conflict: IdentityConflict, pick: ConflictRowPick | undefined): string | null {
  if (!pick) return null;
  let value: string | null = null;
  if (pick.choice === 'label') value = pick.value === conflict.label_value ? pick.value : null;
  if (pick.choice === 'digikey') value = conflict.digikey_values.includes(pick.value) ? pick.value : null;
  if (pick.choice === 'typed') {
    value = conflict.allows_typed_value && typedManufacturerPartNumberProblem(pick.value) === null ? pick.value.trim() : null;
  }
  if (value === null) return null;
  if (conflict.needs_bag_check_confirmation && !pick.bagChecked) return null;
  return value;
}

/** The answer to send: one resolution per conflict, or null until every row is complete. */
export function conflictResolutionsToSend(
  conflicts: readonly IdentityConflict[],
  picks: ConflictRowPicks,
): IdentityConflictResolution[] | null {
  const resolutions: IdentityConflictResolution[] = [];
  for (const conflict of conflicts) {
    const pick = picks[conflict.kind];
    const value = chosenValueOfRow(conflict, pick);
    if (value === null || !pick) return null;
    resolutions.push({ conflict_kind: conflict.kind, choice: pick.choice, value, bag_checked: pick.bagChecked });
  }
  return resolutions.length > 0 ? resolutions : null;
}

/**
 * The pick with its choice and value changed. The bag check confirmation names the chosen MPN, so it is cleared
 * whenever the chosen value changes and must be ticked again.
 */
export function pickWithChoice(
  previous: ConflictRowPick | undefined,
  choice: ConflictResolutionChoice,
  value: string,
): ConflictRowPick {
  const sameValue = previous !== undefined && previous.choice === choice && previous.value === value;
  return { choice, value, bagChecked: sameValue ? previous.bagChecked : false };
}

/** The value the bag check sentence names: what the row would resolve to, ignoring the confirmation itself. */
export function valueToConfirmOnTheBag(conflict: IdentityConflict, pick: ConflictRowPick | undefined): string | null {
  if (!pick) return null;
  return chosenValueOfRow({ ...conflict, needs_bag_check_confirmation: false }, pick);
}
