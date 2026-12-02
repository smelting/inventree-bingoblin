import type {
  IdentifyAnswerName,
  IdentifyAnswers,
  IdentifyRequestBody,
  ParameterTemplateChoice,
  RejectedChoice,
} from './identifyEndpoint.ts';
import type { ScanMode } from './checkEndpoint.ts';
import type { ScanRequestBody } from './scanEndpoint.ts';

/**
 * The order the questions come in. A manufacturer part number search first asks for the manufacturer typed by hand
 * (no supplier knows the MPN) or picked among the search's groups, then which supplier product fills the card; its
 * "also add as a supplier part" ticks (mpn_supplier_part_keys) come last and survive every later answer but those three.
 * A typed MPN leads to the DigiKey search, its narrowing and the candidate pick, whose
 * product may disagree with the label (resolved per row), which lead to the manufacturer, which leads to the InvenTree part, whose receive plan may ask which DigiKey variant the bag
 * is, and whose new-part plan may ask which template each unmatched DigiKey parameter fills. Each answer was given to a
 * question its predecessors produced.
 */
export const IDENTIFY_ANSWER_NAMES_IN_QUESTION_ORDER: readonly IdentifyAnswerName[] = [
  'mpn_typed_manufacturer_name',
  'mpn_manufacturer_key',
  'mpn_data_source_key',
  'typed_manufacturer_part_number',
  'narrow_by_manufacturer_name',
  'digikey_candidate_key',
  'identity_conflict_resolutions',
  'manufacturer_choice',
  'manufacturer_part_choice',
  'digikey_variant_product_number',
  'parameter_template_choices',
  'mpn_supplier_part_keys',
];

const MPN_SEARCH_ANSWERS_THAT_CHANGE_THE_SUPPLIER_PART_OPTIONS: ReadonlySet<IdentifyAnswerName> = new Set([
  'mpn_typed_manufacturer_name',
  'mpn_manufacturer_key',
  'mpn_data_source_key',
]);

function questionPosition(answerName: IdentifyAnswerName): number {
  return IDENTIFY_ANSWER_NAMES_IN_QUESTION_ORDER.indexOf(answerName);
}

function withPartCategoryOf(source: IdentifyAnswers): IdentifyAnswers {
  return source.part_category_id === undefined ? {} : { part_category_id: source.part_category_id };
}

/**
 * Only the answers to questions that come before answerName; later answers belonged to what it led to. The card's
 * part category (part_category_id) answers no question, so it is always kept, and so are the ticked "also add as a
 * supplier part" options unless answerName picks another manufacturer or data source of the MPN search.
 */
export function answersGivenBefore(answers: IdentifyAnswers, answerName: IdentifyAnswerName): IdentifyAnswers {
  const position = questionPosition(answerName);
  const kept: IdentifyAnswers = withPartCategoryOf(answers);
  for (const earlierName of IDENTIFY_ANSWER_NAMES_IN_QUESTION_ORDER.slice(0, position)) {
    if (answers[earlierName] !== undefined) Object.assign(kept, { [earlierName]: answers[earlierName] });
  }
  if (
    answers.mpn_supplier_part_keys !== undefined &&
    answerName !== 'mpn_supplier_part_keys' &&
    !MPN_SEARCH_ANSWERS_THAT_CHANGE_THE_SUPPLIER_PART_OPTIONS.has(answerName)
  ) {
    kept.mpn_supplier_part_keys = answers.mpn_supplier_part_keys;
  }
  return kept;
}

/**
 * Adds one new answer to those given so far. The answer replaces an earlier answer to the same question and drops
 * every answer to a later question, since those were given for the outcome the replaced answer led to.
 */
export function answersWithNewAnswer(answers: IdentifyAnswers, newAnswer: IdentifyAnswers): IdentifyAnswers {
  const answeredNames = IDENTIFY_ANSWER_NAMES_IN_QUESTION_ORDER.filter((name) => newAnswer[name] !== undefined);
  if (answeredNames.length !== 1) {
    throw new Error(`exactly one answer is added at a time, got ${answeredNames.join(', ') || 'none'}`);
  }
  const [answeredName] = answeredNames;
  return { ...answersGivenBefore(answers, answeredName), [answeredName]: newAnswer[answeredName] };
}

/**
 * The server ignored these answers and asked again, so re-sending them would only repeat the same rejection. The
 * parameter template picks are rejected one at a time (sent_value is the DigiKey ParameterId), so only those picks go;
 * so are the ticked supplier part options (sent_value is the option's key).
 */
export function answersWithoutRejectedChoices(
  answers: IdentifyAnswers,
  rejectedChoices: readonly RejectedChoice[],
): IdentifyAnswers {
  const rejectedNames = new Set<IdentifyAnswerName>(
    rejectedChoices
      .map((rejected) => rejected.choice)
      .filter((name) => name !== 'parameter_template_choices' && name !== 'mpn_supplier_part_keys'),
  );
  const rejectedSupplierPartKeys = new Set(
    rejectedChoices
      .filter((rejected) => rejected.choice === 'mpn_supplier_part_keys')
      .map((rejected) => rejected.sent_value),
  );
  const rejectedParameterIds = new Set(
    rejectedChoices
      .filter((rejected) => rejected.choice === 'parameter_template_choices')
      .map((rejected) => rejected.sent_value),
  );
  const kept: IdentifyAnswers = withPartCategoryOf(answers);
  for (const name of IDENTIFY_ANSWER_NAMES_IN_QUESTION_ORDER) {
    if (answers[name] === undefined || rejectedNames.has(name)) continue;
    if (name === 'parameter_template_choices') {
      const keptPicks = (answers.parameter_template_choices ?? []).filter(
        (pick) => !rejectedParameterIds.has(String(pick.digikey_parameter_id)),
      );
      if (keptPicks.length > 0) kept.parameter_template_choices = keptPicks;
      continue;
    }
    if (name === 'mpn_supplier_part_keys') {
      kept.mpn_supplier_part_keys = (answers.mpn_supplier_part_keys ?? []).filter(
        (key) => !rejectedSupplierPartKeys.has(key),
      );
      continue;
    }
    Object.assign(kept, { [name]: answers[name] });
  }
  return kept;
}

/**
 * The picks with the one for digikeyParameterId set: a template id to fill, null to skip it always, undefined to drop
 * the pick (back to "not mapped"). Picks keep the order they were first made in.
 */
export function parameterTemplateChoicesWithPick(
  picks: readonly ParameterTemplateChoice[] | undefined,
  digikeyParameterId: number,
  parameterTemplateId: number | null | undefined,
): ParameterTemplateChoice[] {
  const existing = picks ?? [];
  if (parameterTemplateId === undefined) {
    return existing.filter((pick) => pick.digikey_parameter_id !== digikeyParameterId);
  }
  const newPick = { digikey_parameter_id: digikeyParameterId, parameter_template_id: parameterTemplateId };
  if (!existing.some((pick) => pick.digikey_parameter_id === digikeyParameterId)) return [...existing, newPick];
  return existing.map((pick) => (pick.digikey_parameter_id === digikeyParameterId ? newPick : pick));
}

/** The ticked "also add as a supplier part" keys with optionKey ticked or unticked, in the order first ticked. */
export function supplierPartKeysWithTick(
  tickedKeys: readonly string[] | undefined,
  optionKey: string,
  ticked: boolean,
): string[] {
  const others = (tickedKeys ?? []).filter((key) => key !== optionKey);
  return ticked ? [...others, optionKey] : others;
}

/** The answers with the card's part category set (null: none picked, the plan's remembered one counts). */
export function answersWithPartCategory(answers: IdentifyAnswers, partCategoryId: number | null): IdentifyAnswers {
  const { part_category_id: _previous, ...others } = answers;
  return partCategoryId === null ? others : { ...others, part_category_id: partCategoryId };
}

const ANSWERS_TYPED_BY_THE_USER: ReadonlySet<IdentifyAnswerName> = new Set([
  'typed_manufacturer_part_number',
  'narrow_by_manufacturer_name',
  'mpn_typed_manufacturer_name',
]);

/**
 * The same scan input as the decode request, with every answer given so far. Typed answers are trimmed and left out
 * when blank; the candidate key is opaque and sent back unchanged.
 */
export function identifyRequestBody(scanRequestBody: ScanRequestBody, answers: IdentifyAnswers): IdentifyRequestBody {
  const body: IdentifyRequestBody = { ...scanRequestBody, ...withPartCategoryOf(answers) };
  for (const name of IDENTIFY_ANSWER_NAMES_IN_QUESTION_ORDER) {
    const answer = answers[name];
    if (answer === undefined) continue;
    if (ANSWERS_TYPED_BY_THE_USER.has(name)) {
      const typedText = String(answer).trim();
      if (typedText !== '') Object.assign(body, { [name]: typedText });
      continue;
    }
    Object.assign(body, { [name]: answer });
  }
  return body;
}

/** identifyRequestBody, plus check_mode for a scan taken in a check mode (Receive sends none). */
export function identifyRequestBodyForMode(
  scanRequestBody: ScanRequestBody,
  answers: IdentifyAnswers,
  mode: ScanMode,
): IdentifyRequestBody {
  const body = identifyRequestBody(scanRequestBody, answers);
  return mode === 'receive' ? body : { ...body, check_mode: mode };
}
