import type { IdentifyOutcome, IdentifyResponse, RejectedChoice } from '../src/identifyEndpoint.ts';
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
