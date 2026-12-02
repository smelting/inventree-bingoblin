"""Every parameter template of the part's InvenTree category, each accounted for: nothing is dropped silently.

Which templates: those linked to the category or any of its parents (PartCategoryParameterTemplate) that a part
parameter may use (enabled, model type Part or none), each once; the nearest category's default value wins, as in
InvenTree's own Part.copy_category_parameters. It applies whatever the PART_CATEGORY_PARAMETERS setting says.

Every template gets exactly one source (CategoryParameterSource), first rule that applies:
- supplier: the label's supplier fills it (receiving/part_parameters.py); the card only counts these rows.
- user: the user typed a value for it (typed_values), and it passed stored_value_typed_for.
- category_default / digikey_fallback: the category's default value (not for templates with a uniqueness rule, which
  InvenTree does not copy either), else the value every DigiKey listing of the exact part agrees on
  (receiving/digikey_parameter_fallback.py). Both are proposals the user may overwrite or clear (typed ''); in a part
  check a proposal is written only while ticked (accepted_proposal_template_ids).
- same_quantity: another template of the same quantity (parameter_template_matching.py) has the value: the supplier
  fills it, the part already has it (part check), or the category default or DigiKey's value fills it. Nothing is
  written for this one: a part holds a quantity once. DigiKey is never asked for such a template.
- left_empty: none of the above, and the user ticked "leave the rest empty" (leave_missing_empty).
- missing: none of the above. Receive and part check Apply are refused while any row is missing.
A typed value that is not valid for its template keeps the row missing and carries error: the server's rules are the
only ones that count, and a bad value is never dropped quietly.

Typed values (stored_value_typed_for) are stored as an InvenTree user would type them:
- checkbox template: true/yes/1/on or false/no/0/off (any case) -> "True" / "False";
- choices or selection list: one allowed value, compared case-insensitively, stored as the template spells it;
- units: one quantity InvenTree's convert_physical_value reads in the template's units (no "@", "±" or range), stored as
  a number with at most an SI prefix and no unit ("100nF" -> "100n", "0.1 µF" -> "0.1u", "1e-7" in an F template ->
  "100n"; a bare number's "K" (in a template not in kelvin) or "µ" is read as the prefix k or u, "4.7K" -> "4.7k"); InvenTree must read the stored
  text back as the same value;
- anything else: the trimmed text, at most PARAMETER_DATA_MAXIMUM_LENGTH characters.
"""

import math
import re
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Callable

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction

from common.models import ParameterTemplate
from part.models import Part, PartCategory, PartCategoryParameterTemplate

from .digikey_parameter_fallback import NOT_NEEDED, DigiKeyFallbackResult
from .part_parameters import (
    PARAMETER_DATA_MAXIMUM_LENGTH,
    RANGE_PATTERN,
    StoredValueDecision,
    certain_quantity_of,
    magnitude_inventree_reads,
    save_part_parameter,
    stored_text_that_round_trips,
)
from .parameter_template_matching import ParameterQuantities
from .remembered_categories import category_json
from .remembered_parameter_mappings import parameter_template_json, part_parameter_templates

TRUE_CHECKBOX_TEXTS = frozenset({'true', 'yes', '1', 'on', 'y'})
FALSE_CHECKBOX_TEXTS = frozenset({'false', 'no', '0', 'off', 'n'})
ENGINEERING_PREFIX_BY_EXPONENT = {-15: 'f', -12: 'p', -9: 'n', -6: 'u', -3: 'm', 0: '', 3: 'k', 6: 'M', 9: 'G', 12: 'T'}
TYPED_NUMBER_WITH_PREFIX_PATTERN = re.compile(r'^(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?P<prefix>[fpnuµμmkKMGT]?)$')
MAXIMUM_CATEGORY_PARAMETER_VALUES = 200
KELVIN_UNIT_SPELLINGS = frozenset({'K', 'kelvin'})


class CategoryParameterSource(StrEnum):
    SUPPLIER = 'supplier'
    CATEGORY_DEFAULT = 'category_default'
    DIGIKEY_FALLBACK = 'digikey_fallback'
    USER = 'user'
    LEFT_EMPTY = 'left_empty'
    SAME_QUANTITY = 'same_quantity'
    MISSING = 'missing'


WRITTEN_SOURCES = (CategoryParameterSource.CATEGORY_DEFAULT, CategoryParameterSource.DIGIKEY_FALLBACK, CategoryParameterSource.USER)


@dataclass(frozen=True)
class CategoryTemplate:
    template: ParameterTemplate
    default_value: str


@dataclass(frozen=True)
class CategoryParameterRow:
    """value is what is (or would be) stored for supplier and the WRITTEN_SOURCES, else None. proposed_value and
    proposed_source are the category default or DigiKey value offered for the template, even when the user typed
    over it; supplier_parameter_name names the supplier's (or DigiKey's) parameter a value came from. typed_value is
    the user's text as sent; error says why it was refused; same_quantity_as names the template that holds this row's
    quantity instead (source same_quantity)."""

    template: ParameterTemplate
    source: CategoryParameterSource
    value: str | None = None
    proposed_value: str | None = None
    proposed_source: CategoryParameterSource | None = None
    supplier_parameter_name: str | None = None
    typed_value: str | None = None
    error: str | None = None
    same_quantity_as: str | None = None

    @property
    def will_write(self) -> bool:
        return self.source in WRITTEN_SOURCES


@dataclass(frozen=True)
class CategoryParameterPlan:
    category: PartCategory
    rows: tuple[CategoryParameterRow, ...]
    digikey_fallback: DigiKeyFallbackResult = NOT_NEEDED
    leave_missing_empty: bool = False

    @property
    def missing_rows(self) -> tuple[CategoryParameterRow, ...]:
        return tuple(each for each in self.rows if each.source is CategoryParameterSource.MISSING)

    @property
    def rows_with_errors(self) -> tuple[CategoryParameterRow, ...]:
        return tuple(each for each in self.rows if each.error)

    @property
    def rows_to_write(self) -> tuple[CategoryParameterRow, ...]:
        return tuple(each for each in self.rows if each.will_write)


@dataclass(frozen=True)
class SupplierFilledValue:
    value: str
    supplier_parameter_name: str


def category_templates_of(category: PartCategory) -> tuple[CategoryTemplate, ...]:
    """In template name order; the nearest category's link wins (its default value), each template once."""
    usable_template_ids = set(part_parameter_templates().values_list('pk', flat=True))
    links = (
        PartCategoryParameterTemplate.objects.filter(category__in=category.get_ancestors(include_self=True))
        .select_related('template', 'category')
        .order_by('-category__level', 'pk')
    )
    nearest_by_template_id: dict[int, CategoryTemplate] = {}
    for link in links:
        if link.template_id in usable_template_ids and link.template_id not in nearest_by_template_id:
            nearest_by_template_id[link.template_id] = CategoryTemplate(link.template, (link.default_value or '').strip())
    return tuple(sorted(nearest_by_template_id.values(), key=lambda each: (each.template.name.casefold(), each.template.pk)))


def category_template_ids_of(category: PartCategory | None) -> frozenset[int] | None:
    """The ids of category_templates_of(category); None without a category (part parameters match provisionally)."""
    return frozenset(each.template.pk for each in category_templates_of(category)) if category is not None else None


def _refused(reason: str) -> StoredValueDecision:
    return StoredValueDecision(skip_reason=reason)


def _engineering_text(magnitude: float) -> str:
    if magnitude == 0:
        return '0'
    exponent = int(math.floor(math.log10(abs(magnitude)) / 3) * 3)
    exponent = max(min(exponent, 12), -15)
    mantissa = magnitude / 10**exponent
    return f'{format(mantissa, ".6g")}{ENGINEERING_PREFIX_BY_EXPONENT[exponent]}'


def _same_magnitude(first: float | None, second: float | None) -> bool:
    return first is not None and second is not None and math.isclose(first, second, rel_tol=1e-9, abs_tol=0.0)


def _typed_quantity(text: str, units: str) -> StoredValueDecision:
    if '@' in text or '±' in text or RANGE_PATTERN.search(text):
        return _refused(f'Type one value in {units}, without a condition (@), tolerance (±) or range.')
    number_with_prefix = TYPED_NUMBER_WITH_PREFIX_PATTERN.match(text)
    candidates = []
    if number_with_prefix is not None:
        prefix_spellings = {'µ': 'u', 'μ': 'u'} if units in KELVIN_UNIT_SPELLINGS else {'µ': 'u', 'μ': 'u', 'K': 'k'}
        prefix = prefix_spellings.get(number_with_prefix['prefix'], number_with_prefix['prefix'])
        candidates.append(f'{number_with_prefix["number"]}{prefix}')
    magnitude = magnitude_inventree_reads(candidates[0] if candidates else text, units)
    if magnitude is None:
        return _refused(f'"{text}" is not a value InvenTree reads in {units}.')
    quantity = certain_quantity_of(text)
    if quantity is not None:
        try:
            candidates.append(stored_text_that_round_trips(quantity, units))
        except Exception:
            pass
    candidates.extend((_engineering_text(magnitude), format(magnitude, '.12g')))
    for candidate in candidates:
        if candidate and _same_magnitude(magnitude_inventree_reads(candidate, units), magnitude):
            return StoredValueDecision(value=candidate)
    return _refused(f'"{text}" cannot be stored for a {units} template without changing its value.')


def stored_value_typed_for(typed_text: str, template: ParameterTemplate) -> StoredValueDecision:
    """The text to store for what the user typed, or why it is refused (skip_reason); typed_text must not be blank."""
    text = (typed_text or '').strip()
    if template.checkbox:
        if text.casefold() in TRUE_CHECKBOX_TEXTS:
            return StoredValueDecision(value='True')
        if text.casefold() in FALSE_CHECKBOX_TEXTS:
            return StoredValueDecision(value='False')
        return _refused(f'"{text}" is not yes or no, which the checkbox template needs.')
    choices = list(template.get_choices())
    if choices:
        matching = [each for each in choices if each == text] or [each for each in choices if each.casefold() == text.casefold()]
        if len(matching) != 1:
            return _refused(f'"{text}" is not one of the allowed values: {", ".join(choices)}.')
        return StoredValueDecision(value=matching[0])
    units = (template.units or '').strip()
    if units:
        return _typed_quantity(text, units)
    if len(text) > PARAMETER_DATA_MAXIMUM_LENGTH:
        return _refused(f'The value is longer than the {PARAMETER_DATA_MAXIMUM_LENGTH} characters a parameter holds.')
    return StoredValueDecision(value=text)


def _proposal_for(
    category_template: CategoryTemplate, fallback: DigiKeyFallbackResult
) -> tuple[str | None, CategoryParameterSource | None, str | None]:
    template = category_template.template
    if category_template.default_value and template.unique == ParameterTemplate.UniqueOptions.NONE:
        return category_template.default_value, CategoryParameterSource.CATEGORY_DEFAULT, None
    fallback_value = fallback.values_by_template_id.get(template.pk)
    if fallback_value is not None:
        return fallback_value.value, CategoryParameterSource.DIGIKEY_FALLBACK, fallback_value.digikey_parameter_name
    return None, None, None


def _row_for(
    category_template: CategoryTemplate,
    fallback: DigiKeyFallbackResult,
    typed_values: dict[int, str],
    accepted_proposal_template_ids: set[int] | None,
    leave_missing_empty: bool,
) -> CategoryParameterRow:
    template = category_template.template
    proposed_value, proposed_source, proposed_from = _proposal_for(category_template, fallback)
    row = CategoryParameterRow(
        template,
        CategoryParameterSource.MISSING,
        proposed_value=proposed_value,
        proposed_source=proposed_source,
        supplier_parameter_name=proposed_from,
    )
    typed = typed_values.get(template.pk)
    if typed is not None and typed.strip():
        decision = stored_value_typed_for(typed, template)
        if decision.value is None:
            return replace(row, typed_value=typed, error=decision.skip_reason)
        if decision.value == proposed_value:
            return replace(row, source=proposed_source, value=proposed_value, typed_value=typed)
        return replace(row, source=CategoryParameterSource.USER, value=decision.value, typed_value=typed, supplier_parameter_name=None)
    proposal_accepted = accepted_proposal_template_ids is None or template.pk in accepted_proposal_template_ids
    if typed is None and proposed_value is not None and proposal_accepted:
        return replace(row, source=proposed_source, value=proposed_value)
    if leave_missing_empty:
        return replace(row, source=CategoryParameterSource.LEFT_EMPTY, typed_value=typed)
    return replace(row, typed_value=typed)


def category_parameter_plan_for(
    category: PartCategory,
    supplier_filled: dict[int, SupplierFilledValue],
    already_set_template_ids: set[int],
    typed_values: dict[int, str],
    *,
    leave_missing_empty: bool,
    digikey_fallback_for: Callable[[tuple[ParameterTemplate, ...]], DigiKeyFallbackResult],
    accepted_proposal_template_ids: set[int] | None = None,
    quantities: ParameterQuantities | None = None,
) -> CategoryParameterPlan:
    """supplier_filled: the templates the supplier fills, with the value; already_set_template_ids: templates the part
    already has a value for (part check), which get no row; typed_values: the user's text by template id ('' = the
    user cleared the proposal); digikey_fallback_for is asked once, with the templates nothing else fills;
    accepted_proposal_template_ids None accepts every proposal (receive), else only those (part check ticks);
    quantities says which templates hold the same quantity (starter names only when None)."""
    quantities = quantities or ParameterQuantities(part_parameter_templates().in_bulk(), {})
    filled_quantity_names: dict[str, str] = {}
    for template_id in [*supplier_filled, *sorted(already_set_template_ids)]:
        template = quantities.offered_templates.get(template_id)
        if template is not None:
            filled_quantity_names.setdefault(quantities.key_of(template), template.name)
    category_templates = tuple(
        each for each in category_templates_of(category) if each.template.pk not in already_set_template_ids
    )
    same_quantity_as = {
        each.template.pk: filled_quantity_names[quantities.key_of(each.template)]
        for each in category_templates
        if each.template.pk not in supplier_filled and quantities.key_of(each.template) in filled_quantity_names
    }
    without_supplier = tuple(
        each
        for each in category_templates
        if each.template.pk not in supplier_filled and each.template.pk not in same_quantity_as
    )
    wanted_from_digikey = tuple(
        each.template
        for each in without_supplier
        if not (each.default_value and each.template.unique == ParameterTemplate.UniqueOptions.NONE)
    )
    fallback = digikey_fallback_for(wanted_from_digikey) if wanted_from_digikey else NOT_NEEDED
    rows = []
    for category_template in category_templates:
        filled = supplier_filled.get(category_template.template.pk)
        if filled is not None:
            rows.append(
                CategoryParameterRow(
                    category_template.template,
                    CategoryParameterSource.SUPPLIER,
                    value=filled.value,
                    supplier_parameter_name=filled.supplier_parameter_name,
                )
            )
            continue
        if category_template.template.pk in same_quantity_as:
            rows.append(
                CategoryParameterRow(
                    category_template.template,
                    CategoryParameterSource.SAME_QUANTITY,
                    same_quantity_as=same_quantity_as[category_template.template.pk],
                )
            )
            continue
        rows.append(
            _row_for(category_template, fallback, typed_values, accepted_proposal_template_ids, leave_missing_empty)
        )
    return CategoryParameterPlan(
        category, _rows_with_filled_quantities_marked(rows, typed_values, quantities), fallback, leave_missing_empty
    )


def _rows_with_filled_quantities_marked(
    rows: list[CategoryParameterRow], typed_values: dict[int, str], quantities: ParameterQuantities
) -> tuple[CategoryParameterRow, ...]:
    """A missing or left-empty row the user typed nothing into becomes same_quantity when another row of its
    quantity has a value."""
    filled_names_by_key: dict[str, str] = {}
    for row in rows:
        if row.value is not None:
            filled_names_by_key.setdefault(quantities.key_of(row.template), row.template.name)
    return tuple(
        replace(
            row,
            source=CategoryParameterSource.SAME_QUANTITY,
            same_quantity_as=filled_names_by_key[quantities.key_of(row.template)],
        )
        if row.source in (CategoryParameterSource.MISSING, CategoryParameterSource.LEFT_EMPTY)
        and not (typed_values.get(row.template.pk) or '').strip()
        and not row.error
        and quantities.key_of(row.template) in filled_names_by_key
        else row
        for row in rows
    )


def category_parameter_row_json(row: CategoryParameterRow) -> dict:
    return {
        'template': parameter_template_json(row.template),
        'source': row.source.value,
        'value': row.value,
        'proposed_value': row.proposed_value,
        'proposed_source': row.proposed_source.value if row.proposed_source else None,
        'supplier_parameter_name': row.supplier_parameter_name,
        'typed_value': row.typed_value,
        'error': row.error,
        'same_quantity_as': row.same_quantity_as,
    }


def category_parameter_plan_json(plan: CategoryParameterPlan | None) -> dict | None:
    if plan is None:
        return None
    return {
        'category': category_json(plan.category),
        'rows': [category_parameter_row_json(each) for each in plan.rows],
        'digikey_fallback': {'status': plan.digikey_fallback.status.value, 'message': plan.digikey_fallback.message},
        'missing_count': len(plan.missing_rows),
        'error_count': len(plan.rows_with_errors),
        'leave_missing_empty': plan.leave_missing_empty,
    }


def recorded_category_parameters_json(plan: CategoryParameterPlan | None) -> list[dict] | None:
    """The receipt / check metadata rows: one {parameter_template_id, name, source, value} per template."""
    if plan is None:
        return None
    return [
        {
            'parameter_template_id': each.template.pk,
            'name': each.template.name,
            'source': each.source.value,
            'value': each.value,
            **({'digikey_parameter_name': each.supplier_parameter_name} if each.source is CategoryParameterSource.DIGIKEY_FALLBACK else {}),
            **({'same_quantity_as': each.same_quantity_as} if each.same_quantity_as else {}),
        }
        for each in plan.rows
    ]


def digikey_fallback_note_text(plan: CategoryParameterPlan | None) -> str | None:
    """For the stock or part note: the values that came from DigiKey, or None when none did."""
    if plan is None:
        return None
    from_digikey = [f'{each.template.name} {each.value}' for each in plan.rows if each.source is CategoryParameterSource.DIGIKEY_FALLBACK]
    return f'from DigiKey: {"; ".join(from_digikey)}' if from_digikey else None


def category_parameter_errors_json(plan: CategoryParameterPlan) -> list[dict]:
    """One {parameter_template_id, name, error} per row the receive or Apply cannot go ahead with."""
    return [
        {
            'parameter_template_id': each.template.pk,
            'name': each.template.name,
            'error': each.error or 'Fill this in, or tick "leave the rest empty".',
        }
        for each in plan.rows
        if each.error or each.source is CategoryParameterSource.MISSING
    ]


def refusal_message_for(plan: CategoryParameterPlan) -> tuple[str, str] | None:
    """(outcome, message) when the plan does not let the receive or Apply go ahead, else None."""
    if plan.rows_with_errors:
        names = ', '.join(each.template.name for each in plan.rows_with_errors)
        return 'category_parameter_values_invalid', f'Fix the values of {names}: InvenTree cannot store them as typed.'
    if plan.missing_rows:
        names = ', '.join(each.template.name for each in plan.missing_rows)
        return (
            'category_parameters_missing',
            f'Fill in {names}, or tick "leave the rest empty": the category asks for '
            f'{"it" if len(plan.missing_rows) == 1 else "them"} and no supplier had a value.',
        )
    return None


def positive_whole_number_or_none(value: object) -> int | None:
    """Whole numbers > 0, also as digit-only text; booleans, fractions and anything else are None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float) and value.is_integer():
        return int(value) if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip()) or None
    return None


def usable_part_category_or_none(category_id: object) -> PartCategory | None:
    category_id = positive_whole_number_or_none(category_id)
    category = PartCategory.objects.filter(pk=category_id).first() if category_id else None
    return category if category is not None and not category.structural else None


class CategoryParameterRefused(Exception):
    """InvenTree refused a category parameter value while writing; errors are the per-template rows. Raised inside
    the caller's transaction so that nothing of the receive or check is written."""

    def __init__(self, message: str, errors: list[dict]):
        super().__init__(message)
        self.errors = errors


def write_category_parameters(part: Part, plan: CategoryParameterPlan, user) -> None:
    """Writes every row whose source is a default, DigiKey's value or the user's (updating a parameter copied from the
    category); raises CategoryParameterRefused when InvenTree refuses any of them."""
    part_content_type = ContentType.objects.get_for_model(Part)
    errors = []
    for row in plan.rows_to_write:
        try:
            with transaction.atomic():
                save_part_parameter(part, part_content_type, row.template, row.value, user)
        except ValidationError as error:
            reason = '; '.join(str(each) for each in error.messages) or 'InvenTree refused the value.'
            errors.append({'parameter_template_id': row.template.pk, 'name': row.template.name, 'error': f'InvenTree refused "{row.value}": {reason}'})
    if errors:
        raise CategoryParameterRefused(
            f'InvenTree refused the values of {", ".join(each["name"] for each in errors)}, so nothing was written.', errors
        )
