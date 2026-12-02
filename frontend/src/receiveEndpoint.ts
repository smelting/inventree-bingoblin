/**
 * The milestone 3 contract (docs/api/receive.md): identify/ answers a final outcome with a receive_plan that says
 * what a receive would create and what it would reuse; receive/ takes the same scan and answers plus the location,
 * category, quantity and duplicate confirmation, re-runs the whole identification on the server and writes all or
 * nothing. Every receive answer is a 200 carrying the identify response as of that request (null when the request failed
 * before matching ran, or when it was a retry answered with what an earlier attempt of the same submission wrote). A
 * receive carries the card's receive_id, kept across retries of one submission, so a retry after a lost answer is
 * answered with the earlier result instead of writing twice. The pickers list every category and stock location;
 * remembered category picks are listed and deleted like remembered manufacturers. A new part's plan lists which
 * InvenTree parameters its DigiKey parameters fill; the template picker lists the templates a part parameter may use,
 * and remembered parameter mappings are listed and deleted the same way.
 */
import type { StoredSupplierPrices } from './pricing.ts';
import type {
  IdentifyRequestBody,
  IdentifyResponse,
  InvenTreeCompany,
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
import { supplierQueryOf } from './supplierWording.ts';

export const RECEIVE_ENDPOINT = '/plugin/bingoblin/receive/';
export const PART_CATEGORIES_ENDPOINT = '/plugin/bingoblin/part-categories/';
export const STOCK_LOCATIONS_ENDPOINT = '/plugin/bingoblin/stock-locations/';
export const REMEMBERED_CATEGORIES_ENDPOINT = '/plugin/bingoblin/remembered-categories/';
export const PARAMETER_TEMPLATES_ENDPOINT = '/plugin/bingoblin/parameter-templates/';
export const REMEMBERED_PARAMETER_MAPPINGS_ENDPOINT = '/plugin/bingoblin/remembered-parameter-mappings/';

export function rememberedParameterMappingEndpoint(digikeyParameterId: number, supplierName?: string): string {
  return `${REMEMBERED_PARAMETER_MAPPINGS_ENDPOINT}${digikeyParameterId}/${supplierQueryOf(supplierName)}`;
}

export function rememberedCategoryEndpoint(digikeyCategoryId: number, supplierName?: string): string {
  return `${REMEMBERED_CATEGORIES_ENDPOINT}${digikeyCategoryId}/${supplierQueryOf(supplierName)}`;
}

export type DigiKeyCategory = { digikey_category_id: number; name: string };

export type PartCategory = { category_id: number; pathstring: string; structural: boolean };

export type PartCategoryListing = PartCategory & { parent_id: number | null };

export type StockLocation = { location_id: number; pathstring: string; structural: boolean };

export type StockLocationListing = StockLocation & { parent_id: number | null };

export type StockItem = {
  stock_item_id: number;
  quantity: number;
  location: { location_id: number; pathstring: string } | null;
  batch: string | null;
  part_id: number;
  web_url: string | null;
};

export type PreviousReceipt = {
  stock_item: StockItem | null;
  received_at: string | null;
  received_by_username: string | null;
};

/** The remembered-categories listing entry (section 4); chosen_at is '' when it was not recorded. */
export type RememberedCategoryChoice = RememberedCategoryListing;

export type CategoryResolution = 'remembered' | 'unresolved' | 'not_needed';

export type ReceivePlanCategory = {
  needed: boolean;
  resolution: CategoryResolution;
  category: PartCategory | null;
  remembered_choice: RememberedCategoryChoice | null;
  digikey_category: DigiKeyCategory | null;
  starter_suggestion?: StarterCategorySuggestion | null;
};

/**
 * The one existing starter-categories leaf that lists the DigiKey category, offered when nothing is remembered for it.
 * Only a preselection: the part is filed there when the user confirms it as their pick.
 */
export type StarterCategorySuggestion = { category: PartCategory; starter_leaf_path: string };

export type ReceivePlanVariantOption = { digikey_product_number: string; package_type_name: string | null };

export type ReceivePlanKind = 'new_part' | 'add_stock';

/** choices are the only values the template takes ([] = any); model_type null means the template is for every model. */
export type ParameterTemplate = {
  parameter_template_id: number;
  name: string;
  units: string;
  description: string;
  checkbox: boolean;
  choices: string[];
  model_type: string | null;
};

export type ParameterTemplatesResponse = { parameter_templates: ParameterTemplate[] };

export type RememberedParameterMapping = {
  /** Set in the listing (every supplier's mappings); the supplier whose parameter id this is. */
  supplier?: string;
  digikey_parameter_id: number;
  digikey_parameter_name: string;
  skip: boolean;
  template: ParameterTemplate | null;
  template_is_usable: boolean;
  chosen_by_username: string | null;
  chosen_at: string;
};

export type RememberedParameterMappingsResponse = { remembered_parameter_mappings: RememberedParameterMapping[] };

export type ParameterResolution =
  | 'name_match'
  | 'chosen'
  | 'chosen_skip'
  | 'merged_name'
  | 'starter_alias'
  | 'same_quantity'
  | 'remembered'
  | 'remembered_skip'
  | 'unmatched';

/**
 * One DigiKey parameter of a new part: value is the text that will be stored when will_fill (for a template with units,
 * the number with at most an SI prefix, e.g. "1500p"; InvenTree shows it followed by the template's units), else
 * skip_reason says why not.
 */
export type ReceivePlanParameter = {
  digikey_parameter_id: number | null;
  digikey_name: string;
  digikey_value: string;
  resolution: ParameterResolution;
  template: ParameterTemplate | null;
  remembered_choice: RememberedParameterMapping | null;
  value: string | null;
  will_fill: boolean;
  skip_reason: string | null;
  /** Whether the template is one of the part category's; null while no category is known (provisional). */
  in_category?: boolean | null;
};

export type ParameterFilled = {
  digikey_parameter_id: number | null;
  digikey_name: string;
  template: { parameter_template_id: number; name: string };
  value: string;
};

/** A category parameter copied with an empty default that DigiKey had no value for, deleted again. */
export type ParameterLeftOutEmpty = { parameter_template_id: number; name: string };

export type ParameterSkipped = {
  digikey_parameter_id: number | null;
  digikey_name: string;
  digikey_value: string;
  template: { parameter_template_id: number; name: string } | null;
  reason: string;
};

export type ExistingStockLocation = {
  /** null for stock that has no location. */
  location_id: number | null;
  pathstring: string | null;
  web_url: string | null;
  quantity: number;
  stock_item_count: number;
};

/** The part's in-stock stock by location, biggest quantity first; more_location_count are left off the list. */
export type ExistingStock = { locations: ExistingStockLocation[]; more_location_count: number };

export type ReceivePlan = {
  kind: ReceivePlanKind;
  part: InvenTreePart | null;
  proposed_part: { name: string; description: string } | null;
  manufacturer: { company: InvenTreeCompany | null; will_create: boolean; name: string };
  manufacturer_part: {
    existing: InvenTreeManufacturerPart | null;
    will_create: boolean;
    manufacturer_part_number: string;
  };
  supplier_part: {
    existing: InvenTreeSupplierPart | null;
    will_create: boolean;
    sku: string | null;
    packaging: string | null;
  };
  digikey_supplier: { company: InvenTreeCompany | null; will_create: boolean; name: string };
  variant_choice_needed: boolean;
  variant_options: ReceivePlanVariantOption[];
  category: ReceivePlanCategory;
  quantity_from_label: number | null;
  batch: string | null;
  receipt_key: string | null;
  previous_receipts: PreviousReceipt[];
  blocked_reason: string | null;
  /** True only for new_part when the supplier has a photo on an allowed host and DOWNLOAD_PART_PHOTOS is on. */
  photo_will_be_added: boolean;
  /** new_part only (else []): every DigiKey parameter, in DigiKey's order, and what it will fill. */
  parameters: ReceivePlanParameter[];
  /** True while no part category is picked or remembered: the matches may change once one is. */
  parameters_provisional?: boolean;
  /**
   * new_part with a category picked (part_category_id) or remembered, while the user may change parts: every template
   * of that category and its source (categoryParameterForm.ts); null otherwise.
   */
  category_parameters?: CategoryParameterPlan | null;
  /** add_stock only, and null without the stock.view permission. */
  existing_stock?: ExistingStock | null;
  /** Null unless the card came from a manufacturer part number search. */
  mpn_search?: ReceivePlanMpnSearch | null;
};

export type ReceivePlanMpnSupplierPartOption = {
  key: string;
  supplier: string;
  sku: string;
  packaging: string | null;
  ticked: boolean;
  status: 'will_create' | 'exists' | 'blocked';
  will_be_created: boolean;
  supplier_company: InvenTreeCompany | null;
  existing: InvenTreeSupplierPart | null;
  message: string;
};

export type ReceivePlanMpnSearch = {
  data_source: { supplier: string; skus: string[] } | null;
  identified_by_hand: boolean;
  supplier_part_options: ReceivePlanMpnSupplierPartOption[];
};

export type ReceiveRequestBody = IdentifyRequestBody & {
  stock_location_id: number;
  quantity: number;
  receive_duplicate_anyway: boolean;
  expected_receive_plan_kind: ReceivePlanKind;
  receive_id?: string;
  category_parameter_values?: CategoryParameterValue[];
  leave_missing_parameters_empty?: boolean;
};

export type ReceiveOutcome =
  | 'received'
  | 'not_receivable'
  | 'variant_choice_needed'
  | 'category_needed'
  | 'category_parameters_missing'
  | 'category_parameter_values_invalid'
  | 'location_invalid'
  | 'quantity_invalid'
  | 'duplicate_receipt'
  | 'permission_denied'
  | 'receive_failed';

export type CreatedRecords = {
  manufacturer: InvenTreeCompany | null;
  part: InvenTreePart | null;
  manufacturer_part: InvenTreeManufacturerPart | null;
  supplier_part: InvenTreeSupplierPart | null;
  digikey_supplier: InvenTreeCompany | null;
  /** Manufacturer part number search: every supplier part and supplier company the ticked options created. */
  supplier_parts?: InvenTreeSupplierPart[];
  supplier_companies?: InvenTreeCompany[];
};

export type ReceiveResponse = {
  outcome: ReceiveOutcome;
  message: string;
  identify: IdentifyResponse | null;
  created?: CreatedRecords;
  stock_item?: StockItem;
  notices?: string[];
  /** received: the created part got the supplier's photo as its image; when not, notices say why. */
  part_photo_attached?: boolean;
  parameters_filled?: ParameterFilled[];
  parameters_skipped?: ParameterSkipped[];
  parameters_left_out_empty?: ParameterLeftOutEmpty[];
  previous_receipts?: PreviousReceipt[];
  missing_permissions?: string[];
  /** received: the label-versus-DigiKey overrides recorded with the stock item. */
  identity_conflict_resolutions?: RecordedConflictResolution[];
  /** received: how each template of the new part's category was filled or left empty ([] for add_stock). */
  category_parameters?: RecordedCategoryParameter[];
  /** category_parameters_missing / category_parameter_values_invalid: one row per template that stops the receive. */
  category_parameter_errors?: CategoryParameterError[];
  /** received: what happened to the price breaks of each supplier part the receive found or created. */
  supplier_prices?: StoredSupplierPrices[];
};

export type PartCategoriesResponse = { categories: PartCategoryListing[] };

export type StockLocationsResponse = { locations: StockLocationListing[] };

export type RememberedCategoryListing = {
  /** Set in the listing (every supplier's categories); the supplier whose category id this is. */
  supplier?: string;
  digikey_category_id: number;
  digikey_category_name: string;
  category: PartCategory | null;
  category_is_usable: boolean;
  chosen_by_username: string | null;
  chosen_at: string | null;
};

export type RememberedCategoriesResponse = { remembered_categories: RememberedCategoryListing[] };
