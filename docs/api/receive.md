# Receive API: write a scanned bag into InvenTree

The backend may add keys but does not rename or remove any key below. The identify contract is in [identify.md](identify.md); this document lists what receiving adds to it.

All endpoints are under `/plugin/bingoblin/`, need a signed-in user, and return JSON. Ids are InvenTree primary keys.

The JSON examples below were produced by the backend code in the test environment: a picked 33 Ω bag with separators (dummy sales order `10000001`, invoice `200000002`), DigiKey's answer with its category chain, a new manufacturer, and no DigiKey supplier company yet.

## 1. Additions to `POST identify/`

Request: one new optional answer, `digikey_variant_product_number` (string, at most 100 characters): which DigiKey part number the bag is, when the label's own number was unknown to DigiKey. It is checked against the product's variants. An answer that is not one of them, or that is sent when no choice is needed, is ignored and listed in `rejected_choices` (`choice: "digikey_variant_product_number"`).

Identify never writes anything.

Response: `digikey.product` gains
- `category_path`: `[{digikey_category_id, name}]` from DigiKey's top category to the deepest one, or `[]`. DigiKey's nested `ChildCategories` are followed while there is exactly one child.
- `photo_url`: string or null. Shown on the card; on a receive that creates a part, the server downloads it itself (see *Part image*). The client's copy is never used.

```json
"category_path": [
  {"digikey_category_id": 2, "name": "Resistors"},
  {"digikey_category_id": 52, "name": "Chip Resistor - Surface Mount"}
],
"photo_url": "https://mm.digikey.com/Volume0/opasdata/d220001/medias/images/639/0805-RMCF-Series.jpg"
```

New top-level key `receive_plan`, null unless `outcome` is `new_part` or `add_stock_to_existing_part`:

```json
{
  "kind": "new_part",
  "part": null,
  "proposed_part": {"name": "RMCF0805FT33R0", "description": "RES 33 OHM 1% 1/8W 0805"},
  "manufacturer": {"company": null, "will_create": true, "name": "Stackpole Electronics Inc"},
  "manufacturer_part": {"existing": null, "will_create": true, "manufacturer_part_number": "RMCF0805FT33R0"},
  "supplier_part": {"existing": null, "will_create": true, "sku": "RMCF0805FT33R0CT-ND", "packaging": "Cut Tape (CT)"},
  "digikey_supplier": {"company": null, "will_create": true, "name": "DigiKey"},
  "variant_choice_needed": false,
  "variant_options": [
    {"digikey_product_number": "RMCF0805FT33R0TR-ND", "package_type_name": "Tape & Reel (TR)"},
    {"digikey_product_number": "RMCF0805FT33R0CT-ND", "package_type_name": "Cut Tape (CT)"},
    {"digikey_product_number": "RMCF0805FT33R0DKR-ND", "package_type_name": "Digi-Reel®"}
  ],
  "category": {
    "needed": true,
    "resolution": "unresolved",
    "category": null,
    "remembered_choice": null,
    "digikey_category": {"digikey_category_id": 52, "name": "Chip Resistor - Surface Mount"}
  },
  "quantity_from_label": 100,
  "batch": "E2243101460",
  "receipt_key": "digikey:picked:RMCF0805FT33R0CT-ND|10000001|E2243101460|100",
  "previous_receipts": [],
  "blocked_reason": null,
  "photo_will_be_added": true
}
```

- `kind` is `new_part` or `add_stock`. `part` is the existing part for `add_stock`; `proposed_part` is set for `new_part`.
- `manufacturer.company`, `manufacturer_part.existing`, `supplier_part.existing` and `digikey_supplier.company` are the identify company, manufacturer part and supplier part objects when an existing record is used.
- `supplier_part`: an InvenTree DigiKey supplier part whose SKU is the label's number is reused. Otherwise the label's own number is used if it is one of DigiKey's variants, else the `digikey_variant_product_number` answer. `sku` is null while the variant is undecided.
- `category.needed` is false for `add_stock` (`resolution: "not_needed"`). `remembered` means a remembered choice preselects `category` (the UI shows it labelled and lets the user change it). `remembered_choice` is then the remembered-category entry of section 4. `digikey_category` is the deepest category of `category_path`, or null.
- `variant_choice_needed` is true when the supplier part SKU is undecided; `variant_options` lists DigiKey's variants.
- `receipt_key` is `digikey:prepack:<J license plate>` for a prepacked bag, or `digikey:picked:<sku>|<sales order>|<lot>|<label quantity>` for a picked one. It is null when the label has no lot or quantity, for example a manual entry. It is informative; duplicates are found from the receipt fields stored on each stock item.
- `previous_receipts` is non-empty when this bag was already received. A prepacked bag matches on its license plate (`J`). A picked bag matches on DigiKey number, lot and label quantity, and on the sales order unless either scan lacks one (separator-less scans lose the sales order).
- `blocked_reason`: string or null. Set when the bag cannot be received even though identify found a part. Today that is one case: DigiKey's supplier part for this number already belongs to another InvenTree part. `receive/` answers `not_receivable` while it is set.
- `photo_will_be_added`: true when `kind` is `new_part`, the `DOWNLOAD_PART_PHOTOS` setting is on and the supplier gave a `photo_url` on an allowed host over https. It is a promise to try, not that the download will succeed. Always false for `add_stock`: an existing part's image is never changed.
- A stock item is `{stock_item_id, quantity, location: {location_id, pathstring}, batch, part_id, web_url}`. A category is `{category_id, pathstring, structural}`. A location is `{location_id, pathstring, structural}`.

## 2. `POST receive/`

Body: everything `identify/` takes (the scan or manual entry plus all answers), plus

| Key | Type | Rule |
|---|---|---|
| `stock_location_id` | int | required; must exist and not be structural |
| `part_category_id` | int | required when `receive_plan.kind` is `new_part`; must exist and not be structural; ignored for `add_stock` |
| `quantity` | int | required; > 0, in pieces (not multiplied by the supplier part's pack quantity) |
| `receive_duplicate_anyway` | bool | must be true when `previous_receipts` is non-empty |
| `expected_receive_plan_kind` | `"new_part"` \| `"add_stock"` | optional; the `receive_plan.kind` the card showed. When it differs (for example, another user created the part meanwhile), the answer is `not_receivable` and nothing is written. The Receive page always sends it. |
| `receive_id` | string, at most 100 characters | optional; the id of this submission (see *Idempotency*). Blank or null means none. |

Missing, null or wrongly typed ids and quantities (text, booleans, fractions) give their outcome below, not a 400.

The server re-runs the whole identify pipeline (fresh DigiKey lookup, fresh database), and writes only if the outcome is `new_part` or `add_stock_to_existing_part` and every check passes. The client's product data is never used. Everything is created in one transaction: all or nothing. DigiKey is asked first. The transaction then locks the plugin's configuration row and runs matching, the plan, the checks and the writes. Two receives of the same bag or of the same new MPN therefore run one after the other, and the second sees what the first created: it becomes `duplicate_receipt`, or `add_stock` to the part the first created.

What is written, as the plan says:
- The `DigiKey` supplier company (website `https://www.digikey.com`) when none is configured; the `DIGIKEY_SUPPLIER_COMPANY` setting is then set to it.
- The manufacturer company for "new manufacturer"; the pick is remembered under DigiKey's manufacturer id.
- A new Part: name = MPN exactly, description = DigiKey's (cut to 250 characters), purchaseable, component, active, in the picked category, created by the user. DigiKey's datasheet becomes a link attachment on the part. An invalid datasheet link is skipped and reported in `notices`.
- Its ManufacturerPart.
- The DigiKey SupplierPart (SKU, packaging, DigiKey product link, description), unless one is reused.
- The new Part's image, when `photo_will_be_added` (see *Part image*).
- Always a new StockItem: quantity, location, supplier part, packaging, and batch = the label's lot. Date code, country of origin, sales order, invoice, prepack license plate, label quantity, the raw scan, user and time go to the stock item's metadata under `bingoblin`. Its creation entry in InvenTree's stock history names the user. The note reads "Received by the BinGoblin plugin (bingoblin) for <user>: DigiKey <sku>, lot …, date code …".

Response 200, always with `outcome`, `message`, `identify` (the full identify response as of this request, including `receive_plan`; null when the request failed before matching ran, or when a retried `receive_id` was answered with its earlier result), and:

| `outcome` | Meaning | Extra keys |
|---|---|---|
| `received` | Written. | `created`: `{manufacturer, part, manufacturer_part, supplier_part, digikey_supplier}` each the created record or null when reused; `stock_item`; `notices`: list of strings; `part_photo_attached`: bool, true when the part created by this receive now has the supplier's photo as its image (false for `add_stock`, and when the photo was not added: a notice then says why) |
| `not_receivable` | The identify outcome is not `new_part`/`add_stock_to_existing_part` (a question or a block, possibly because the data changed since the card was shown), or `receive_plan.blocked_reason` is set, or `expected_receive_plan_kind` no longer holds. The UI shows `identify` as the card's new state. | |
| `variant_choice_needed` | `digikey_variant_product_number` missing or invalid. | |
| `category_needed` | Category missing, unknown or structural. | |
| `location_invalid` | Location missing, unknown or structural. | |
| `quantity_invalid` | | |
| `duplicate_receipt` | Already received; resend with `receive_duplicate_anyway: true`. | `previous_receipts` |
| `permission_denied` | The user lacks an InvenTree permission this receive needs. | `missing_permissions: ["part.add", "purchase_order.add", "stock.add"]` (only the missing ones) |
| `receive_failed` | InvenTree refused to save a record (or another unexpected error), or the `receive_id` already received another scan. Nothing was written; the message names the error. | |

Checks run in this order, and the first that fails answers: `not_receivable`, `permission_denied`, `variant_choice_needed`, `category_needed`, `location_invalid`, `quantity_invalid`, `duplicate_receipt`.

Permissions (InvenTree roles):
- `stock.add`: always.
- `part.add`: when a part, manufacturer part or supplier part is created.
- Creating a company (new manufacturer, or the DigiKey supplier) needs a role that may add companies. In InvenTree that is `purchase_order.add`, `sales_order.add` or `return_order.add`; any one is enough, and the missing permission is reported as `purchase_order.add`.

400 only for a malformed body (for example, a non-boolean `receive_duplicate_anyway`, an `expected_receive_plan_kind` that is not one of the two kinds, or a `receive_id` over 100 characters) or a scan that is not a supported label, exactly as `identify/`. Never 500 for DigiKey trouble: those come back as `not_receivable` with the DigiKey outcome inside `identify` (whose `receive_plan` is null).

**Idempotency.** The Receive page generates a `receive_id` (a random version 4 UUID) per card submission and keeps it across retries of that submission: a request that failed without an answer (network or HTTP error) may have been written, so pressing the same button again resends the same id. Any answer settles the submission; the next press (for example a deliberate "Receive again anyway" after `duplicate_receipt`) gets a new id. The server stores the id in the stock item's metadata, `bingoblin.receive_id`, along with `bingoblin.created_record_ids` (`{manufacturer, part, manufacturer_part, supplier_part, digikey_supplier}`, each a primary key or null). A receive whose id already wrote a stock item for the same user answers `received` for that item: `stock_item` is that item as it is now, `created` the records it created (still existing), `notices` says it was already written, `part_photo_attached` tells whether the part it created has an image, and `identify` is null. Nothing is written, DigiKey is not asked and no photo is downloaded again. The id is looked up before DigiKey is asked, and again under the lock, so a retry that overtakes its own first attempt waits for it and then finds its stock item. An id that already wrote a stock item for a different scan (another raw scan text) answers `receive_failed` and writes nothing.

**Part image.** After the receive's transaction has committed and its lock is released, the server downloads the supplier's `photo_url` and sets it as the new Part's image (InvenTree also makes its thumbnail and preview). A receive that failed or rolled back never downloads anything, so no media file is left behind. A photo problem never changes the outcome: the answer is still `received`, `part_photo_attached` is false and `notices` gets "DigiKey's product photo was not added to the new part: <reason>". Rules:
- https only, on the supplier's photo hosts (DigiKey: `mm.digikey.com`); a protocol-relative `//` link is read as https; links with user info are refused. Redirects are followed only to https on the same host, at most 3.
- About 10 seconds in total (5 to connect) and at most 5 MB, both enforced while streaming.
- Decoded with Pillow as JPEG, PNG, WebP or GIF (first frame) only, at most 40 megapixels, then turned upright by its EXIF orientation, shrunk to at most 2048 pixels per side and encoded again (JPEG stays JPEG at quality 90; everything else becomes PNG). Metadata is dropped.
- Stored as `part_images/<MPN>.<jpg|png>`, the MPN cut to letters, digits, `.`, `_` and `-` (InvenTree adds a suffix when the name is taken). If saving the part fails, the stored file is deleted again.
- The `DOWNLOAD_PART_PHOTOS` plugin setting (default on) turns it off.

On `received`, a picked category for a DigiKey category with no remembered choice (or a different one) is remembered. On any other outcome nothing is written, not even a remembered choice.

Examples (`identify` left out):

```json
{
  "outcome": "received",
  "message": "Received 100 × RMCF0805FT33R0 into Shelf A (stock item 1). Created: manufacturer, part, manufacturer part, supplier part, DigiKey supplier company.",
  "created": {
    "manufacturer": {"company_id": 3, "name": "Stackpole Electronics Inc", "description": "", "website": "", "is_manufacturer": true, "is_supplier": false, "active": true, "web_url": "/web/purchasing/manufacturer/3"},
    "part": {"part_id": 1, "name": "RMCF0805FT33R0", "full_name": "RMCF0805FT33R0", "ipn": null, "description": "RES 33 OHM 1% 1/8W 0805", "active": true, "web_url": "/web/part/1"},
    "manufacturer_part": {"manufacturer_part_id": 1, "manufacturer_part_number": "RMCF0805FT33R0", "manufacturer": {"company_id": 3, "...": "..."}, "part": {"part_id": 1, "...": "..."}, "web_url": null},
    "supplier_part": {"supplier_part_id": 1, "sku": "RMCF0805FT33R0CT-ND", "supplier": {"company_id": 2, "...": "..."}, "part": {"part_id": 1, "...": "..."}, "manufacturer_part": {"manufacturer_part_id": 1, "...": "..."}, "active": true, "web_url": "/web/purchasing/supplier-part/1"},
    "digikey_supplier": {"company_id": 2, "name": "DigiKey", "description": "", "website": "https://www.digikey.com", "is_manufacturer": false, "is_supplier": true, "active": true, "web_url": "/web/purchasing/manufacturer/2"}
  },
  "stock_item": {"stock_item_id": 1, "quantity": 100, "location": {"location_id": 1, "pathstring": "Shelf A"}, "batch": "E2243101460", "part_id": 1, "web_url": "/web/stock/item/1"},
  "notices": [],
  "part_photo_attached": true
}
```

```json
{
  "outcome": "duplicate_receipt",
  "message": "This bag was already received (1×). Receive it again only if it really is another bag.",
  "previous_receipts": [
    {
      "stock_item": {"stock_item_id": 1, "quantity": 100, "location": {"location_id": 1, "pathstring": "Shelf A"}, "batch": "E2243101460", "part_id": 1, "web_url": "/web/stock/item/1"},
      "received_at": "2026-11-30T01:30:32.828168",
      "received_by_username": "testuser"
    }
  ]
}
```

```json
{"outcome": "category_needed", "message": "Pick the InvenTree category for the new part."}
```

```json
{"outcome": "permission_denied", "message": "You need the InvenTree permission stock.add to receive this bag.", "missing_permissions": ["stock.add"]}
```

## 3. Pickers

- `GET part-categories/` → `{"categories": [{category_id, pathstring, structural, parent_id}]}` sorted by `pathstring`, all categories.
- `GET stock-locations/` → `{"locations": [{location_id, pathstring, structural, parent_id}]}` sorted by `pathstring`.

```json
{"categories": [
  {"category_id": 2, "pathstring": "Electronics", "structural": true, "parent_id": null},
  {"category_id": 1, "pathstring": "Resistors", "structural": false, "parent_id": null}
]}
```

## 4. Remembered categories

- `GET remembered-categories/` → `{"remembered_categories": [{digikey_category_id, digikey_category_name, category: {category_id, pathstring, structural} | null, category_is_usable, chosen_by_username, chosen_at}]}`.
- `DELETE remembered-categories/<digikey_category_id>/` → 204, or 404.
- A remembered category that was deleted or became structural is dropped and the user is asked again.

```json
{"remembered_categories": [
  {
    "digikey_category_id": 52,
    "digikey_category_name": "Chip Resistor - Surface Mount",
    "category": {"category_id": 1, "pathstring": "Resistors", "structural": false},
    "category_is_usable": true,
    "chosen_by_username": "testuser",
    "chosen_at": "2026-11-30T01:30:32.873439"
  }
]}
```
