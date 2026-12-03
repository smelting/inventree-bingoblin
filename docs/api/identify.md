# Identify API: look up a scanned label

This is the contract between the plugin backend and the receiving page.

All endpoints sit under `/plugin/bingoblin/`, need a signed-in InvenTree user (anonymous requests get 401) and speak JSON. Send the CSRF token the same way as for `/scan/`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/plugin/bingoblin/scan/` | Decode only, no DigiKey call. |
| POST | `/plugin/bingoblin/identify/` | Decode, look the part up at its supplier (DigiKey, LCSC or Mouser) or search a typed MPN at every configured supplier, and match it to InvenTree. |
| GET | `/plugin/bingoblin/remembered-manufacturers/` | List remembered manufacturer choices of every supplier. |
| DELETE | `/plugin/bingoblin/remembered-manufacturers/<digikey_manufacturer_id>/[?supplier=LCSC]` | Forget one remembered choice. |
| POST | `/plugin/bingoblin/stock-check/`, `/plugin/bingoblin/part-check/` | Check mode writes; see [check.md](check.md). |

## How the page uses `/identify/`

`/identify/` is stateless. Every call runs the whole check again: it decodes the scan, looks it up at DigiKey, and matches the result to InvenTree. When the response asks the user something, the page sends the **same scan input again** with the user's answer added. Answers pile up: once the user has picked a DigiKey candidate and then a manufacturer, the third request carries the scan, the candidate key and the manufacturer choice.

The server never trusts the page. It decodes the scan itself, so the page cannot declare a garbled scan good. Every answer is checked against the fresh lookup and the current InvenTree data. An answer that does not fit (a stale candidate key, or a company that is not among the options) is ignored, listed in `rejected_choices` with a reason, and the question is asked again.

## Request

```json
{
  "barcode": "<the scanner input, exactly as for /scan/>",
  "typed_manufacturer_part_number": "RMCF0805FT51R0",
  "digikey_candidate_key": "4878|BAT54|4878-BAT54TR-ND|4878-BAT54CT-ND|4878-BAT54DKR-ND",
  "narrow_by_manufacturer_name": "diotec",
  "manufacturer_choice": {"company_id": 14},
  "manufacturer_part_choice": 56
}
```

| Field | Required | Meaning |
|---|---|---|
| `barcode` | one of `barcode`, `supplier` + `supplier_sku`, or `manufacturer_part_number` | The same input `/scan/` takes. With `supplier` (`"DigiKey"`, `"Mouser"`, `"LCSC"`) and `supplier_sku`, a hand-typed part number is used instead. With `manufacturer_part_number` (at most 100 characters), the typed MPN is searched at every configured supplier; see [Manufacturer part number search](#manufacturer-part-number-search). |
| `typed_manufacturer_part_number` | no | The MPN the user typed after `digikey_not_found`. It is used only when DigiKey does not know the label's part number, or the label has none. If the label also has an MPN, the two must match exactly, or the result is `identity_conflict`. Characters an MPN cannot contain give a 400. |
| `digikey_candidate_key` | no | `candidates[].candidate_key` from `choose_digikey_candidate`. It is valid only if the fresh lookup offers the same candidate. |
| `narrow_by_manufacturer_name` | no | Narrows `too_many_matches`. It keeps exact matches whose DigiKey manufacturer name contains this text (case-insensitive), and applies only when there are more than 5 exact matches. |
| `identity_conflict_resolutions` | no | Answers `identity_conflict`: a list (at most 10) with one `{"conflict_kind", "choice", "value", "bag_checked"}` per `identity_conflicts[]` entry. See [Resolving `identity_conflict`](#resolving-identity_conflict). A typed value with characters an MPN cannot contain gives a 400. |
| `manufacturer_choice` | no | Answers `choose_manufacturer`: either `{"company_id": <id from manufacturer.options>}` or `{"new_manufacturer": true}` (only when `manufacturer.new_manufacturer_allowed`). Sending both, or neither, gives a 400. |
| `manufacturer_part_choice` | no | Answers `choose_existing_part`: a `manufacturer_part_id` from `inventree.matched_parts`. |
| `check_mode` | no | `"stock_check"` or `"part_check"`: also answer `check_plan`, what a check of this bag would do. See [check.md](check.md), section 1. Null or absent: `check_plan` is null. |
| `part_category_id`, `category_parameter_values`, `leave_missing_parameters_empty` | no | The category picked on the card and the values typed for its parameter templates: the plan's `category_parameters` is then that category's. See [receive.md](receive.md), *Category parameters*. |
| `mpn_manufacturer_key`, `mpn_data_source_key`, `mpn_typed_manufacturer_name`, `mpn_supplier_part_keys` | no | Answers to a manufacturer part number search. See [Manufacturer part number search](#manufacturer-part-number-search). |
| `digikey_variant_product_number`, `parameter_template_choices` | no | Answers to the receive plan's questions (which DigiKey variant the bag is; which InvenTree parameter template each unmatched DigiKey parameter of a new part fills). See [receive.md](receive.md), section 1. |

Blank strings and `null` mean "not sent".

### HTTP status

| Status | When |
|---|---|
| 200 | Every outcome below, including every DigiKey failure. The plugin never answers 500 for a DigiKey problem. |
| 400 | A malformed request (`{"field": ["message"]}`, DRF style), or input that is not a supported label: `{"error": "<operator text>", "raw_barcode": "<what was sent>"}`, the same as `/scan/`. A short one-dimensional code (letters, digits and `-` only, at most 40 characters, such as an LCSC reel code `X10000001` or `AL100001`) is never read as a part number: the error says "This barcode is not a supplier label; type the part number (e.g. LCSC C-number) instead", and the body adds `"not_a_supplier_label": true` and `"suggested_manual_supplier"`, `"LCSC"` for an LCSC reel code (`X` and 8 digits, `AL` and 6 digits), else null. The page then offers the manual entry with that supplier preselected. A DigiKey `-ND` part number is still read as before. |
| 401 / 403 | Not signed in. |

## Response

Every 200 response has all of these top-level keys. A section that does not apply is `null` (an object) or `[]` (a list); no key is ever missing.

| Key | Type | Content |
|---|---|---|
| `outcome` | string | One of the outcomes below. The page switches on this. |
| `message` | string | One operator sentence for the outcome, ready to show. |
| `label` | object | The server's decode, the same shape as `/scan/`'s `label`. |
| `digikey` | object or null | The DigiKey lookup. `null` when no lookup ran or it failed. |
| `identity_conflicts` | list | Label versus DigiKey disagreements, each showing both values. After they are resolved, they stay listed, each with its `resolution`. |
| `lifecycle_notices` | list of strings | For example `DigiKey lists Stackpole Electronics Inc RMCF0805FT33R0 as "Obsolete".`. Informational only. |
| `manufacturer` | object or null | Which InvenTree manufacturer this is. Present once DigiKey verified the part. |
| `inventree` | object or null | Matching InvenTree parts, supplier parts and the DigiKey supplier company. Present once DigiKey verified the part. |
| `inventree_conflicts` | list | InvenTree supplier parts that disagree with DigiKey, each showing both sides. |
| `notices` | list of strings | Things the user should know that do not block, for example that a label's DigiKey part number has been renamed. |
| `rejected_choices` | list | Answers that were sent but not used: `{"choice", "sent_value", "message"}`. `choice` is one of `typed_manufacturer_part_number`, `digikey_candidate_key`, `identity_conflict_resolutions` (one entry per rejected row, `sent_value` like `manufacturer_part_number_differs: label "X"`), `narrow_by_manufacturer_name`, `manufacturer_choice`, `manufacturer_part_choice`, `digikey_variant_product_number`, `parameter_template_choices`, `mpn_manufacturer_key`, `mpn_data_source_key`, `mpn_typed_manufacturer_name`, `mpn_supplier_part_keys` (one entry per rejected key) (the first two of these are in [receive.md](receive.md); a rejected parameter pick has the DigiKey ParameterId as `sent_value`, one entry per pick). |
| `receive_plan`, `check_plan` | object or null | What a receive would write ([receive.md](receive.md)) and, with `check_mode`, what a check would do ([check.md](check.md)). |
| `digikey_error` | object or null | Set for the `digikey_*` failure outcomes: `error_type`, `error_text` (no credentials or tokens, ever), `http_status` (null when no HTTP answer arrived, or when the answer could not be read), `request_id`, `retry_after_seconds`. |
| `mpn_search` | object or null | Set only for a manufacturer part number search: what every supplier answered, the manufacturers found and the user's picks. See [Manufacturer part number search](#manufacturer-part-number-search). |
| `rate_limit` | object or null | DigiKey's limit headers from the last call: `daily_limit`, `daily_remaining`, `burst_limit_per_minute`, `burst_remaining`, `retry_after_seconds`. Any of them can be null. |

### Outcomes

The outcome decides what the page shows. Those marked **blocks** must not lead to receiving. Those marked **asks** wait for the user's answer, which goes into the next request.

| `outcome` | Kind | What the page does |
|---|---|---|
| `refused_garbled_scan` | blocks | Ask for a rescan. Nothing was looked up. |
| `nothing_to_look_up` | blocks | The label has neither a DigiKey part number nor an MPN. Ask for a rescan, or for manual entry. |
| `supplier_not_supported` | blocks | A label of a supplier BinGoblin does not look up. DigiKey, LCSC and Mouser labels never get it. |
| `credentials_not_set` | blocks | Show `message` exactly: "DigiKey API credentials are not set — add them in Admin Center > Plugins > BinGoblin". |
| `digikey_authentication_failed` | blocks | DigiKey refused the client ID or secret. |
| `digikey_rate_limited` | blocks | Show `message`, which includes DigiKey's wait time when it sent one. |
| `digikey_unreachable` | blocks | Network error or timeout (10 s). Offer to retry. |
| `digikey_server_error` | blocks | DigiKey 5xx. Offer to retry. |
| `digikey_request_rejected` | blocks | DigiKey rejected the request as invalid (a 4xx other than 401, 403, 404 and 429). |
| `digikey_malformed_response` | blocks | DigiKey answered with something unreadable, so nothing was verified. |
| `lcsc_lookups_off` | blocks | An LCSC label while the `LCSC_LOOKUPS` setting is off. Nothing was asked. |
| `lcsc_rate_limited` | blocks | BinGoblin's own LCSC limit (30 lookups a minute), or LCSC answered 429. Offer to retry. |
| `lcsc_unreachable` | blocks | Network error or timeout (10 s). Offer to retry. |
| `lcsc_server_error` | blocks | LCSC answered with an HTTP error. Offer to retry. |
| `lcsc_malformed_response` | blocks | LCSC answered with something unreadable, or for another part number, so nothing was verified. |
| `lcsc_not_found` | blocks | LCSC has no part with this C-number. LCSC cannot be searched by MPN, so nothing else is asked. |
| `mouser_lookups_off` | blocks | A Mouser label while the `MOUSER_LOOKUPS` setting is off. Nothing was asked. |
| `mouser_api_key_not_set` | blocks | No `MOUSER_SEARCH_API_KEY` is set. Nothing was asked. |
| `mouser_authentication_failed` | blocks | Mouser refused the API key. |
| `mouser_rate_limited` | blocks | BinGoblin's own Mouser limits (30 lookups a minute, 1,000 a day), or Mouser reported a limit. Offer to retry later. |
| `mouser_unreachable` | blocks | Network error or timeout (15 s). Offer to retry. |
| `mouser_server_error` | blocks | Mouser answered with an HTTP error. Offer to retry. |
| `mouser_request_rejected` | blocks | Mouser reported an error other than a key or limit problem. |
| `mouser_malformed_response` | blocks | Mouser answered with something unreadable, so nothing was verified. |
| `mouser_not_found` | asks | Mouser has no part with exactly this MPN (or typed Mouser part number). `digikey.manual_mpn_entry_offered` is true: ask for the MPN from the bag and send it as `typed_manufacturer_part_number`. |
| `ti_no_digikey_match` | blocks | A TI 2D label whose TI part number (1P) DigiKey does not list exactly, made by Texas Instruments. `message` says so and names any other manufacturer DigiKey lists it by. Nothing is received; the label's lot, date code and ship trace code stay on the card. See [TI 2D labels](#ti-2d-labels). |
| `mpn_search_choose_manufacturer` | asks | A typed MPN belongs to several manufacturers, or to one while a supplier failed or cut its list short. Show `mpn_search.manufacturers` with nothing preselected; send the picked `key` as `mpn_manufacturer_key`. |
| `mpn_search_no_match` | asks | No configured supplier and no InvenTree part has exactly this MPN. Ask for the manufacturer on the bag (`mpn_typed_manufacturer_name`), or offer typing a supplier part number instead. |
| `digikey_not_found` | asks | `digikey.manual_mpn_entry_offered` is true. Ask the user to type the MPN from the bag, then send it as `typed_manufacturer_part_number`. |
| `choose_digikey_candidate` | asks | Show `digikey.candidates` (up to 5) and send the chosen `candidate_key`. If `digikey.candidate_list_may_be_incomplete` is true, the search was cut short and the right part may be missing, so offer a rescan or manual MPN as well. |
| `too_many_matches` | asks | `digikey.exact_match_count` is above 5. Show `digikey.exact_match_manufacturer_names` and send the user's text as `narrow_by_manufacturer_name`. |
| `identity_conflict` | blocks until resolved | Show each `identity_conflicts[]` entry with both values and let the user choose per row; send the choices as `identity_conflict_resolutions`. |
| `digikey_supplier_company_unclear` | blocks | Several InvenTree suppliers look like DigiKey (listed in `inventree.unclear_digikey_suppliers`), or the configured company is no longer a supplier. An admin sets "DigiKey supplier company" in the plugin settings. |
| `inventree_conflict` | blocks | Show each `inventree_conflicts[]` entry with both sides. An InvenTree DigiKey supplier part with this part number names another MPN or manufacturer. |
| `choose_manufacturer` | asks | Show `manufacturer.options` (similar names first, flagged `is_similar`) and, if `manufacturer.new_manufacturer_allowed`, a "new manufacturer" choice. Send `manufacturer_choice`. Nothing is preselected. |
| `choose_existing_part` | asks | Show `inventree.matched_parts` and send the chosen `manufacturer_part_id` as `manufacturer_part_choice`. |
| `add_stock_to_existing_part` | final | The stock goes to `inventree.chosen_part`. Writing it is described in [receive.md](receive.md). |
| `new_part` | final | No InvenTree part has this manufacturer and MPN. Creating it is described in [receive.md](receive.md). |

### The `digikey` section

| Key | Meaning |
|---|---|
| `verified` | True only when the identity is certain. True for `add_stock_to_existing_part`, `new_part`, `choose_manufacturer`, `choose_existing_part`, `inventree_conflict` and `digikey_supplier_company_unclear`. |
| `looked_up_by`, `looked_up_value` | `digikey_part_number` or `manufacturer_part_number`, and the value sent to DigiKey last. |
| `explanation` | What the DigiKey check found, in one sentence. |
| `label_sku_unknown_to_digikey` | The label's DigiKey part number when DigiKey answered "not found" for it. Otherwise null. |
| `searched_manufacturer_part_number`, `searched_manufacturer_part_number_source` | The MPN that was searched, and where it came from: `label` or `typed_by_user`. |
| `manual_mpn_entry_offered` | True exactly for `digikey_not_found`. |
| `product` | The verified, or conflicting, DigiKey product (fields below). |
| `matched_digikey_product_number`, `matched_package_type_name` | The DigiKey variant the label's part number matched. Null when the part was verified by MPN. |
| `candidates` | For `choose_digikey_candidate`: product objects, each with an added `candidate_key`. |
| `exact_match_count` | The number of DigiKey products whose MPN equals the searched MPN exactly. Null when no MPN search ran. |
| `exact_match_manufacturer_names` | Their distinct DigiKey manufacturer names. |
| `candidate_list_may_be_incomplete` | DigiKey had more results than it returned, so an exact match may be missing. |
| `supplier_prices` | The matched SKU's price breaks, `{currency, breaks: [{quantity, unit_price}]}`, or null. See [pricing.md](pricing.md). |
| `resolved_by_user` | True when the identity is verified only because the user resolved every label-versus-DigiKey conflict. |

A product is `{manufacturer_name, digikey_manufacturer_id, manufacturer_part_number, product_description, detailed_description, datasheet_url, product_url, product_status, is_discontinued, is_end_of_life, date_last_buy_chance, digikey_product_numbers: [{digikey_product_number, package_type_name}]}`.

The `candidate_key` is opaque: send it back unchanged. It joins the DigiKey manufacturer ID, the MPN and every DigiKey part number of the product, so two product families with the same MPN from the same manufacturer get different keys.

### The `manufacturer` section

| Key | Meaning |
|---|---|
| `resolution` | How the manufacturer was decided. `exact_name_match` means the DigiKey name equals an InvenTree manufacturer's name exactly (trimmed, case-sensitive). `matched_by_remembered_choice` means an earlier pick for this DigiKey manufacturer ID was applied; show it labelled, using `remembered_choice`. `user_pick` means this request's `manufacturer_choice` was used. `new_manufacturer` means the user chose a new manufacturer. `unresolved` means it is not decided yet, either because the user is being asked or because a conflict blocked before the manufacturer was resolved. |
| `company` | The InvenTree company, or null. |
| `remembered_choice` | For `matched_by_remembered_choice`: `{digikey_manufacturer_id, digikey_manufacturer_name, company_id, chosen_by_username, chosen_at}`. `digikey_manufacturer_name` is the DigiKey name as it was when the choice was made. |
| `options` | For `choose_manufacturer`: `{company, similarity (0..1), is_similar, is_exact_name_match}`, best match first. With several exact-name companies, only those are offered and `is_exact_name_match` is true. |
| `new_manufacturer_allowed` | False when several InvenTree companies have exactly DigiKey's name. The user must pick one of them. |

A company is `{company_id, name, description, website, is_manufacturer, is_supplier, active, web_url}`. A part is `{part_id, name, full_name, ipn, description, active, web_url}`. A manufacturer part is `{manufacturer_part_id, manufacturer_part_number, manufacturer, part, web_url}`. A supplier part is `{supplier_part_id, sku, supplier, part, manufacturer_part (or null), active, web_url}`. `web_url` is a path in the InvenTree web UI, or null. Inactive companies and parts are included, with `active: false`.

### The `inventree` section

| Key | Meaning |
|---|---|
| `matched_parts` | Manufacturer parts of the resolved manufacturer whose MPN equals DigiKey's exactly. |
| `chosen_part` | The manufacturer part the stock goes to (`add_stock_to_existing_part`). |
| `same_manufacturer_part_number_under_other_manufacturers` | Manufacturer parts with the same MPN under other manufacturers. This is informational only and is never matched. |
| `digikey_supplier` | The InvenTree supplier company that is DigiKey, or null when there is none. When it is null, the supplier part check is skipped and a notice says so. |
| `digikey_supplier_parts` | Supplier parts of that company whose SKU is the label's DigiKey part number, or any DigiKey part number of the product. |
| `unclear_digikey_suppliers` | For `digikey_supplier_company_unclear`. |

An `inventree_conflicts[]` entry is `{kind, supplier_part, inventree_manufacturer_name, inventree_manufacturer_part_number, digikey_manufacturer_name, digikey_manufacturer_part_number, message}`. `kind` is one of:

- `supplier_part_manufacturer_part_number_differs`
- `supplier_part_manufacturer_differs`
- `supplier_part_has_no_manufacturer_part`

An `identity_conflicts[]` entry is `{kind, field, label_value, digikey_values, message, is_serious, needs_bag_check_confirmation, allows_typed_value, packaging_variant, resolution}`.

- `kind` is `sku_not_among_product_variations` (`field` `digikey_part_number`) or `manufacturer_part_number_differs` (`field` `manufacturer_part_number`).
- `is_serious` and `needs_bag_check_confirmation` are true for the MPN: the two values may be different components.
- `allows_typed_value` is true for the MPN only.
- `packaging_variant` is set when the label's DigiKey part number and one DigiKey lists are the same part in another packaging, else null: `{explanation, label_packaging, digikey_part_number, digikey_packaging, usual_choice: "label"}`. See the rule below.
- `resolution` is `{choice, chosen_value, bag_checked}` once the server accepted a choice for the row, else null.

### Resolving `identity_conflict`

Send `identity_conflict_resolutions` with one entry per conflict, together with every earlier answer, and keep sending it with every later answer (and with the receive or check). The server checks each entry against the conflicts of its own fresh lookup:

| `choice` | `value` must be | Allowed for |
|---|---|---|
| `label` | exactly the conflict's `label_value` | every conflict |
| `digikey` | exactly one of the conflict's `digikey_values` | every conflict |
| `typed` | a non-blank MPN (same character rule as `typed_manufacturer_part_number`) | `allows_typed_value` only |

A row with `needs_bag_check_confirmation` also needs `"bag_checked": true` (the user ticked "I checked the bag and the part is <value>"). An entry that breaks a rule, names a conflict the lookup does not have, or repeats a row is listed in `rejected_choices`, and its row stays open. Nothing is ever chosen for the user.

Only when every row is resolved does the outcome go on as for a verified label (`new_part`, `choose_manufacturer`, …), with `digikey.verified` and `digikey.resolved_by_user` true and DigiKey's product as the source of the product data:

- DigiKey part number, `label`: the DigiKey supplier part gets the label's number (what was bought); its packaging comes from the label number's suffix. `digikey`: the supplier part uses the chosen DigiKey number.
- MPN: the part and manufacturer part get the chosen MPN; description, parameters and photo come from DigiKey's product.

A `notices` line says which of these applied. The choices are recorded with what is written (see [receive.md](receive.md) and [check.md](check.md)).

**Packaging variant rule.** A DigiKey part number of the form `<base>-<code>-ND` with a known packaging code (`1` Cut Tape, `2` Tape & Reel, `6` Digi-Reel) is a packaging variant of a DigiKey-listed number when both have the same base and a different known code, and the label's MPN is exactly DigiKey's MPN. Example: the label's `296-15799-1-ND` (Cut Tape) against DigiKey's only listed `296-15799-2-ND` (Tape & Reel) for an obsolete TPS72325DBVT.

## Examples

The examples below were produced by the plugin's code from the recorded DigiKey responses in `bingoblin/tests/digikey_api_responses/`. The first is complete. The others replace `label` and repeated objects with `"…"`.

### `add_stock_to_existing_part` (complete)

Request: `{"barcode": "<scan of RMCF0805FT33R0CT-ND>"}`. The InvenTree company is named "Stackpole Electronics Inc" and has a manufacturer part RMCF0805FT33R0.

```json
{
  "outcome": "add_stock_to_existing_part",
  "message": "Stackpole Electronics Inc RMCF0805FT33R0 is InvenTree part \"R 33R 0805\": the stock is added to it.",
  "label": {
    "raw_barcode": "[)>06PRMCF0805FT33R0CT-ND1PRMCF0805FT33R030PRMCF0805FT33R0CT-NDK1K1000000110K2000000029D22501TE224310146011K14LTWQ10011ZPICK12Z100000613Z99999920Z00000000000000000000000000000000000000000000000000000000000000000000000",
    "supplier": "DigiKey",
    "barcode_format": "iso15434_separators_lost",
    "supplier_sku": "RMCF0805FT33R0CT-ND",
    "manufacturer_part_number": "RMCF0805FT33R0",
    "manufacturer_name": null,
    "quantity": 100,
    "lot_code": "E2243101460",
    "date_code": "2250",
    "country_of_origin": "TW",
    "customer_part_number": null,
    "customer_purchase_order": null,
    "supplier_sales_order": null,
    "supplier_invoice": null,
    "data_identifier_fields": [],
    "warnings": [
      "The scanner delivered this DataMatrix without its field separators, so fields were recovered by DigiKey label structure. Configure the scanner to transmit GS (ASCII 29) to remove this uncertainty."
    ],
    "scan_is_garbled": false
  },
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "product_description": "RES 33 OHM 1% 1/8W 0805",
      "detailed_description": "33 Ohms ±1% 0.125W, 1/8W Chip Resistor 0805 (2012 Metric) Automotive AEC-Q200 Thick Film",
      "datasheet_url": "https://www.seielect.com/catalog/SEI-RMCF_RMCP.pdf",
      "product_url": "https://www.digikey.com/en/products/detail/stackpole-electronics-inc/RMCF0805FT33R0/1760586",
      "product_status": "Active",
      "is_discontinued": false,
      "is_end_of_life": false,
      "date_last_buy_chance": null,
      "digikey_product_numbers": [
        {
          "digikey_product_number": "RMCF0805FT33R0TR-ND",
          "package_type_name": "Tape & Reel (TR)"
        },
        {
          "digikey_product_number": "RMCF0805FT33R0CT-ND",
          "package_type_name": "Cut Tape (CT)"
        },
        {
          "digikey_product_number": "RMCF0805FT33R0DKR-ND",
          "package_type_name": "Digi-Reel®"
        }
      ]
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "exact_name_match",
    "company": {
      "company_id": 12,
      "name": "Stackpole Electronics Inc",
      "description": "",
      "website": "",
      "is_manufacturer": true,
      "is_supplier": false,
      "active": true,
      "web_url": "/web/company/12/"
    },
    "remembered_choice": null,
    "options": [],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [
      {
        "manufacturer_part_id": 55,
        "manufacturer_part_number": "RMCF0805FT33R0",
        "manufacturer": {
          "company_id": 12,
          "name": "Stackpole Electronics Inc",
          "description": "",
          "website": "",
          "is_manufacturer": true,
          "is_supplier": false,
          "active": true,
          "web_url": "/web/company/12/"
        },
        "part": {
          "part_id": 301,
          "name": "R 33R 0805",
          "full_name": "R 33R 0805",
          "ipn": "RES-0805-33R",
          "description": "Resistor 33 ohm 1% 0805",
          "active": true,
          "web_url": "/web/part/301/"
        },
        "web_url": "/web/manufacturer-part/55/"
      }
    ],
    "chosen_part": {
      "manufacturer_part_id": 55,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "manufacturer": {
        "company_id": 12,
        "name": "Stackpole Electronics Inc",
        "description": "",
        "website": "",
        "is_manufacturer": true,
        "is_supplier": false,
        "active": true,
        "web_url": "/web/company/12/"
      },
      "part": {
        "part_id": 301,
        "name": "R 33R 0805",
        "full_name": "R 33R 0805",
        "ipn": "RES-0805-33R",
        "description": "Resistor 33 ohm 1% 0805",
        "active": true,
        "web_url": "/web/part/301/"
      },
      "web_url": "/web/manufacturer-part/55/"
    },
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": {
      "company_id": 9000,
      "name": "DigiKey",
      "description": "",
      "website": "",
      "is_manufacturer": false,
      "is_supplier": true,
      "active": true,
      "web_url": null
    },
    "digikey_supplier_parts": [],
    "unclear_digikey_suppliers": []
  },
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

### `new_part`

```json
{
  "outcome": "new_part",
  "message": "InvenTree has no part for Stackpole Electronics Inc RMCF0805FT33R0: this is a new part.",
  "label": "…",
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "…": "…"
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "exact_name_match",
    "company": {
      "company_id": 12,
      "name": "Stackpole Electronics Inc",
      "…": "…"
    },
    "remembered_choice": null,
    "options": [],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [],
    "chosen_part": null,
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": {
      "company_id": 9000,
      "name": "DigiKey",
      "…": "…"
    },
    "digikey_supplier_parts": [],
    "unclear_digikey_suppliers": []
  },
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

### `choose_manufacturer`

InvenTree has "Stackpole" and "Vishay Dale", but no company named exactly "Stackpole Electronics Inc".

```json
{
  "outcome": "choose_manufacturer",
  "message": "No InvenTree manufacturer is named \"Stackpole Electronics Inc\" exactly. Pick the manufacturer, or choose a new one. Similar names are listed first; none was chosen.",
  "label": "…",
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "…": "…"
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "unresolved",
    "company": null,
    "remembered_choice": null,
    "options": [
      {
        "company": {
          "company_id": 14,
          "name": "Stackpole",
          "…": "…"
        },
        "similarity": 0.95,
        "is_similar": true,
        "is_exact_name_match": false
      },
      {
        "company": {
          "company_id": 15,
          "name": "Vishay Dale",
          "…": "…"
        },
        "similarity": 0.25,
        "is_similar": false,
        "is_exact_name_match": false
      }
    ],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [],
    "chosen_part": null,
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": {
      "company_id": 9000,
      "name": "DigiKey",
      "…": "…"
    },
    "digikey_supplier_parts": [],
    "unclear_digikey_suppliers": []
  },
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

The next request adds `"manufacturer_choice": {"company_id": 14}`, or `{"new_manufacturer": true}`.

### Remembered choice applied (`new_part` with `matched_by_remembered_choice`)

The same scan, after the user picked "Stackpole" for DigiKey manufacturer 738 once:

```json
{
  "outcome": "new_part",
  "message": "InvenTree has no part for Stackpole RMCF0805FT33R0: this is a new part.",
  "label": "…",
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "…": "…"
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "matched_by_remembered_choice",
    "company": {
      "company_id": 14,
      "name": "Stackpole",
      "…": "…"
    },
    "remembered_choice": {
      "digikey_manufacturer_id": 738,
      "digikey_manufacturer_name": "Stackpole Electronics Inc",
      "company_id": 14,
      "chosen_by_username": "receiver",
      "chosen_at": "2026-11-28T09:00:00+00:00"
    },
    "options": [],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [],
    "chosen_part": null,
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": {
      "company_id": 9000,
      "name": "DigiKey",
      "…": "…"
    },
    "digikey_supplier_parts": [],
    "unclear_digikey_suppliers": []
  },
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

### `choose_existing_part`

```json
{
  "outcome": "choose_existing_part",
  "message": "2 InvenTree parts are Stackpole Electronics Inc RMCF0805FT33R0. Pick the one the stock goes to.",
  "label": "…",
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "…": "…"
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "exact_name_match",
    "company": {
      "company_id": 12,
      "name": "Stackpole Electronics Inc",
      "…": "…"
    },
    "remembered_choice": null,
    "options": [],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [
      {
        "manufacturer_part_id": 55,
        "manufacturer_part_number": "RMCF0805FT33R0",
        "manufacturer": {
          "company_id": 12,
          "name": "Stackpole Electronics Inc",
          "…": "…"
        },
        "part": {
          "part_id": 301,
          "name": "R 33R 0805",
          "…": "…"
        },
        "web_url": "/web/manufacturer-part/55/"
      },
      {
        "manufacturer_part_id": 56,
        "manufacturer_part_number": "RMCF0805FT33R0",
        "manufacturer": {
          "company_id": 12,
          "name": "Stackpole Electronics Inc",
          "…": "…"
        },
        "part": {
          "part_id": 302,
          "name": "R 33R 0805 (old)",
          "…": "…"
        },
        "web_url": null
      }
    ],
    "chosen_part": null,
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": {
      "company_id": 9000,
      "name": "DigiKey",
      "…": "…"
    },
    "digikey_supplier_parts": [],
    "unclear_digikey_suppliers": []
  },
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

The next request adds `"manufacturer_part_choice": 55`.

### `inventree_conflict`

The InvenTree DigiKey supplier part RMCF0805FT33R0CT-ND is linked to MPN RMCF0805FT33R1:

```json
{
  "outcome": "inventree_conflict",
  "message": "An InvenTree DigiKey supplier part disagrees with DigiKey. Manufacturer and MPN outrank the DigiKey part number, so receiving is blocked until the supplier part is corrected.",
  "label": "…",
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "…": "…"
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "unresolved",
    "company": null,
    "remembered_choice": null,
    "options": [],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [],
    "chosen_part": null,
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": {
      "company_id": 9000,
      "name": "DigiKey",
      "…": "…"
    },
    "digikey_supplier_parts": [
      {
        "supplier_part_id": 88,
        "sku": "RMCF0805FT33R0CT-ND",
        "supplier": {
          "company_id": 9000,
          "name": "DigiKey",
          "…": "…"
        },
        "part": {
          "part_id": 303,
          "name": "R 33R1",
          "…": "…"
        },
        "manufacturer_part": {
          "manufacturer_part_id": 57,
          "manufacturer_part_number": "RMCF0805FT33R1",
          "manufacturer": {
            "company_id": 12,
            "name": "Stackpole Electronics Inc",
            "…": "…"
          },
          "part": {
            "part_id": 303,
            "name": "R 33R1",
            "…": "…"
          },
          "web_url": null
        },
        "active": true,
        "web_url": null
      }
    ],
    "unclear_digikey_suppliers": []
  },
  "inventree_conflicts": [
    {
      "kind": "supplier_part_manufacturer_part_number_differs",
      "supplier_part": {
        "supplier_part_id": 88,
        "sku": "RMCF0805FT33R0CT-ND",
        "supplier": {
          "company_id": 9000,
          "name": "DigiKey",
          "…": "…"
        },
        "part": {
          "part_id": 303,
          "name": "R 33R1",
          "…": "…"
        },
        "manufacturer_part": {
          "manufacturer_part_id": 57,
          "manufacturer_part_number": "RMCF0805FT33R1",
          "manufacturer": {
            "company_id": 12,
            "name": "Stackpole Electronics Inc",
            "…": "…"
          },
          "part": {
            "part_id": 303,
            "name": "R 33R1",
            "…": "…"
          },
          "web_url": null
        },
        "active": true,
        "web_url": null
      },
      "inventree_manufacturer_name": "Stackpole Electronics Inc",
      "inventree_manufacturer_part_number": "RMCF0805FT33R1",
      "digikey_manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_part_number": "RMCF0805FT33R0",
      "message": "InvenTree supplier part \"RMCF0805FT33R0CT-ND\" is manufacturer part number \"RMCF0805FT33R1\" (Stackpole Electronics Inc), but DigiKey says \"RMCF0805FT33R0\" (Stackpole Electronics Inc)."
    }
  ],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

### `digikey_supplier_company_unclear`

```json
{
  "outcome": "digikey_supplier_company_unclear",
  "message": "2 supplier companies are named like DigiKey (DigiKey, Digi-Key Electronics). Choose the DigiKey supplier company in Admin Center > Plugins > BinGoblin.",
  "label": "…",
  "digikey": {
    "verified": true,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "DigiKey part number \"RMCF0805FT33R0CT-ND\" is Stackpole Electronics Inc RMCF0805FT33R0, and the label MPN matches exactly.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R0",
      "…": "…"
    },
    "matched_digikey_product_number": "RMCF0805FT33R0CT-ND",
    "matched_package_type_name": "Cut Tape (CT)",
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": {
    "resolution": "unresolved",
    "company": null,
    "remembered_choice": null,
    "options": [],
    "new_manufacturer_allowed": true
  },
  "inventree": {
    "matched_parts": [],
    "chosen_part": null,
    "same_manufacturer_part_number_under_other_manufacturers": [],
    "digikey_supplier": null,
    "digikey_supplier_parts": [],
    "unclear_digikey_suppliers": [
      {
        "company_id": 9000,
        "name": "DigiKey",
        "…": "…"
      },
      {
        "company_id": 9001,
        "name": "Digi-Key Electronics",
        "…": "…"
      }
    ]
  },
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 963,
    "retry_after_seconds": null
  }
}
```

### `identity_conflict`

The label says RMCF0805FT33R0, and DigiKey says its part number is RMCF0805FT33R1. Resolving it needs `{"conflict_kind": "manufacturer_part_number_differs", "choice": "label", "value": "RMCF0805FT33R0", "bag_checked": true}` (or DigiKey's value, or a typed one):

```json
{
  "outcome": "identity_conflict",
  "message": "The label and DigiKey disagree; choose for each difference which value is right.",
  "label": "…",
  "digikey": {
    "verified": false,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "RMCF0805FT33R0CT-ND",
    "explanation": "The label and DigiKey disagree; choose for each difference which value is right.",
    "label_sku_unknown_to_digikey": null,
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": false,
    "product": {
      "manufacturer_name": "Stackpole Electronics Inc",
      "digikey_manufacturer_id": 738,
      "manufacturer_part_number": "RMCF0805FT33R1",
      "…": "…"
    },
    "matched_digikey_product_number": null,
    "matched_package_type_name": null,
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false,
    "resolved_by_user": false
  },
  "identity_conflicts": [
    {
      "kind": "manufacturer_part_number_differs",
      "field": "manufacturer_part_number",
      "label_value": "RMCF0805FT33R0",
      "digikey_values": [
        "RMCF0805FT33R1"
      ],
      "message": "The label says manufacturer part number \"RMCF0805FT33R0\" but DigiKey has \"RMCF0805FT33R1\" (Stackpole Electronics Inc). These may be different components: check the bag.",
      "is_serious": true,
      "needs_bag_check_confirmation": true,
      "allows_typed_value": true,
      "packaging_variant": null,
      "resolution": null
    }
  ],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": null,
    "daily_remaining": null,
    "retry_after_seconds": null
  }
}
```

### `identity_conflict` with a packaging variant

The label of an obsolete cut-tape bag says `296-15799-1-ND`, and DigiKey lists only `296-15799-2-ND`. The usual answer is `{"conflict_kind": "sku_not_among_product_variations", "choice": "label", "value": "296-15799-1-ND", "bag_checked": false}`:

```json
{
  "kind": "sku_not_among_product_variations",
  "field": "digikey_part_number",
  "label_value": "296-15799-1-ND",
  "digikey_values": ["296-15799-2-ND"],
  "message": "DigiKey answered the lookup of \"296-15799-1-ND\" with Texas Instruments TPS72325DBVT, whose DigiKey part numbers are 296-15799-2-ND; none is exactly \"296-15799-1-ND\".",
  "is_serious": false,
  "needs_bag_check_confirmation": false,
  "allows_typed_value": false,
  "packaging_variant": {
    "explanation": "Same part in a different packaging (Cut Tape vs Tape & Reel). DigiKey no longer lists the label's packaging.",
    "label_packaging": "Cut Tape",
    "digikey_part_number": "296-15799-2-ND",
    "digikey_packaging": "Tape & Reel",
    "usual_choice": "label"
  },
  "resolution": null
}
```

Sent with that answer, the response is `new_part` (or whatever the verified label leads to), the entry has `"resolution": {"choice": "label", "chosen_value": "296-15799-1-ND", "bag_checked": false}`, and the receive plan's supplier part has SKU `296-15799-1-ND`.

### `digikey_not_found`

A hand-typed DigiKey part number that DigiKey does not know, with no MPN to fall back on:

```json
{
  "outcome": "digikey_not_found",
  "message": "DigiKey part number \"NOSUCHPART-XYZ123-ND\" not found. The label has no manufacturer part number to search for; type it from the bag.",
  "label": "…",
  "digikey": {
    "verified": false,
    "looked_up_by": "digikey_part_number",
    "looked_up_value": "NOSUCHPART-XYZ123-ND",
    "explanation": "DigiKey part number \"NOSUCHPART-XYZ123-ND\" not found. The label has no manufacturer part number to search for; type it from the bag.",
    "label_sku_unknown_to_digikey": "NOSUCHPART-XYZ123-ND",
    "searched_manufacturer_part_number": null,
    "searched_manufacturer_part_number_source": null,
    "manual_mpn_entry_offered": true,
    "product": null,
    "matched_digikey_product_number": null,
    "matched_package_type_name": null,
    "candidates": [],
    "exact_match_count": null,
    "exact_match_manufacturer_names": [],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": null
}
```

The next request adds `"typed_manufacturer_part_number": "<what the user typed>"`. When the label itself carries an MPN, the plugin searches it before asking. If that search verifies the part, `label_sku_unknown_to_digikey` is set and `notices` names the current DigiKey part numbers.

### `choose_digikey_candidate`

```json
{
  "outcome": "choose_digikey_candidate",
  "message": "2 DigiKey product(s) have manufacturer part number \"BAT54\"; none was chosen. Pick the one on the bag.",
  "label": "…",
  "digikey": {
    "verified": false,
    "looked_up_by": "manufacturer_part_number",
    "looked_up_value": "BAT54",
    "explanation": "2 DigiKey product(s) have manufacturer part number \"BAT54\"; none was chosen. Pick the one on the bag.",
    "label_sku_unknown_to_digikey": "NOSUCHPART-XYZ123-ND",
    "searched_manufacturer_part_number": "BAT54",
    "searched_manufacturer_part_number_source": "typed_by_user",
    "manual_mpn_entry_offered": false,
    "product": null,
    "matched_digikey_product_number": null,
    "matched_package_type_name": null,
    "candidates": [
      {
        "candidate_key": "4878|BAT54|4878-BAT54TR-ND|4878-BAT54CT-ND|4878-BAT54DKR-ND",
        "manufacturer_name": "Diotec Semiconductor",
        "digikey_manufacturer_id": 4878,
        "manufacturer_part_number": "BAT54",
        "digikey_product_numbers": [
          {
            "digikey_product_number": "4878-BAT54TR-ND",
            "package_type_name": "Tape & Reel (TR)"
          },
          {
            "digikey_product_number": "4878-BAT54CT-ND",
            "package_type_name": "Cut Tape (CT)"
          },
          {
            "digikey_product_number": "4878-BAT54DKR-ND",
            "package_type_name": "Digi-Reel®"
          }
        ],
        "…": "…"
      },
      {
        "candidate_key": "1655|BAT54|1655-BAT54TR-ND|1655-BAT54CT-ND|1655-BAT54DKR-ND",
        "manufacturer_name": "SMC Diode Solutions",
        "digikey_manufacturer_id": 1655,
        "manufacturer_part_number": "BAT54",
        "digikey_product_numbers": [
          {
            "digikey_product_number": "1655-BAT54TR-ND",
            "package_type_name": "Tape & Reel (TR)"
          },
          {
            "digikey_product_number": "1655-BAT54CT-ND",
            "package_type_name": "Cut Tape (CT)"
          },
          {
            "digikey_product_number": "1655-BAT54DKR-ND",
            "package_type_name": "Digi-Reel®"
          }
        ],
        "…": "…"
      }
    ],
    "exact_match_count": 2,
    "exact_match_manufacturer_names": [
      "Diotec Semiconductor",
      "SMC Diode Solutions"
    ],
    "candidate_list_may_be_incomplete": false
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": null,
    "daily_remaining": null,
    "retry_after_seconds": null
  }
}
```

The next request repeats everything and adds `"digikey_candidate_key": "<the picked key>"`.

### `too_many_matches`

```json
{
  "outcome": "too_many_matches",
  "message": "Too many matches: 6 DigiKey products have manufacturer part number \"BAT54\". Narrow them down by manufacturer name to at most 5.",
  "label": "…",
  "digikey": {
    "verified": false,
    "looked_up_by": "manufacturer_part_number",
    "looked_up_value": "BAT54",
    "explanation": "Too many matches: 6 DigiKey products have manufacturer part number \"BAT54\". Narrow them down by manufacturer name to at most 5.",
    "label_sku_unknown_to_digikey": "NOSUCHPART-XYZ123-ND",
    "searched_manufacturer_part_number": "BAT54",
    "searched_manufacturer_part_number_source": "typed_by_user",
    "manual_mpn_entry_offered": false,
    "product": null,
    "matched_digikey_product_number": null,
    "matched_package_type_name": null,
    "candidates": [],
    "exact_match_count": 6,
    "exact_match_manufacturer_names": [
      "Diotec Semiconductor",
      "SMC Diode Solutions",
      "Good-Ark Semiconductor",
      "Huixin",
      "GOODWORK"
    ],
    "candidate_list_may_be_incomplete": true
  },
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 959,
    "retry_after_seconds": null
  }
}
```

The next request adds `"narrow_by_manufacturer_name": "diotec"`. That gives `choose_digikey_candidate` with the two Diotec products.

### `refused_garbled_scan`

```json
{
  "outcome": "refused_garbled_scan",
  "message": "The scan is garbled, so nothing from it is looked up. Rescan the label.",
  "label": "…",
  "digikey": null,
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": null
}
```

`nothing_to_look_up` and `supplier_not_supported` have the same shape.

### `supplier_not_supported`

```json
{
  "outcome": "supplier_not_supported",
  "message": "Unknown lookups are not supported; only DigiKey, LCSC and Mouser parts are identified.",
  "label": "…",
  "digikey": null,
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": null
}
```

### `credentials_not_set`

```json
{
  "outcome": "credentials_not_set",
  "message": "DigiKey API credentials are not set — add them in Admin Center > Plugins > BinGoblin",
  "label": "…",
  "digikey": null,
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": null,
  "rate_limit": null
}
```

### `digikey_rate_limited`

```json
{
  "outcome": "digikey_rate_limited",
  "message": "DigiKey's request limit is reached. Wait and scan again. DigiKey asks to wait 3600 s.",
  "label": "…",
  "digikey": null,
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": {
    "error_type": "DigiKeyRateLimitedError",
    "error_text": "DigiKey product details for \"RMCF0805FT33R0CT-ND\" failed with HTTP 429 (Daily limit exceeded); retry after 3600 s.",
    "http_status": 429,
    "request_id": null,
    "retry_after_seconds": 3600
  },
  "rate_limit": {
    "burst_limit_per_minute": null,
    "burst_remaining": null,
    "daily_limit": 1000,
    "daily_remaining": 0,
    "retry_after_seconds": 3600
  }
}
```

### `digikey_authentication_failed`

```json
{
  "outcome": "digikey_authentication_failed",
  "message": "DigiKey refused the plugin's credentials. Check the DigiKey client ID and secret in Admin Center > Plugins > BinGoblin, and that the DigiKey app is subscribed to Product Information v4.",
  "label": "…",
  "digikey": null,
  "identity_conflicts": [],
  "lifecycle_notices": [],
  "manufacturer": null,
  "inventree": null,
  "inventree_conflicts": [],
  "notices": [],
  "rejected_choices": [],
  "digikey_error": {
    "error_type": "DigiKeyAuthenticationError",
    "error_text": "DigiKey token request failed with HTTP 401 (Invalid client).",
    "http_status": 401,
    "request_id": null,
    "retry_after_seconds": null
  },
  "rate_limit": null
}
```

`digikey_unreachable`, `digikey_server_error`, `digikey_request_rejected` and `digikey_malformed_response` have the same shape. Only `digikey_error` and `message` change.

## LCSC labels

An LCSC label (`label.supplier` `"LCSC"`, `barcode_format` `"lcsc_qr_code"`) is looked up by its LCSC part number only, on LCSC's public product data: `GET https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=C17168`. A hand-typed C-number (`supplier: "LCSC"`, `supplier_sku`) is checked against `C` followed by digits (otherwise 400) and looked up the same way. The answer fills the same sections as DigiKey's, so the page needs no second shape:

- `digikey` is LCSC's lookup. `product.digikey_product_numbers` holds the one C-number, `product.manufacturer_name` and `digikey_manufacturer_id` are LCSC's brand name and id, `category_path` comes from LCSC's catalog, `photo_url` is on `assets.lcsc.com`, `product_url` is `https://www.lcsc.com/product-detail/C17168.html`. `rate_limit` is always null.
- The answer must be for the same C-number, and the label's `pm` must be LCSC's MPN exactly; otherwise the outcome is `identity_conflict`, resolved row by row exactly as in [Resolving `identity_conflict`](#resolving-identity_conflict): `digikey` means LCSC's value, the MPN row is serious and needs `bag_checked`, the messages and the recorded note name LCSC (`label and LCSC disagreed, chosen: …`). There is no packaging-variant rule (`packaging_variant` is always null). A label without `pm` is verified by its C-number alone.
- `typed_manufacturer_part_number`, `digikey_candidate_key` and `narrow_by_manufacturer_name` never apply: each one sent is listed in `rejected_choices`.
- Matching to InvenTree is the same as for DigiKey, with the LCSC supplier company: the supplier part whose SKU is the C-number first, then MPN plus manufacturer. `inventree.digikey_supplier` and `digikey_supplier_parts` name the LCSC company and its supplier parts.
- Remembered manufacturers, categories and parameter mappings are LCSC's own (LCSC's ids are not DigiKey's).
- A failure is one of the `lcsc_*` outcomes, with `digikey_error` filled in as for DigiKey. Every failure blocks.

BinGoblin sends `User-Agent: BinGoblin/<version> (InvenTree plugin)`, waits at most 10 s, asks LCSC at most 30 times in any 60 s per server process, and keeps each answer (including "no such part") for 15 minutes.

## Mouser labels

A Mouser bag carries an ISO/IEC 15434 DataMatrix (`label.supplier` `"Mouser"`): K the customer's purchase order and 14K its line, 1P the MPN, Q the quantity, 11K Mouser's sales order, 4L the country of origin, 1V the manufacturer's name, and sometimes 10D a date code and 1T a lot. P, when a label has it, is kept apart from 1P: it is `supplier_sku` only when it has a Mouser part number's form (`595-TCAN332DR`), and `customer_part_number` otherwise.

The part is looked up with Mouser's Search API, `POST https://api.mouser.com/api/v1/search/partnumber?apiKey=<key>` with `{"SearchByPartRequest": {"mouserPartNumber": "<1P>", "partSearchOptions": "Exact"}}`. The answer fills the same sections as DigiKey's:

- Only parts whose MPN equals 1P exactly (case and all) count; a part Mouser lists but does not sell (Mouser part number "N/A") is left out. None: `mouser_not_found`, which offers typing the MPN. Several Mouser part numbers for one MPN: `choose_digikey_candidate`, the user picks. A label with a Mouser-form P is looked up by it, and a P whose part names another MPN is an `identity_conflict` resolved as for DigiKey (in Mouser words).
- A hand-typed Mouser part number (`supplier: "Mouser"`, `supplier_sku`) is looked up the same way; it has no receipt key.
- `product.digikey_product_numbers` holds the Mouser part number, `product.manufacturer_name` is Mouser's name, `category_path` is Mouser's one category, `photo_url` is on `www.mouser.com`, the parameters are Mouser's ProductAttributes (repeated values joined with ", "). Mouser sends no ids, so `digikey_manufacturer_id`, category ids and parameter ids are derived from the exact name (the first 48 bits of its SHA-256): only exactly the same name shares a remembered choice.
- The label's 1V must agree with Mouser's manufacturer name. When they differ (1V "TI", Mouser "Texas Instruments"), the company is resolved by Mouser's name (exact name, then remembered pick) and must be the same company 1V resolves to (exact name, then remembered pick). If 1V resolves to nothing yet, or to another company, the outcome is `choose_manufacturer` with the one company to confirm, `new_manufacturer_allowed` false and `manufacturer.label_manufacturer_name_to_confirm` set to the 1V name (null otherwise); confirming remembers it for both names. Nothing is matched by similarity alone.
- Matching to InvenTree is the same as for DigiKey, with the Mouser supplier company: the supplier part whose SKU is the Mouser part number first, then MPN plus manufacturer.
- Remembered manufacturers, categories and parameter mappings are Mouser's own (`?supplier=Mouser` on the list and delete endpoints).
- A failure is one of the `mouser_*` outcomes, with `digikey_error` filled in as for DigiKey (never the key). Every failure blocks.

BinGoblin waits at most 15 s, asks Mouser at most 30 times in any 60 s and 1,000 times in any 24 h per server process (Mouser's own limits per key), and keeps each answer for an hour. Failures are not kept.

## TI 2D labels

Texas Instruments' own label on reels, tubes, trays and bags is an ISO/IEC 15434 format-06 DataMatrix (`label.supplier` `"DigiKey"`, `barcode_format` `"ti_2d_label"`). It is recognised by `V0033317` (TI's supplier id) together with 1P and at least one identifier only TI prints (4W, 31T, 20L to 23L, 3Z, E), and none of DigiKey's or Mouser's markers; DigiKey and Mouser labels are tried first. A scan with backticks for GS decodes the same; one whose separators were lost is refused.

| Field | Label JSON | Meaning |
|---|---|---|
| 1P | `manufacturer_part_number` | TI's orderable part number, the MPN, kept letter for letter (suffixes such as `R`, `T`, `/NOPB` included) |
| P | `customer_part_number` | The customer's own part number, never the MPN; usually empty |
| Q | `quantity` | Quantity in the container |
| 31T | `lot_code` | Lot (batch) |
| D | `date_code` | `YYWW`, optionally `+N` extra shelf-life years (real labels: mostly `+5`, sometimes none) |
| 23L | `country_of_origin` | Assembly country: ISO 3166 alpha-3 converted to alpha-2 (`MEX` becomes `MX`); an unknown code is kept as printed |
| 1T | `data_identifier_fields` | Ship trace code, one per shipping container (not the lot) |
| 2P | `data_identifier_fields` | Revision (such as `A`, `B2`, `A0`), kept as printed |
| E | `data_identifier_fields` | Environmental category (real labels: `EG4`, `EX4`), kept as printed |
| 3Z | `data_identifier_fields` | MSL / peak temperature / floor life `;//;` seal date `MMDDYY`, kept as printed |
| L | `data_identifier_fields` | Four digits, kept as printed |
| 7K, N | `data_identifier_fields` | Printed at the end of real TI-store labels (7K empty, N `00`); TI's specification does not explain them, so they are kept and not used |
| V, 4W, 6P, 20L to 22L, 2T to 26T | `data_identifier_fields` | Kept as printed, not interpreted |

`manufacturer_name` is always `"Texas Instruments"` and `supplier_sku` is null: a TI label names no supplier part. The label is looked up at DigiKey:

- DigiKey's keyword search for exactly the 1P. Only products whose MPN equals it (case and surrounding spaces aside) and whose DigiKey manufacturer is named exactly `Texas Instruments` count. A suffix is never stripped or added.
- The search follows the DigiKey fallback's quota rule: an answer DigiKey gave within the last hour is reused, and while fewer than 100 DigiKey requests are left today no new search is made (`digikey_rate_limited`, `message` says why).
- One match: matched to InvenTree as a DigiKey bag. `notices` says it is a TI label matched to DigiKey by the TI part number with manufacturer Texas Instruments, and why. The receive plan always asks which DigiKey packaging the bag is (`variant_choice_needed`, see [receive.md](receive.md#ti-2d-labels)).
- Several matches, or one in a search DigiKey cut short: `choose_digikey_candidate`.
- None: `ti_no_digikey_match`. Nothing is received.
- `typed_manufacturer_part_number` never applies (listed in `rejected_choices`). No DigiKey credentials: `credentials_not_set`, its `message` naming the TI label.

Field order on real TI-store labels: P (empty), 1P, 6P (empty), 2P, Q, V, 1T, 4W, D, 31T, 20L, 21L, 22L, 23L, E, 3Z, L, 7K, N; the scanner typically sends GS as a backtick and drops RS. Any identifier not in this table marks the scan garbled. A 1P that begins with `P` (a TI pre-production part number) is searched as printed. Engineering material (4W `SWR`) and every other field give no warning. TI's own API is not used.

## Manufacturer part number search

A bag with no supplier origin (a loose reel, a sample, a part from a drawer) has no supplier part number to look up. Send `{"manufacturer_part_number": "BGX7001-Q1"}` instead of `barcode` or `supplier` + `supplier_sku`. `label.barcode_format` is `"mpn_search"`, `label.manufacturer_part_number` the trimmed MPN, `label.supplier_sku` null, and `label.supplier` a nominal `"DigiKey"` until a data source is chosen (then the data source's supplier). A blank MPN, or one with characters an MPN cannot contain, gives a 400.

### Where it is searched

| Supplier | How | When |
|---|---|---|
| DigiKey | Product Information v4 keyword search, through the client's one-hour cache and DigiKey's rate limit handling | DigiKey credentials are set |
| Mouser | Search API part number search with `"partSearchOptions": "Exact"`, through the Mouser client's one-hour cache and its 30 a minute and 1,000 a day limits | `MOUSER_LOOKUPS` is on and a key is set |
| LCSC | **Not searched.** LCSC offers search by MPN only through its partner Open API, which needs an approved key and signed requests. BinGoblin uses only LCSC's public product data by C-number. | never: status `not_searchable` |

DigiKey and Mouser are asked at the same time. Each fails on its own: a timeout, a refused key or a rate limit is that source's `failed` status with its message, and the other source's answer is still used.

### Identity

- **Exact MPN only.** A product counts only when its MPN equals the typed one letter for letter, ignoring case and surrounding spaces. `BG7001IDE#PBF` is not `BG7001IDE`, and `BGX7001-Q1-TR` is not `BGX7001-Q1`. Near misses are never shown.
- **Grouped by manufacturer.** Each product's manufacturer is resolved as for a scanned bag of its supplier: the InvenTree company with exactly that name, else the company remembered for that supplier's manufacturer id. Products resolving to one company form one group (`key` `"company:<id>"`). A manufacturer InvenTree does not know yet forms a group by its trimmed name (`key` `"name:<name>"`), so two spellings of an unknown manufacturer stay two groups. An InvenTree manufacturer part with this MPN (case aside) adds its manufacturer as a group too.
- **One manufacturer is used without asking** only when it is the only group and every configured source answered completely (none failed, none cut its list short). Otherwise the outcome is `mpn_search_choose_manufacturer` and nothing is preselected.
- **No group at all** gives `mpn_search_no_match`. The user types the manufacturer (`mpn_typed_manufacturer_name`), or retries with a supplier part number. A typed manufacturer is accepted only while no supplier matched. It is matched like a new manufacturer name (the exact company name, else `choose_manufacturer`), and nothing is remembered for it.

Once a manufacturer is decided, matching and the receive plan go on as for a scanned bag: `add_stock_to_existing_part` when InvenTree has the part, else `new_part`, with `choose_manufacturer` or `choose_existing_part` as usual.

### Answers

| Field | Answers |
|---|---|
| `mpn_manufacturer_key` | A `mpn_search.manufacturers[].key`. A key not among the fresh groups is rejected and the question asked again. |
| `mpn_data_source_key` | A `data_source_key` of the chosen manufacturer's products: which product fills the description, category, parameters and photo. Default: DigiKey's, else Mouser's (LCSC's once it can be searched). |
| `mpn_typed_manufacturer_name` | The manufacturer on the bag, after `mpn_search_no_match` (at most 100 printable characters). |
| `mpn_supplier_part_keys` | The ticked "Also add <supplier> <SKU> as a supplier part" options, as `supplier_part_options[].key` (`"Mouser|999-BGX7001-Q1"`). At most 50. A key the chosen manufacturer does not offer is rejected on its own (one `rejected_choices` entry, `sent_value` the key). |

The data source's supplier becomes the label's supplier for matching: its remembered categories, parameter mappings and the DigiKey parameter fallback work as for a scanned bag of that supplier.

### The `mpn_search` section

| Key | Content |
|---|---|
| `typed_manufacturer_part_number` | The MPN searched. |
| `sources` | One per supplier, DigiKey, Mouser, LCSC: `supplier`, `status` (`matched`, `no_match`, `not_configured`, `not_searchable`, `failed`), `message`, `returned_every_match` (false when the supplier found more than it returned), `products` (exact matches only). |
| `every_source_answered_without_doubt` | False when a source failed or cut its list short. |
| `manufacturers` | The groups: `key`, `name`, `company` (null for a name-only group), `inventree_parts` (manufacturer parts with this MPN), `products` (DigiKey's first, then Mouser's). |
| `chosen_manufacturer_key`, `manufacturer_chosen_by_user` | The decided group, null while the user must pick. |
| `data_source_key`, `data_source_supplier` | The product whose data fills the card; null when the manufacturer was typed by hand or known only from InvenTree. |
| `typed_manufacturer_name`, `identified_by_hand` | Set when no supplier knows the MPN. |
| `supplier_part_options` | `key`, `supplier`, `sku`, `packaging`, `ticked`; one per supplier part number of the chosen manufacturer's products. Nothing is ticked unless the user ticks it. |

Each product is the shape of `digikey.product`, plus `supplier` and `data_source_key` (`"<supplier>|<candidate key>"`).

Receiving such a bag: [receive.md](receive.md#manufacturer-part-number-search). Checking one: [check.md](check.md#manufacturer-part-number-search).

### `mpn_search_choose_manufacturer` (abridged)

```json
{
  "outcome": "mpn_search_choose_manufacturer",
  "message": "2 manufacturer(s) make a part numbered \"BGX7002\". Pick the one on the bag.",
  "label": {"barcode_format": "mpn_search", "supplier": "DigiKey", "supplier_sku": null, "manufacturer_part_number": "BGX7002"},
  "mpn_search": {
    "typed_manufacturer_part_number": "BGX7002",
    "sources": [
      {"supplier": "DigiKey", "status": "matched", "message": "…", "returned_every_match": true, "products": ["…"]},
      {"supplier": "Mouser", "status": "matched", "message": "…", "returned_every_match": true, "products": ["…"]},
      {"supplier": "LCSC", "status": "not_searchable", "message": "LCSC is not searched: LCSC offers search by manufacturer part number only through its partner API, which needs an approved key. Type the LCSC C-number instead.", "returned_every_match": true, "products": []}
    ],
    "every_source_answered_without_doubt": true,
    "manufacturers": [
      {"key": "company:41", "name": "Acme Semiconductor", "company": {"company_id": 41, "name": "Acme Semiconductor"}, "inventree_parts": [], "products": ["…DigiKey BGX7002-ND…"]},
      {"key": "company:42", "name": "Globex Devices", "company": {"company_id": 42, "name": "Globex Devices"}, "inventree_parts": [], "products": ["…Mouser 998-BGX7002…"]}
    ],
    "chosen_manufacturer_key": null,
    "manufacturer_chosen_by_user": false,
    "data_source_key": null,
    "data_source_supplier": null,
    "typed_manufacturer_name": null,
    "identified_by_hand": false,
    "supplier_part_options": []
  }
}
```

The next request sends the same `manufacturer_part_number` with `"mpn_manufacturer_key": "company:42"`.

## Remembered manufacturer choices

Each supplier has its own remembered choices, because the ids are the supplier's own. The list endpoint returns every supplier's, each row starting with `supplier` (`"DigiKey"`, `"LCSC"` or `"Mouser"`). `DELETE` forgets DigiKey's without a query, as before LCSC, and another supplier's with `?supplier=LCSC` or `?supplier=Mouser`; an unknown supplier is a 400. The DigiKey store keeps its metadata key; LCSC's is `remembered_manufacturer_choices_lcsc`, Mouser's `remembered_manufacturer_choices_mouser`.

When the user picks an existing manufacturer (`manufacturer_choice.company_id`) for a DigiKey manufacturer that has no exact-name match, the plugin remembers the choice under DigiKey's manufacturer ID. The DigiKey name is not used as the key. The choice is stored once the scan reaches `new_part`, `add_stock_to_existing_part` or `choose_existing_part`. It is not stored when the scan ends in a conflict.

- Later scans with that DigiKey manufacturer ID use the company without asking. `manufacturer.resolution` is then `matched_by_remembered_choice`, and `manufacturer.remembered_choice` says which DigiKey name was seen.
- An exact name match always wins over a remembered choice.
- If several companies have the exact name, the user picks every time and nothing is remembered.
- While a choice is remembered, a different `manufacturer_choice` is rejected (`rejected_choices`). To change the choice, delete it first.
- A choice whose company was deleted, or is no longer a manufacturer, is deleted at the next scan. `notices` says so, and the user is asked again.
- A "new manufacturer" choice is not remembered by identify. Receive records it after creating the company, through `remember_choice_for_created_manufacturer` in `receiving/inventree_matching.py`.

The choices are stored in the plugin's own configuration row (`PluginConfig.metadata["remembered_manufacturer_choices"]`). They survive restarts and plugin reloads, and they are uninstalled with the plugin's configuration. InvenTree's Django admin hides plugin metadata, so the list endpoint is the way to see them.

### `GET /plugin/bingoblin/remembered-manufacturers/`

```json
{
  "remembered_manufacturer_choices": [
    {
      "supplier": "DigiKey",
      "digikey_manufacturer_id": 738,
      "digikey_manufacturer_name": "Stackpole Electronics Inc",
      "company_id": 14,
      "chosen_by_username": "receiver",
      "chosen_at": "2026-11-28T09:00:00+00:00",
      "company": {"company_id": 14, "name": "Stackpole", "description": "", "website": "", "is_manufacturer": true, "is_supplier": false, "active": true, "web_url": "/web/company/14/"},
      "company_is_usable_manufacturer": true
    }
  ]
}
```

The list has DigiKey's choices first, then LCSC's, each sorted by `digikey_manufacturer_id`. `company` is null when the company was deleted. `company_is_usable_manufacturer` is false when the next scan would drop the choice.

### `DELETE /plugin/bingoblin/remembered-manufacturers/738/`

The response is 204 with no body. It is 404 with `{"error": "No manufacturer choice is remembered for DigiKey manufacturer id 738."}` when there is nothing to delete.

## Settings and the DigiKey supplier company

The settings are in Admin Center > Plugins > BinGoblin.

| Setting | Meaning |
|---|---|
| `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET` | The DigiKey API app credentials. They are protected, so the settings API shows `***`. The plugin uses one client per server process and reuses its token. Changing either setting takes effect at the next scan. |
| `DIGIKEY_SUPPLIER_COMPANY` | The InvenTree supplier company that is DigiKey. When it is empty, the plugin uses the only supplier whose name, ignoring case and punctuation, contains "digikey". If there are several, the result is `digikey_supplier_company_unclear`. If there are none, the supplier part check is skipped and a notice says so. |
| `LCSC_LOOKUPS` | Bool, default true. Off: an LCSC label stops at `lcsc_lookups_off` and LCSC is never asked. |
| `MOUSER_LOOKUPS` | Bool, default true. Off: a Mouser label stops at `mouser_lookups_off` and Mouser is never asked. |
| `MOUSER_SEARCH_API_KEY` | Mouser's Search API key (mouser.com, My Account > APIs). Protected. Empty: a Mouser label stops at `mouser_api_key_not_set`. |
| `MOUSER_SUPPLIER_COMPANY` | The InvenTree supplier company that is Mouser, found like LCSC's (a supplier whose name contains "mouser"). A receive that finds none creates "Mouser" (`https://www.mouser.com`) and sets this setting. |
| `LCSC_SUPPLIER_COMPANY` | The InvenTree supplier company that is LCSC, found like DigiKey's (a supplier whose name contains "lcsc"). A receive that finds none creates "LCSC" (`https://www.lcsc.com`) and sets this setting. |
| `DOWNLOAD_PART_PHOTOS` | Bool, default true. When a receive creates a part, the supplier's product photo becomes its image (`receive_plan.photo_will_be_added`, see receive.md, *Part image*). A receive never changes an existing part's image; a part check offers adding or replacing it (check.md). Off: neither happens. |

DigiKey lookups use DigiKey US, English and USD, with no account ID. LCSC lookups use LCSC's English fields.
