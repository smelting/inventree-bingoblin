# Receive API: write a scanned bag into InvenTree

The backend may add keys but does not rename or remove any key below. The identify contract is in [identify.md](identify.md); this document lists what receiving adds to it.

All endpoints are under `/plugin/bingoblin/`, need a signed-in user, and return JSON. Ids are InvenTree primary keys.

The JSON examples below were produced by the backend code in the test environment: a picked 33 Ω bag with separators (dummy sales order `10000001`, invoice `200000002`), DigiKey's answer with its category chain, a new manufacturer, and no DigiKey supplier company yet.

## 1. Additions to `POST identify/`

Request: one new optional answer, `digikey_variant_product_number` (string, at most 100 characters): which DigiKey part number the bag is, when the label's own number was unknown to DigiKey. It is checked against the product's variants. An answer that is not one of them, or that is sent when no choice is needed, is ignored and listed in `rejected_choices` (`choice: "digikey_variant_product_number"`).

Request: a second new optional answer, `parameter_template_choices`: at most 200 picks `{digikey_parameter_id: int >= 0, parameter_template_id: int >= 1 | null}`, one per DigiKey parameter of a new part, saying which InvenTree parameter template it fills (null: skip it, always). A pick is ignored and listed in `rejected_choices` (`choice: "parameter_template_choices"`, `sent_value`: the DigiKey ParameterId as text) when DigiKey sent no parameter with that id for this product, when that parameter already fills a template by name, or when the template does not exist, is disabled or is not for parts. Picks are remembered only when a receive that creates the part commits (see section 5).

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
  "photo_will_be_added": true,
  "parameters": [
    {
      "digikey_parameter_id": 2085, "digikey_name": "Resistance", "digikey_value": "33 Ohms",
      "resolution": "name_match",
      "template": {"parameter_template_id": 1, "name": "Resistance", "units": "ohm", "description": "", "checkbox": false, "choices": [], "model_type": "part"},
      "remembered_choice": null, "value": "33", "will_fill": true, "skip_reason": null
    },
    {
      "digikey_parameter_id": 3, "digikey_name": "Tolerance", "digikey_value": "±1%",
      "resolution": "name_match",
      "template": {"parameter_template_id": 2, "name": "Tolerance", "units": "", "description": "", "checkbox": false, "choices": [], "model_type": "part"},
      "remembered_choice": null, "value": "±1%", "will_fill": true, "skip_reason": null
    },
    {
      "digikey_parameter_id": 16, "digikey_name": "Package / Case", "digikey_value": "0805 (2012 Metric)",
      "resolution": "unmatched", "template": null, "remembered_choice": null, "value": null, "will_fill": false,
      "skip_reason": "No parameter template is named \"Package / Case\"; map it to one, or skip it."
    },
    {
      "digikey_parameter_id": 707, "digikey_name": "Ratings", "digikey_value": "-",
      "resolution": "remembered_skip", "template": null,
      "remembered_choice": {"digikey_parameter_id": 707, "digikey_parameter_name": "Ratings", "skip": true, "template": null, "template_is_usable": true, "chosen_by_username": "testuser", "chosen_at": "2026-11-30T01:30:32.873439+00:00"},
      "value": null, "will_fill": false, "skip_reason": "Skipped, as remembered for this DigiKey parameter."
    }
  ]
}
```

(`parameters` shortened: DigiKey sends 14 for this resistor, and every one is listed.)

- `kind` is `new_part` or `add_stock`. `part` is the existing part for `add_stock`; `proposed_part` is set for `new_part`.
- `manufacturer.company`, `manufacturer_part.existing`, `supplier_part.existing` and `digikey_supplier.company` are the identify company, manufacturer part and supplier part objects when an existing record is used.
- `supplier_part`: an InvenTree DigiKey supplier part whose SKU is the label's number is reused. Otherwise the label's own number is used if it is one of DigiKey's variants, else the `digikey_variant_product_number` answer. `sku` is null while the variant is undecided.
- `category.needed` is false for `add_stock` (`resolution: "not_needed"`). `remembered` means a remembered choice preselects `category` (the UI shows it labelled and lets the user change it). `remembered_choice` is then the remembered-category entry of section 4. `digikey_category` is the deepest category of `category_path`, or null. `starter_suggestion` is `{category, starter_leaf_path}` or null: set only for `new_part` with no remembered category, when exactly one existing non-structural InvenTree category is a starter-categories leaf (path `Family/Leaf`, or ending in `/Family/Leaf`) that lists `digikey_category` among its supplier categories for the label's supplier (for an LCSC bag, LCSC's catalogName). It is a suggestion only: `resolution` stays `unresolved`, the UI preselects it labelled "suggested by starter categories", and `receive/` still needs `part_category_id` (it answers `category_needed` without one), so the part is filed there only when the user confirms the pick, which is then remembered.
- `variant_choice_needed` is true when the supplier part SKU is undecided; `variant_options` lists DigiKey's variants.
- `receipt_key` is `digikey:prepack:<J license plate>` for a prepacked bag, or `digikey:picked:<sku>|<sales order>|<lot>|<label quantity>` for a picked one. It is null when the label has no lot or quantity, for example a manual entry. It is informative; duplicates are found from the receipt fields stored on each stock item.
- `previous_receipts` is non-empty when this bag was already received. A prepacked bag matches on its license plate (`J`). A picked bag matches on DigiKey number, lot and label quantity, and on the sales order unless either scan lacks one (separator-less scans lose the sales order).
- `blocked_reason`: string or null. Set when the bag cannot be received even though identify found a part. Today that is one case: DigiKey's supplier part for this number already belongs to another InvenTree part. `receive/` answers `not_receivable` while it is set.
- `photo_will_be_added`: true when `kind` is `new_part`, the `DOWNLOAD_PART_PHOTOS` setting is on and the supplier gave a `photo_url` on an allowed host over https. It is a promise to try, not that the download will succeed. Always false for `add_stock`: an existing part's image is never changed.
- `parameters`: `[]` for `add_stock` (an existing part's parameters are never touched). For `new_part`, every DigiKey parameter in DigiKey's order with what it will fill:
  - `resolution`: `starter_alias` (the supplier's parameter name is one of that supplier's aliases of a starter-categories template, for example LCSC's `Package` for `Package / Case`, and an enabled template with that starter name exists; an alias scoped to supplier categories counts only when the product's supplier category is one of them; a template is never created), `merged_name` (the name of a duplicate merged in Settings › Duplicate parameters: it fills the canonical template), `name_match` (a template has the parameter's name, compared trimmed and case-insensitively), `same_quantity` (the one template of the part's category that holds the same quantity, for example a category's own "Voltage Rating" for DigiKey's "Voltage - Rated"), `chosen` / `chosen_skip` (this request's `parameter_template_choices`), `remembered` / `remembered_skip` (a remembered mapping, then in `remembered_choice`), or `unmatched`. See *One template per quantity* for the order.
  - `in_category`: whether `template` is one of the part category's templates; null while no category is picked or remembered. `receive_plan.parameters_provisional` is then true: the card says the matches are provisional, and they are matched again once a category is picked.
  - `template`: the template it fills, `{parameter_template_id, name, units, description, checkbox, choices, model_type}` (`choices`: the allowed values, `[]` = any; `model_type`: `"part"` or null), or null.
  - `value`: the text that will be stored, when `will_fill` (for a template with units the number with at most an SI prefix, such as `1500p`; InvenTree shows it followed by the template's units, "1500p F", and so does the card); otherwise `skip_reason` says why not. Only templates that exist, are enabled and have model type Part or none are used; BinGoblin never creates a template.
  - Values are stored only when certain (see *Parameter values*). When two supplier parameters land on one template, or on two templates of one quantity, the first that has a value fills it (category templates first, then name matches, picks, aliases, same quantity and remembered mappings, then the supplier's order) and the other gets `skip_reason` '"T" is already filled from DigiKey\'s "N".' or 'same quantity as "T", already filled from …'.
  - Without the `part.change` permission every parameter has `will_fill: false` and says so; the receive itself is not refused.
  - Parameters never change which part is matched, and a pick never re-identifies anything but the plan.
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
| `category_parameter_values` | list | optional; `[{parameter_template_id, value}]`, the values typed for the new part's category templates (see *Category parameters*). `""` clears a proposed value. Rows for templates outside the category are ignored. |
| `leave_missing_parameters_empty` | bool | optional; the user ticked "leave the rest empty": templates no source filled stay empty instead of refusing the receive |

Missing, null or wrongly typed ids and quantities (text, booleans, fractions) give their outcome below, not a 400.

The server re-runs the whole identify pipeline (fresh DigiKey lookup, fresh database), and writes only if the outcome is `new_part` or `add_stock_to_existing_part` and every check passes. The client's product data is never used. Everything is created in one transaction: all or nothing. DigiKey is asked first. The transaction then locks the plugin's configuration row and runs matching, the plan, the checks and the writes. Two receives of the same bag or of the same new MPN therefore run one after the other, and the second sees what the first created: it becomes `duplicate_receipt`, or `add_stock` to the part the first created.

What is written, as the plan says:
- The `DigiKey` supplier company (website `https://www.digikey.com`) when none is configured; the `DIGIKEY_SUPPLIER_COMPANY` setting is then set to it.
- The manufacturer company for "new manufacturer"; the pick is remembered under DigiKey's manufacturer id.
- A new Part: name = MPN exactly, description = DigiKey's (cut to 250 characters), purchaseable, component, active, in the picked category, created by the user. DigiKey's datasheet becomes a link attachment on the part. An invalid datasheet link is skipped and reported in `notices`.
- Its ManufacturerPart.
- The DigiKey SupplierPart (SKU, packaging, DigiKey product link, description), unless one is reused.
- The new Part's image, when `photo_will_be_added` (see *Part image*).
- The new Part's parameters: first InvenTree's category parameters (when the global setting `PART_CATEGORY_PARAMETERS` is on, as the part form does: the templates attached to the picked category and its parent categories, with their default values), then every plan entry with `will_fill`. A template the category already put on the part is updated, never duplicated. Each parameter is written in its own savepoint inside the receive's transaction: when InvenTree's validation refuses one (for example a template marked unique that another part already uses with that value), only that parameter is skipped and `notices` says 'Parameter "T" was not filled from DigiKey\'s "N": InvenTree refused "v": …'. Any other error rolls the whole receive back (`receive_failed`). Then a category parameter that was copied with an empty default and is still empty (DigiKey had no value for it, say an electrolytic's ESR on a ceramic in a shared category) is deleted again and listed in `parameters_left_out_empty`, unless the plugin setting `KEEP_EMPTY_CATEGORY_PARAMETERS` ("Keep category parameters that DigiKey has no value for (empty) on new parts", default off) is on. A parameter with a value, from DigiKey or from a category default, is never deleted.
- The supplier's price breaks for the supplier part's SKU, after the commit, when the user has `purchase_order.add` and `purchase_order.delete`; the response's `supplier_prices` says per supplier part what happened. See [pricing.md](pricing.md).
- Always a new StockItem: quantity, location, supplier part, packaging, and batch = the label's lot. Date code, country of origin, sales order, invoice, prepack license plate, label quantity, the raw scan, user and time go to the stock item's metadata under `bingoblin`. Its creation entry in InvenTree's stock history names the user. The note reads "Received by the BinGoblin plugin (bingoblin) for <user>: DigiKey <sku>, lot …, date code …".
- When the identification needed the user's label-versus-DigiKey choices (`identity_conflict_resolutions`, see [identify.md](identify.md#resolving-identity_conflict)), the server checks them again against its own lookup; without valid choices for every conflict the answer is `not_receivable`. Each choice is stored in the metadata as `bingoblin.identity_conflict_resolutions`: `[{field, conflict_kind, label_value, digikey_values, choice, chosen_value, bag_checked, resolved_by_username, resolved_at}]` (`resolved_at` is the receive time), and the note ends with e.g. `label and DigiKey disagreed, chosen: DigiKey part number the label's "296-15799-1-ND" (DigiKey: 296-15799-2-ND)`. A DigiKey part number chosen from the label gives the supplier part that SKU, with the packaging its suffix names; the plan's `supplier_part.sku` shows it.

Response 200, always with `outcome`, `message`, `identify` (the full identify response as of this request, including `receive_plan`; null when the request failed before matching ran, or when a retried `receive_id` was answered with its earlier result), and:

| `outcome` | Meaning | Extra keys |
|---|---|---|
| `received` | Written. | `created`: `{manufacturer, part, manufacturer_part, supplier_part, digikey_supplier}` each the created record or null when reused, plus `supplier_parts` and `supplier_companies`, every supplier part and supplier company this receive created (one entry at most for a scanned bag; each ticked option for a [manufacturer part number search](#manufacturer-part-number-search)); `stock_item`; `notices`: list of strings; `part_photo_attached`: bool, true when the part created by this receive now has the supplier's photo as its image (false for `add_stock`, and when the photo was not added: a notice then says why); `parameters_filled`: `[{digikey_parameter_id, digikey_name, template: {parameter_template_id, name}, value}]`; `parameters_skipped`: `[{digikey_parameter_id, digikey_name, digikey_value, template: {parameter_template_id, name} \| null, reason}]`; `parameters_left_out_empty`: `[{parameter_template_id, name}]`, the empty category parameters deleted again (all three `[]` for `add_stock`); `identity_conflict_resolutions`: the recorded choices above (`[]` when there were none); `category_parameters`: how each template of the new part's category was filled, as recorded in `bingoblin.category_parameters` (`[]` for `add_stock`); `supplier_prices`: `[{supplier_part_id, sku, outcome, message, prices}]`, see [pricing.md](pricing.md) |
| `not_receivable` | The identify outcome is not `new_part`/`add_stock_to_existing_part` (a question or a block, possibly because the data changed since the card was shown), or `receive_plan.blocked_reason` is set, or `expected_receive_plan_kind` no longer holds. The UI shows `identify` as the card's new state. | |
| `variant_choice_needed` | `digikey_variant_product_number` missing or invalid. | |
| `category_needed` | Category missing, unknown or structural. | |
| `location_invalid` | Location missing, unknown or structural. | |
| `quantity_invalid` | | |
| `category_parameters_missing` | A template of the new part's category has no value from any source and `leave_missing_parameters_empty` is not set. `identify` carries the plan with the rows. | `category_parameter_errors: [{parameter_template_id, name, error}]` |
| `category_parameter_values_invalid` | A typed value is not valid for its template (for example "sixteen" in a template in V). `identify`'s rows carry `typed_value` and `error`. | `category_parameter_errors` |
| `duplicate_receipt` | Already received; resend with `receive_duplicate_anyway: true`. | `previous_receipts` |
| `permission_denied` | The user lacks an InvenTree permission this receive needs. | `missing_permissions: ["part.add", "purchase_order.add", "stock.add"]` (only the missing ones) |
| `receive_failed` | InvenTree refused to save a record (or another unexpected error), or the `receive_id` already received another scan. Nothing was written; the message names the error. | |

Checks run in this order, and the first that fails answers: `not_receivable`, `permission_denied`, `variant_choice_needed`, `category_needed`, `category_parameter_values_invalid`, `category_parameters_missing`, `location_invalid`, `quantity_invalid`, `duplicate_receipt`.

Permissions (InvenTree roles):
- `stock.add`: always.
- `part.add`: when a part, manufacturer part or supplier part is created.
- `part.change`: to fill the new part's parameters. Missing it skips the parameters (each says why) but does not refuse the receive. InvenTree 1.7 grants `part.change` with `part.add`, so in practice everyone who may create a part may fill its parameters.
- Creating a company (new manufacturer, or the DigiKey supplier) needs a role that may add companies. In InvenTree that is `purchase_order.add`, `sales_order.add` or `return_order.add`; any one is enough, and the missing permission is reported as `purchase_order.add`.

400 only for a malformed body (for example, a non-boolean `receive_duplicate_anyway`, an `expected_receive_plan_kind` that is not one of the two kinds, or a `receive_id` over 100 characters) or a scan that is not a supported label, exactly as `identify/`. Never 500 for DigiKey trouble: those come back as `not_receivable` with the DigiKey outcome inside `identify` (whose `receive_plan` is null).

**Idempotency.** The Receive page generates a `receive_id` (a random version 4 UUID) per card submission and keeps it across retries of that submission: a request that failed without an answer (network or HTTP error) may have been written, so pressing the same button again resends the same id. Any answer settles the submission; the next press (for example a deliberate "Receive again anyway" after `duplicate_receipt`) gets a new id. The server stores the id in the stock item's metadata, `bingoblin.receive_id`, along with `bingoblin.created_record_ids` (`{manufacturer, part, manufacturer_part, supplier_part, digikey_supplier}`, each a primary key or null). A receive whose id already wrote a stock item for the same user answers `received` for that item: `stock_item` is that item as it is now, `created` the records it created (still existing), `notices` says it was already written, `part_photo_attached` tells whether the part it created has an image, `parameters_filled` / `parameters_skipped` / `parameters_left_out_empty` are what that receive recorded in the stock item's metadata (`bingoblin.part_parameters`), `identity_conflict_resolutions` the choices it recorded, and `identify` is null. Nothing is written, DigiKey is not asked and no photo is downloaded again. The id is looked up before DigiKey is asked, and again under the lock, so a retry that overtakes its own first attempt waits for it and then finds its stock item. An id that already wrote a stock item for a different scan (another raw scan text) answers `receive_failed` and writes nothing.

**Parameter values.** A wrong number is never stored; when in doubt the parameter is skipped with a reason.
- A template without units stores DigiKey's text trimmed (at most 500 characters), conditions and all: "±1%", "0805 (2012 Metric)", "33mOhm @ 100kHz".
- A template with units takes only one certain quantity: a number (`51`, `0.125`, `.5`, `1/8`), an optional SI prefix (p n µ μ u m k K M G) and a unit BinGoblin knows (Ohm, Ohms, Ω → ohm; F; H; A, Amp, Amps → A; V; W; Hz). It must convert to the template's units (InvenTree's own unit check).
- InvenTree shows a parameter as its stored text followed by the template's units, so a template with units stores what an InvenTree user would type: the number with at most an SI prefix and no unit symbol. In a template with units F, "1500 pF" is stored as `1500p` and shown as "1500p F"; "100V" (V) as `100`; "51 Ohms" (ohm) as `51`; "4.7 kOhms" as `4.7k`; "10 mOhm" as `10m`; "1 MOhms" as `1M`; "0.1 µF" as `0.1u` (µ and μ become u); "2 Amps" as `2`; "500 mA" into an A template as `500m`; "0.125W, 1/8W" as `0.125`. DigiKey's number and prefix are kept, never rescaled. InvenTree reads `10m` in an ohm template as 10 milliohm, not 10 metres, and `1M` as megaohm: it tries the text alone, then the text followed by the template's units, and only the latter converts.
- A template whose units carry a prefix takes the bare number when DigiKey uses that same prefix: "1500 pF" into a pF template is stored as `1500`. "1.5 nF" into a pF template is skipped (storing `1.5n` would not read back as 1500 pF, and BinGoblin does not rescale).
- Every stored text is checked with InvenTree's own `convert_physical_value(stored, template units)`: it must give exactly the number DigiKey's value converts to, or the parameter is skipped with a reason (a fraction such as "1/3W", whose short decimal is not exact, is skipped too).
- Comma-separated equivalent forms ("0.125W, 1/8W") are used only when every form converts to the same value; the first form is stored.
- Skipped into a template with units: a value with "@" (a test condition), "±", a range ("~", "to", "1-2"), "Variable", a bare number, an unknown unit word, a unit of the wrong kind, or template units InvenTree does not know.
- Skipped always: "", "-", "Not Applicable", "N/A", "NA".
- A checkbox template takes only Yes/No/True/False (stored as True/False). A template with choices takes exactly one of them (case-sensitive, as InvenTree checks).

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
  "part_photo_attached": true,
  "parameters_filled": [
    {"digikey_parameter_id": 2085, "digikey_name": "Resistance", "template": {"parameter_template_id": 1, "name": "Resistance"}, "value": "33"},
    {"digikey_parameter_id": 3, "digikey_name": "Tolerance", "template": {"parameter_template_id": 2, "name": "Tolerance"}, "value": "±1%"}
  ],
  "parameters_skipped": [
    {"digikey_parameter_id": 16, "digikey_name": "Package / Case", "digikey_value": "0805 (2012 Metric)", "template": null, "reason": "No parameter template is named \"Package / Case\"; map it to one, or skip it."}
  ],
  "parameters_left_out_empty": [
    {"parameter_template_id": 7, "name": "ESR"}
  ]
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

## Category parameters

Nothing a category asks for is dropped silently. For a `new_part` whose category is picked (`part_category_id`, sent with `identify/` too, so the card shows the picked category's rows) or remembered, `receive_plan.category_parameters` lists every parameter template of that category and its parents, each with exactly one source:

| `source` | Meaning |
|---|---|
| `supplier` | The label's supplier fills it (its row is also in `parameters`). LCSC's package (`encapStandard`) arrives as one more LCSC parameter named "Package", which fills "Package / Case" by its LCSC alias, even where a "Package" template exists (one template per quantity). Mouser's "Case Code - in" (0402) fills "Package / Case" by its Mouser alias. |
| `category_default` | The category's default value. A proposal: the user may overwrite it or clear it. |
| `digikey_fallback` | For a non-DigiKey bag (LCSC or Mouser): the value DigiKey gives for the same part. A proposal, as above. |
| `user` | The value the user typed, as stored. |
| `left_empty` | No source, and `leave_missing_parameters_empty` is set. |
| `same_quantity` | Another template of the part holds the same quantity (`same_quantity_as` names it), say a category that links both "Package" and "Package / Case". Nothing is written for this row and DigiKey is not asked for it. |
| `missing` | No source yet. `receive/` refuses with `category_parameters_missing`. |

```json
"category_parameters": {
  "category": {"category_id": 12, "pathstring": "Capacitors/MLCC", "structural": false},
  "rows": [
    {"template": {"parameter_template_id": 5, "name": "Package / Case", "units": "", "...": "..."}, "source": "supplier", "value": "0402", "proposed_value": null, "proposed_source": null, "supplier_parameter_name": "Package", "typed_value": null, "error": null},
    {"template": {"parameter_template_id": 6, "name": "Mounting Type", "...": "..."}, "source": "digikey_fallback", "value": "Surface Mount, MLCC", "proposed_value": "Surface Mount, MLCC", "proposed_source": "digikey_fallback", "supplier_parameter_name": "Mounting Type", "typed_value": null, "error": null},
    {"template": {"parameter_template_id": 7, "name": "Operating Temperature", "...": "..."}, "source": "missing", "value": null, "proposed_value": null, "proposed_source": null, "supplier_parameter_name": null, "typed_value": null, "error": null}
  ],
  "digikey_fallback": {"status": "filled", "message": "DigiKey filled 2 of 3 missing parameters from its listing of \"CL05B104KO5NNNC\" by Samsung Electro-Mechanics."},
  "missing_count": 1,
  "error_count": 0,
  "leave_missing_empty": false
}
```

It is null for `add_stock`, while no category is chosen, and when the user lacks `part.change`. Rows are sorted by template name.

**Typed values** are checked by the server, which is the only judge: a checkbox template takes yes/no, true/false, 1/0, on/off (stored `True`/`False`); a template with choices takes one of them (case-insensitive, stored as the template spells it); a template with units takes one quantity in those units, stored as a number with at most an SI prefix (`100nF` → `100n`, `0.1 µF` → `0.1u`, `4.7K` → `4.7k` unless the units are kelvin); anything else is stored as trimmed text. A refused value keeps the row `missing` with `typed_value` and `error`.

**DigiKey fallback** (`digikey_fallback.status`): asked only for a non-DigiKey bag whose templates are still empty after the supplier and the category defaults, with DigiKey credentials set and more than 100 requests left today. It uses the cached keyword search for the MPN and takes a value only when:
- the product's MPN equals the label's exactly, and DigiKey's manufacturer is the same company (the same name, or the DigiKey manufacturer remembered for that InvenTree company);
- the search was not truncated;
- every packaging variant (cut tape, reel, Digi-Reel) of that MPN gives the same value; a template they disagree on is left to the user.

DigiKey's values fill parameters only: no DigiKey supplier part is created. Statuses: `not_needed` (no message), `filled`, `no_values`, `no_credentials`, `quota_low`, `no_exact_match`, `failed`. Every status but `not_needed` has a one-line `message` the card shows. None of them blocks the receive.

**Recording.** The receipt metadata `bingoblin.category_parameters` lists `{parameter_template_id, name, source, value}` per template (`digikey_parameter_name` for a DigiKey value), and the stock note adds "from DigiKey: Mounting Type Surface Mount, MLCC; Operating Temperature -55°C ~ 125°C". A `left_empty` template is treated as any empty category parameter: deleted again unless `KEEP_EMPTY_CATEGORY_PARAMETERS` is on (see above).

## One template per quantity

A part gets each physical quantity once. Templates hold the same quantity when one's name is a starter template's name and the other's is, unambiguously, a global alias of it for any supplier ("Package" and "Package / Case"; "Voltage Rating" and "Voltage - Rated"), or when a merge (Settings › Duplicate parameters, [duplicate-parameters.md](duplicate-parameters.md)) joined them. Each supplier parameter is matched in this order:

1. With a category (picked or remembered), its templates and its parents' come first: the alias or merge target, then a template with the parameter's exact name, then the one category template of the same quantity, then a remembered mapping to a category template.
2. A template outside the category only when nothing in it matched: the alias or merge target, the exact name, a remembered mapping.
3. Before a category is known the same order runs without step 1, and the plan is marked `parameters_provisional`.

An alias of a category template never fills another template by its exact name: LCSC's "Package" fills the MLCC category's "Package / Case", not a "Package" template elsewhere. No template is filled twice and no quantity twice; the supplier's value wins over the DigiKey fallback, which is asked only for quantities nothing else holds. The DigiKey fallback and Part check use the same rules.

## LCSC bags

An LCSC bag is received the same way, with these differences:

- The supplier company is `LCSC_SUPPLIER_COMPANY`; when none is configured or found, the `LCSC` supplier company (website `https://www.lcsc.com`) is created and the setting set to it. `created.digikey_supplier` names it.
- The SupplierPart's SKU is the C-number and its link `https://www.lcsc.com/product-detail/<C-number>.html`. Manufacturer, description, datasheet, category path, parameters and photo come from LCSC (photo host `assets.lcsc.com`). Parameters are mapped by LCSC's parameter id, with values stored as for DigiKey (the unit left to the template).
- The label quantity is the stock quantity. An LCSC label has no lot, so `batch` is empty.
- Receipt metadata under `bingoblin`: `supplier` (`"LCSC"`), `lcsc_product_number` in place of `digikey_product_number`, `sales_order` (the label's `on`), `pick_batch` (`pbn`), `lcsc_bag_id` (`pdi`, null when the label has none), `label_quantity` and the raw scan as for DigiKey.
- `pdi` is unique per bag, while one order and pick (`on`, `pbn`) often holds several bags. With a `pdi`, `receipt_key` is `lcsc:bag:<pdi>`, and a previous receipt of the same bag is one with the same `lcsc_bag_id`, whatever else its label said.
- Without a `pdi` (older labels), `receipt_key` is `lcsc:picked:<C-number>|<on>|<pbn>|<quantity>`, null unless the label has the C-number, a quantity and at least one of `on` and `pbn`. A previous receipt of the same bag then has the same C-number and label quantity, differs in neither `on` nor `pbn` where both have it, and shares at least one of them.
- A label-versus-LCSC conflict is resolved and recorded as for DigiKey (`identity_conflict_resolutions`), the note reading `label and LCSC disagreed, chosen: …`.
- Remembered manufacturers, categories and parameter mappings are LCSC's own (`remembered_*_lcsc` in the plugin's metadata); the listings carry `supplier` and `DELETE` takes `?supplier=LCSC`, as for remembered manufacturers in [identify.md](identify.md).

## Mouser bags

A Mouser bag is received the same way, with these differences:

- The supplier company is `MOUSER_SUPPLIER_COMPANY`; when none is configured or found, the `Mouser` supplier company (website `https://www.mouser.com`) is created and the setting set to it.
- The SupplierPart's SKU is the Mouser part number from Mouser's answer (`595-TCAN332DR`), its link Mouser's product page, its packaging Mouser's Packaging attribute. Manufacturer, description, datasheet, category, parameters (ProductAttributes) and photo come from Mouser (photo host `www.mouser.com`). Mouser has no ids: parameters and categories are remembered by an id derived from Mouser's exact name.
- The label quantity is the stock quantity; 1T, when present, is the batch.
- Receipt metadata under `bingoblin`: `supplier` (`"Mouser"`), `mouser_product_number` in place of `digikey_product_number`, `sales_order` (11K), `customer_purchase_order` (K), `order_line` (14K), `lot_code`, `date_code`, `country_of_origin`, `label_quantity` and the raw scan as for DigiKey.
- `receipt_key` is `mouser:line:<11K>|<14K>|<1P>`, null unless the label has all three. One Mouser bag holds one line of one sales order, so the sales order, the customer's order line and the MPN name the bag; a reprinted label of the same bag gives the same key, and a second line of the same part in one order (another 14K) is another bag. A previous receipt of the same bag is one with the same `receipt_key`, and `receive_duplicate_anyway` receives it again all the same.
- A label-versus-Mouser conflict is resolved and recorded as for DigiKey (`identity_conflict_resolutions`), the note reading `label and Mouser disagreed, chosen: …`.
- Remembered manufacturers, categories and parameter mappings are Mouser's own (`remembered_*_mouser` in the plugin's metadata); `DELETE` takes `?supplier=Mouser`.

## TI 2D labels

A TI 2D label ([identify.md](identify.md#ti-2d-labels)) is received as a DigiKey bag, with these differences:

- The label names no DigiKey part number, so `variant_choice_needed` is always true: the user picks the DigiKey packaging (Cut Tape, Tape & Reel, Digi-Reel) and sends it as `digikey_variant_product_number`. Nothing is guessed.
- Manufacturer, part, DigiKey supplier part, parameters, photo and prices come from DigiKey, as for a DigiKey bag. Mouser and LCSC are not asked.
- The lot (31T) is the batch.
- Receipt metadata under `bingoblin`: `digikey_product_number` is the picked packaging, plus `ti_ship_trace_code` (1T); `lot_code`, `date_code`, `country_of_origin` (alpha-2), `label_quantity` and the raw scan as for DigiKey. The tracking note says `TI label, ship trace code <1T>`.
- `receipt_key` is `ti:trace:<1P>|<1T>|<31T>` (the lot empty when the label has none), null unless the label has 1P and 1T. A previous receipt of the same container is one with the same `receipt_key`. **Provisional:** chosen from TI's published label spec. Real TI-store scans from different orders each had a different 1T; whether bags of one order share a 1T is not yet known.

## Manufacturer part number search

A typed MPN searched at every configured supplier ([identify.md](identify.md#manufacturer-part-number-search)) is received the same way, with these differences. The bag has no supplier origin, so nothing names it:

| | Scanned or typed supplier part number | Manufacturer part number search |
|---|---|---|
| Supplier part on the stock item | the bag's | none |
| Supplier parts created | the bag's, unless reused | only the options the user ticked, each with its supplier company when InvenTree has none (the supplier's setting is then set to it) |
| Product data (description, category, parameters, photo) | the bag's supplier | the data source the user picked (default DigiKey, else Mouser); none when the manufacturer was typed by hand |
| Quantity | the label's, editable | typed by the user |
| `receipt_key`, `previous_receipts`, `receive_duplicate_anyway` | as for the supplier | null, `[]`, never needed |

`receive_plan.mpn_search` (null otherwise):

| Key | Content |
|---|---|
| `data_source` | `{supplier, skus}` of the product whose data fills the part, or null. |
| `identified_by_hand` | True when the manufacturer was typed, no supplier data. |
| `supplier_part_options` | One per "Also add <supplier> <SKU> as a supplier part": `key`, `supplier`, `sku`, `packaging`, `ticked`, `status` (`will_create`; `exists`, already a supplier part of this part; `blocked`, the SKU belongs to another part), `will_be_created` (ticked and `will_create`), `supplier_company` (null when it will be created), `existing`, `message`. A ticked `blocked` option makes the plan `not_receivable`. |

The plan's own `supplier_part` and `digikey_supplier` rows are never `will_create`. `digikey_variant_product_number` is rejected: no packaging variant is asked.

Receipt metadata under `bingoblin`: `supplier` (the data source's, null when typed by hand) and `mpn_search`: `typed_manufacturer_part_number`, `data_source`, `typed_manufacturer_name`, `sources` (`[{supplier, status}]`), `supplier_parts_added` (`[{supplier, sku}]`), `created_supplier_part_ids`, `created_supplier_company_ids`, `manufacturer_part_id`. The note reads `Received by the BinGoblin plugin (bingoblin) for <user>: identified by manufacturer part number search for "BGX7001-Q1" (data from DigiKey BGX7001-Q1-ND / BGX7001-Q1CT-ND), added Mouser supplier part 999-BGX7001-Q1`.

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

## 5. Parameter templates and remembered parameter mappings

- `GET parameter-templates/` → `{"parameter_templates": [{parameter_template_id, name, units, description, checkbox, choices, model_type}]}`, sorted by name: the enabled templates with model type Part or none, the ones a part parameter may use. The receive card offers them in the picker of each DigiKey parameter that is not filled.
- `GET remembered-parameter-mappings/` → `{"remembered_parameter_mappings": [{digikey_parameter_id, digikey_parameter_name, skip, template | null, template_is_usable, chosen_by_username, chosen_at}]}`, sorted by DigiKey ParameterId. `skip` is true for "skip always" (then `template` is null and `template_is_usable` true). A mapping to a template that was deleted, disabled or moved off parts has `template: null` and `template_is_usable: false`; it is dropped the next time that DigiKey parameter is planned.
- `DELETE remembered-parameter-mappings/<digikey_parameter_id>/` → 204, or 404.
- A mapping is remembered under DigiKey's ParameterId (stable across products, unlike its text) when a receive that creates a part commits with a `chosen` or `chosen_skip` entry; a later pick for the same id replaces it. It is stored in the plugin's configuration metadata, `remembered_parameter_mappings`.

```json
{"remembered_parameter_mappings": [
  {
    "digikey_parameter_id": 16,
    "digikey_parameter_name": "Package / Case",
    "skip": false,
    "template": {"parameter_template_id": 3, "name": "Package", "units": "", "description": "", "checkbox": false, "choices": [], "model_type": "part"},
    "template_is_usable": true,
    "chosen_by_username": "testuser",
    "chosen_at": "2026-11-30T01:30:32.873439+00:00"
  }
]}
```
