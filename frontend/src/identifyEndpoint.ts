/**
 * The milestone 2 contract (docs/api/identify.md): POST /identify/ is stateless, so the page re-sends the scan input
 * with every answer given so far, and every outcome is a 200 with the same top-level keys. The remembered
 * manufacturer choices (decision 12) are listed and deleted through their own endpoints. Milestone 3 adds the DigiKey
 * variant answer, the product's category path and photo, and the receive plan of a final outcome (receiveEndpoint.ts);
 * check mode adds check_mode to the request and the check_plan to the answer (checkEndpoint.ts).
 */
import type { CheckMode, CheckPlan } from './checkEndpoint.ts';
import type { SupplierPrices } from './pricing.ts';
import type { DigiKeyCategory, ReceivePlan } from './receiveEndpoint.ts';
import type { ScanRequestBody, ScannedLabel } from './scanEndpoint.ts';
import { supplierQueryOf } from './supplierWording.ts';

export const IDENTIFY_ENDPOINT = '/plugin/bingoblin/identify/';
export const REMEMBERED_MANUFACTURERS_ENDPOINT = '/plugin/bingoblin/remembered-manufacturers/';

export function rememberedManufacturerEndpoint(digikeyManufacturerId: number, supplierName?: string): string {
  return `${REMEMBERED_MANUFACTURERS_ENDPOINT}${digikeyManufacturerId}/${supplierQueryOf(supplierName)}`;
}

export type IdentifyOutcome =
  | 'refused_garbled_scan'
  | 'nothing_to_look_up'
  | 'supplier_not_supported'
  | 'credentials_not_set'
  | 'digikey_authentication_failed'
  | 'digikey_rate_limited'
  | 'digikey_unreachable'
  | 'digikey_server_error'
  | 'digikey_request_rejected'
  | 'digikey_malformed_response'
  | 'digikey_not_found'
  | 'lcsc_lookups_off'
  | 'lcsc_rate_limited'
  | 'lcsc_unreachable'
  | 'lcsc_server_error'
  | 'lcsc_malformed_response'
  | 'lcsc_not_found'
  | 'mouser_lookups_off'
  | 'mouser_api_key_not_set'
  | 'mouser_authentication_failed'
  | 'mouser_rate_limited'
  | 'mouser_unreachable'
  | 'mouser_server_error'
  | 'mouser_request_rejected'
  | 'mouser_malformed_response'
  | 'mouser_not_found'
  | 'choose_digikey_candidate'
  | 'too_many_matches'
  | 'identity_conflict'
  | 'digikey_supplier_company_unclear'
  | 'inventree_conflict'
  | 'choose_manufacturer'
  | 'mpn_search_choose_manufacturer'
  | 'mpn_search_no_match'
  | 'ti_no_digikey_match'
  | 'choose_existing_part'
  | 'add_stock_to_existing_part'
  | 'new_part';

export type DigiKeyProductNumber = { digikey_product_number: string; package_type_name: string | null };

export type DigiKeyProduct = {
  manufacturer_name: string;
  digikey_manufacturer_id: number | null;
  manufacturer_part_number: string;
  product_description: string | null;
  detailed_description: string | null;
  datasheet_url: string | null;
  product_url: string | null;
  product_status: string | null;
  is_discontinued: boolean;
  is_end_of_life: boolean;
  date_last_buy_chance: string | null;
  digikey_product_numbers: DigiKeyProductNumber[];
  category_path?: DigiKeyCategory[];
  photo_url?: string | null;
};

export type DigiKeyCandidate = DigiKeyProduct & { candidate_key: string };

export type DigiKeySection = {
  verified: boolean;
  looked_up_by: 'digikey_part_number' | 'manufacturer_part_number' | null;
  looked_up_value: string | null;
  explanation: string;
  label_sku_unknown_to_digikey: string | null;
  searched_manufacturer_part_number: string | null;
  searched_manufacturer_part_number_source: 'label' | 'typed_by_user' | null;
  manual_mpn_entry_offered: boolean;
  product: DigiKeyProduct | null;
  matched_digikey_product_number: string | null;
  matched_package_type_name: string | null;
  candidates: DigiKeyCandidate[];
  exact_match_count: number | null;
  exact_match_manufacturer_names: string[];
  candidate_list_may_be_incomplete: boolean;
  /** True when the identity is usable only because the user resolved every label-versus-DigiKey conflict. */
  resolved_by_user?: boolean;
  /** The matched SKU's quantity price breaks in the supplier's currency, or null when it stated none. */
  supplier_prices?: SupplierPrices | null;
};

export type InvenTreeCompany = {
  company_id: number;
  name: string;
  description: string;
  website: string;
  is_manufacturer: boolean;
  is_supplier: boolean;
  active: boolean;
  web_url: string | null;
};

export type InvenTreePart = {
  part_id: number;
  name: string;
  full_name: string;
  ipn: string | null;
  description: string;
  active: boolean;
  web_url: string | null;
};

export type InvenTreeManufacturerPart = {
  manufacturer_part_id: number;
  manufacturer_part_number: string;
  manufacturer: InvenTreeCompany;
  part: InvenTreePart;
  web_url: string | null;
};

export type InvenTreeSupplierPart = {
  supplier_part_id: number;
  sku: string;
  supplier: InvenTreeCompany;
  part: InvenTreePart;
  manufacturer_part: InvenTreeManufacturerPart | null;
  active: boolean;
  web_url: string | null;
};

export type RememberedManufacturerChoice = {
  digikey_manufacturer_id: number;
  digikey_manufacturer_name: string;
  company_id: number;
  chosen_by_username: string | null;
  chosen_at: string | null;
};

export type ManufacturerOption = {
  company: InvenTreeCompany;
  similarity: number;
  is_similar: boolean;
  is_exact_name_match: boolean;
};

export type ManufacturerResolution =
  | 'exact_name_match'
  | 'matched_by_remembered_choice'
  | 'user_pick'
  | 'new_manufacturer'
  | 'unresolved';

export type ManufacturerSection = {
  resolution: ManufacturerResolution;
  company: InvenTreeCompany | null;
  remembered_choice: RememberedManufacturerChoice | null;
  options: ManufacturerOption[];
  new_manufacturer_allowed: boolean;
  label_manufacturer_name_to_confirm?: string | null;
};

export type InvenTreeSection = {
  matched_parts: InvenTreeManufacturerPart[];
  chosen_part: InvenTreeManufacturerPart | null;
  same_manufacturer_part_number_under_other_manufacturers: InvenTreeManufacturerPart[];
  digikey_supplier: InvenTreeCompany | null;
  digikey_supplier_parts: InvenTreeSupplierPart[];
  unclear_digikey_suppliers: InvenTreeCompany[];
};

export type ConflictResolutionChoice = 'label' | 'digikey' | 'typed';

/** The label's SKU and one DigiKey lists are the same part on another tape (same base, other -1/-2/-6 suffix). */
export type PackagingVariant = {
  explanation: string;
  label_packaging: string;
  digikey_part_number: string;
  digikey_packaging: string;
  usual_choice: 'label';
};

export type IdentityConflict = {
  kind: 'manufacturer_part_number_differs' | 'sku_not_among_product_variations' | string;
  label_value: string;
  digikey_values: string[];
  message: string;
  field?: 'digikey_part_number' | 'manufacturer_part_number' | string;
  /** The MPN: possibly a different component, so the choice needs the "I checked the bag" confirmation. */
  is_serious?: boolean;
  needs_bag_check_confirmation?: boolean;
  allows_typed_value?: boolean;
  packaging_variant?: PackagingVariant | null;
  /** The resolution the server applied, or null while the row is open. */
  resolution?: { choice: ConflictResolutionChoice; chosen_value: string; bag_checked: boolean } | null;
};

/** One row of the blocked card's answer: which conflict, which side, the value, and the bag check confirmation. */
export type IdentityConflictResolution = {
  conflict_kind: string;
  choice: ConflictResolutionChoice;
  value: string;
  bag_checked: boolean;
};

/** An override as recorded with a receipt, stock count or part check. */
export type RecordedConflictResolution = {
  field: string;
  conflict_kind: string;
  label_value: string;
  digikey_values: string[];
  choice: ConflictResolutionChoice;
  chosen_value: string;
  bag_checked: boolean;
  resolved_by_username: string;
  resolved_at: string;
};

export type InvenTreeConflict = {
  kind:
    | 'supplier_part_manufacturer_part_number_differs'
    | 'supplier_part_manufacturer_differs'
    | 'supplier_part_has_no_manufacturer_part'
    | string;
  supplier_part: InvenTreeSupplierPart;
  inventree_manufacturer_name: string | null;
  inventree_manufacturer_part_number: string | null;
  digikey_manufacturer_name: string;
  digikey_manufacturer_part_number: string;
  message: string;
};

export type IdentifyAnswerName =
  | 'typed_manufacturer_part_number'
  | 'narrow_by_manufacturer_name'
  | 'digikey_candidate_key'
  | 'identity_conflict_resolutions'
  | 'manufacturer_choice'
  | 'manufacturer_part_choice'
  | 'digikey_variant_product_number'
  | 'parameter_template_choices'
  | 'mpn_manufacturer_key'
  | 'mpn_data_source_key'
  | 'mpn_typed_manufacturer_name'
  | 'mpn_supplier_part_keys';

export type RejectedChoice = { choice: IdentifyAnswerName; sent_value: string; message: string };

export type MpnSourceStatus = 'matched' | 'no_match' | 'not_configured' | 'not_searchable' | 'failed';

export type MpnSearchProduct = DigiKeyProduct & { supplier: string; data_source_key: string };

/** One supplier's answer to a manufacturer part number search; products only those whose MPN equals the typed one. */
export type MpnSourceSearch = {
  supplier: string;
  status: MpnSourceStatus;
  message: string;
  returned_every_match: boolean;
  products: MpnSearchProduct[];
};

/** One manufacturer the typed MPN belongs to: key "company:<id>" for an InvenTree company, else "name:<name>". */
export type MpnManufacturerGroup = {
  key: string;
  name: string;
  company: InvenTreeCompany | null;
  inventree_parts: InvenTreeManufacturerPart[];
  products: MpnSearchProduct[];
};

export type MpnSupplierPartOption = {
  key: string;
  supplier: string;
  sku: string;
  packaging: string | null;
  ticked: boolean;
};

/** Null unless the scan was a typed manufacturer part number (docs/api/identify.md, "Manufacturer part number search"). */
export type MpnSearchSection = {
  typed_manufacturer_part_number: string;
  sources: MpnSourceSearch[];
  every_source_answered_without_doubt: boolean;
  manufacturers: MpnManufacturerGroup[];
  chosen_manufacturer_key: string | null;
  manufacturer_chosen_by_user: boolean;
  data_source_key: string | null;
  data_source_supplier: string | null;
  typed_manufacturer_name: string | null;
  identified_by_hand: boolean;
  supplier_part_options: MpnSupplierPartOption[];
};

export type DigiKeyError = {
  error_type: string;
  error_text: string;
  http_status: number | null;
  request_id: string | null;
  retry_after_seconds: number | null;
};

export type DigiKeyRateLimit = {
  daily_limit: number | null;
  daily_remaining: number | null;
  burst_limit_per_minute: number | null;
  burst_remaining: number | null;
  retry_after_seconds: number | null;
};

export type IdentifyResponse = {
  outcome: IdentifyOutcome;
  message: string;
  label: ScannedLabel;
  digikey: DigiKeySection | null;
  identity_conflicts: IdentityConflict[];
  lifecycle_notices: string[];
  manufacturer: ManufacturerSection | null;
  inventree: InvenTreeSection | null;
  inventree_conflicts: InvenTreeConflict[];
  notices: string[];
  rejected_choices: RejectedChoice[];
  digikey_error: DigiKeyError | null;
  rate_limit: DigiKeyRateLimit | null;
  mpn_search?: MpnSearchSection | null;
  receive_plan?: ReceivePlan | null;
  /** Set when the request had a check_mode and the identification names one part (or says why it cannot). */
  check_plan?: CheckPlan | null;
};

export type ManufacturerChoice = { company_id: number } | { new_manufacturer: true };

export type IdentifyAnswers = {
  typed_manufacturer_part_number?: string;
  narrow_by_manufacturer_name?: string;
  digikey_candidate_key?: string;
  /** One resolution per label-versus-DigiKey conflict, all sent together. */
  identity_conflict_resolutions?: IdentityConflictResolution[];
  manufacturer_choice?: ManufacturerChoice;
  manufacturer_part_choice?: number;
  digikey_variant_product_number?: string;
  /** One pick per unmatched DigiKey parameter of a new part: a template to fill, or null to skip it always. */
  parameter_template_choices?: ParameterTemplateChoice[];
  /**
   * Not an answer to a question but the category the card's new part goes to, sent so the plan lists that category's
   * parameter templates; kept whatever is answered later.
   */
  part_category_id?: number;
  /** Manufacturer part number search: the manufacturer group picked ("company:<id>" or "name:<name>"). */
  mpn_manufacturer_key?: string;
  /** Manufacturer part number search: the product whose data fills the card ("<supplier>|<candidate key>"). */
  mpn_data_source_key?: string;
  /** Manufacturer part number search with no supplier match: the manufacturer typed by hand. */
  mpn_typed_manufacturer_name?: string;
  /** Manufacturer part number search: the ticked "also add as a supplier part" options ("<supplier>|<sku>"). */
  mpn_supplier_part_keys?: string[];
};

export type ParameterTemplateChoice = { digikey_parameter_id: number; parameter_template_id: number | null };

export type IdentifyRequestBody = ScanRequestBody & IdentifyAnswers & { check_mode?: CheckMode };

export type RememberedManufacturerChoiceListing = RememberedManufacturerChoice & {
  /** The supplier whose manufacturer id this is; the listing has every supplier's choices. */
  supplier: string;
  company: InvenTreeCompany | null;
  company_is_usable_manufacturer: boolean;
};

export type RememberedManufacturerChoicesResponse = {
  remembered_manufacturer_choices: RememberedManufacturerChoiceListing[];
};
