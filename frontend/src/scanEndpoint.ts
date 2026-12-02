export const SCAN_ENDPOINT = '/plugin/bingoblin/scan/';

export type ScannedLabel = {
  raw_barcode: string;
  supplier: string;
  barcode_format: string;
  supplier_sku: string | null;
  manufacturer_part_number: string | null;
  manufacturer_name: string | null;
  quantity: number | null;
  lot_code: string | null;
  date_code: string | null;
  country_of_origin: string | null;
  customer_part_number: string | null;
  data_identifier_fields: { identifier: string; value: string }[];
  warnings: string[];
  scan_is_garbled: boolean;
};

/**
 * A scan the server refused as not a supplier label (a short one-dimensional code, such as a reel code): the card
 * offers manual entry instead, with suggestedSupplier preselected when the server named one.
 */
export type ManualEntryHint = { suggestedSupplier: string | null };

export function manualEntryHintFromFailedRequest(error: any): ManualEntryHint | null {
  const responseData = error?.response?.data;
  if (!responseData?.not_a_supplier_label) return null;
  const suggested = responseData.suggested_manual_supplier;
  return { suggestedSupplier: typeof suggested === 'string' && suggested ? suggested : null };
}

/** InvenTree's axios gives a request 5000 ms by default; requests whose work grows with the data ask for far longer. */
export const LONG_RUNNING_REQUEST_TIMEOUT_MILLISECONDS = 180_000;

export function errorMessageFromFailedRequest(error: any): string {
  const responseData = error?.response?.data;
  if (responseData?.error) return responseData.error;
  if (responseData && typeof responseData === 'object') return JSON.stringify(responseData);
  return error?.message ?? 'The scan request failed.';
}

/** A scanned barcode, a typed supplier part number, or a typed manufacturer part number searched at every supplier. */
export type ScanRequestBody =
  | { barcode: string }
  | { supplier: string; supplier_sku: string }
  | { manufacturer_part_number: string };
