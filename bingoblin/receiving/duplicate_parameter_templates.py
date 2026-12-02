"""Duplicate parameter templates: find them, preview a merge, merge, and delete a duplicate nothing uses any more.

A duplicate (duplicate_parameter_templates) is a part template whose name is not a starter template's name but is,
unambiguously, a global alias of one for any supplier ("Package", LCSC's name for "Package / Case"; "Voltage Rating"
for "Voltage - Rated"), while a part template with that starter template's name (the canonical template) exists. A
name that is only a scoped alias (LCSC's resistor "Type") is never listed: elsewhere it is a quantity of its own.

Merge preview (merge_preview_for), one row per part holding a parameter of the duplicate (MergeAction):
- move: the canonical template is empty on the part; the value is stored as a user would type it into the canonical
  template (category_parameters.stored_value_typed_for; a duplicate with units is read in its units first);
- remove_same: both hold the same value (same trimmed text, or for a canonical template with units the same number),
  so only the duplicate's parameter goes;
- remove_empty: the duplicate's parameter is empty;
- conflict: both hold different values: skipped, the part keeps both;
- unreadable: the value cannot be stored in the canonical template (its units, choices or checkbox): skipped.
Nothing in a preview is written, and nothing is preselected on the page.

Merge (merge_duplicate_template) runs in the caller's transaction. It acts only on the parts the page showed with the
action it showed; each is planned again and one whose action changed is skipped ("changed since the preview"). One
savepoint per part: a refused value skips that part only. Category links (PartCategoryParameterTemplate) of the
duplicate are moved to the canonical template, or dropped where the category already links it, when the user also
may change part categories. The merge is recorded (merged_parameter_templates.py): its counts and who / when, and the
name now redirects to the canonical template in every later receive and part check. The duplicate template itself is
never deleted by a merge.

Delete (delete_unused_duplicate_template) is a separate step, only for a listed or merged duplicate that no parameter
of any model and no category uses any more, and only for staff users (InvenTree lets only staff change templates).
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count

from common.models import Parameter, ParameterTemplate
from part.models import Part, PartCategoryParameterTemplate

from ..starter_categories.starter_tree import comparable_supplier_name, electronics_starter_tree
from .category_parameters import stored_value_typed_for
from .merged_parameter_templates import MergedParameterTemplates
from .part_parameters import magnitude_inventree_reads, magnitude_of_existing_text, save_part_parameter
from .remembered_parameter_mappings import parameter_template_json, part_parameter_templates

MAXIMUM_MERGE_PREVIEW_PARTS = 2000


class MergeAction(StrEnum):
    MOVE = 'move'
    REMOVE_SAME = 'remove_same'
    REMOVE_EMPTY = 'remove_empty'
    CONFLICT = 'conflict'
    UNREADABLE = 'unreadable'


MERGING_ACTIONS = (MergeAction.MOVE, MergeAction.REMOVE_SAME, MergeAction.REMOVE_EMPTY)


@dataclass(frozen=True)
class DuplicateTemplate:
    duplicate: ParameterTemplate
    canonical: ParameterTemplate
    part_count: int
    other_model_count: int
    category_link_count: int
    merged_before: bool

    @property
    def deletable(self) -> bool:
        return not self.part_count and not self.other_model_count and not self.category_link_count


@dataclass(frozen=True)
class MergeRow:
    """value is what the canonical template would get (move only); reason says why a part is skipped."""

    part: Part
    action: MergeAction
    duplicate_value: str
    canonical_value: str | None
    value: str | None = None
    reason: str | None = None


def _part_content_type():
    return ContentType.objects.get_for_model(Part)


def canonical_template_for(template: ParameterTemplate, templates_by_name: dict[str, ParameterTemplate]):
    starter_template = electronics_starter_tree().template_of_quantity_named(template.name)
    if starter_template is None or comparable_supplier_name(starter_template.name) == comparable_supplier_name(
        template.name
    ):
        return None
    canonical = templates_by_name.get(comparable_supplier_name(starter_template.name))
    return canonical if canonical is not None and canonical.pk != template.pk else None


def duplicate_parameter_templates(plugin_slug: str) -> list[DuplicateTemplate]:
    """Every duplicate, by name, with how many parts and other models carry it and how many categories link it; a
    merged name whose duplicate template still exists is listed with its recorded canonical template."""
    offered = part_parameter_templates().in_bulk()
    templates_by_name = {comparable_supplier_name(each.name): each for each in offered.values()}
    merged = MergedParameterTemplates(plugin_slug).canonical_template_ids_by_merged_name()
    pairs = []
    for template in sorted(offered.values(), key=lambda each: (each.name.casefold(), each.pk)):
        canonical_id = merged.get(comparable_supplier_name(template.name))
        canonical = offered.get(canonical_id) if canonical_id is not None else None
        canonical = canonical if canonical is not None and canonical.pk != template.pk else None
        canonical = canonical or canonical_template_for(template, templates_by_name)
        if canonical is not None:
            pairs.append((template, canonical, canonical_id is not None))
    duplicate_ids = [each[0].pk for each in pairs]
    part_content_type = _part_content_type()
    part_counts = dict(
        Parameter.objects.filter(template_id__in=duplicate_ids, model_type=part_content_type)
        .values_list('template_id')
        .annotate(count=Count('pk'))
    )
    all_counts = dict(
        Parameter.objects.filter(template_id__in=duplicate_ids).values_list('template_id').annotate(count=Count('pk'))
    )
    link_counts = dict(
        PartCategoryParameterTemplate.objects.filter(template_id__in=duplicate_ids)
        .values_list('template_id')
        .annotate(count=Count('pk'))
    )
    return [
        DuplicateTemplate(
            duplicate=duplicate,
            canonical=canonical,
            part_count=part_counts.get(duplicate.pk, 0),
            other_model_count=all_counts.get(duplicate.pk, 0) - part_counts.get(duplicate.pk, 0),
            category_link_count=link_counts.get(duplicate.pk, 0),
            merged_before=merged_before,
        )
        for duplicate, canonical, merged_before in pairs
    ]


def duplicate_of(plugin_slug: str, duplicate_template_id: int) -> DuplicateTemplate | None:
    return next(
        (each for each in duplicate_parameter_templates(plugin_slug) if each.duplicate.pk == duplicate_template_id),
        None,
    )


def duplicate_template_json(duplicate: DuplicateTemplate) -> dict:
    return {
        'duplicate': parameter_template_json(duplicate.duplicate),
        'canonical': parameter_template_json(duplicate.canonical),
        'part_count': duplicate.part_count,
        'other_model_count': duplicate.other_model_count,
        'category_link_count': duplicate.category_link_count,
        'merged_before': duplicate.merged_before,
        'deletable': duplicate.deletable,
    }


def _typed_text_of_duplicate_value(value: str, duplicate: ParameterTemplate) -> str:
    duplicate_units = (duplicate.units or '').strip()
    if not duplicate_units:
        return value
    magnitude = magnitude_of_existing_text(value, duplicate_units)
    return f'{format(magnitude, ".12g")} {duplicate_units}' if magnitude is not None else value


def _same_value(duplicate_value: str, canonical_value: str, moved_value: str | None, canonical: ParameterTemplate):
    if duplicate_value == canonical_value or (moved_value is not None and moved_value == canonical_value):
        return True
    units = (canonical.units or '').strip()
    if not units or moved_value is None:
        return False
    current = magnitude_of_existing_text(canonical_value, units)
    moved = magnitude_inventree_reads(moved_value, units)
    return current is not None and moved is not None and math.isclose(current, moved, rel_tol=1e-9)


def merge_row_for(part: Part, duplicate_value: str, canonical_value: str | None, duplicate, canonical) -> MergeRow:
    duplicate_value = (duplicate_value or '').strip()
    canonical_value = (canonical_value or '').strip() or None
    if not duplicate_value:
        return MergeRow(part, MergeAction.REMOVE_EMPTY, duplicate_value, canonical_value)
    decision = stored_value_typed_for(_typed_text_of_duplicate_value(duplicate_value, duplicate), canonical)
    if canonical_value is None:
        if decision.value is None:
            return MergeRow(part, MergeAction.UNREADABLE, duplicate_value, None, reason=decision.skip_reason)
        return MergeRow(part, MergeAction.MOVE, duplicate_value, None, value=decision.value)
    if _same_value(duplicate_value, canonical_value, decision.value, canonical):
        return MergeRow(part, MergeAction.REMOVE_SAME, duplicate_value, canonical_value)
    return MergeRow(
        part,
        MergeAction.CONFLICT,
        duplicate_value,
        canonical_value,
        reason=f'The part has "{canonical_value}" in {canonical.name} and "{duplicate_value}" in {duplicate.name}.',
    )


def merge_preview_for(duplicate: ParameterTemplate, canonical: ParameterTemplate, part_ids=None) -> list[MergeRow]:
    """One row per part with a parameter of duplicate (only part_ids when given), by part name."""
    part_content_type = _part_content_type()
    duplicate_parameters = Parameter.objects.filter(template=duplicate, model_type=part_content_type)
    if part_ids is not None:
        duplicate_parameters = duplicate_parameters.filter(model_id__in=part_ids)
    duplicate_value_by_part_id = dict(duplicate_parameters.values_list('model_id', 'data')[:MAXIMUM_MERGE_PREVIEW_PARTS])
    canonical_value_by_part_id = dict(
        Parameter.objects.filter(
            template=canonical, model_type=part_content_type, model_id__in=duplicate_value_by_part_id
        ).values_list('model_id', 'data')
    )
    parts = Part.objects.filter(pk__in=duplicate_value_by_part_id).order_by('name', 'pk')
    return [
        merge_row_for(
            part,
            duplicate_value_by_part_id[part.pk],
            canonical_value_by_part_id.get(part.pk),
            duplicate,
            canonical,
        )
        for part in parts
    ]


def merge_row_json(row: MergeRow) -> dict:
    return {
        'part_id': row.part.pk,
        'part_name': row.part.full_name,
        'action': row.action.value,
        'duplicate_value': row.duplicate_value,
        'canonical_value': row.canonical_value,
        'value': row.value,
        'reason': row.reason,
    }


def merge_counts_of(rows: list[MergeRow]) -> dict:
    return {action.value: sum(1 for row in rows if row.action is action) for action in MergeAction}


@dataclass
class MergeResult:
    moved: list[dict]
    removed: list[dict]
    skipped: list[dict]
    category_links_moved: int = 0
    category_links_dropped: int = 0
    category_links_left: int = 0


def _relink_categories(duplicate: ParameterTemplate, canonical: ParameterTemplate, result: MergeResult) -> None:
    for link in PartCategoryParameterTemplate.objects.filter(template=duplicate).select_related('category'):
        if PartCategoryParameterTemplate.objects.filter(category=link.category, template=canonical).exists():
            link.delete()
            result.category_links_dropped += 1
        else:
            link.template = canonical
            link.save()
            result.category_links_moved += 1


def merge_duplicate_template(
    plugin_slug: str,
    duplicate: ParameterTemplate,
    canonical: ParameterTemplate,
    shown_actions_by_part_id: dict[int, str],
    user,
    *,
    may_change_categories: bool,
) -> MergeResult:
    """shown_actions_by_part_id: the parts the preview showed and the action it showed for each; conflicts and
    unreadable values are skipped. Must run inside a transaction."""
    part_content_type = _part_content_type()
    result = MergeResult(moved=[], removed=[], skipped=[])
    rows = merge_preview_for(duplicate, canonical, part_ids=list(shown_actions_by_part_id))
    rows_by_part_id = {row.part.pk: row for row in rows}
    for part_id, shown_action in shown_actions_by_part_id.items():
        row = rows_by_part_id.get(part_id)
        if row is None or row.action.value != shown_action:
            result.skipped.append({'part_id': part_id, 'reason': 'Changed since the preview; preview again.'})
            continue
        if row.action not in MERGING_ACTIONS:
            result.skipped.append({'part_id': part_id, 'reason': row.reason})
            continue
        try:
            with transaction.atomic():
                if row.action is MergeAction.MOVE:
                    save_part_parameter(row.part, part_content_type, canonical, row.value, user)
                Parameter.objects.filter(template=duplicate, model_type=part_content_type, model_id=part_id).delete()
        except ValidationError as error:
            reason = '; '.join(str(each) for each in error.messages) or 'InvenTree refused the value.'
            result.skipped.append({'part_id': part_id, 'reason': f'InvenTree refused "{row.value}": {reason}'})
            continue
        (result.moved if row.action is MergeAction.MOVE else result.removed).append(merge_row_json(row))
    if may_change_categories:
        _relink_categories(duplicate, canonical, result)
    result.category_links_left = PartCategoryParameterTemplate.objects.filter(template=duplicate).count()
    MergedParameterTemplates(plugin_slug).record(
        duplicate,
        canonical,
        user,
        moved_count=len(result.moved),
        removed_count=len(result.removed),
        conflict_count=len(result.skipped),
    )
    return result


def merge_result_json(result: MergeResult) -> dict:
    return {
        'moved': result.moved,
        'removed': result.removed,
        'skipped': result.skipped,
        'category_links_moved': result.category_links_moved,
        'category_links_dropped': result.category_links_dropped,
        'category_links_left': result.category_links_left,
    }


def delete_unused_duplicate_template(duplicate: DuplicateTemplate) -> str | None:
    """Deletes the duplicate template when nothing uses it (recounted under a row lock); returns why not, else None."""
    template = ParameterTemplate.objects.select_for_update().filter(pk=duplicate.duplicate.pk).first()
    if template is None:
        return 'The template is already gone.'
    if Parameter.objects.filter(template=template).exists():
        return f'Parameters still use "{template.name}"; merge them first.'
    if PartCategoryParameterTemplate.objects.filter(template=template).exists():
        return f'Categories still link "{template.name}"; merge with permission to change part categories first.'
    template.delete()
    return None
