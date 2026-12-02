# Check API: count a bag's stock item, or compare its part with DigiKey

The backend may add keys but does not rename or remove any key below. The identify contract is in [identify.md](identify.md) and the receive contract in [receive.md](receive.md); this document lists what check mode adds.

All endpoints are under `/plugin/bingoblin/`, need a signed-in user, and return JSON. Ids are InvenTree primary keys.

| Method | Path | Purpose |
|---|---|---|
| POST | `identify/` with `check_mode` | Look the bag up and say what a check would do. Writes nothing. |
| POST | `stock-check/` | Record a count on one stock item of the bag's part. |
| POST | `part-check/` | Write the ticked parameters and photo of the bag's part. |

The JSON examples below were produced by the backend code in the test environment: a picked 33 Ω bag (dummy sales order `10000001`, invoice `200000002`) received by BinGoblin into stock item 1, on a part whose DigiKey supplier part is `RMCF0805FT33R0CT-ND`. The part has the parameters `resistance` = `33 Ohms` (template units `ohm`, written before 0.4.1) and `Tolerance` = `±5%`, and no image. Repeated part, company and template objects are shortened to `{...}`.

## LCSC

Check mode works the same for an LCSC bag: identity goes by the LCSC supplier part whose SKU is the C-number, then MPN plus manufacturer; the part check compares the part with LCSC's parameters and photo (host `assets.lcsc.com`), and the bag's own stock items are found by the LCSC receipt fields (the bag id `pdi` when the label has one, else C-number, label quantity, `on`, `pbn`; see [receive.md](receive.md#lcsc-bags)). A label-versus-LCSC conflict is resolved as for DigiKey. Where this page says DigiKey, read the label's supplier.

## Mouser

A Mouser bag is checked the same way: identity goes by the Mouser supplier part whose SKU is the Mouser part number Mouser answered with, then MPN plus manufacturer; the part check compares the part with Mouser's attributes and photo (host `www.mouser.com`), and the bag's own stock items are found by its `receipt_key` (`mouser:line:<11K>|<14K>|<1P>`, see [receive.md](receive.md#mouser-bags)).

## Manufacturer part number search

A typed MPN ([identify.md](identify.md#manufacturer-part-number-search)) can be checked too: send `manufacturer_part_number` with `check_mode`. Identity goes by MPN plus the manufacturer decided by the search (or picked, or typed), never by a supplier part. The part check compares the part with the data source the user picked. A stock check has no receipt to find the bag by, so the user picks from the part's countable stock items. `new_part` is not checkable, as always.

## Identity

A check finds the existing part with the same rules as a receive, and never creates anything:

1. **DigiKey supplier part.** Exactly one DigiKey supplier part whose SKU is the label's DigiKey part number, linked to a manufacturer part, names the part (`identified_by: "digikey_supplier_part"`). Matching already refuses a supplier part whose manufacturer part has another MPN (`inventree_conflict`), so this also settles a manufacturer or part question.
2. **MPN and manufacturer.** Otherwise the identify outcome `add_stock_to_existing_part` names the part (`identified_by: "manufacturer_part_number"`), also after the user picked the manufacturer or the part.

Not checkable, with `blocked_reason` set and nothing written:

- `new_part`: InvenTree has no such part. `offer_receive` is true; the card offers switching to Receive.
- The user picked another part than the one the label's supplier part names.
- Stock check only: BinGoblin received this bag into a stock item of another part; the label and InvenTree disagree.
- Stock check only: the part has no countable stock item (in stock, not serialized).

Every other identify outcome (DigiKey errors, conflicts, open questions) has `check_plan: null`; the card shows the identify outcome and its questions as in Receive.

## 1. `POST identify/` with `check_mode`

Request: one new optional field, `check_mode`: `"stock_check"`, `"part_check"` or null. All other fields are those of identify and receive (`parameter_template_choices` also applies to a part check).

Response: a new top-level key `check_plan`, always present, null without `check_mode` and while the identify outcome still stops or asks. The `receive_plan` is still sent, but the page does not show it for a check card.

```json
{
  "mode": "stock_check",
  "part": {"part_id": 1, "name": "R 33 ohm 0805", "full_name": "R 33 ohm 0805", "ipn": null, "description": "resistor", "active": true, "web_url": "/web/part/1"},
  "identified_by": "digikey_supplier_part",
  "manufacturer_part": {"manufacturer_part_id": 1, "manufacturer_part_number": "RMCF0805FT33R0", "manufacturer": {...}, "part": {...}, "web_url": null},
  "supplier_part": {"supplier_part_id": 1, "sku": "RMCF0805FT33R0CT-ND", "supplier": {...}, "part": {...}, "manufacturer_part": {...}, "active": true, "web_url": "/web/purchasing/supplier-part/1"},
  "blocked_reason": null,
  "offer_receive": false,
  "missing_permissions": [],
  "stock_check": {
    "candidates": [
      {
        "stock_item": {"stock_item_id": 1, "quantity": 100, "location": {"location_id": 1, "pathstring": "Shelf A"}, "batch": "E2243101460", "part_id": 1, "web_url": "/web/stock/item/1"},
        "received_from_this_bag": true,
        "received_at": "2026-11-30T05:44:46.615300",
        "delete_on_deplete": true
      }
    ],
    "suggested_stock_item_id": 1,
    "candidates_truncated": false,
    "label_quantity": 100,
    "blocked_reason": null
  },
  "part_check": null
}
```

| Key | Meaning |
|---|---|
| `mode` | The `check_mode` sent. |
| `part`, `manufacturer_part`, `supplier_part` | The identified part and the records that identified it; `supplier_part` is null when the MPN and manufacturer did. |
| `identified_by` | `digikey_supplier_part` or `manufacturer_part_number`; null when not checkable. |
| `blocked_reason` | Why this bag cannot be checked, or null. Apply is refused while it is set. |
| `offer_receive` | True for a part that does not exist yet. |
| `missing_permissions` | `["stock.change"]` for a stock check or `["part.change"]` for a part check when the user lacks it. The plan is still shown; Apply is refused. |
| `stock_check`, `part_check` | The plan of the mode; the other is null. Both are null when not checkable. |

### Stock check plan

- `candidates`: the countable stock items of the part (in stock, not serialized), the bag's own first, at most 50 (`candidates_truncated` then true). `received_from_this_bag` marks the stock items BinGoblin received this very bag into (the prepack license plate, or picked DigiKey number + lot + label quantity + sales order), with `received_at`.
- `suggested_stock_item_id`: the bag's own stock item when exactly one is on this part; otherwise null and the user picks.
- `label_quantity`: the quantity printed on the label, or null. The page never fills the count with it on its own: it offers a *Use label quantity* button, because the label says what the bag held when it shipped, not what is left.
- `delete_on_deplete`: InvenTree deletes such an item when its quantity reaches 0, so a count of 0 is refused for it.

### Part check plan

```json
{
  "parameters": [
    {
      "digikey_parameter_id": 2085,
      "digikey_name": "Resistance",
      "digikey_value": "33 Ohms",
      "resolution": "name_match",
      "template": {"parameter_template_id": 1, "name": "resistance", "units": "ohm", "description": "", "checkbox": false, "choices": [], "model_type": null},
      "remembered_choice": null,
      "value": "33",
      "will_fill": true,
      "skip_reason": null,
      "status": "reformat",
      "current_value": "33 Ohms",
      "ticked_by_default": true
    },
    {
      "digikey_parameter_id": 3,
      "digikey_name": "Tolerance",
      "digikey_value": "±1%",
      "resolution": "name_match",
      "template": {"parameter_template_id": 2, "name": "Tolerance", "units": "", ...},
      "remembered_choice": null,
      "value": "±1%",
      "will_fill": true,
      "skip_reason": null,
      "status": "different",
      "current_value": "±5%",
      "ticked_by_default": false
    },
    {
      "digikey_parameter_id": 2,
      "digikey_name": "Power (Watts)",
      "digikey_value": "0.125W, 1/8W",
      "resolution": "unmatched",
      "template": null,
      "remembered_choice": null,
      "value": null,
      "will_fill": false,
      "skip_reason": "No parameter template is named \"Power (Watts)\"; map it to one, or skip it.",
      "status": "no_template",
      "current_value": null,
      "ticked_by_default": false
    }
  ],
  "photo": {
    "status": "add",
    "current_image_url": null,
    "digikey_photo_url": "https://mm.digikey.com/Volume0/opasdata/d220001/medias/images/639/0805-RMCF-Series.jpg",
    "ticked_by_default": true,
    "reason": null
  }
}
```

Each parameter row is a receive plan parameter (receive.md, *Parameters*): the template and value are decided exactly as for a new part (category templates first, one template per quantity; see receive.md, *One template per quantity*; the same value rules). Three keys are added:

| `status` | Meaning | `ticked_by_default` |
|---|---|---|
| `fill` | The part has no value for this template, or an empty one. | true |
| `same` | The part already has DigiKey's value, in the same text. Nothing to write. | false |
| `reformat` | The same value in other text: for a template with units the same number (InvenTree's `data_numeric`, else the text as InvenTree reads it, else as BinGoblin reads a DigiKey value such as `33 Ohms` or `4.7 kOhms`); a checkbox spelled differently. Writing changes only the text, to what BinGoblin stores today. This is what parts received before 0.4.1 with doubled units ("33 Ohms ohm") need. | true |
| `different` | Another value: another number, text neither InvenTree nor BinGoblin reads as a number, another truth value, or other text. | false |
| `no_value` | DigiKey's value cannot be stored for certain (`skip_reason`). | false |
| `no_template` | No template; the card offers the template picker, as for Receive. | false |

`current_value` is the part's stored text, or null. `same_quantity_held_in` names another template of the part that already holds this quantity (say "Package" for a `fill` of "Package / Case"); such a `fill` is not ticked by default, so a part check never adds the same quantity twice unless the user ticks it. Merge the two in Settings › Duplicate parameters ([duplicate-parameters.md](duplicate-parameters.md)). `ticked_by_default` is the page's starting tick; only what is sent in `parameter_selections` is ever written.

`photo.status`:

| Status | Meaning | `ticked_by_default` |
|---|---|---|
| `add` | The part has no image; DigiKey's photo can become it. | true |
| `replace` | The part has an image (`current_image_url`); DigiKey's photo can replace it. The old image file is left in InvenTree's media folder. | false |
| `unavailable` | No photo can be added (`reason`): the setting **Add product photos to parts** (`DOWNLOAD_PART_PHOTOS`) is off, DigiKey has no photo, or its URL is not https on an allowed host (`mm.digikey.com`). | false |

## 2. `POST stock-check/`

Request: the identify request of the scan (`barcode` or `supplier` + `supplier_sku`, and every answer the card sent), plus:

| Field | Required | Meaning |
|---|---|---|
| `stock_item_id` | yes | One of `stock_check.candidates`. |
| `counted_quantity` | yes | The pieces counted: a whole number, 0 or more. |
| `check_id` | recommended | A fresh UUID per submission, kept across retries of it (at most 100 characters). |
| `expected_part_id` | recommended | `check_plan.part.part_id` as shown; a bag that now identifies as another part is refused. |

The server decodes the scan again, asks DigiKey again and builds the plan again inside one transaction that locks the plugin's row; nothing the client sends about the part is trusted. The count goes through InvenTree's own `StockItem.stocktake`, which records a **Stock counted** tracking entry (also when the count equals the quantity) and stamps the stocktake date and user. The entry's note says *Counted by the BinGoblin plugin (bingoblin) for &lt;user&gt;* with the bag's label details and the quantity before. The check is recorded in the stock item's metadata under `bingoblin_stock_checks`.

A check resolves a label-versus-DigiKey conflict exactly as a receive does: the request carries `identity_conflict_resolutions` (see [identify.md](identify.md#resolving-identity_conflict)), `check_plan` is only checkable once every conflict has a valid choice, and the server checks the choices again. The chosen values are recorded with the check, `[{field, conflict_kind, label_value, digikey_values, choice, chosen_value, bag_checked, resolved_by_username, resolved_at}]`: in the stock check record and `count.identity_conflict_resolutions` (also on a replayed `check_id`), and on the stock count's tracking note.

```json
{
  "outcome": "counted",
  "message": "Counted 85 × R 33 ohm 0805 in Shelf A (stock item 1): was 100, now 85.",
  "identify": {"...": "the identify response, with check_plan"},
  "count": {
    "stock_item": {"stock_item_id": 1, "quantity": 85, "location": {"location_id": 1, "pathstring": "Shelf A"}, "batch": "E2243101460", "part_id": 1, "web_url": "/web/stock/item/1"},
    "quantity_before": 100,
    "quantity_after": 85,
    "checked_at": "2026-11-30T05:44:46.666025",
    "checked_by_username": "testuser",
    "identity_conflict_resolutions": []
  },
  "notices": []
}
```

## 3. `POST part-check/`

Request: the identify request of the scan (with any `parameter_template_choices` picked on the card), plus:

| Field | Required | Meaning |
|---|---|---|
| `parameter_selections` | no | At most 200 `{parameter_template_id, expected_current_value}`: the ticked rows, with the `current_value` the user saw (null for none). |
| `photo_action` | no | `"add"` or `"replace"` when the photo was ticked; must equal `photo.status`. |
| `category_parameter_values`, `leave_missing_parameters_empty` | no | As for a receive: values typed for the category templates the part lacks, and "leave the rest empty". |
| `check_id`, `expected_part_id` | recommended | As for a stock check. |

Only ticked rows whose status is `fill`, `reformat` or `different` are written, and only while the part's value is still `expected_current_value`; otherwise the row is listed in `parameters_not_changed` with the reason "changed since it was shown". A selection for a template DigiKey does not fill is ignored with a notice. Each parameter is written in its own savepoint, so a value InvenTree refuses skips only that row. Template picks are remembered, as on a receive. The photo is downloaded after the commit with the same safety rules as a receive (https, allowed host, size limit, re-encoded), and only while the part's image state is still what was ticked; a photo problem is a notice and never undoes the parameters. The check is recorded in the part's metadata under `bingoblin_part_checks`, with the label-versus-DigiKey choices it was made with; the response's `identity_conflict_resolutions` lists them (`[]` when there were none).

```json
{
  "outcome": "checked",
  "message": "Checked R 33 ohm 0805 (part 1): 2 parameters changed, photo added.",
  "identify": {"...": "the identify response, with check_plan"},
  "part": {"part_id": 1, "name": "R 33 ohm 0805", "full_name": "R 33 ohm 0805", ...},
  "parameters_changed": [
    {"digikey_parameter_id": 2085, "digikey_name": "Resistance", "template": {"parameter_template_id": 1, "name": "resistance"}, "value": "33", "value_before": "33 Ohms", "status": "reformat"},
    {"digikey_parameter_id": 174, "digikey_name": "Composition", "template": {"parameter_template_id": 3, "name": "Composition"}, "value": "Thick Film", "value_before": null, "status": "fill"}
  ],
  "parameters_not_changed": [],
  "photo_action": "add",
  "photo_attached": true,
  "identity_conflict_resolutions": [],
  "notices": []
}
```

**Category parameters.** `part_check.category_parameters` has the shape of a receive's (see [receive.md](receive.md), *Category parameters*), for every template of the part's category the part has no value for. A `fill` row fills its template only while ticked. A proposal (category default, or DigiKey's value for a part checked from a non-DigiKey label) is written only when its template id is in `parameter_selections` (with `expected_current_value: null`); the page selects every proposal its input still shows. While a template has no value and `leave_missing_parameters_empty` is not set, Apply answers `category_parameters_missing`; a value the template cannot take answers `category_parameter_values_invalid`; both carry `category_parameter_errors: [{parameter_template_id, name, error}]` and write nothing. A `checked` answer lists `category_parameters: [{parameter_template_id, name, source, value}]`, also recorded with the check.

`parameters_not_changed[]` rows are `{digikey_parameter_id, digikey_name, template, current_value, value, reason}`.

**Prices.** A `counted` or `checked` answer also carries `supplier_prices: [{supplier_part_id, sku, outcome, message, prices}]`: the supplier's price breaks for the bag's existing supplier part, saved inside the check's transaction when the user has `purchase_order.add` and `purchase_order.delete` (see [pricing.md](pricing.md)). `[]` when the bag has no supplier part in InvenTree.

## Outcomes and HTTP status

Both endpoints answer 200 with an `outcome`; 400 only for a malformed body or an unsupported label, 401 for an anonymous request. Every refusal writes nothing.

| Outcome | Meaning |
|---|---|
| `counted` | Stock check written. |
| `checked` | Part check written (possibly with 0 parameters changed). |
| `not_checkable` | No plan (DigiKey error, open question), or `blocked_reason`, or the part is not `expected_part_id`. `identify` carries the fresh answer. |
| `stock_item_invalid` | No stock item sent, or not a candidate. |
| `quantity_invalid` | The count is missing, not a whole number >= 0, or 0 on a `delete_on_deplete` item. Checked before DigiKey is asked. |
| `permission_denied` | `missing_permissions` lists `stock.change` or `part.change`. Checked before DigiKey is asked. |
| `category_parameters_missing` | Part check: a template of the part's category is still empty and "leave the rest empty" was not ticked. |
| `category_parameter_values_invalid` | Part check: a typed value is not valid for its template. |
| `check_failed` | InvenTree refused to save, or the `check_id` already checked another scan or belongs to another user. |

## Retries

A submission whose `check_id` already wrote, for the same user and the same `raw_barcode`, answers with what it wrote (`identify: null`, a notice saying so) and writes nothing; it is looked for before DigiKey is asked and again under the lock. The page keeps the id until an answer arrives, so a lost answer is retried safely; a later submission on the same card gets a new id.

## Reuse

`checking/part_check.py` builds and applies its plan from a `Part` and a verified DigiKey product, not from a scan, so a later part-page button or bulk check can use the same rules; `checking/stock_check.py` needs the part and the scanned label (to find the bag's own stock item). One DigiKey lookup is made per identify and per Apply, through the same cache and rate limits as Receive.
