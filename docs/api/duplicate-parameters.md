# Duplicate parameters API

Settings › **Duplicate parameters**. One quantity, one template: this tab finds part templates that hold a quantity another template already holds, merges the parts' values into that one, and, as a separate step, deletes the emptied duplicate.

| Method | Path | Needs | Does |
|---|---|---|---|
| GET | `parameter-duplicates/` | signed in | List duplicates and earlier merges. |
| POST | `parameter-duplicates/preview/` | signed in | Show what a merge would do, part by part. Writes nothing. |
| POST | `parameter-duplicates/merge/` | `part.change` (category links: `part_category.change`) | Merge the ticked parts. |
| POST | `parameter-duplicates/delete/` | staff | Delete a duplicate nothing uses. |
| POST | `parameter-duplicates/forget/` | `part.change` | Forget a merge record. |

Paths are under `/plugin/bingoblin/`. A refusal answers 200 with its `outcome` and writes nothing; 400 is only for a malformed body.

## What is a duplicate

A part template whose name is not a starter template's name but is, unambiguously, a global alias of one (any supplier), while a template with the starter name exists. For example "Package" (LCSC) beside "Package / Case", or "Voltage Rating" beside "Voltage - Rated". The starter name is the **canonical** template. A name that is only a scoped alias (LCSC's resistor "Type") is never listed. A merged name stays listed (`merged_before`) until its template is deleted.

## 1. `GET parameter-duplicates/`

```json
{
  "duplicates": [
    {
      "duplicate": {"parameter_template_id": 61, "name": "Package", "units": "", ...},
      "canonical": {"parameter_template_id": 62, "name": "Package / Case", "units": "", ...},
      "part_count": 4, "other_model_count": 0, "category_link_count": 1,
      "merged_before": false, "deletable": false
    }
  ],
  "merged": [],
  "may_merge": true, "may_relink_categories": true, "may_delete_templates": true
}
```

`deletable`: no parameter of any model and no category uses the duplicate. `merged[]` is the merge record (below).

## 2. `POST parameter-duplicates/preview/`

Request `{"duplicate_template_id": 61}`. The answer is the duplicate's listing row plus the permissions, `outcome: "preview"`, `counts` per action and one row per part (at most 2000):

`{"part_id", "part_name", "action", "duplicate_value", "canonical_value", "value", "reason"}`

| `action` | When | Merge does | Can be ticked |
|---|---|---|---|
| `move` | The canonical template is empty on the part. | Stores `value` (the duplicate's value as typed into the canonical template; read in the duplicate's units first) and removes the duplicate's parameter. | yes |
| `remove_same` | Both hold the same value (same text, or the same number for a template with units). | Removes the duplicate's parameter. | yes |
| `remove_empty` | The duplicate's parameter is empty. | Removes it. | yes |
| `conflict` | Different values. | Nothing: the part keeps both. | no |
| `unreadable` | The canonical template cannot hold the value (units, choices, checkbox). | Nothing. | no |

The page ticks nothing by itself.

## 3. `POST parameter-duplicates/merge/`

```json
{"duplicate_template_id": 61, "canonical_template_id": 62, "parts": [{"part_id": 1, "action": "move"}]}
```

`parts` holds the ticked rows with the action the preview showed. The server takes a lock on the plugin's row, plans those parts again and writes only a part whose action is unchanged; any other part is skipped ("Changed since the preview; preview again."). Each part is written in its own savepoint, so a value InvenTree refuses skips only that part. With `part_category.change`, the duplicate's category links move to the canonical template (or are dropped where the category already links it); without it they stay and are counted in `category_links_left`. A merge with no parts is how category links alone are moved.

The duplicate template is **never deleted** by a merge.

```json
{"outcome": "merged", "moved": [{...row}], "removed": [], "skipped": [{"part_id": 2, "reason": "..."}],
 "category_links_moved": 1, "category_links_dropped": 0, "category_links_left": 0, "duplicate": {...listing row} }
```

Other outcomes: `permission_denied`, `not_a_duplicate`, `canonical_changed` (the duplicate now maps to another canonical template: preview again).

**Remembered.** Each merge is recorded in the plugin's metadata under `merged_parameter_templates`, keyed by the duplicate's name: canonical template, who, when, counts, and a `history` of every merge of that name (the audit trail). From then on, a supplier parameter with the duplicate's name fills the canonical template (resolution `merged_name`), and both templates count as one quantity on the receive and part check cards. A record whose canonical template is gone does nothing.

## 4. `POST parameter-duplicates/delete/`

Request `{"duplicate_template_id": 61, "confirm_name": "Package"}`. Only staff users (InvenTree lets only staff change templates); `confirm_name` must equal the template's name exactly. The use is counted again under a row lock: a template any parameter or category still uses answers `still_used`. Outcomes: `deleted`, `permission_denied`, `not_a_duplicate`, `not_confirmed`, `still_used`.

## 5. `POST parameter-duplicates/forget/`

Request `{"duplicate_name": "Package"}` (compared trimmed, case-insensitive). Drops that name's merge record, history included: later scans match the name as if it had never been merged. Values already moved stay where they are. Outcomes: `forgotten`, `permission_denied`, `not_found`.
