/**
 * The "Already in stock" hint of a Receive card for an existing part: where the part's stock already is, whether this
 * bag's chosen location is one of those places, and what the per-location "Receive into" button does.
 *
 * The button only changes the card's own location override (the page-level location is untouched), so it is hidden
 * for the location the card already goes to and for stock without a location.
 */
import type { ExistingStock, ExistingStockLocation } from './receiveEndpoint.ts';

export const NO_LOCATION_NAME = 'No location';

/** The hint's locations, or null when there is nothing to say: no existing_stock, or no stock in stock. */
export function existingStockToShow(existingStock: ExistingStock | null | undefined): ExistingStock | null {
  return existingStock && existingStock.locations.length > 0 ? existingStock : null;
}

export function existingLocationName(location: ExistingStockLocation): string {
  return location.pathstring ?? NO_LOCATION_NAME;
}

export function moreLocationsText(existingStock: ExistingStock): string | null {
  const more = existingStock.more_location_count;
  return more > 0 ? `and ${more} more location${more === 1 ? '' : 's'}` : null;
}

/**
 * True when the bag goes to a chosen location that none of the part's existing stock is in. False while the list is
 * cut off (the chosen location may be among the left-out ones), while no location is chosen yet, and when the only
 * existing stock has no location.
 */
export function chosenLocationDiffersFromExistingStock(
  existingStock: ExistingStock,
  chosenLocationId: number | null,
): boolean {
  if (chosenLocationId === null || existingStock.more_location_count > 0) return false;
  const namedLocations = existingStock.locations.filter((location) => location.location_id !== null);
  return namedLocations.length > 0 && namedLocations.every((location) => location.location_id !== chosenLocationId);
}

export function canReceiveIntoExistingLocation(location: ExistingStockLocation, chosenLocationId: number | null): boolean {
  return location.location_id !== null && location.location_id !== chosenLocationId;
}

/** The notice for a bag whose chosen location differs: "This bag goes to X, but existing stock is in Y and Z." */
export function differingLocationNotice(
  existingStock: ExistingStock,
  chosenLocationName: string | null,
): string {
  const where = existingStock.locations.map(existingLocationName).join(' and ');
  return `This bag goes to ${chosenLocationName ?? 'a different location'}, but existing stock is in ${where}.`;
}
