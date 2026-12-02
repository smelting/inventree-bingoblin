/**
 * TI 2D labels: Texas Instruments' own label names no supplier part, so the server looks it up at DigiKey by the TI
 * part number (1P) with manufacturer Texas Instruments and receives it as a DigiKey part. Its 1T is the ship trace
 * code (one per shipping container), not the lot; the lot is 31T and arrives as lot_code.
 */
import type { ScannedLabel } from './scanEndpoint.ts';

export const TI_2D_LABEL_FORMAT = 'ti_2d_label';
export const TI_SHIP_TRACE_CODE_FIELD_NAME = 'TI ship trace code (1T)';
export const TI_LABEL_EXPLANATION =
  'A TI label names no supplier part, so BinGoblin looks it up at DigiKey by the TI part number (1P) with ' +
  'manufacturer Texas Instruments, and receives it as that DigiKey part.';

export function isTiLabel(label: Pick<ScannedLabel, 'barcode_format'>): boolean {
  return label.barcode_format === TI_2D_LABEL_FORMAT;
}

export function tiShipTraceCodeOf(label: Pick<ScannedLabel, 'barcode_format' | 'data_identifier_fields'>): string | null {
  if (!isTiLabel(label)) return null;
  const field = label.data_identifier_fields.find((each) => each.identifier === '1T' && each.value.trim() !== '');
  return field ? field.value.trim() : null;
}

export function variantPickerQuestion(supplierName: string, label: Pick<ScannedLabel, 'barcode_format'> | null): string {
  if (label && isTiLabel(label)) {
    return 'Which DigiKey packaging is this bag? A TI label names no DigiKey part number, so pick it; nothing is guessed.';
  }
  return `Which ${supplierName} part number is this bag? ${supplierName} did not know the label's number, so pick the variant.`;
}
