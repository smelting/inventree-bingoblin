/**
 * The check mode contract (docs/api/check.md): identify/ sent with check_mode answers a check_plan next to the usual
 * identification; stock-check/ and part-check/ take the same scan and answers plus the user's decisions, identify the
 * bag again on the server, and write only what the user ticked (or the count typed). Every answer is a 200 with an
 * outcome; a check carries the card's check_id, kept across retries of one submission, so a retry after a lost answer
 * is answered with what the first attempt wrote.
 */
import type { StoredSupplierPrices } from './pricing.ts';
import type {
  IdentifyRequestBody,
  IdentifyResponse,
  InvenTreeManufacturerPart,
  InvenTreePart,
  InvenTreeSupplierPart,
  RecordedConflictResolution,
} from './identifyEndpoint.ts';
import type {
  CategoryParameterError,
  CategoryParameterPlan,
  CategoryParameterValue,
  RecordedCategoryParameter,
} from './categoryParameterForm.ts';
import type { ReceivePlanParameter, StockItem } from './receiveEndpoint.ts';

export const STOCK_CHECK_ENDPOINT = '/plugin/bingoblin/stock-check/';
export const PART_CHECK_ENDPOINT = '/plugin/bingoblin/part-check/';

export type CheckMode = 'stock_check' | 'part_check';

export type ScanMode = 'receive' | CheckMode;

export type StockCheckCandidate = {
  stock_item: StockItem;
  received_from_this_bag: boolean;
  received_at: string | null;
  delete_on_deplete: boolean;
};

export type StockCheckPlan = {
  candidates: StockCheckCandidate[];
  suggested_stock_item_id: number | null;
  candidates_truncated: boolean;
  label_quantity: number | null;
  blocked_reason: string | null;
};

export type ParameterCheckStatus = 'fill' | 'same' | 'reformat' | 'different' | 'no_value' | 'no_template';

/** current_value is the part's stored text of that template ('' or null when it has none); same_quantity_held_in names
 * another template of the same quantity the part already has a value in (a fill row is then not ticked by default). */
export type ParameterCheck = ReceivePlanParameter & {
  status: ParameterCheckStatus;
  current_value: string | null;
  ticked_by_default: boolean;
  same_quantity_held_in?: string | null;
};

export type PhotoCheckStatus = 'add' | 'replace' | 'unavailable';

export type PartPhotoCheck = {
  status: PhotoCheckStatus;
  current_image_url: string | null;
  digikey_photo_url: string | null;
  ticked_by_default: boolean;
  reason: string | null;
};

/** category_parameters: every template of the part's category it has no value for (null without a category). */
export type PartCheckPlan = {
  parameters: ParameterCheck[];
  photo: PartPhotoCheck;
  category_parameters?: CategoryParameterPlan | null;
};

export type CheckPlan = {
  mode: CheckMode;
  part: InvenTreePart | null;
  identified_by: 'digikey_supplier_part' | 'manufacturer_part_number' | null;
  manufacturer_part: InvenTreeManufacturerPart | null;
  supplier_part: InvenTreeSupplierPart | null;
  blocked_reason: string | null;
  offer_receive: boolean;
  missing_permissions: string[];
  stock_check: StockCheckPlan | null;
  part_check: PartCheckPlan | null;
};

type CheckRequestCommon = IdentifyRequestBody & { check_id?: string; expected_part_id: number };

export type StockCheckRequestBody = CheckRequestCommon & { stock_item_id: number; counted_quantity: number };

export type ParameterSelection = { parameter_template_id: number; expected_current_value: string | null };

export type PartCheckRequestBody = CheckRequestCommon & {
  parameter_selections: ParameterSelection[];
  photo_action: 'add' | 'replace' | null;
  category_parameter_values?: CategoryParameterValue[];
  leave_missing_parameters_empty?: boolean;
};

export type CheckRequestBody = StockCheckRequestBody | PartCheckRequestBody;

export type CheckOutcome =
  | 'counted'
  | 'checked'
  | 'not_checkable'
  | 'stock_item_invalid'
  | 'quantity_invalid'
  | 'permission_denied'
  | 'category_parameters_missing'
  | 'category_parameter_values_invalid'
  | 'check_failed';

export type StockCount = {
  stock_item: StockItem;
  quantity_before: number | null;
  quantity_after: number | null;
  checked_at: string | null;
  checked_by_username: string | null;
  /** The label-versus-DigiKey overrides the count was made with. */
  identity_conflict_resolutions?: RecordedConflictResolution[];
};

export type ParameterChanged = {
  digikey_parameter_id: number | null;
  digikey_name: string;
  template: { parameter_template_id: number; name: string };
  value: string;
  value_before: string | null;
  status: ParameterCheckStatus;
};

export type ParameterNotChanged = {
  digikey_parameter_id: number | null;
  digikey_name: string;
  template: { parameter_template_id: number; name: string } | null;
  current_value: string | null;
  value: string | null;
  reason: string;
};

export type CheckResponse = {
  outcome: CheckOutcome;
  message: string;
  identify: IdentifyResponse | null;
  notices?: string[];
  missing_permissions?: string[];
  count?: StockCount;
  part?: InvenTreePart;
  parameters_changed?: ParameterChanged[];
  parameters_not_changed?: ParameterNotChanged[];
  photo_action?: 'add' | 'replace' | null;
  photo_attached?: boolean;
  /** part_checked: the label-versus-DigiKey overrides the check was made with. */
  identity_conflict_resolutions?: RecordedConflictResolution[];
  /** checked: the source of each category template; refused: the rows that stop Apply. */
  category_parameters?: RecordedCategoryParameter[] | null;
  category_parameter_errors?: CategoryParameterError[];
  /** checked or counted: what happened to the price breaks of the bag's existing supplier part. */
  supplier_prices?: StoredSupplierPrices[];
};

export function checkEndpointOfMode(mode: CheckMode): string {
  return mode === 'stock_check' ? STOCK_CHECK_ENDPOINT : PART_CHECK_ENDPOINT;
}
