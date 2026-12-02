"""Creating the selected part of the starter tree: only what is missing, never changing or deleting anything.

apply_starter_selection runs inside the caller's transaction (the apply view holds the PluginConfig row lock) and
plans again first, so what it creates is decided by the database as it is now, not by the page's preview. Order:
templates used by a selected leaf, then the families of the selected leaves, then those leaves, then their links. Each
record is created in its own savepoint after full_clean; a ValidationError or IntegrityError rolls back only that
record and skips it with the reason, along with whatever depends on it (the leaves of a family that failed, the links
of a leaf or template that failed). Any other error propagates and rolls back the whole apply.

A template is created for parts (model type Part), enabled, with the tree's units, description and choices. A family
is always created structural and a leaf never; a family goes under the chosen parent. Existing records are reused as
they are; conflicting templates, structural leaves and their links are skipped with the plan's reason. Running the
same selection again therefore creates nothing.

The one change to an existing record is opt-in: make_structural_category_ids names existing non-structural categories
the page's "Make structural" tick chose, each of which must be the chosen parent or the existing family of a selected
leaf (otherwise IneligibleStructuralChange, and nothing is written). Each is set structural first, in its own
savepoint, through InvenTree's full_clean, which refuses while a part sits directly in it; a refusal is a skip with
InvenTree's reason and leaves the category as it was.

Permissions (missing_starter_permissions): a superuser, or a staff user who also holds the InvenTree role
part_category.add. InvenTree's own API lets only staff users create parameter templates, and part_category.add covers
both categories and category parameters; requiring both whatever the selection holds is the strictest rule that still
lets the people who could build this tree by hand build it here.

Replays (StarterApplyRecords): each apply carries the page's apply_id, kept across retries of one click. The ids it
created, its existing counts and its skips are stored in this plugin's PluginConfig.metadata under
STARTER_APPLIES_METADATA_KEY (the MAXIMUM_REMEMBERED_APPLIES most recent; ids only, since every receive locks that
row), so a retry after a lost answer is answered with the first result, rebuilt from the database (records deleted
since are left out), instead of an empty one.
"""

from dataclasses import dataclass, field

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from common.models import ParameterTemplate
from part.models import Part, PartCategory, PartCategoryParameterTemplate
from plugin.models import PluginConfig
from users.permissions import check_user_role

from .starter_plan import PlanStatus, StarterPlan, starter_plan_for
from .starter_tree import StarterCategory, StarterTree

STARTER_APPLIES_METADATA_KEY = 'starter_category_applies'
MAXIMUM_REMEMBERED_APPLIES = 5
APPLY_ID_MAXIMUM_LENGTH = 100
STAFF_PERMISSION_NAME = 'staff'
PART_CATEGORY_ADD_PERMISSION_NAME = 'part_category.add'


def missing_starter_permissions(user) -> list[str]:
    if user is None or not user.is_active:
        return [STAFF_PERMISSION_NAME, PART_CATEGORY_ADD_PERMISSION_NAME]
    if user.is_superuser:
        return []
    missing = []
    if not user.is_staff:
        missing.append(STAFF_PERMISSION_NAME)
    if not check_user_role(user, 'part_category', 'add'):
        missing.append(PART_CATEGORY_ADD_PERMISSION_NAME)
    return missing


class IneligibleStructuralChange(ValueError):
    """A make-structural id that is not the parent or an existing non-structural family of the selection."""

    def __init__(self, category_ids: list[int]):
        super().__init__(f'these categories cannot be made structural here: {category_ids}')
        self.category_ids = category_ids


@dataclass(frozen=True)
class SkippedStarterItem:
    """kind: structural_change, category, parameter_template or category_parameter; name is a category path, a
    template name or "path: name"."""

    kind: str
    name: str
    reason: str


@dataclass
class StarterApplyResult:
    created_categories: list[PartCategory] = field(default_factory=list)
    created_templates: list[ParameterTemplate] = field(default_factory=list)
    created_links: list[PartCategoryParameterTemplate] = field(default_factory=list)
    made_structural: list[PartCategory] = field(default_factory=list)
    existing_category_count: int = 0
    existing_template_count: int = 0
    existing_link_count: int = 0
    skipped: list[SkippedStarterItem] = field(default_factory=list)


def _error_text(error: Exception) -> str:
    messages = getattr(error, 'messages', None)
    return '; '.join(str(each) for each in messages) if messages else (str(error) or type(error).__name__)


def _created_in_savepoint(record, already_verified_foreign_keys=()):
    """record after full_clean and save, or the reason InvenTree refused it (only that savepoint is rolled back).

    already_verified_foreign_keys names relations this apply itself just read from or created in the database, whose
    existence full_clean need not look up again (one query each; the database's foreign key constraint still holds).
    Every other check, InvenTree's clean() and plugin validation included, runs as always."""
    try:
        with transaction.atomic():
            record.full_clean(exclude=list(already_verified_foreign_keys))
            record.save()
        return record
    except (ValidationError, IntegrityError) as error:
        return _error_text(error)


def selected_leaves_of(tree: StarterTree, selected_leaf_paths) -> list[StarterCategory]:
    """The tree's leaves whose path was selected, in the tree's order."""
    selected = set(selected_leaf_paths)
    return [leaf for leaf in tree.leaves if leaf.path in selected]


def unknown_leaf_paths(tree: StarterTree, selected_leaf_paths) -> list[str]:
    known = set(tree.leaves_by_path())
    return sorted({each for each in selected_leaf_paths if each not in known})


def eligible_structural_changes(plan: StarterPlan, selected_leaves) -> dict:
    """Category id -> StructuralChange for the parent and the existing non-structural families of selected leaves."""
    selected_family_paths = {leaf.family_name for leaf in selected_leaves}
    changes = {}
    if plan.parent_structural_change is not None:
        changes[plan.parent_structural_change.category.pk] = plan.parent_structural_change
    for path, category_plan in plan.categories.items():
        if path in selected_family_paths and category_plan.structural_change is not None:
            changes[category_plan.structural_change.category.pk] = category_plan.structural_change
    return changes


def _apply_structural_changes(changes, result: StarterApplyResult) -> None:
    for change in changes:
        category = change.category
        if not change.allowed:
            result.skipped.append(SkippedStarterItem('structural_change', category.pathstring, change.refusal))
            continue
        category.structural = True
        changed = _created_in_savepoint(category)
        if isinstance(changed, str):
            category.refresh_from_db()
            result.skipped.append(SkippedStarterItem('structural_change', category.pathstring, changed))
        else:
            result.made_structural.append(category)


def apply_starter_selection(
    tree: StarterTree, parent_category: PartCategory | None, selected_leaf_paths, make_structural_category_ids=()
) -> StarterApplyResult:
    """Creates what the selected leaves need and is missing; see the module docstring for order and failures."""
    plan = starter_plan_for(tree, parent_category)
    selected_leaves = selected_leaves_of(tree, selected_leaf_paths)
    eligible = eligible_structural_changes(plan, selected_leaves)
    requested_ids = list(dict.fromkeys(make_structural_category_ids))
    ineligible_ids = [each for each in requested_ids if each not in eligible]
    if ineligible_ids:
        raise IneligibleStructuralChange(ineligible_ids)
    result = StarterApplyResult()
    _apply_structural_changes([eligible[each] for each in requested_ids], result)
    available_templates = _available_templates(plan, selected_leaves, result)
    available_categories = _available_categories(plan, tree, parent_category, selected_leaves, result)

    for leaf in selected_leaves:
        leaf_category = available_categories.get(leaf.path)
        for template_name in leaf.template_names:
            link_plan = plan.link_plan(leaf.path, template_name)
            link_name = f'{leaf.path}: {link_plan.template_name}'
            if link_plan.status == PlanStatus.EXISTS:
                result.existing_link_count += 1
                continue
            if link_plan.status == PlanStatus.CONFLICT:
                result.skipped.append(SkippedStarterItem('category_parameter', link_name, link_plan.conflict_reason))
                continue
            template = available_templates.get(template_name.lower())
            if leaf_category is None or template is None:
                result.skipped.append(
                    SkippedStarterItem(
                        'category_parameter',
                        link_name,
                        'its category could not be created' if leaf_category is None else 'its template could not be created',
                    )
                )
                continue
            created = _created_in_savepoint(
                PartCategoryParameterTemplate(category=leaf_category, template=template),
                already_verified_foreign_keys=('category', 'template'),
            )
            if isinstance(created, str):
                result.skipped.append(SkippedStarterItem('category_parameter', link_name, created))
            else:
                result.created_links.append(created)
    return result


def _available_templates(plan: StarterPlan, selected_leaves, result: StarterApplyResult) -> dict[str, ParameterTemplate]:
    """Lowercase name -> the existing or created template, for every template a selected leaf uses and that works."""
    part_content_type = ContentType.objects.get_for_model(Part)
    needed_lowercase_names = list(dict.fromkeys(name.lower() for leaf in selected_leaves for name in leaf.template_names))
    available: dict[str, ParameterTemplate] = {}
    for lowercase_name in needed_lowercase_names:
        template_plan = plan.templates[lowercase_name]
        starter = template_plan.starter
        if template_plan.status == PlanStatus.EXISTS:
            result.existing_template_count += 1
            available[lowercase_name] = template_plan.existing
            continue
        if template_plan.status == PlanStatus.CONFLICT:
            result.skipped.append(SkippedStarterItem('parameter_template', starter.name, template_plan.conflict_reason))
            continue
        created = _created_in_savepoint(
            ParameterTemplate(
                name=starter.name,
                units=starter.units,
                description=starter.description,
                choices=','.join(starter.choices),
                model_type=part_content_type,
                enabled=True,
            ),
            already_verified_foreign_keys=('model_type',),
        )
        if isinstance(created, str):
            result.skipped.append(SkippedStarterItem('parameter_template', starter.name, created))
        else:
            result.created_templates.append(created)
            available[lowercase_name] = created
    return available


def _available_categories(
    plan: StarterPlan, tree: StarterTree, parent_category: PartCategory | None, selected_leaves, result
) -> dict[str, PartCategory]:
    """Starter path -> the existing or created category, for the selected leaves and their families."""
    available: dict[str, PartCategory] = {}
    selected_family_names = {leaf.family_name for leaf in selected_leaves}
    selected_leaf_paths = {leaf.path for leaf in selected_leaves}
    for family in tree.families:
        if family.category.name not in selected_family_names:
            continue
        family_category = _existing_or_created_category(plan, family.category, parent_category, result)
        if family_category is None:
            continue
        available[family.category.path] = family_category
        for leaf in family.leaves:
            if leaf.path not in selected_leaf_paths:
                continue
            leaf_category = _existing_or_created_category(plan, leaf, family_category, result)
            if leaf_category is not None:
                available[leaf.path] = leaf_category
    for leaf in selected_leaves:
        if leaf.family_name not in available:
            result.skipped.append(SkippedStarterItem('category', leaf.path, 'its family could not be created'))
    return available


def _existing_or_created_category(
    plan: StarterPlan, starter: StarterCategory, parent: PartCategory | None, result: StarterApplyResult
) -> PartCategory | None:
    category_plan = plan.categories[starter.path]
    if category_plan.status == PlanStatus.EXISTS:
        result.existing_category_count += 1
        return category_plan.existing
    if category_plan.status == PlanStatus.CONFLICT:
        result.skipped.append(SkippedStarterItem('category', starter.path, category_plan.conflict_reason))
        return None
    created = _created_in_savepoint(
        PartCategory(name=starter.name, description=starter.description, parent=parent, structural=starter.is_family),
        already_verified_foreign_keys=('parent',),
    )
    if isinstance(created, str):
        result.skipped.append(SkippedStarterItem('category', starter.path, created))
        return None
    result.created_categories.append(created)
    return created


def starter_apply_result_json(result: StarterApplyResult) -> dict:
    return {
        'created': {
            'categories': [
                {'category_id': each.pk, 'pathstring': each.pathstring, 'structural': bool(each.structural)}
                for each in result.created_categories
            ],
            'parameter_templates': [
                {'parameter_template_id': each.pk, 'name': each.name, 'units': each.units or ''}
                for each in result.created_templates
            ],
            'category_parameters': [
                {
                    'category_parameter_id': each.pk,
                    'category_id': each.category_id,
                    'category_pathstring': each.category.pathstring,
                    'parameter_template_id': each.template_id,
                    'template_name': each.template.name,
                }
                for each in result.created_links
            ],
        },
        'made_structural': [
            {'category_id': each.pk, 'pathstring': each.pathstring} for each in result.made_structural
        ],
        'existing': {
            'categories': result.existing_category_count,
            'parameter_templates': result.existing_template_count,
            'category_parameters': result.existing_link_count,
        },
        'skipped': [{'kind': each.kind, 'name': each.name, 'reason': each.reason} for each in result.skipped],
    }


def starter_applied_message(result: StarterApplyResult) -> str:
    created = (
        f'Created {len(result.created_categories)} categories, {len(result.created_templates)} parameter templates '
        f'and {len(result.created_links)} category parameters.'
    )
    made_structural = f' Made {len(result.made_structural)} structural.' if result.made_structural else ''
    skipped = f' Skipped {len(result.skipped)}.' if result.skipped else ''
    return created + made_structural + skipped


class StarterApplyRecords:
    """apply_id -> {username, applied_at, created ids, existing counts, skipped} on the PluginConfig row of plugin_slug;
    written under its lock."""

    def __init__(self, plugin_slug: str):
        self.plugin_slug = plugin_slug

    @staticmethod
    def _stored_from(plugin_config: PluginConfig | None) -> dict:
        if plugin_config is None:
            return {}
        stored = (plugin_config.metadata or {}).get(STARTER_APPLIES_METADATA_KEY, {})
        return stored if isinstance(stored, dict) else {}

    def recorded(self, apply_id: str | None) -> dict | None:
        """The stored entry of apply_id, or None."""
        if not apply_id:
            return None
        entry = self._stored_from(PluginConfig.objects.filter(key=self.plugin_slug).first()).get(apply_id)
        return entry if isinstance(entry, dict) else None

    def record(self, apply_id: str | None, username: str, result: StarterApplyResult) -> None:
        """Call inside a transaction that holds the select_for_update lock on the PluginConfig row."""
        if not apply_id:
            return
        plugin_config = PluginConfig.objects.filter(key=self.plugin_slug).first()
        if plugin_config is None:
            return
        stored = dict(self._stored_from(plugin_config))
        stored[apply_id] = {
            'username': username,
            'applied_at': timezone.now().isoformat(),
            'created_category_ids': [each.pk for each in result.created_categories],
            'created_parameter_template_ids': [each.pk for each in result.created_templates],
            'created_category_parameter_ids': [each.pk for each in result.created_links],
            'made_structural_category_ids': [each.pk for each in result.made_structural],
            'existing': {
                'categories': result.existing_category_count,
                'parameter_templates': result.existing_template_count,
                'category_parameters': result.existing_link_count,
            },
            'skipped': [{'kind': each.kind, 'name': each.name, 'reason': each.reason} for each in result.skipped],
        }
        most_recent = sorted(stored.items(), key=lambda item: str((item[1] or {}).get('applied_at', '')), reverse=True)
        metadata = dict(plugin_config.metadata or {})
        metadata[STARTER_APPLIES_METADATA_KEY] = dict(most_recent[:MAXIMUM_REMEMBERED_APPLIES])
        PluginConfig.objects.filter(pk=plugin_config.pk).update(metadata=metadata)


def _stored_ids(entry: dict, key: str) -> list[int]:
    ids = entry.get(key)
    return [each for each in ids if isinstance(each, int) and not isinstance(each, bool)] if isinstance(ids, list) else []


def _stored_count(existing: object, key: str) -> int:
    count = existing.get(key) if isinstance(existing, dict) else None
    return count if isinstance(count, int) and not isinstance(count, bool) else 0


def recorded_starter_apply_result(entry: dict) -> StarterApplyResult:
    """The result a stored apply entry describes, from the records that still exist, in creation order."""

    def still_existing(model, ids: list[int], *related) -> list:
        by_id = model.objects.select_related(*related).in_bulk(ids)
        return [by_id[each] for each in ids if each in by_id]

    existing = entry.get('existing')
    skipped = entry.get('skipped') if isinstance(entry.get('skipped'), list) else []
    return StarterApplyResult(
        created_categories=still_existing(PartCategory, _stored_ids(entry, 'created_category_ids')),
        created_templates=still_existing(ParameterTemplate, _stored_ids(entry, 'created_parameter_template_ids')),
        created_links=still_existing(
            PartCategoryParameterTemplate,
            _stored_ids(entry, 'created_category_parameter_ids'),
            'category',
            'template',
        ),
        made_structural=still_existing(PartCategory, _stored_ids(entry, 'made_structural_category_ids')),
        existing_category_count=_stored_count(existing, 'categories'),
        existing_template_count=_stored_count(existing, 'parameter_templates'),
        existing_link_count=_stored_count(existing, 'category_parameters'),
        skipped=[
            SkippedStarterItem(str(each.get('kind', '')), str(each.get('name', '')), str(each.get('reason', '')))
            for each in skipped
            if isinstance(each, dict)
        ],
    )
