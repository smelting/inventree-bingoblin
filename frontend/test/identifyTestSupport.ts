import type { IdentifyOutcome, IdentifyResponse, RejectedChoice } from '../src/identifyEndpoint.ts';
import type { CategoryParameterPlan, CategoryParameterRow } from '../src/categoryParameterForm.ts';
import type {
  ParameterTemplate,
  PartCategory,
  ReceiveOutcome,
  ReceivePlan,
  ReceiveResponse,
  StockItem,
  StockLocation,
} from '../src/receiveEndpoint.ts';
import type { ScannedLabel } from '../src/scanEndpoint.ts';

export function scannedLabel(overrides: Partial<ScannedLabel> = {}): ScannedLabel {
  return {
    raw_barcode: 'RMCF0805FT33R0CT-ND',
    supplier: 'DigiKey',
    barcode_format: 'supplier_sku_only',
    supplier_sku: 'RMCF0805FT33R0CT-ND',
    manufacturer_part_number: 'RMCF0805FT33R0',
    manufacturer_name: null,
    quantity: 100,
    lot_code: null,
    date_code: null,
    country_of_origin: null,
    customer_part_number: null,
    data_identifier_fields: [],
    warnings: [],
    scan_is_garbled: false,
    ...overrides,
  };
}

export function identifyResponse(
  outcome: IdentifyOutcome,
  overrides: Partial<IdentifyResponse> = {},
  rejectedChoices: RejectedChoice[] = [],
): IdentifyResponse {
  return {
    outcome,
    message: `message for ${outcome}`,
    label: scannedLabel(),
    digikey: null,
    identity_conflicts: [],
    lifecycle_notices: [],
    manufacturer: null,
    inventree: null,
    inventree_conflicts: [],
    notices: [],
    rejected_choices: rejectedChoices,
    digikey_error: null,
    rate_limit: null,
    ...overrides,
  };
}

export function receivePlan(overrides: Partial<ReceivePlan> = {}): ReceivePlan {
  return {
    kind: 'new_part',
    part: null,
    proposed_part: { name: 'RMCF0805FT33R0', description: 'RES 33 OHM 1% 1/8W 0805' },
    manufacturer: { company: null, will_create: false, name: 'Stackpole Electronics Inc' },
    manufacturer_part: { existing: null, will_create: true, manufacturer_part_number: 'RMCF0805FT33R0' },
    supplier_part: { existing: null, will_create: true, sku: 'RMCF0805FT33R0CT-ND', packaging: 'Cut Tape (CT)' },
    digikey_supplier: { company: null, will_create: true, name: 'DigiKey' },
    variant_choice_needed: false,
    variant_options: [],
    category: {
      needed: true,
      resolution: 'unresolved',
      category: null,
      remembered_choice: null,
      digikey_category: { digikey_category_id: 52, name: 'Chip Resistor - Surface Mount' },
    },
    quantity_from_label: 100,
    batch: 'E2243101460',
    receipt_key: 'receipt-key',
    previous_receipts: [],
    blocked_reason: null,
    photo_will_be_added: false,
    parameters: [],
    ...overrides,
  };
}

export const RESISTORS_CATEGORY: PartCategory = { category_id: 7, pathstring: 'Passives/Resistors', structural: false };
export const PASSIVES_CATEGORY: PartCategory = { category_id: 3, pathstring: 'Passives', structural: true };
export const SHELF_LOCATION: StockLocation = { location_id: 11, pathstring: 'Shelf A/Bin 3', structural: false };
export const ROOM_LOCATION: StockLocation = { location_id: 10, pathstring: 'Shelf A', structural: true };

export function stockItem(overrides: Partial<StockItem> = {}): StockItem {
  return {
    stock_item_id: 501,
    quantity: 100,
    location: { location_id: 11, pathstring: 'Shelf A/Bin 3' },
    batch: 'E2243101460',
    part_id: 77,
    web_url: '/web/stock/item/501/',
    ...overrides,
  };
}

export function identifyResponseWithPlan(planOverrides: Partial<ReceivePlan> = {}): IdentifyResponse {
  return identifyResponse('new_part', { receive_plan: receivePlan(planOverrides) });
}

export function receiveResponse(
  outcome: ReceiveOutcome,
  overrides: Partial<ReceiveResponse> = {},
): ReceiveResponse {
  return {
    outcome,
    message: `message for ${outcome}`,
    identify: identifyResponseWithPlan(),
    ...overrides,
  };
}

let nextTemplateId = 900;

export function parameterTemplate(overrides: Partial<ParameterTemplate> = {}): ParameterTemplate {
  return {
    parameter_template_id: nextTemplateId++,
    name: 'Template',
    units: '',
    description: '',
    checkbox: false,
    choices: [],
    model_type: 'part.part',
    ...overrides,
  };
}

export function categoryParameterRow(overrides: Partial<CategoryParameterRow> = {}): CategoryParameterRow {
  return {
    template: parameterTemplate(),
    source: 'missing',
    value: null,
    proposed_value: null,
    proposed_source: null,
    supplier_parameter_name: null,
    typed_value: null,
    error: null,
    ...overrides,
  };
}

/** Resistors' templates: Resistance from the supplier, Package / Case from DigiKey, Power (Watts) missing. */
export function categoryParameterPlan(overrides: Partial<CategoryParameterPlan> = {}): CategoryParameterPlan {
  return {
    category: RESISTORS_CATEGORY,
    rows: [
      categoryParameterRow({
        template: parameterTemplate({ parameter_template_id: 101, name: 'Resistance', units: 'ohm' }),
        source: 'supplier',
        value: '33',
        supplier_parameter_name: 'Resistance',
      }),
      categoryParameterRow({
        template: parameterTemplate({ parameter_template_id: 102, name: 'Package / Case' }),
        source: 'digikey_fallback',
        value: '0805',
        proposed_value: '0805',
        proposed_source: 'digikey_fallback',
        supplier_parameter_name: 'Package / Case',
      }),
      categoryParameterRow({
        template: parameterTemplate({ parameter_template_id: 103, name: 'Power', units: 'W' }),
      }),
    ],
    digikey_fallback: { status: 'filled', message: 'DigiKey filled 1 of 2 parameters LCSC left empty.' },
    missing_count: 1,
    error_count: 0,
    leave_missing_empty: false,
    ...overrides,
  };
}
