# Starter categories API: preview and create the recommended category tree

The backend may add keys but does not rename or remove any key below.

All endpoints are under `/plugin/bingoblin/`, need a signed-in user, and return JSON. Ids are InvenTree primary keys.

| Method | Path | Purpose |
|---|---|---|
| GET | `starter-categories/plan/` | Say, for every category, parameter template and category parameter of the tree, whether a Create would make it, reuse it or skip it. Writes nothing. |
| POST | `starter-categories/apply/` | Create what the selected leaves need and is missing. |

The tree ships with the plugin in `bingoblin/starter_categories/electronics.json`: 17 families, 74 leaves and 217 parameter templates. The JSON examples below were produced by the backend code in the test environment. The database held a non-structural category `Electronics` (id 1), a non-structural `Electronics/Capacitors` (id 2), and a template `Resistance` with units `kohm`. Lists are shortened.

## The rules

- **Two levels.** A family (for example `Capacitors`) holds leaves (for example `Capacitors/MLCC`). Parts go in leaves only.
- **Parents are structural.** Every category with children is structural, so no part can be filed in it, and every leaf is not. A new family is always created structural.
- **Templates on leaves only.** InvenTree copies a category's templates to every part created in it *and in its subcategories*. A template on a family would therefore reach every leaf.
- **Nothing is deleted.** Nothing existing is changed either, with one exception: an explicit "Make structural" tick (below).
- **A newer tree only adds.** A plugin update may add templates to leaves, but never renames or removes one. Applying it again to categories made by an older tree creates only the new templates and their category parameters; the page lists them per leaf (`+N new parameters`) and in the confirm step.
- **Matching is by name, never by id.**
  - A family matches a category with the same name under the chosen parent, at the top level when there is none.
  - A leaf matches a child of its family's category.
  - The exact name wins. Otherwise a name that differs only in letter case matches, the oldest first.
  - A template matches by name, case-insensitively, as InvenTree's own uniqueness rule does.
  - A category parameter matches by its category and template.
- **Every new template** is created for parts (model type Part) and enabled.
  - Numeric sortable templates carry an InvenTree unit with no prefix: `ohm`, `F`, `H`, `V`, `A`, `W` or `Hz`.
  - All others have no units.

### Conflicts (`status: "conflict"`): reported and skipped, never changed

| What | When | Effect |
|---|---|---|
| Parameter template | The existing template is disabled. | It is not linked to any leaf. |
| Parameter template | Its model type is set to something other than parts. | It is not linked to any leaf. |
| Parameter template | It is a checkbox. | It is not linked to any leaf. |
| Parameter template | Its units differ from the tree's. Units that convert 1:1, such as `Ω` and `ohm`, agree. | It is not linked to any leaf. |
| Leaf category | The existing leaf is structural, so parts cannot be filed in it. | None of its missing category parameters are created. |

A category parameter that already exists is always `exists`, even when its template or leaf is a conflict.

### Not structural: a warning with an opt-in

An existing family, or the chosen parent, that is not structural is reused with the warning `exists but is not structural`. Its `structural_change` says whether it could be made structural:

- **When it is allowed:** InvenTree 1.7 lets a category become structural only while no part sits directly in it. This is `PartCategory.clean`, which the apply runs through `full_clean`.
- **How to opt in:** the page offers a **Make structural** tick, unticked by default. Only the ids in `make_structural_category_ids` are changed.
- **When it is refused:** a category with parts directly in it is reported (`refusal`) and left as it is.

### Supplier names in the tree file

The tree file also holds each supplier's own names, keyed `digikey`, `lcsc` and `mouser`. The plan and apply endpoints do not return them; the receive uses them (docs/api/receive.md).

- A **template's `aliases`** are the names a supplier gives the same parameter where it differs from the template name, for example LCSC's `Pd - Power Dissipation` for `Power (Watts)`. A DigiKey, LCSC or Mouser parameter whose name is one of that supplier's aliases fills the template, but only when the user already has an enabled template with that name. A receive never creates a template. Matching is category-first and one template per quantity (receive.md, *One template per quantity*): an alias wins over a template named like the alias, and over a remembered mapping.
- **One template per quantity.** Each quantity has one starter template; the other names suppliers use for it are aliases (for example "Voltage Rating" for "Voltage - Rated", LCSC's "Package" for "Package / Case"). Every leaf lists only the canonical template, and no global alias names two quantities. A test guards both.
- An alias may be **scoped** to supplier categories: `{"name": "Resistance @ 25℃", "supplier_categories": ["NTC Thermistors", "PTC Thermistors"]}`. It fills the template only when the product's supplier category (DigiKey's category, LCSC's `catalogName`, Mouser's `Category`) is one of those. A plain string alias applies in every category. A scoped alias is checked before plain ones, so one supplier name can fill different templates in different categories, for example LCSC's `Resonant Frequency` fills `Frequency` for a buzzer and `Frequency - Self Resonant (Hz)` for a speaker.
- No alias may equal a template name, compared trimmed and case-insensitively. A plain alias may not be another template's plain alias for the same supplier, and a scoped alias may not be another template's scoped alias for the same supplier and supplier category. Every scoped alias's supplier categories must be listed by some leaf for that supplier. A file that breaks any of this is refused.
- A **leaf's `supplier_categories`** are the supplier categories its parts are filed under. When a new part's DigiKey, LCSC or Mouser category has no remembered InvenTree category, and exactly one existing, non-structural InvenTree category is a leaf listing it, the card preselects that category as a suggestion. The part is filed there only once the user confirms it. Families carry no supplier categories.
- `supplier_name_sources` says where each supplier's names come from.
- DigiKey, LCSC and Mouser receives use these names.

## 1. `GET starter-categories/plan/`

Query: `parent_category_id` (optional). It names the category the families go under; leave it out for the top level. An unknown id answers 400 `{"error": ...}`.

```json
{
  "tree": {"name": "Electronics", "description": "A part category tree for an electronics stock ..."},
  "parent_category": {
    "category_id": 1, "pathstring": "Electronics", "structural": false,
    "structural_change": {"warning": "exists but is not structural", "direct_part_count": 0, "can_make_structural": true, "refusal": null}
  },
  "families": [
    {
      "path": "Capacitors", "name": "Capacitors", "description": "Fixed capacitors",
      "structural": true, "optional": false,
      "status": "exists", "category_id": 2, "existing_pathstring": "Electronics/Capacitors", "existing_structural": false,
      "structural_change": {"warning": "exists but is not structural", "direct_part_count": 0, "can_make_structural": true, "refusal": null},
      "conflict_reason": null, "notes": ["exists but is not structural"],
      "leaves": [
        {
          "path": "Capacitors/MLCC", "name": "MLCC", "description": "Multilayer ceramic capacitors, SMD and leaded",
          "structural": false, "optional": false,
          "status": "create", "category_id": null, "existing_pathstring": null, "existing_structural": null,
          "structural_change": null, "conflict_reason": null, "notes": [],
          "templates": [
            {"name": "Capacitance", "units": "F", "template_status": "create", "link_status": "create", "conflict_reason": null, "link_same_quantity_as": null},
            {"name": "Tolerance", "units": "", "template_status": "create", "link_status": "create", "conflict_reason": null, "link_same_quantity_as": null}
          ]
        }
      ]
    }
  ],
  "templates": [
    {
      "name": "Resistance", "units": "ohm", "description": "Nominal resistance", "choices": [],
      "status": "conflict", "parameter_template_id": 1, "existing_units": "kohm",
      "conflict_reason": "\"Resistance\" exists with units \"kohm\"; the starter tree wants \"ohm\""
    },
    {
      "name": "Shielding", "units": "", "description": "Magnetic shielding", "choices": ["Shielded", "Semi-Shielded", "Unshielded"],
      "status": "create", "parameter_template_id": null, "existing_units": null, "conflict_reason": null
    }
  ],
  "counts": {
    "categories": {"create": 90, "exists": 1, "conflict": 0},
    "parameter_templates": {"create": 172, "exists": 0, "conflict": 1},
    "category_parameters": {"create": 420, "exists": 0, "conflict": 5}
  },
  "missing_permissions": [],
  "can_apply": true
}
```

| Key | Meaning |
|---|---|
| `families[].leaves[].templates[]` | The leaf's templates, in order. `template_status` is the template's own status. `link_status` is the status of the category parameter that ties the template to this leaf. `link_same_quantity_as` names a template already linked to the category that holds the same quantity (for example "Voltage Rating" from an older tree); the link then counts as `exists` and nothing is added. Otherwise null. |
| `optional` | A leaf most stocks do not need. The page leaves it unticked. |
| `status` | `create`, `exists` or `conflict` (see the rules). |
| `existing_structural` | The matched category's current flag. It is null when the category does not exist yet. |
| `structural_change` | Set for an existing family or parent that is not structural. Otherwise null. |
| `counts` | Totals for the whole tree, before any selection. |
| `missing_permissions` | The permissions an apply would still need: `staff`, `part_category.add`, or both. Empty means `can_apply`. |

## 2. `POST starter-categories/apply/`

```json
{
  "apply_id": "5f1c7e2a-8b3d-4c9e-a1f0-2d4b6c8e0a1b",
  "parent_category_id": 1,
  "selected_leaf_paths": ["Resistors/SMD", "Capacitors/MLCC"],
  "make_structural_category_ids": [1, 2]
}
```

| Field | Meaning |
|---|---|
| `apply_id` | One id per confirmed Create, kept across retries of that Create. Optional. |
| `parent_category_id` | Optional. Leave it out or send null for the top level. |
| `selected_leaf_paths` | The leaves to create. A family is created when any of its leaves is selected. |
| `make_structural_category_ids` | Optional. Each id must be the parent or the existing family of a selected leaf, with a `structural_change`. |

The apply does not trust the preview. It plans again under a lock on the plugin's configuration row, then works in this order:

1. The ticked structural changes.
2. The templates.
3. The families.
4. The leaves.
5. The links.

Everything runs in one transaction. Each record gets its own savepoint and passes InvenTree's `full_clean` before it is saved. A record InvenTree refuses is skipped with InvenTree's reason, together with whatever depends on it. Any other error rolls back the whole apply (`apply_failed`).

```json
{
  "outcome": "applied",
  "message": "Created 3 categories, 9 parameter templates and 14 category parameters. Made 2 structural. Skipped 2.",
  "apply_id": "5f1c7e2a-8b3d-4c9e-a1f0-2d4b6c8e0a1b",
  "replayed": false,
  "notices": [],
  "created": {
    "categories": [
      {"category_id": 3, "pathstring": "Electronics/Resistors", "structural": true},
      {"category_id": 4, "pathstring": "Electronics/Resistors/SMD", "structural": false},
      {"category_id": 5, "pathstring": "Electronics/Capacitors/MLCC", "structural": false}
    ],
    "parameter_templates": [{"parameter_template_id": 2, "name": "Tolerance", "units": ""}],
    "category_parameters": [
      {"category_parameter_id": 1, "category_id": 4, "category_pathstring": "Electronics/Resistors/SMD", "parameter_template_id": 2, "template_name": "Tolerance"}
    ]
  },
  "made_structural": [
    {"category_id": 1, "pathstring": "Electronics"},
    {"category_id": 2, "pathstring": "Electronics/Capacitors"}
  ],
  "existing": {"categories": 1, "parameter_templates": 0, "category_parameters": 0},
  "skipped": [
    {"kind": "parameter_template", "name": "Resistance", "reason": "\"Resistance\" exists with units \"kohm\"; the starter tree wants \"ohm\""},
    {"kind": "category_parameter", "name": "Resistors/SMD: Resistance", "reason": "\"Resistance\" exists with units \"kohm\"; the starter tree wants \"ohm\""}
  ]
}
```

`skipped[].kind` is one of:

- `structural_change`: a ticked category that InvenTree would not make structural.
- `category`: a structural leaf, or a family or leaf InvenTree refused.
- `parameter_template`
- `category_parameter`

Running the same selection again creates nothing. `existing` then counts everything.

### Refusals (200, nothing written)

| `outcome` | When | Extra keys |
|---|---|---|
| `permission_denied` | The user is not a superuser, and lacks a staff account or the `part_category.add` role. | `missing_permissions` |
| `selection_invalid` | A selected path is not a leaf of the tree. | `unknown_leaf_paths` |
| `selection_invalid` | A make-structural id is not offered for this selection. | `ineligible_category_ids` |
| `parent_category_missing` | The parent was deleted since the page loaded. | |
| `apply_failed` | Unexpected error. Everything was rolled back. Also sent when the `apply_id` belongs to another user. | |

A malformed body answers 400.

### Permissions

To apply, a user must either be a superuser, or have **both** of these:

- **A staff account.** InvenTree's own API lets only staff users create parameter templates.
- **The `part_category.add` role.** It covers both categories and category parameters.

The rule is the same whatever the selection holds. This is the strictest rule that still lets the people who could build this tree by hand build it here. The plan is open to every signed-in user.

### Retries

The page sends one `apply_id` per confirmed Create and keeps it when that Create is retried. An `apply_id` this user already applied is answered with the first result: `replayed` is true, one notice explains it, and nothing is created again. The result is rebuilt from the records that still exist. The 5 most recent applies are remembered.
