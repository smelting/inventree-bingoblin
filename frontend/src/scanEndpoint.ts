export const SCAN_ENDPOINT = '/plugin/scan-import/scan/';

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

export function errorMessageFromFailedRequest(error: any): string {
  const responseData = error?.response?.data;
  if (responseData?.error) return responseData.error;
  if (responseData && typeof responseData === 'object') return JSON.stringify(responseData);
  return error?.message ?? 'The scan request failed.';
}

export type ScanRequestBody = { barcode: string } | { supplier: string; supplier_sku: string };
