"""DigiKey's product parameters as InvenTree part parameters of a part the receive creates (never of an existing part).

Which template: only existing templates that are enabled and offered for parts (model type Part, or none) are filled;
none is ever created. The automatic match (name_match, merged_name, starter_alias, same_quantity, remembered,
remembered_skip, or unmatched) and its order, the part's category first, are parameter_template_matching.py's. The
user's pick on the card (chosen, or chosen_skip = null) beats every automatic match except an exact name in the
category (or, provisionally, anywhere); a pick for such a parameter, for a parameter the supplier did not send, or of a
template that is not offered is ignored and reported in rejected_choices.

One template per quantity: a template is filled once, and so is a quantity (ParameterQuantities.key_of). Parameters
claim in this order: matches in the category before those outside it, then name_match, chosen, merged_name and
starter_alias, same_quantity, remembered, then the supplier's order; a later parameter for a claimed template or
quantity is skipped and says which one won. Each entry says whether its template is in the category (in_category;
None while provisional).

Which value (stored_value_for_template; anything uncertain is skipped with a reason, never guessed):
- "-", "", "Not Applicable", "N/A" are skipped for every template.
- Checkbox template: exactly Yes / No / True / False. Choices or selection-list template: exactly one allowed value.
- Template with units: ValueText must be one quantity BinGoblin reads for certain: a plain or fractional number and a
  known unit (ohm in DigiKey's spellings Ohm/Ohms/Ω, F, H, A/Amp/Amps, V, W, Hz, each with an optional p n µ u m k M G
  prefix). A "@" condition, "±", a range, "Variable", a bare number and any other unit are skipped. Comma-separated
  equivalent forms ("0.125W, 1/8W") are kept only when every form reads and all convert to the same value. The
  quantity must have the template units' dimension. InvenTree shows a parameter as its data followed by the template's
  units, so the stored text is what an InvenTree user types: the first form's number with at most an SI prefix and no
  unit symbol ("51 Ohms" -> "51", "1500 pF" -> "1500p", "4.7 kOhms" -> "4.7k", "0.1 µF" -> "0.1u", "500 mA" -> "500m";
  µ and μ become u). DigiKey's magnitude and prefix are kept, never rescaled; when the template's units carry the same
  prefix (a pF template and "1500 pF") the bare number is stored. Every stored text is checked with InvenTree's own
  convert_physical_value(stored, template units), which tries the text, its engineering notation, then text + units
  (so "1500p" reads as 1500 pF, and "10m" as 10 mohm, not 10 metres): it must give exactly the number the DigiKey
  value converts to, else nothing is stored and the parameter is skipped ("1.5 nF" into a pF template, say).
- Template without units: ValueText as it is, trimmed, when it fits the 500 characters of a parameter.

Writing (write_part_parameters) runs in the receive's locked transaction, one savepoint per parameter: the template's
parameter on the part is updated when one exists (a category parameter copied when the part was created), else
created; then full_clean and save. A ValidationError rolls back only that savepoint and skips that parameter with a
notice; any other error propagates and rolls back the whole receive. Parameters need part.change, the permission
InvenTree's own API asks for; without it nothing is filled and every parameter says so.

Empty category parameters (left_out_empty_category_parameters): a category parameter copied with an empty default that
no DigiKey value filled is deleted again, unless the plugin's KEEP_EMPTY_CATEGORY_PARAMETERS setting is on (a category
holding ceramics and electrolytics would otherwise give every ceramic an empty ESR). Only parameters copied in this
receive and still empty go; one with a value, filled from DigiKey or by a category default, always stays.
"""

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction

from common.models import Parameter, ParameterTemplate
from InvenTree.conversion import convert_physical_value, get_unit_registry
from part.models import Part

from ..suppliers.digikey_api.products import DigiKeyProductParameter
from ..suppliers.supplier_profiles import profile_of
from .identify_label import ParameterTemplateChoice
from .inventree_matching import MatchRejectedChoice
from .remembered_parameter_mappings import (
    RememberedParameterMappings,
    parameter_template_json,
    part_parameter_templates,
)
from .merged_parameter_templates import MergedParameterTemplates
from .parameter_template_matching import (
    CLAIM_RANK_BY_RESOLUTION,
    AutomaticMatch,
    ParameterQuantities,
    ParameterResolution,
    ParameterTemplateMatcher,
)

PARAMETER_TEMPLATE_CHOICES_ANSWER = 'parameter_template_choices'
PARAMETER_DATA_MAXIMUM_LENGTH = 500
PARAMETERS_NEED_PERMISSION_NAME = 'part.change'

NOT_APPLICABLE_VALUE_TEXTS = frozenset({'', '-', 'not applicable', 'n/a', 'na'})
CHECKBOX_VALUE_TEXTS = {'Yes': True, 'No': False, 'True': True, 'False': False}
UNIT_PREFIX_BY_DIGIKEY_SPELLING = {
    '': '',
    'p': 'p',
    'n': 'n',
    'µ': 'u',
    'μ': 'u',
    'u': 'u',
    'm': 'm',
    'k': 'k',
    'K': 'k',
    'M': 'M',
    'G': 'G',
}
UNIT_NAME_BY_DIGIKEY_SPELLING = {
    'Ohm': 'ohm',
    'Ohms': 'ohm',
    'ohm': 'ohm',
    'ohms': 'ohm',
    'Ω': 'ohm',
    'F': 'F',
    'H': 'H',
    'A': 'A',
    'Amp': 'A',
    'Amps': 'A',
    'V': 'V',
    'W': 'W',
    'Hz': 'Hz',
}
_UNIT_SPELLINGS_LONGEST_FIRST = '|'.join(
    re.escape(each) for each in sorted(UNIT_NAME_BY_DIGIKEY_SPELLING, key=len, reverse=True)
)
_PREFIX_SPELLINGS = ''.join(re.escape(each) for each in UNIT_PREFIX_BY_DIGIKEY_SPELLING if each)
CERTAIN_QUANTITY_PATTERN = re.compile(
    rf'^(?P<number>\d+(?:\.\d+)?|\.\d+|\d+/\d+)\s*'
    rf'(?P<prefix>[{_PREFIX_SPELLINGS}]?)(?P<unit>{_UNIT_SPELLINGS_LONGEST_FIRST})$'
)
RANGE_PATTERN = re.compile(r'~|\bto\b|\d\s*[-–]\s*\.?\d', re.IGNORECASE)


@dataclass(frozen=True)
class StoredValueDecision:
    """Exactly one of value (the text to store) and skip_reason is set."""

    value: str | None = None
    skip_reason: str | None = None


@dataclass(frozen=True)
class PlannedPartParameter:
    """template is where the value goes (None when unmatched or skipped by choice); value is what would be stored,
    None with skip_reason when nothing is; remembered_choice is the mapping's listing row when one was used."""

    digikey_parameter: DigiKeyProductParameter
    resolution: ParameterResolution
    template: ParameterTemplate | None
    value: str | None
    skip_reason: str | None
    remembered_choice: dict | None = None
    in_category: bool | None = None

    @property
    def will_fill(self) -> bool:
        return self.template is not None and self.value is not None

    @property
    def chosen_in_this_request(self) -> bool:
        return self.resolution in (ParameterResolution.CHOSEN, ParameterResolution.CHOSEN_SKIP)


@dataclass(frozen=True)
class PartParameterPlan:
    entries: tuple[PlannedPartParameter, ...] = ()
    rejected_choices: tuple[MatchRejectedChoice, ...] = ()
    provisional: bool = True


@dataclass
class PartParametersWritten:
    """filled, skipped and left_out_empty are the received response's parameters_filled, parameters_skipped and
    parameters_left_out_empty rows."""

    filled: list[dict]
    skipped: list[dict]
    notices: list[str]
    left_out_empty: list[dict] = field(default_factory=list)


def _skip(reason: str) -> StoredValueDecision:
    return StoredValueDecision(skip_reason=reason)


def _number_text(number_text: str) -> str:
    if '/' not in number_text:
        return number_text
    numerator, denominator = number_text.split('/')
    if int(denominator) == 0:
        raise ValueError('division by zero')
    return format(float(Fraction(int(numerator), int(denominator))), 'g')


@dataclass(frozen=True)
class CertainQuantity:
    """One DigiKey value form read for certain: number_text as DigiKey wrote it (a fraction already as a decimal),
    exact_number its exact value, unit_prefix an InvenTree (pint) SI prefix ("" when none) and unit_name a pint unit."""

    number_text: str
    exact_number: Fraction
    unit_prefix: str
    unit_name: str

    @property
    def quantity_text(self) -> str:
        return f'{self.number_text} {self.unit_prefix}{self.unit_name}'

    @property
    def stored_text_candidates(self) -> tuple[str, ...]:
        """Number with DigiKey's prefix first, then the bare number (right only for a template with that prefix)."""
        with_prefix = f'{self.number_text}{self.unit_prefix}'
        return (with_prefix,) if with_prefix == self.number_text else (with_prefix, self.number_text)


def certain_quantity_of(form: str) -> CertainQuantity | None:
    """One DigiKey value form, or None unless it is exactly a number and a known unit."""
    matched = CERTAIN_QUANTITY_PATTERN.match(form.strip())
    if matched is None:
        return None
    try:
        number_text = _number_text(matched['number'])
        exact_number = Fraction(matched['number'])
    except (ValueError, ZeroDivisionError):
        return None
    return CertainQuantity(
        number_text=number_text,
        exact_number=exact_number,
        unit_prefix=UNIT_PREFIX_BY_DIGIKEY_SPELLING[matched['prefix']],
        unit_name=UNIT_NAME_BY_DIGIKEY_SPELLING[matched['unit']],
    )


def magnitude_inventree_reads(stored_text: str, template_units: str) -> float | None:
    try:
        magnitude = convert_physical_value(stored_text, template_units)
    except Exception:
        return None
    return magnitude if isinstance(magnitude, float) and math.isfinite(magnitude) else None


def magnitude_of_existing_text(stored_text: str, template_units: str) -> float | None:
    """An existing parameter's text in template_units: as InvenTree reads it, else as BinGoblin reads a DigiKey value
    form ("33 Ohms", "4.7 kOhms", which InvenTree cannot read and which parts received before 0.4.1 may hold); None
    when neither reads it for certain."""
    magnitude = magnitude_inventree_reads(stored_text, template_units)
    if magnitude is not None:
        return magnitude
    quantity = certain_quantity_of(stored_text)
    if quantity is None:
        return None
    try:
        converted = float(
            get_unit_registry()
            .Quantity(float(quantity.exact_number), f'{quantity.unit_prefix}{quantity.unit_name}')
            .to(template_units)
            .magnitude
        )
    except Exception:
        return None
    return converted if math.isfinite(converted) else None


def stored_text_that_round_trips(quantity: CertainQuantity, template_units: str) -> str | None:
    """The first stored-text candidate InvenTree reads, in template_units, as exactly DigiKey's value; None if none."""
    registry = get_unit_registry()
    digikey_magnitude = float(
        registry.Quantity(float(quantity.exact_number), f'{quantity.unit_prefix}{quantity.unit_name}')
        .to(template_units)
        .magnitude
    )
    for candidate in quantity.stored_text_candidates:
        if magnitude_inventree_reads(candidate, template_units) == digikey_magnitude:
            return candidate
    return None


def _quantity_value_or_skip(value_text: str, template_units: str, supplier_name: str) -> StoredValueDecision:
    if '@' in value_text:
        return _skip(f'"{value_text}" has a test condition (@), so it is not one value in {template_units}.')
    if '±' in value_text:
        return _skip(f'"{value_text}" is a tolerance (±), not one value in {template_units}.')
    if RANGE_PATTERN.search(value_text):
        return _skip(f'"{value_text}" is a range, not one value in {template_units}.')
    if 'variable' in value_text.lower():
        return _skip(f'"{value_text}" is variable, not one value in {template_units}.')
    registry = get_unit_registry()
    try:
        template_dimensionality = registry.Quantity(1, registry.Unit(template_units)).dimensionality
    except Exception:
        return _skip(f'The template\'s units "{template_units}" are not units InvenTree knows.')
    forms = [each.strip() for each in value_text.split(',')]
    converted_magnitudes = []
    first_quantity = None
    for form in forms:
        quantity = certain_quantity_of(form)
        if quantity is None:
            return _skip(f'"{form}" is not a number with a unit BinGoblin reads for certain.')
        try:
            pint_quantity = registry.Quantity(quantity.quantity_text)
            if pint_quantity.dimensionality != template_dimensionality or pint_quantity.unitless:
                return _skip(f'"{form}" is not in units that convert to {template_units}.')
            magnitude = convert_physical_value(quantity.quantity_text, template_units)
        except Exception:
            return _skip(f'"{form}" could not be converted to {template_units}.')
        if not isinstance(magnitude, float) or not math.isfinite(magnitude):
            return _skip(f'"{form}" could not be converted to {template_units}.')
        converted_magnitudes.append(magnitude)
        first_quantity = first_quantity or quantity
    if any(not math.isclose(each, converted_magnitudes[0], rel_tol=1e-9) for each in converted_magnitudes[1:]):
        return _skip(f'The equivalent forms of "{value_text}" are not the same value.')
    try:
        stored_text = stored_text_that_round_trips(first_quantity, template_units)
    except Exception:
        stored_text = None
    if stored_text is None:
        return _skip(
            f'"{forms[0]}" cannot be written for a {template_units} template without changing {supplier_name}\'s number '
            f'(InvenTree would not read it back as the same value).'
        )
    return StoredValueDecision(value=stored_text)


def stored_value_for_template(
    value_text: str,
    *,
    template_units: str,
    template_is_checkbox: bool,
    template_choices: list[str],
    supplier_name: str = 'DigiKey',
) -> StoredValueDecision:
    """What a parameter of such a template would store for the supplier's value text, or why nothing is stored;
    supplier_name (the label's supplier) only words the reasons."""
    value_text = (value_text or '').strip()
    if value_text.lower() in NOT_APPLICABLE_VALUE_TEXTS:
        return _skip(
            f'{supplier_name} has no value ("{value_text}").' if value_text else f'{supplier_name} has no value.'
        )
    if template_is_checkbox:
        if value_text not in CHECKBOX_VALUE_TEXTS:
            return _skip(f'"{value_text}" is not Yes or No, which the checkbox template needs.')
        return StoredValueDecision(value=str(CHECKBOX_VALUE_TEXTS[value_text]))
    if template_choices:
        if value_text not in template_choices:
            return _skip(f'"{value_text}" is not one of the template\'s allowed values.')
        return StoredValueDecision(value=value_text)
    if template_units:
        return _quantity_value_or_skip(value_text, template_units, supplier_name)
    if len(value_text) > PARAMETER_DATA_MAXIMUM_LENGTH:
        return _skip(f'The value is longer than the {PARAMETER_DATA_MAXIMUM_LENGTH} characters a parameter holds.')
    return StoredValueDecision(value=value_text)


def stored_value_for(value_text: str, template: ParameterTemplate, supplier_name: str = 'DigiKey') -> StoredValueDecision:
    return stored_value_for_template(
        value_text,
        template_units=(template.units or '').strip(),
        template_is_checkbox=bool(template.checkbox),
        template_choices=list(template.get_choices()),
        supplier_name=supplier_name,
    )


def _checked_choices(
    choices: tuple[ParameterTemplateChoice, ...],
    product_parameters: tuple[DigiKeyProductParameter, ...],
    name_matched_ids: set[int],
    offered_templates: dict[int, ParameterTemplate],
    supplier_name: str,
) -> tuple[dict[int, ParameterTemplate | None], tuple[MatchRejectedChoice, ...]]:
    sent_ids = {each.parameter_id for each in product_parameters if each.parameter_id is not None}
    accepted: dict[int, ParameterTemplate | None] = {}
    rejected = []
    for choice in choices:
        parameter_id, template_id = choice.digikey_parameter_id, choice.parameter_template_id
        if parameter_id not in sent_ids:
            message = f'{supplier_name} sends no parameter with id {parameter_id} for this product, so the pick was ignored.'
        elif parameter_id in name_matched_ids:
            message = f'This {supplier_name} parameter already fills the template with its exact name, so the pick was ignored.'
        elif template_id is not None and template_id not in offered_templates:
            message = (
                f'Parameter template {template_id} does not exist, is disabled or is not for parts; pick again.'
            )
        else:
            accepted.setdefault(parameter_id, offered_templates[template_id] if template_id is not None else None)
            continue
        rejected.append(MatchRejectedChoice(PARAMETER_TEMPLATE_CHOICES_ANSWER, str(parameter_id), message))
    return accepted, tuple(rejected)


def _unfilled_reason(resolution: ParameterResolution, parameter: DigiKeyProductParameter, supplier_name: str) -> str:
    if resolution is ParameterResolution.CHOSEN_SKIP:
        return 'Skipped, as you picked.'
    if resolution is ParameterResolution.REMEMBERED_SKIP:
        return f'Skipped, as remembered for this {supplier_name} parameter.'
    if parameter.parameter_id is None:
        return f'No parameter template is named "{parameter.parameter_text}", and {supplier_name} sent no id to map it by.'
    return f'No parameter template is named "{parameter.parameter_text}"; map it to one, or skip it.'


def parameter_quantities_for(plugin_slug: str, offered_templates: dict[int, ParameterTemplate] | None = None):
    """The quantities of the offered templates (all part templates when None), with the plugin's merge records."""
    return ParameterQuantities(
        offered_templates if offered_templates is not None else part_parameter_templates().in_bulk(),
        MergedParameterTemplates(plugin_slug).canonical_template_ids_by_merged_name(),
    )


def part_parameter_plan_for(
    product_parameters: tuple[DigiKeyProductParameter, ...],
    choices: tuple[ParameterTemplateChoice, ...],
    remembered_mappings: RememberedParameterMappings,
    *,
    may_write_part_parameters: bool,
    supplier_category_name: str | None = None,
    category_template_ids: frozenset[int] | None = None,
) -> PartParameterPlan:
    """One entry per supplier parameter, in the supplier's order (the supplier is remembered_mappings'); the part's
    supplier category name decides which scoped starter aliases count; category_template_ids are the templates of the
    part's InvenTree category (None while no category is known: the matches are then provisional). Reading never
    writes, except that remembered mappings of templates that are gone, disabled or no longer for parts are dropped."""
    supplier_name = remembered_mappings.supplier.value
    quantities = parameter_quantities_for(remembered_mappings.plugin_slug)
    offered_templates = quantities.offered_templates
    matcher = ParameterTemplateMatcher(
        quantities,
        profile_of(remembered_mappings.supplier).starter_supplier_key,
        supplier_category_name,
        frozenset(category_template_ids) if category_template_ids is not None else None,
    )
    remembered_lookup_ids = {
        each.parameter_id
        for each in product_parameters
        if each.parameter_id is not None and matcher.remembered_lookup_needed(each.parameter_text)
    }
    remembered = remembered_mappings.usable_mappings_for(remembered_lookup_ids) if remembered_lookup_ids else {}
    automatic_matches = [
        matcher.automatic_match(each.parameter_text, remembered.get(each.parameter_id)) for each in product_parameters
    ]
    name_matched_ids = {
        parameter.parameter_id
        for parameter, match in zip(product_parameters, automatic_matches)
        if parameter.parameter_id is not None
        and match.resolution is ParameterResolution.NAME_MATCH
        and matcher.in_category(match.template) is not False
    }
    accepted_choices, rejected = _checked_choices(
        choices, product_parameters, name_matched_ids, offered_templates, supplier_name
    )
    resolved = []
    for parameter, match in zip(product_parameters, automatic_matches):
        if parameter.parameter_id in accepted_choices and parameter.parameter_id not in name_matched_ids:
            template = accepted_choices[parameter.parameter_id]
            match = AutomaticMatch(ParameterResolution.CHOSEN if template else ParameterResolution.CHOSEN_SKIP, template)
        resolved.append((parameter, match))

    def claim_rank(index: int) -> tuple:
        match = resolved[index][1]
        return (
            matcher.in_category(match.template) is False,
            CLAIM_RANK_BY_RESOLUTION.get(match.resolution, len(CLAIM_RANK_BY_RESOLUTION)),
            index,
        )

    claimed_by_template_id: dict[int, DigiKeyProductParameter] = {}
    claimed_by_quantity: dict[str, tuple[ParameterTemplate, DigiKeyProductParameter]] = {}
    entries: list[PlannedPartParameter | None] = [None] * len(resolved)
    for index in sorted(range(len(resolved)), key=claim_rank):
        parameter, match = resolved[index]
        template = match.template
        value, skip_reason = None, None
        quantity_key = quantities.key_of(template) if template is not None else None
        if template is None:
            skip_reason = _unfilled_reason(match.resolution, parameter, supplier_name)
        elif not may_write_part_parameters:
            skip_reason = f'You need the InvenTree permission {PARAMETERS_NEED_PERMISSION_NAME} to fill parameters.'
        elif template.pk in claimed_by_template_id:
            winner = claimed_by_template_id[template.pk]
            skip_reason = f'"{template.name}" is already filled from {supplier_name}\'s "{winner.parameter_text}".'
        elif quantity_key in claimed_by_quantity:
            filled_template, winner = claimed_by_quantity[quantity_key]
            skip_reason = (
                f'"{template.name}" is the same quantity as "{filled_template.name}", already filled from '
                f'{supplier_name}\'s "{winner.parameter_text}".'
            )
        else:
            decision = stored_value_for(parameter.value_text, template, supplier_name)
            value, skip_reason = decision.value, decision.skip_reason
            if value is not None:
                claimed_by_template_id[template.pk] = parameter
                claimed_by_quantity[quantity_key] = (template, parameter)
        entries[index] = PlannedPartParameter(
            parameter,
            match.resolution,
            template,
            value,
            skip_reason,
            match.remembered_entry,
            in_category=matcher.in_category(template),
        )
    return PartParameterPlan(
        entries=tuple(entries), rejected_choices=rejected, provisional=matcher.provisional
    )


def planned_part_parameter_json(entry: PlannedPartParameter) -> dict:
    return {
        'digikey_parameter_id': entry.digikey_parameter.parameter_id,
        'digikey_name': entry.digikey_parameter.parameter_text,
        'digikey_value': entry.digikey_parameter.value_text,
        'resolution': entry.resolution.value,
        'template': parameter_template_json(entry.template) if entry.template is not None else None,
        'remembered_choice': entry.remembered_choice,
        'value': entry.value,
        'will_fill': entry.will_fill,
        'skip_reason': entry.skip_reason,
        'in_category': entry.in_category,
    }


def _filled_row(entry: PlannedPartParameter) -> dict:
    return {
        'digikey_parameter_id': entry.digikey_parameter.parameter_id,
        'digikey_name': entry.digikey_parameter.parameter_text,
        'template': {'parameter_template_id': entry.template.pk, 'name': entry.template.name},
        'value': entry.value,
    }


def _skipped_row(entry: PlannedPartParameter, reason: str) -> dict:
    return {
        'digikey_parameter_id': entry.digikey_parameter.parameter_id,
        'digikey_name': entry.digikey_parameter.parameter_text,
        'digikey_value': entry.digikey_parameter.value_text,
        'template': {'parameter_template_id': entry.template.pk, 'name': entry.template.name}
        if entry.template is not None
        else None,
        'reason': reason,
    }


def _validation_text(error: ValidationError) -> str:
    return '; '.join(str(each) for each in error.messages) or 'InvenTree refused the value.'


def save_part_parameter(part: Part, part_content_type, template: ParameterTemplate, value: str, user) -> None:
    parameter = Parameter.objects.filter(model_type=part_content_type, model_id=part.pk, template=template).first()
    if parameter is None:
        parameter = Parameter(model_type=part_content_type, model_id=part.pk, template=template)
    parameter.data = value
    parameter.full_clean()
    parameter.save(updated_by=user)


def write_part_parameters(
    part: Part, entries: tuple[PlannedPartParameter, ...], user, supplier_name: str = 'DigiKey'
) -> PartParametersWritten:
    """supplier_name words the notices. Must run inside the receive's transaction; a ValidationError skips only its parameter (savepoint rolled back),
    any other exception propagates."""
    part_content_type = ContentType.objects.get_for_model(Part)
    written = PartParametersWritten(filled=[], skipped=[], notices=[])
    for entry in entries:
        if not entry.will_fill:
            written.skipped.append(_skipped_row(entry, entry.skip_reason))
            continue
        try:
            with transaction.atomic():
                save_part_parameter(part, part_content_type, entry.template, entry.value, user)
        except ValidationError as error:
            reason = f'InvenTree refused "{entry.value}": {_validation_text(error)}'
            written.skipped.append(_skipped_row(entry, reason))
            written.notices.append(
                f'Parameter "{entry.template.name}" was not filled from {supplier_name}\'s '
                f'"{entry.digikey_parameter.parameter_text}": {reason}'
            )
            continue
        written.filled.append(_filled_row(entry))
    return written


def remember_parameter_picks(
    entries: tuple[PlannedPartParameter, ...], remembered_mappings: RememberedParameterMappings, user
) -> None:
    """Remembers every pick made in this request (template or skip); called only once the receive is written."""
    for entry in entries:
        if entry.chosen_in_this_request and entry.digikey_parameter.parameter_id is not None:
            remembered_mappings.remember(
                entry.digikey_parameter.parameter_id, entry.digikey_parameter.parameter_text, entry.template, user
            )


def empty_parameter_ids_of(part: Part) -> set[int]:
    """Ids of the part's parameters whose data is empty; called right after the category parameters were copied onto
    a new part, these are the copies whose category has no default value."""
    part_content_type = ContentType.objects.get_for_model(Part)
    return set(
        Parameter.objects.filter(model_type=part_content_type, model_id=part.pk, data='').values_list('pk', flat=True)
    )


def left_out_empty_category_parameters(empty_copied_parameter_ids: set[int]) -> list[dict]:
    """Deletes those of the copied empty parameters that are still empty after filling; returns one
    {parameter_template_id, name} row per deleted parameter, in template name order."""
    still_empty = list(
        Parameter.objects.filter(pk__in=empty_copied_parameter_ids, data='')
        .select_related('template')
        .order_by('template__name', 'pk')
    )
    left_out = [{'parameter_template_id': each.template.pk, 'name': each.template.name} for each in still_empty]
    for parameter in still_empty:
        parameter.delete()
    return left_out
