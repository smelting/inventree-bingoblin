"""Part check: compare an existing part's parameters and photo with DigiKey's product, and apply what the user ticked.

Independent of the scan: part_check_plan_for takes a Part and a verified DigiKeyProduct, so a part-page button or a
bulk check can use it as the scan card does. Reading never writes, except that remembered parameter mappings of
templates that are gone are dropped (as for Receive).

Parameters: which template and which value are decided exactly as for a received part (receiving/part_parameters.py,
with the part's category first; the same value rules). A fill row for a quantity the part already holds in another
template (same_quantity_held_in) is not ticked by default. Each row
then compares DigiKey's value with the part's current parameter of that template (ParameterCheckStatus):
- fill: the part has no parameter of that template, or it is empty. Ticked by default.
- same: the same value in the same text. Nothing to do.
- reformat: the same value in other text (a units template whose current value is the same number: its data_numeric,
  else its text as InvenTree reads it, else as BinGoblin reads a DigiKey value form, so "33 Ohms" next to DigiKey's
  "33 Ohms" stored as "33" in an ohm template; a checkbox spelled differently). Ticked by default: the value
  does not change, only its text becomes what BinGoblin stores today, which is what parts received before 0.4.1 with
  doubled units need.
- different: another value: for a units template a different number (or current text neither InvenTree nor BinGoblin
  reads as one), for a checkbox another truth value, otherwise other trimmed text. Never ticked by
  default; the row shows both values, and only a tick overwrites.
- no_value: the template is known but DigiKey's value is not stored for certain (skip_reason says why).
- no_template: no template (unmatched, or skipped by choice or by mapping); the card offers the template picker.
Photo (PartPhotoCheck): a part without an image is offered DigiKey's photo, ticked by default; a part with one shows
it and offers replacing it, never ticked by default. Only when the DOWNLOAD_PART_PHOTOS setting is on and the photo
URL passes the same download rules as Receive (https, the supplier's host allowlist).

Applying (apply_part_check) runs in the caller's locked transaction and changes only what the user ticked and what is
still as the user saw it: a ticked row is written only while its current value equals the expected_current_value the
client sent (else it is reported as not changed, "changed since it was shown"). Parameters are written by
write_part_parameters, one savepoint each: a value InvenTree refuses skips only that row.

Category parameters (receiving/category_parameters.py, with_category_parameters_of_part): every template of the part's
category that the part has no value for gets a row, filled by a ticked fill row, a ticked proposal (category default,
or DigiKey's value for a part checked from a non-DigiKey label), a typed value, or left empty on purpose; Apply is
refused while one is missing or a typed value is invalid, and the source of each is recorded with the check. Nothing
is deleted for a template left empty. The user's template picks
are remembered. The photo is downloaded by the caller after the commit (attach_product_photo_to_part), only while the
part's image state is still what was ticked ("add" needs no image, "replace" an image). The result is recorded in the
part's metadata under PART_CHECKS_METADATA_KEY {check_id: {...}} (the newest MAXIMUM_RECORDED_PART_CHECKS), so a
retried submission with the same check id is answered from there and never writes twice.
"""

import math
from dataclasses import dataclass, field, replace
from enum import StrEnum

from django.contrib.contenttypes.models import ContentType

from common.models import Parameter
from InvenTree.helpers import str2bool
from part.models import Part

from .. import PLUGIN_VERSION
from ..receiving.category_parameters import (
    CategoryParameterPlan,
    SupplierFilledValue,
    category_parameter_plan_for,
    category_parameter_plan_json,
    category_template_ids_of,
    recorded_category_parameters_json,
    write_category_parameters,
)
from ..receiving.identify_label import ParameterTemplateChoice
from ..receiving.inventree_matching import MatchRejectedChoice
from ..receiving.part_parameters import (
    PlannedPartParameter,
    magnitude_inventree_reads,
    magnitude_of_existing_text,
    parameter_quantities_for,
    part_parameter_plan_for,
    planned_part_parameter_json,
    remember_parameter_picks,
    write_part_parameters,
)
from ..receiving.remembered_parameter_mappings import RememberedParameterMappings
from ..scanner.scanned_label import Supplier
from ..suppliers.digikey_api.products import DigiKeyProduct
from ..suppliers.product_photos import ProductPhotoSource, photo_url_is_downloadable, product_photo_source_for

PART_CHECKS_METADATA_KEY = 'bingoblin_part_checks'
MAXIMUM_RECORDED_PART_CHECKS = 20
PART_CHECK_NEEDS_PERMISSION_NAME = 'part.change'
CHANGED_SINCE_SHOWN_REASON = 'Its current value changed since it was shown, so it was not overwritten. Check again.'


class ParameterCheckStatus(StrEnum):
    FILL = 'fill'
    SAME = 'same'
    REFORMAT = 'reformat'
    DIFFERENT = 'different'
    NO_VALUE = 'no_value'
    NO_TEMPLATE = 'no_template'


WRITABLE_PARAMETER_STATUSES = (ParameterCheckStatus.FILL, ParameterCheckStatus.REFORMAT, ParameterCheckStatus.DIFFERENT)
TICKED_BY_DEFAULT_PARAMETER_STATUSES = (ParameterCheckStatus.FILL, ParameterCheckStatus.REFORMAT)


class PhotoCheckStatus(StrEnum):
    ADD = 'add'
    REPLACE = 'replace'
    UNAVAILABLE = 'unavailable'


@dataclass(frozen=True)
class ParameterCheck:
    """current_value is the part's parameter text for the template (None when it has none); same_quantity_held_in
    names another template of the same quantity the part already has a value in (a fill row is then not ticked by
    default: ticking it would give the part the quantity twice, which Settings › Duplicate parameters repairs)."""

    planned: PlannedPartParameter
    status: ParameterCheckStatus
    current_value: str | None
    same_quantity_held_in: str | None = None

    @property
    def template_id(self) -> int | None:
        return self.planned.template.pk if self.planned.template is not None else None

    @property
    def ticked_by_default(self) -> bool:
        if self.status is ParameterCheckStatus.FILL and self.same_quantity_held_in is not None:
            return False
        return self.status in TICKED_BY_DEFAULT_PARAMETER_STATUSES


@dataclass(frozen=True)
class PartPhotoCheck:
    """source is where the photo would come from (None when unavailable); reason says why it is unavailable."""

    status: PhotoCheckStatus
    source: ProductPhotoSource | None
    current_image_url: str | None
    reason: str | None = None

    @property
    def ticked_by_default(self) -> bool:
        return self.status is PhotoCheckStatus.ADD


@dataclass(frozen=True)
class PartCheckPlan:
    part: Part
    manufacturer_part_number: str
    parameters: tuple[ParameterCheck, ...]
    photo: PartPhotoCheck
    rejected_choices: tuple[MatchRejectedChoice, ...] = ()
    category_parameters: CategoryParameterPlan | None = None

    def parameter_for_template(self, template_id: int) -> ParameterCheck | None:
        return next((each for each in self.parameters if each.template_id == template_id), None)


def current_parameters_by_template_id(part: Part) -> dict[int, Parameter]:
    part_content_type = ContentType.objects.get_for_model(Part)
    return {
        each.template_id: each
        for each in Parameter.objects.filter(model_type=part_content_type, model_id=part.pk).select_related('template')
    }


def _numbers_agree(first: float | None, second: float | None) -> bool:
    return first is not None and second is not None and math.isclose(first, second, rel_tol=1e-9, abs_tol=0.0)


def compared_status(planned: PlannedPartParameter, current: Parameter | None) -> ParameterCheckStatus:
    if planned.template is None:
        return ParameterCheckStatus.NO_TEMPLATE
    if planned.value is None:
        return ParameterCheckStatus.NO_VALUE
    current_text = (current.data or '').strip() if current is not None else ''
    if not current_text:
        return ParameterCheckStatus.FILL
    if current_text == planned.value:
        return ParameterCheckStatus.SAME
    template = planned.template
    units = (template.units or '').strip()
    if template.checkbox:
        same_truth = str2bool(current_text) == str2bool(planned.value)
        return ParameterCheckStatus.REFORMAT if same_truth else ParameterCheckStatus.DIFFERENT
    if units:
        current_number = current.data_numeric
        if current_number is None:
            current_number = magnitude_of_existing_text(current_text, units)
        proposed_number = magnitude_inventree_reads(planned.value, units)
        if _numbers_agree(current_number, proposed_number):
            return ParameterCheckStatus.REFORMAT
    return ParameterCheckStatus.DIFFERENT


def _part_image_url(part: Part) -> str | None:
    if not part.image:
        return None
    try:
        return part.image.url
    except Exception:
        return None


def part_photo_check_for(part: Part, supplier: Supplier, photo_url: str | None, download_part_photos: bool) -> PartPhotoCheck:
    current_image_url = _part_image_url(part)
    if not download_part_photos:
        return PartPhotoCheck(
            PhotoCheckStatus.UNAVAILABLE, None, current_image_url, 'Downloading part photos is off in the plugin settings.'
        )
    source = product_photo_source_for(supplier, photo_url)
    if source.photo_url is None:
        return PartPhotoCheck(PhotoCheckStatus.UNAVAILABLE, None, current_image_url, f'{supplier.value} has no photo of this part.')
    if not photo_url_is_downloadable(source):
        return PartPhotoCheck(
            PhotoCheckStatus.UNAVAILABLE,
            None,
            current_image_url,
            f'{source.supplier_name}\'s photo link is not one BinGoblin downloads from.',
        )
    status = PhotoCheckStatus.REPLACE if current_image_url or part.image else PhotoCheckStatus.ADD
    return PartPhotoCheck(status, source, current_image_url)


def with_category_parameters_of_part(
    plan: PartCheckPlan,
    typed_values: dict[int, str],
    *,
    leave_missing_empty: bool,
    digikey_fallback_for,
    accepted_proposal_template_ids: set[int] | None,
    quantities=None,
) -> PartCheckPlan:
    """The plan with a row for every template of the part's category the part has no value for: filled by a ticked
    fill row of the supplier, else proposed (category default, DigiKey for a non-DigiKey label), typed or missing. A proposal is
    written only while ticked: accepted_proposal_template_ids, None while only showing the plan (all ticked)."""
    if plan.part.category is None:
        return plan
    current = current_parameters_by_template_id(plan.part)
    already_set = {template_id for template_id, each in current.items() if (each.data or '').strip()}
    supplier_filled = {
        each.template_id: SupplierFilledValue(each.planned.value, each.planned.digikey_parameter.parameter_text)
        for each in plan.parameters
        if each.status is ParameterCheckStatus.FILL
        and (accepted_proposal_template_ids is None or each.template_id in accepted_proposal_template_ids)
    }
    category_parameters = category_parameter_plan_for(
        plan.part.category,
        supplier_filled,
        already_set,
        typed_values,
        leave_missing_empty=leave_missing_empty,
        digikey_fallback_for=digikey_fallback_for,
        accepted_proposal_template_ids=accepted_proposal_template_ids,
        quantities=quantities,
    )
    return replace(plan, category_parameters=category_parameters)


def part_check_plan_for(
    part: Part,
    product: DigiKeyProduct,
    supplier: Supplier,
    choices: tuple[ParameterTemplateChoice, ...],
    remembered_mappings: RememberedParameterMappings,
    *,
    download_part_photos: bool,
) -> PartCheckPlan:
    supplier_category = product.deepest_category
    parameter_plan = part_parameter_plan_for(
        product.parameters,
        choices,
        remembered_mappings,
        may_write_part_parameters=True,
        supplier_category_name=supplier_category.name if supplier_category is not None else None,
        category_template_ids=category_template_ids_of(part.category),
    )
    current = current_parameters_by_template_id(part)
    quantities = parameter_quantities_for(remembered_mappings.plugin_slug)
    held_template_name_by_quantity: dict[str, str] = {}
    for template_id, parameter in sorted(current.items()):
        template = quantities.offered_templates.get(template_id)
        if template is not None and (parameter.data or '').strip():
            held_template_name_by_quantity.setdefault(quantities.key_of(template), template.name)
    parameters = tuple(
        ParameterCheck(
            planned,
            compared_status(planned, current.get(planned.template.pk) if planned.template is not None else None),
            current[planned.template.pk].data
            if planned.template is not None and planned.template.pk in current
            else None,
            held_template_name_by_quantity.get(quantities.key_of(planned.template))
            if planned.template is not None
            and held_template_name_by_quantity.get(quantities.key_of(planned.template)) != planned.template.name
            else None,
        )
        for planned in parameter_plan.entries
    )
    return PartCheckPlan(
        part=part,
        manufacturer_part_number=product.manufacturer_product_number,
        parameters=parameters,
        photo=part_photo_check_for(part, supplier, product.photo_url, download_part_photos),
        rejected_choices=parameter_plan.rejected_choices,
    )


@dataclass(frozen=True)
class ParameterSelection:
    """The client's tick: overwrite the template's parameter, which it saw as expected_current_value (None = none)."""

    parameter_template_id: int
    expected_current_value: str | None


@dataclass
class PartCheckApplied:
    """parameters_changed / parameters_not_changed are the response rows; photo_to_attach is the ticked photo action
    the caller carries out after the commit (None when none), and photo_attached / photo_notice its outcome."""

    parameters_changed: list[dict]
    parameters_not_changed: list[dict]
    notices: list[str] = field(default_factory=list)
    photo_action: str | None = None
    photo_to_attach: ProductPhotoSource | None = None
    photo_attached: bool = False
    category_parameters: list[dict] | None = None


def _template_reference(check: ParameterCheck) -> dict:
    return {'parameter_template_id': check.planned.template.pk, 'name': check.planned.template.name}


def _not_changed_row(check: ParameterCheck, reason: str) -> dict:
    return {
        'digikey_parameter_id': check.planned.digikey_parameter.parameter_id,
        'digikey_name': check.planned.digikey_parameter.parameter_text,
        'template': _template_reference(check),
        'current_value': check.current_value,
        'value': check.planned.value,
        'reason': reason,
    }


def _comparable_current(value: str | None) -> str | None:
    return (value or '').strip() or None


def apply_part_check(
    plan: PartCheckPlan,
    parameter_selections: tuple[ParameterSelection, ...],
    photo_action: str | None,
    remembered_mappings: RememberedParameterMappings,
    user,
) -> PartCheckApplied:
    """Inside the caller's transaction; writes only the ticked rows that are still as the user saw them. The
    supplier named in notices is remembered_mappings' (the label's)."""
    supplier_name = remembered_mappings.supplier.value
    applied = PartCheckApplied(parameters_changed=[], parameters_not_changed=[])
    to_write: list[ParameterCheck] = []
    category_template_ids = (
        {each.template.pk for each in plan.category_parameters.rows} if plan.category_parameters is not None else set()
    )
    for selection in parameter_selections:
        check = plan.parameter_for_template(selection.parameter_template_id)
        if check is None and selection.parameter_template_id in category_template_ids:
            continue
        if check is None:
            applied.notices.append(
                f'Parameter template {selection.parameter_template_id} is not filled from {supplier_name} for this part, so '
                'it was not changed.'
            )
            continue
        if check.status not in WRITABLE_PARAMETER_STATUSES:
            continue
        if _comparable_current(check.current_value) != _comparable_current(selection.expected_current_value):
            applied.parameters_not_changed.append(_not_changed_row(check, CHANGED_SINCE_SHOWN_REASON))
            continue
        if check not in to_write:
            to_write.append(check)

    written = write_part_parameters(plan.part, tuple(each.planned for each in to_write), user, supplier_name)
    by_template_id = {each.template_id: each for each in to_write}
    for row in written.filled:
        check = by_template_id[row['template']['parameter_template_id']]
        applied.parameters_changed.append(
            {
                **row,
                'value_before': check.current_value,
                'status': check.status.value,
            }
        )
    for row in written.skipped:
        check = by_template_id[row['template']['parameter_template_id']]
        applied.parameters_not_changed.append(_not_changed_row(check, row['reason']))
    applied.notices.extend(written.notices)
    remember_parameter_picks(tuple(each.planned for each in plan.parameters), remembered_mappings, user)
    if plan.category_parameters is not None:
        write_category_parameters(plan.part, plan.category_parameters, user)
        applied.category_parameters = recorded_category_parameters_json(plan.category_parameters)

    if photo_action is not None:
        applied.photo_action = photo_action
        if plan.photo.status.value != photo_action or plan.photo.source is None:
            applied.notices.append(
                'The part\'s photo changed since it was shown, so it was not touched. Check again.'
                if plan.photo.status is not PhotoCheckStatus.UNAVAILABLE
                else f'No {supplier_name} photo was added: {plan.photo.reason}'
            )
        else:
            applied.photo_to_attach = plan.photo.source
    return applied


def part_checks_recorded_on(part: Part) -> dict:
    return dict((part.metadata or {}).get(PART_CHECKS_METADATA_KEY) or {})


def record_part_check(part_id: int, check_id: str, record: dict) -> None:
    """Read-modify-write of the part's metadata column only (no Part.save, so no other field or signal is touched)."""
    part = Part.objects.get(pk=part_id)
    recorded = part_checks_recorded_on(part)
    recorded[check_id] = {**record, 'plugin_version': PLUGIN_VERSION}
    newest = dict(
        sorted(recorded.items(), key=lambda each: each[1].get('checked_at') or '')[-MAXIMUM_RECORDED_PART_CHECKS:]
    )
    metadata = dict(part.metadata or {})
    metadata[PART_CHECKS_METADATA_KEY] = newest
    Part.objects.filter(pk=part_id).update(metadata=metadata)


def part_checked_by_check_id(check_id: str | None) -> Part | None:
    check_id = (check_id or '').strip()
    if not check_id:
        return None
    return Part.objects.filter(**{f'metadata__{PART_CHECKS_METADATA_KEY}__has_key': check_id}).order_by('pk').first()


def parameter_check_json(check: ParameterCheck) -> dict:
    return {
        **planned_part_parameter_json(check.planned),
        'status': check.status.value,
        'current_value': check.current_value,
        'ticked_by_default': check.ticked_by_default,
        'same_quantity_held_in': check.same_quantity_held_in,
    }


def part_photo_check_json(photo: PartPhotoCheck) -> dict:
    return {
        'status': photo.status.value,
        'current_image_url': photo.current_image_url,
        'digikey_photo_url': photo.source.photo_url if photo.source is not None else None,
        'ticked_by_default': photo.ticked_by_default,
        'reason': photo.reason,
    }


def part_check_plan_json(plan: PartCheckPlan) -> dict:
    return {
        'parameters': [parameter_check_json(each) for each in plan.parameters],
        'photo': part_photo_check_json(plan.photo),
        'category_parameters': category_parameter_plan_json(plan.category_parameters),
    }
