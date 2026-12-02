/**
 * The pure side of the part page panel "Fill from supplier" (docs/api/part-fill.md): the endpoints, the answers, the
 * body Preview and Apply send, and the lines that say which product was matched and why.
 *
 * The browser names only which of the part's sources to use (source_key; the server's default when the user picked
 * none) and its ticks; the server turns the source into the scan fields and runs Part check's identification, so the
 * panel never sends a part number or a part id of its own. Apply sends the same decisions a scan card's part check
 * sends (partCheckFields), from the preview the user saw: a source, template pick or data source changed since then
 * needs a new preview first.
 */
import type { CheckPlan, CheckResponse } from './checkEndpoint.ts';
import { type CheckForm, partCheckFields } from './checkQueue.ts';
import type {
  IdentifyResponse,
  InvenTreeManufacturerPart,
  InvenTreePart,
  InvenTreeSupplierPart,
  ParameterTemplateChoice,
} from './identifyEndpoint.ts';

export function partFillSourcesEndpoint(partId: number): string {
  return `/plugin/bingoblin/part-fill/${partId}/`;
}

export function partFillPreviewEndpoint(partId: number): string {
  return `${partFillSourcesEndpoint(partId)}preview/`;
}

export function partFillApplyEndpoint(partId: number): string {
  return `${partFillSourcesEndpoint(partId)}apply/`;
}

export type PartFillSourceKind = 'supplier_part' | 'manufacturer_part_number';

export type PartFillSource = {
  key: string;
  kind: PartFillSourceKind;
  title: string;
  supplier: string | null;
  sku: string | null;
  supplier_part: InvenTreeSupplierPart | null;
  manufacturer_part: InvenTreeManufacturerPart | null;
  asks_digikey: boolean;
};

/** default_source_key is null when the user must pick (default_reason says why) or nothing can fill the part. */
export type PartFillSourcesResponse = {
  part: InvenTreePart;
  sources: PartFillSource[];
  default_source_key: string | null;
  default_reason: string;
  notices: string[];
  missing_permissions: string[];
};

export type PartFillPreviewOutcome =
  | 'previewed'
  | 'source_needed'
  | 'source_invalid'
  | 'quota_reserve'
  | 'no_supplier_data'
  | 'not_identified'
  | 'other_part'
  | 'not_checkable';

export type PartFillPreviewResponse = {
  outcome: PartFillPreviewOutcome;
  message: string;
  identify: IdentifyResponse | null;
  source: PartFillSource | null;
};

export type PartFillApplyResponse = CheckResponse | { outcome: PartFillPreviewOutcome; message: string; identify: null };

/** What the preview was asked with; Apply is offered only while the panel still shows the same. */
export type PartFillPreviewRequest = {
  source_key: string | null;
  parameter_template_choices: ParameterTemplateChoice[];
  mpn_data_source_key: string | null;
};

export const PART_FILL_REFUSAL_TITLES: Record<Exclude<PartFillPreviewOutcome, 'previewed'>, string> = {
  source_needed: 'Pick what to fill from',
  source_invalid: 'That source is gone',
  quota_reserve: 'DigiKey is saved for scanning today',
  no_supplier_data: 'No supplier lists this part',
  not_identified: 'Not identified for certain',
  other_part: 'That is another part',
  not_checkable: 'This part cannot be filled',
};

export function sourceKeyShown(sources: PartFillSourcesResponse, pickedKey: string | null): string | null {
  if (pickedKey && sources.sources.some((each) => each.key === pickedKey)) return pickedKey;
  return sources.default_source_key;
}

export function sourceOptionLabel(source: PartFillSource, defaultKey: string | null): string {
  return source.key === defaultKey ? `${source.title} (default)` : source.title;
}

export function previewRequestBody(request: PartFillPreviewRequest): Record<string, unknown> {
  const body: Record<string, unknown> = { parameter_template_choices: request.parameter_template_choices };
  if (request.source_key) body.source_key = request.source_key;
  if (request.mpn_data_source_key) body.mpn_data_source_key = request.mpn_data_source_key;
  return body;
}

export function previewRequestsMatch(shown: PartFillPreviewRequest | null, current: PartFillPreviewRequest): boolean {
  if (!shown) return false;
  return (
    shown.source_key === current.source_key &&
    shown.mpn_data_source_key === current.mpn_data_source_key &&
    JSON.stringify(shown.parameter_template_choices) === JSON.stringify(current.parameter_template_choices)
  );
}

export function checkPlanOfPreview(preview: PartFillPreviewResponse | null): CheckPlan | null {
  if (!preview || preview.outcome !== 'previewed') return null;
  const plan = preview.identify?.check_plan ?? null;
  return plan && plan.mode === 'part_check' ? plan : null;
}

/** body is what Apply sends (without check_id); when null, reason says why Apply is disabled. */
export type PartFillApplyDecision = { body: Record<string, unknown> | null; reason: string | null };

export function partFillApplyDecision(
  preview: PartFillPreviewResponse | null,
  previewedWith: PartFillPreviewRequest | null,
  current: PartFillPreviewRequest,
  form: CheckForm,
  missingPermissions: readonly string[],
): PartFillApplyDecision {
  const plan = checkPlanOfPreview(preview);
  if (!plan) return { body: null, reason: null };
  if (missingPermissions.length) {
    return { body: null, reason: `You need the InvenTree permission ${missingPermissions.join(', ')} to apply.` };
  }
  if (!previewRequestsMatch(previewedWith, current)) {
    return { body: null, reason: 'The choices changed since this preview. Press Preview again before applying.' };
  }
  if (plan.blocked_reason) return { body: null, reason: plan.blocked_reason };
  if (!plan.part_check) return { body: null, reason: null };
  const decided = partCheckFields(plan.part_check, form);
  if (!decided.fields) return { body: null, reason: decided.reason };
  const body: Record<string, unknown> = {
    ...decided.fields,
    parameter_template_choices: current.parameter_template_choices,
  };
  if (current.source_key) body.source_key = current.source_key;
  if (current.mpn_data_source_key) body.mpn_data_source_key = current.mpn_data_source_key;
  return { body, reason: null };
}

export type MatchedProductLines = {
  product: string | null;
  supplierNumber: string | null;
  productUrl: string | null;
  why: string[];
};

const IDENTIFIED_BY_REASON: Record<string, string> = {
  digikey_supplier_part: 'The supplier part number names this part in InvenTree.',
  manufacturer_part_number: "The manufacturer part number and manufacturer are this part's manufacturer part.",
};

/** Which product the preview matched (manufacturer, MPN, the supplier's number) and why it is this part. */
export function matchedProductLines(preview: PartFillPreviewResponse): MatchedProductLines {
  const identify = preview.identify;
  const product = identify?.digikey?.product ?? null;
  const plan = checkPlanOfPreview(preview);
  const why = [preview.message];
  const mpnSearch = identify?.mpn_search ?? null;
  if (mpnSearch?.data_source_supplier) {
    why.push(`The data comes from ${mpnSearch.data_source_supplier}'s listing of that part number and manufacturer.`);
  }
  if (plan?.identified_by) why.push(IDENTIFIED_BY_REASON[plan.identified_by]);
  return {
    product: product ? `${product.manufacturer_name} ${product.manufacturer_part_number}` : null,
    supplierNumber: identify?.digikey?.matched_digikey_product_number ?? preview.source?.sku ?? null,
    productUrl: product?.product_url ?? null,
    why: why.filter((line) => line.trim() !== ''),
  };
}

export function mpnDataSourceOptions(preview: PartFillPreviewResponse | null): { value: string; label: string }[] {
  const mpnSearch = preview?.identify?.mpn_search;
  if (!mpnSearch) return [];
  const group = mpnSearch.manufacturers.find((each) => each.key === mpnSearch.chosen_manufacturer_key);
  return (group?.products ?? []).map((product) => ({
    value: product.data_source_key,
    label: `${product.supplier}: ${product.digikey_product_numbers.map((each) => each.digikey_product_number).join(', ') || product.manufacturer_part_number}`,
  }));
}
