# Milestone 2 decisions

Milestone 2 adds the DigiKey lookup and matching to existing InvenTree data. The project owner decided the points below on 2026-11-29. Correct component identity outranks everything else: values are compared exactly, and the user decides whenever the plugin is not certain.

## DigiKey lookup

| # | Situation | Decision |
|---|---|---|
| 1 | DigiKey does not know the label's part number (for example an old number, `RMCF0805FT51R0CT-ND` now `738-RMCF0805FT51R0CT-ND`) | Search by the label's MPN (1P) instead. If the label has no MPN, or the search finds no exact match, show "DigiKey part number not found" and ask the user to type the MPN. |
| 2 | An MPN search finds more than one exact match | When there are only a few (up to 5), show them and let the user pick one. Beyond that, show "too many matches" and let the user narrow it down. Nothing is picked automatically. |
| 3 | Region, language, currency | US, English, USD. Pricing is out of scope for now. |
| 4 | DigiKey account ID | Not set. Lookups use public pricing. |
| 5 | Credentials | DigiKey client ID and secret are plugin settings in the Admin Center, stored as hidden (protected) values. |
| 6 | When the lookup runs | Automatically after every good scan. A scan flagged as garbled is never looked up. |
| 11 | The label's MPN differs from DigiKey's, or the label's DigiKey part number is not one of the product's variants | Block, showing both values. An override comes in a later milestone. |

## Matching to existing InvenTree data

| # | Situation | Decision |
|---|---|---|
| 7 | Manufacturer | An exact name match is used. Otherwise, show the existing manufacturers, with similar names first, and let the user pick one or choose a new manufacturer. A similar name is only a suggestion, never chosen automatically. |
| 8 | A part with this manufacturer and MPN already exists | The scan becomes an inventory update: stock is added to that part. If more than one part has the same manufacturer and MPN, the user picks one. |
| 9 | A supplier part with this DigiKey part number exists, but its manufacturer or MPN disagrees with DigiKey | Show a conflict and block receiving. Manufacturer and MPN outrank the supplier part number. |
| 10 | Nothing in InvenTree matches | Show "new part". Creating parts comes in milestone 3. |

## Assumption to confirm

When the user picks a manufacturer for a name that did not match exactly, the plugin remembers the choice for that DigiKey manufacturer ID, so later scans of the same manufacturer match automatically.
