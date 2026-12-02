# Part fill API: fill a part from its supplier, on InvenTree's part page

The "Fill from supplier" panel on InvenTree's own part page (added in 0.17.0) runs [Part check](check.md) for that part
without a bag: the server picks one of the part's own supplier or manufacturer parts as the "label", identifies the
product exactly as a scan would, and shows the same check plan. Nothing is written before Apply.

The backend may add keys but does not rename or remove any key below. All endpoints are under `/plugin/bingoblin/`,
need a signed-in user, and return JSON. `<part_id>` is the InvenTree part's primary key.

| Method | Path | Needs | Purpose |
|---|---|---|---|
| GET | `part-fill/<part_id>/` | `part.view` | The part's sources, the default one and why. Writes nothing, asks no supplier. |
| POST | `part-fill/<part_id>/preview/` | `part.view` | Identify the product from one source and return the part check plan. Writes nothing. |
| POST | `part-fill/<part_id>/apply/` | `part.change` | Write the ticked values, through `part-check/`'s own code. |

## The panel

The plugin offers the panel through InvenTree's `UserInterfaceMixin.get_ui_panels` for `target_model: "part"`, to users
with `part.view`, on a purchaseable part or any part that has a manufacturer or supplier part. Its key is
`bingoblin-part-fill`, so it opens at `/web/part/<part_id>/bingoblin-part-fill`. The panel's code is
`bingoblin/static/PartFillPanel.js` (`renderPartFillPanel`), built from `frontend/src/PartFillPanel.tsx`.

## Sources and the default

A source is one of the part's own records:

- `supplier_part`: a DigiKey, Mouser or LCSC supplier part, looked up by its SKU as if the bag's label named it. An LCSC
  SKU that is not a C-number is left out with a line in `notices`.
- `manufacturer_part_number`: a manufacturer part, searched by MPN at DigiKey and Mouser (the
  [MPN search](identify.md#manufacturer-part-number-search)) with the manufacturer group fixed to that manufacturer part's
  own InvenTree manufacturer.

The default, in this order, and only when it is the only one of its kind:

1. the part's one DigiKey supplier part,
2. else its one Mouser supplier part,
3. else its one LCSC supplier part,
4. else its one manufacturer part (searched by MPN).

Two supplier parts of the first supplier present, or two manufacturer parts with no supplier part, give no default:
`default_source_key` is null, `default_reason` says why, and the user picks. BinGoblin never chooses between them.

```json
{
  "part": {"part_id": 6, "name": "KEMET 1.5nF 0805 capacitor", ...},
  "sources": [
    {"key": "supplier_part:11", "kind": "supplier_part", "title": "DigiKey 399-C0805C152K5RACTUCT-ND",
     "supplier": "DigiKey", "sku": "399-C0805C152K5RACTUCT-ND", "supplier_part": {...}, "manufacturer_part": {...},
     "asks_digikey": true},
    {"key": "supplier_part:12", "kind": "supplier_part", "title": "Mouser 80-C0805C152K5RAC", "supplier": "Mouser", ...,
     "asks_digikey": false},
    {"key": "manufacturer_part:9", "kind": "manufacturer_part_number",
     "title": "C0805C152K5RACTU by KEMET (searched at DigiKey and Mouser)", "supplier": null, "sku": null, ...,
     "asks_digikey": true}
  ],
  "default_source_key": "supplier_part:11",
  "default_reason": "The part's DigiKey supplier part is 399-C0805C152K5RACTUCT-ND.",
  "notices": [],
  "missing_permissions": []
}
```

`missing_permissions` lists `part.change` when the user may look but not apply.

## Preview

Request body, all optional:

| Key | Meaning |
|---|---|
| `source_key` | One of the `sources[].key` above; the default when absent. |
| `parameter_template_choices` | The template picks of the check plan, as for [identify](identify.md). |
| `mpn_data_source_key` | Which supplier's listing fills an MPN source (DigiKey by default). |

The browser never sends a part number, a supplier or a part id. The server turns the source into the scan fields
(`supplier` + `supplier_sku`, or `manufacturer_part_number` + `mpn_manufacturer_key`), forces
`expected_part_id` to the page's part and runs identify with `check_mode: "part_check"`, with Part check's matcher and
rules (empty values ticked, differing values unticked, the photo offered when the part has none, the category's missing
templates to fill or leave empty).

```json
{
  "outcome": "previewed",
  "message": "DigiKey part number 399-C0805C152K5RACTUCT-ND is KEMET C0805C152K5RACTU.",
  "identify": {"outcome": "add_stock_to_existing_part", "digikey": {...}, "mpn_search": null, "check_plan": {...}, ...},
  "source": {"key": "supplier_part:11", ...}
}
```

Any other `outcome` is a refusal: `identify.check_plan` is null, `message` says why, and nothing can be applied.

| Outcome | When |
|---|---|
| `source_needed` | No `source_key` and no default (several of a kind). |
| `source_invalid` | The key is not one of this part's sources now. |
| `quota_reserve` | The source asks DigiKey and fewer than the reserved daily DigiKey requests are left; DigiKey is not asked. |
| `no_supplier_data` | No supplier lists the MPN under the part's manufacturer. |
| `not_identified` | The product is not certain (a label-versus-supplier question, several candidates, a manufacturer to pick). |
| `other_part` | The product is another InvenTree part, or not this part's manufacturer part. |
| `not_checkable` | The check plan is blocked for another reason. |

## Apply

The body is the preview request plus Part check's own fields (`check_id`, `parameter_selections`, `photo_action`,
`category_parameter_values`, `leave_missing_parameters_empty`; see [check.md](check.md)). The server repeats the whole
preview (source, identify, the refusals above except the DigiKey reserve) and then runs `part-check/`'s code, so the
answer is a `part-check/` answer (`outcome: "checked"`, with the same retry safety by `check_id`) or one of the refusals.

The record in the part's metadata (`bingoblin_part_checks`) has Part check's shape plus:

```json
{"filled_on_part_page": true,
 "fill_source": {"key": "supplier_part:11", "kind": "supplier_part", "supplier": "DigiKey",
                 "sku": "399-C0805C152K5RACTUCT-ND", "manufacturer_part_number": null}}
```
