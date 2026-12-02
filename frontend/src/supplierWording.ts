/**
 * The name of the supplier a scan card's part came from, as its wording uses it. The server answers every identified
 * supplier (DigiKey, LCSC, Mouser) in the same shape and the card words it with the label's supplier: "Verified by LCSC",
 * "From LCSC". Fields keep their digikey_ names for every supplier; only the visible wording changes.
 *
 * The card puts the name in SupplierNameContext, so its panels (receive, check) read it with useSupplierName; pure
 * helpers take it as an argument whose default is DigiKey, the only supplier before LCSC.
 */
import { createContext, useContext } from 'react';

export const DEFAULT_SUPPLIER_NAME = 'DigiKey';
export const LOOKED_UP_SUPPLIER_NAMES = ['DigiKey', 'LCSC', 'Mouser'] as const;

/** The label's supplier when BinGoblin looks it up, DigiKey otherwise (a card that never got that far). */
export function supplierNameOfLabel(label: { supplier: string } | null | undefined): string {
  const supplier = label?.supplier;
  return supplier && (LOOKED_UP_SUPPLIER_NAMES as readonly string[]).includes(supplier) ? supplier : DEFAULT_SUPPLIER_NAME;
}

/** Text written for DigiKey, worded for supplierName instead: every "DigiKey" becomes the supplier's name. */
export function inSupplierWording(digikeyText: string, supplierName: string): string {
  return supplierName === DEFAULT_SUPPLIER_NAME ? digikeyText : digikeyText.replaceAll(DEFAULT_SUPPLIER_NAME, supplierName);
}

/**
 * The ?supplier= query of a remembered-choice endpoint: none for DigiKey, so a DigiKey request is the one it always
 * was; the supplier's name otherwise, because every other supplier's ids are its own.
 */
export function supplierQueryOf(supplierName: string = DEFAULT_SUPPLIER_NAME): string {
  return supplierName === DEFAULT_SUPPLIER_NAME ? '' : `?supplier=${encodeURIComponent(supplierName)}`;
}

/**
 * A supplier's own message, prefixed with its name only when the message does not already start with it: "LCSC is not
 * searched: …" stays as it is, "Network error" becomes "Mouser: Network error".
 */
export function messageNamingItsSupplier(supplierName: string, message: string): string {
  return message.trimStart().startsWith(supplierName) ? message : `${supplierName}: ${message}`;
}

export const SupplierNameContext = createContext<string>(DEFAULT_SUPPLIER_NAME);

export function useSupplierName(): string {
  return useContext(SupplierNameContext);
}
