"""What creating the starter tree would do in this database: for every category, template and category-template link,
create, exists or conflict. Reads only; starter_apply.py writes.

Matching (never by primary key, since the tree comes from a file):
- A family matches an existing category with its name under the chosen parent (top level when none); a leaf matches a
  child of its family's existing category. Same name first; otherwise one that differs only in letter case, so a
  hand-made "resistors" is reused rather than given a "Resistors" twin. A family that does not exist yet has only new
  leaves.
- A template matches an existing ParameterTemplate by name, case-insensitively (InvenTree's own uniqueness rule).
- A link matches an existing PartCategoryParameterTemplate of that category and template. A leaf that already links a
  template of the same quantity under another name (a name that is now an alias, such as "Voltage Rating" from the
  0.11.0 tree for "Voltage - Rated") counts as linked (same_quantity_as names it), so re-applying never gives a
  category the same quantity twice; Settings › Duplicate parameters merges the two templates.

A template that exists is reused as it is, whatever its description or choices. It is a conflict, never changed and
never linked, when it could not work as the starter tree's template: it is disabled, it is a checkbox, its model type
is set to something other than parts, or its units differ (units that convert 1:1, such as "Ω" and "ohm", agree).
Every link to a conflicting template is a conflict too, unless that link already exists.

Structure: categories with children are structural, leaves are not. An existing leaf that is structural is a conflict
(parts cannot be filed in it), and so is every link it still lacks, since templates on it would never reach a part. An
existing family, or the chosen parent, that is not structural is reused with the warning NOT_STRUCTURAL_WARNING; the
page may offer to make it structural (StructuralChange), which InvenTree allows only while no part sits directly in it
(PartCategory.clean); the plan says whether it would, and why not.
"""

import math
from dataclasses import dataclass, field
from enum import StrEnum

from django.contrib.contenttypes.models import ContentType

from common.models import ParameterTemplate
from InvenTree.conversion import get_unit_registry
from part.models import Part, PartCategory, PartCategoryParameterTemplate

from .starter_tree import StarterCategory, StarterTemplate, StarterTree


class PlanStatus(StrEnum):
    CREATE = 'create'
    EXISTS = 'exists'
    CONFLICT = 'conflict'


@dataclass
class TemplatePlan:
    starter: StarterTemplate
    status: PlanStatus
    existing: ParameterTemplate | None = None
    conflict_reason: str | None = None


NOT_STRUCTURAL_WARNING = 'exists but is not structural'
STRUCTURAL_LEAF_CONFLICT = 'exists but is structural, so parts cannot be filed in it'


@dataclass
class StructuralChange:
    """Whether an existing non-structural category that should hold only categories could be made structural."""

    category: PartCategory
    direct_part_count: int

    @property
    def allowed(self) -> bool:
        return self.direct_part_count == 0

    @property
    def refusal(self) -> str | None:
        if self.allowed:
            return None
        parts = 'part sits' if self.direct_part_count == 1 else 'parts sit'
        return f'{self.direct_part_count} {parts} directly in "{self.category.pathstring}", so InvenTree keeps it non-structural'


def structural_change_for(category: PartCategory | None) -> StructuralChange | None:
    """None when there is nothing to change: no category, or one already structural."""
    if category is None or category.structural:
        return None
    return StructuralChange(category, category.partcount(cascade=False, active=False))


@dataclass
class CategoryPlan:
    """structural_change is set for an existing family that is not structural."""

    starter: StarterCategory
    status: PlanStatus
    existing: PartCategory | None = None
    notes: list[str] = field(default_factory=list)
    structural_change: StructuralChange | None = None
    conflict_reason: str | None = None


@dataclass
class LinkPlan:
    leaf_path: str
    template_name: str
    status: PlanStatus
    conflict_reason: str | None = None
    same_quantity_as: str | None = None


@dataclass
class StarterPlan:
    """categories are keyed by starter path, templates by lowercase name, links by (leaf path, lowercase name)."""

    tree: StarterTree
    parent_category: PartCategory | None
    parent_structural_change: StructuralChange | None
    categories: dict[str, CategoryPlan]
    templates: dict[str, TemplatePlan]
    links: dict[tuple[str, str], LinkPlan]

    def template_plan(self, template_name: str) -> TemplatePlan:
        return self.templates[template_name.lower()]

    def link_plan(self, leaf_path: str, template_name: str) -> LinkPlan:
        return self.links[(leaf_path, template_name.lower())]

    def structural_changes(self) -> dict[int, StructuralChange]:
        """Category id -> the change the page may opt into: the parent's and every existing non-structural family's."""
        changes = [self.parent_structural_change] + [each.structural_change for each in self.categories.values()]
        return {change.category.pk: change for change in changes if change is not None}


def units_agree(existing_units: str, starter_units: str) -> bool:
    """Same text, or both physical units that convert 1:1 in InvenTree's unit registry; no units agrees only with none."""
    existing_units = (existing_units or '').strip()
    starter_units = (starter_units or '').strip()
    if existing_units == starter_units:
        return True
    if not existing_units or not starter_units:
        return False
    try:
        registry = get_unit_registry()
        magnitude = registry.Quantity(1, existing_units).to(starter_units).magnitude
    except Exception:
        return False
    return math.isclose(float(magnitude), 1.0, rel_tol=1e-9)


def template_conflict_reason(existing: ParameterTemplate, starter: StarterTemplate, part_content_type) -> str | None:
    if not existing.enabled:
        return f'"{existing.name}" exists but is disabled'
    if existing.model_type_id is not None and existing.model_type_id != part_content_type.pk:
        return f'"{existing.name}" exists for {existing.model_type.name}, not for parts'
    if existing.checkbox:
        return f'"{existing.name}" exists as a checkbox'
    if not units_agree(existing.units, starter.units):
        return (
            f'"{existing.name}" exists with units "{existing.units or "none"}"; '
            f'the starter tree wants "{starter.units or "none"}"'
        )
    return None


def matching_category(candidates: list[PartCategory], name: str) -> PartCategory | None:
    """The candidate with exactly this name, else the oldest one whose name differs only in letter case."""
    for candidate in candidates:
        if candidate.name == name:
            return candidate
    case_insensitive_matches = sorted(
        (each for each in candidates if each.name.lower() == name.lower()), key=lambda each: each.pk
    )
    return case_insensitive_matches[0] if case_insensitive_matches else None


def _existing_templates_by_lowercase_name() -> dict[str, list[ParameterTemplate]]:
    templates: dict[str, list[ParameterTemplate]] = {}
    for template in ParameterTemplate.objects.select_related('model_type').order_by('pk'):
        templates.setdefault(template.name.lower(), []).append(template)
    return templates


def matching_template(candidates: list[ParameterTemplate], name: str) -> ParameterTemplate | None:
    """The candidate with exactly this name, else the oldest; InvenTree allows only one, older data may hold more."""
    for candidate in candidates:
        if candidate.name == name:
            return candidate
    return candidates[0] if candidates else None


def _existing_family_plan(family: StarterCategory, existing: PartCategory) -> CategoryPlan:
    change = structural_change_for(existing)
    return CategoryPlan(
        family, PlanStatus.EXISTS, existing, [NOT_STRUCTURAL_WARNING] if change else [], structural_change=change
    )


def _existing_leaf_plan(leaf: StarterCategory, existing: PartCategory) -> CategoryPlan:
    if existing.structural:
        return CategoryPlan(leaf, PlanStatus.CONFLICT, existing, conflict_reason=STRUCTURAL_LEAF_CONFLICT)
    return CategoryPlan(leaf, PlanStatus.EXISTS, existing)


def starter_plan_for(tree: StarterTree, parent_category: PartCategory | None) -> StarterPlan:
    """The whole tree against the database, under parent_category (None = top level). A handful of queries."""
    part_content_type = ContentType.objects.get_for_model(Part)
    existing_templates = _existing_templates_by_lowercase_name()
    templates: dict[str, TemplatePlan] = {}
    for starter_template in tree.templates:
        existing = matching_template(existing_templates.get(starter_template.name.lower(), []), starter_template.name)
        if existing is None:
            templates[starter_template.name.lower()] = TemplatePlan(starter_template, PlanStatus.CREATE)
            continue
        reason = template_conflict_reason(existing, starter_template, part_content_type)
        templates[starter_template.name.lower()] = TemplatePlan(
            starter_template, PlanStatus.CONFLICT if reason else PlanStatus.EXISTS, existing, reason
        )

    family_candidates = list(PartCategory.objects.filter(parent=parent_category))
    categories: dict[str, CategoryPlan] = {}
    existing_families: dict[str, PartCategory] = {}
    for family in tree.families:
        existing_family = matching_category(family_candidates, family.category.name)
        if existing_family is None:
            categories[family.category.path] = CategoryPlan(family.category, PlanStatus.CREATE)
        else:
            existing_families[family.category.name] = existing_family
            categories[family.category.path] = _existing_family_plan(family.category, existing_family)

    leaf_candidates_by_family_id: dict[int, list[PartCategory]] = {}
    for candidate in PartCategory.objects.filter(parent__in=list(existing_families.values())):
        leaf_candidates_by_family_id.setdefault(candidate.parent_id, []).append(candidate)
    for family in tree.families:
        existing_family = existing_families.get(family.category.name)
        candidates = leaf_candidates_by_family_id.get(existing_family.pk, []) if existing_family else []
        for leaf in family.leaves:
            existing_leaf = matching_category(candidates, leaf.name)
            categories[leaf.path] = (
                CategoryPlan(leaf, PlanStatus.CREATE)
                if existing_leaf is None
                else _existing_leaf_plan(leaf, existing_leaf)
            )

    existing_leaf_ids = [plan.existing.pk for plan in categories.values() if plan.existing and not plan.starter.is_family]
    existing_link_rows = list(
        PartCategoryParameterTemplate.objects.filter(category_id__in=existing_leaf_ids).values_list(
            'category_id', 'template_id', 'template__name'
        )
    )
    existing_link_pairs = {(category_id, template_id) for category_id, template_id, _ in existing_link_rows}
    linked_name_by_quantity: dict[tuple[int, str], str] = {}
    for category_id, _, linked_name in existing_link_rows:
        quantity = tree.template_of_quantity_named(linked_name)
        if quantity is not None:
            linked_name_by_quantity.setdefault((category_id, quantity.name.lower()), linked_name)
    links: dict[tuple[str, str], LinkPlan] = {}
    for leaf in tree.leaves:
        leaf_plan = categories[leaf.path]
        for template_name in leaf.template_names:
            template_plan = templates[template_name.lower()]
            link_exists = (
                leaf_plan.existing is not None
                and template_plan.existing is not None
                and (leaf_plan.existing.pk, template_plan.existing.pk) in existing_link_pairs
            )
            same_quantity_as = (
                linked_name_by_quantity.get((leaf_plan.existing.pk, template_name.lower()))
                if leaf_plan.existing is not None and not link_exists
                else None
            )
            if link_exists or same_quantity_as is not None:
                status, reason = PlanStatus.EXISTS, None
            elif leaf_plan.status == PlanStatus.CONFLICT:
                status, reason = PlanStatus.CONFLICT, f'"{leaf.path}" {leaf_plan.conflict_reason}'
            elif template_plan.status == PlanStatus.CONFLICT:
                status, reason = PlanStatus.CONFLICT, template_plan.conflict_reason
            else:
                status, reason = PlanStatus.CREATE, None
            links[(leaf.path, template_name.lower())] = LinkPlan(
                leaf.path, template_plan.starter.name, status, reason, same_quantity_as
            )

    return StarterPlan(tree, parent_category, structural_change_for(parent_category), categories, templates, links)


def _status_counts(statuses) -> dict[str, int]:
    counts = {status.value: 0 for status in PlanStatus}
    for status in statuses:
        counts[status.value] += 1
    return counts


def _template_json(template_plan: TemplatePlan) -> dict:
    existing = template_plan.existing
    return {
        'name': template_plan.starter.name,
        'units': template_plan.starter.units,
        'description': template_plan.starter.description,
        'choices': list(template_plan.starter.choices),
        'status': template_plan.status.value,
        'parameter_template_id': existing.pk if existing else None,
        'existing_units': (existing.units or '') if existing else None,
        'conflict_reason': template_plan.conflict_reason,
    }


def structural_change_json(change: StructuralChange | None) -> dict | None:
    if change is None:
        return None
    return {
        'warning': NOT_STRUCTURAL_WARNING,
        'direct_part_count': change.direct_part_count,
        'can_make_structural': change.allowed,
        'refusal': change.refusal,
    }


def _category_json(category_plan: CategoryPlan) -> dict:
    existing = category_plan.existing
    starter = category_plan.starter
    return {
        'existing_structural': existing.structural if existing else None,
        'structural_change': structural_change_json(category_plan.structural_change),
        'conflict_reason': category_plan.conflict_reason,
        'path': starter.path,
        'name': starter.name,
        'description': starter.description,
        'structural': starter.structural,
        'optional': starter.optional,
        'status': category_plan.status.value,
        'category_id': existing.pk if existing else None,
        'existing_pathstring': existing.pathstring if existing else None,
        'notes': list(category_plan.notes),
    }


def starter_plan_json(plan: StarterPlan) -> dict:
    """The plan as docs/api/starter-categories.md section 1 describes it."""
    families_json = []
    for family in plan.tree.families:
        leaves_json = []
        for leaf in family.leaves:
            leaf_json = _category_json(plan.categories[leaf.path])
            leaf_json['templates'] = [
                {
                    'name': plan.template_plan(name).starter.name,
                    'units': plan.template_plan(name).starter.units,
                    'template_status': plan.template_plan(name).status.value,
                    'link_status': plan.link_plan(leaf.path, name).status.value,
                    'conflict_reason': plan.link_plan(leaf.path, name).conflict_reason,
                    'link_same_quantity_as': plan.link_plan(leaf.path, name).same_quantity_as,
                }
                for name in leaf.template_names
            ]
            leaves_json.append(leaf_json)
        family_json = _category_json(plan.categories[family.category.path])
        family_json['leaves'] = leaves_json
        families_json.append(family_json)
    return {
        'tree': {'name': plan.tree.name, 'description': plan.tree.description},
        'parent_category': (
            {
                'category_id': plan.parent_category.pk,
                'pathstring': plan.parent_category.pathstring,
                'structural': plan.parent_category.structural,
                'structural_change': structural_change_json(plan.parent_structural_change),
            }
            if plan.parent_category
            else None
        ),
        'families': families_json,
        'templates': [_template_json(each) for each in plan.templates.values()],
        'counts': {
            'categories': _status_counts(each.status for each in plan.categories.values()),
            'parameter_templates': _status_counts(each.status for each in plan.templates.values()),
            'category_parameters': _status_counts(each.status for each in plan.links.values()),
        },
    }
