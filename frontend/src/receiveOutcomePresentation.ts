/**
 * How each receive answer looks on the card, and the one-line summary of a received bag.
 * Pure, so the mapping is unit tested. Only 'received' means something was written; every other answer keeps the card
 * open with the reason and leaves the user to fix it and press Receive again.
 */
import { DEFAULT_SUPPLIER_NAME, inSupplierWording } from './supplierWording.ts';
import type { IdentifyResponse } from './identifyEndpoint.ts';
import type { ReceiveOutcome, ReceiveResponse } from './receiveEndpoint.ts';

export type ReceiveOutcomePresentation = { color: 'green' | 'yellow' | 'orange' | 'red'; title: string };

export const RECEIVE_PRESENTATION_BY_OUTCOME: Record<ReceiveOutcome, ReceiveOutcomePresentation> = {
  received: { color: 'green', title: 'Received' },
  not_receivable: { color: 'orange', title: 'Not received: the data changed since this card was shown' },
  variant_choice_needed: { color: 'yellow', title: 'Not received: pick which DigiKey variant this bag is' },
  category_needed: { color: 'yellow', title: 'Not received: pick a category for the new part' },
  location_invalid: { color: 'yellow', title: 'Not received: choose another stock location' },
  quantity_invalid: { color: 'yellow', title: 'Not received: the quantity is not a whole number above zero' },
  category_parameters_missing: {
    color: 'yellow',
    title: 'Not received: fill in the missing parameters, or tick "leave the rest empty"',
  },
  category_parameter_values_invalid: { color: 'yellow', title: 'Not received: a parameter value was refused' },
  duplicate_receipt: { color: 'orange', title: 'Not received: this bag was already received' },
  permission_denied: { color: 'red', title: 'Not received: you lack InvenTree permissions' },
  receive_failed: { color: 'red', title: 'Not received: InvenTree refused to save it' },
};

/** The card's title for a receive answer, worded for the label's supplier (DigiKey unless told otherwise). */
export function receiveOutcomePresentation(
  outcome: string,
  supplierName: string = DEFAULT_SUPPLIER_NAME
): ReceiveOutcomePresentation {
  const presentation = RECEIVE_PRESENTATION_BY_OUTCOME[outcome as ReceiveOutcome] ?? {
    color: 'red',
    title: `Not received: unknown answer "${outcome}" from the server`,
  };
  return { ...presentation, title: inSupplierWording(presentation.title, supplierName) };
}

/**
 * The names receive/ and the check endpoints report in missing_permissions; purchase_order.add stands for "may add
 * companies".
 */
const PERMISSION_DESCRIPTIONS: Record<string, string> = {
  'part.add': 'add parts, manufacturer parts and supplier parts',
  'stock.add': 'add stock',
  'purchase_order.add': 'add companies: the new manufacturer or the DigiKey supplier',
  'stock.change': 'change stock: record a stock count',
  'part.change': 'change parts: their parameters and image',
};

export function missingPermissionText(permission: string, supplierName: string = DEFAULT_SUPPLIER_NAME): string {
  const description = PERMISSION_DESCRIPTIONS[permission];
  return description ? `${permission} (${inSupplierWording(description, supplierName)})` : permission;
}

function manufacturerPartNumberOf(identify: IdentifyResponse | null | undefined): string | null {
  return (
    identify?.receive_plan?.manufacturer_part.manufacturer_part_number ??
    identify?.receive_plan?.proposed_part?.name ??
    identify?.digikey?.product?.manufacturer_part_number ??
    identify?.label?.manufacturer_part_number ??
    null
  );
}

/** "Received 100 × RMCF0805FT33R0 → Shelves/A/Bin 3", from the written stock item. */
export function receivedSummaryText(response: ReceiveResponse): string {
  const stockItem = response.stock_item;
  const quantity = stockItem?.quantity ?? '?';
  const manufacturerPartNumber = manufacturerPartNumberOf(response.identify) ?? 'the part';
  const locationText = stockItem?.location?.pathstring ?? 'no location';
  return `Received ${quantity} × ${manufacturerPartNumber} → ${locationText}`;
}

export type ReceivedLinks = { stockItemUrl: string | null; partUrl: string | null };

export function receivedLinks(response: ReceiveResponse): ReceivedLinks {
  const identify = response.identify;
  const partUrl =
    response.created?.part?.web_url ??
    identify?.receive_plan?.part?.web_url ??
    identify?.inventree?.chosen_part?.part.web_url ??
    null;
  return { stockItemUrl: response.stock_item?.web_url ?? null, partUrl };
}
