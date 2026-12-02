"""Which InvenTree template a supplier parameter fills: one template per quantity, the part's category first.

Quantity (ParameterQuantities.key_of): templates that hold the same physical quantity share a key, so a part never gets
it twice. A merged duplicate (merged_parameter_templates.py) has its canonical template's key; any other template whose
name is a starter template's name, or unambiguously a global alias of one for any supplier ("Package", LCSC's name for
"Package / Case"), has that starter template's key; every other template is a quantity of its own.

Automatic match of one supplier parameter (ParameterTemplateMatcher.automatic_match). The redirect target is the
canonical template of a merged name (merged_name), else the template named after the starter template the name is a
scoped, then global, alias of for this supplier (starter_alias). A merged duplicate is never filled by its name.
- With the part's category (category_template_ids, the templates of the category and its parents):
  1. the redirect target, when it is in the category;
  2. a template of the category with the parameter's exact name (name_match);
  3. the one template of the category with the parameter's quantity (same_quantity), e.g. a category's own "Voltage
     Rating" for DigiKey's "Voltage - Rated";
  4. a remembered mapping to a template of the category, or a remembered skip;
  5. outside the category, only when nothing in it matched: the redirect target, the exact name, the remembered mapping.
- Provisionally, before a category is known (category_template_ids None): redirect target, exact name, remembered
  mapping. The card shows these as provisional and the server matches again once a category is picked.
A remembered mapping is looked up only for a parameter that steps 1 to 3 did not match (remembered_lookup_needed).
"""

from dataclasses import dataclass
from enum import StrEnum

from common.models import ParameterTemplate

from ..starter_categories.starter_tree import comparable_supplier_name, electronics_starter_tree


class ParameterResolution(StrEnum):
    NAME_MATCH = 'name_match'
    CHOSEN = 'chosen'
    CHOSEN_SKIP = 'chosen_skip'
    MERGED_NAME = 'merged_name'
    STARTER_ALIAS = 'starter_alias'
    SAME_QUANTITY = 'same_quantity'
    REMEMBERED = 'remembered'
    REMEMBERED_SKIP = 'remembered_skip'
    UNMATCHED = 'unmatched'


CLAIM_RANK_BY_RESOLUTION = {
    ParameterResolution.NAME_MATCH: 0,
    ParameterResolution.CHOSEN: 1,
    ParameterResolution.MERGED_NAME: 2,
    ParameterResolution.STARTER_ALIAS: 2,
    ParameterResolution.SAME_QUANTITY: 3,
    ParameterResolution.REMEMBERED: 4,
}


@dataclass(frozen=True)
class AutomaticMatch:
    resolution: ParameterResolution
    template: ParameterTemplate | None
    remembered_entry: dict | None = None


UNMATCHED = AutomaticMatch(ParameterResolution.UNMATCHED, None)


def starter_quantity_key(starter_template_name: str) -> str:
    return f'starter:{comparable_supplier_name(starter_template_name)}'


class ParameterQuantities:
    """offered_templates: the templates a part parameter may use, by id; canonical_template_ids_by_merged_name: the
    merge records (MergedParameterTemplates.canonical_template_ids_by_merged_name)."""

    def __init__(
        self, offered_templates: dict[int, ParameterTemplate], canonical_template_ids_by_merged_name: dict[str, int]
    ):
        self.offered_templates = offered_templates
        self.canonical_template_ids_by_merged_name = {
            name: template_id
            for name, template_id in canonical_template_ids_by_merged_name.items()
            if template_id in offered_templates
        }

    def canonical_of_merged_name(self, name: str) -> ParameterTemplate | None:
        template_id = self.canonical_template_ids_by_merged_name.get(comparable_supplier_name(name))
        return self.offered_templates.get(template_id) if template_id is not None else None

    def is_merged_duplicate(self, template: ParameterTemplate) -> bool:
        canonical = self.canonical_of_merged_name(template.name)
        return canonical is not None and canonical.pk != template.pk

    def key_of(self, template: ParameterTemplate) -> str:
        canonical = self.canonical_of_merged_name(template.name)
        named = canonical if canonical is not None else template
        starter_template = electronics_starter_tree().template_of_quantity_named(named.name)
        return starter_quantity_key(starter_template.name) if starter_template is not None else f'template:{named.pk}'


class ParameterTemplateMatcher:
    """starter_supplier_key: 'digikey', 'lcsc' or 'mouser'; supplier_category_name: the part's supplier category
    (decides scoped aliases); category_template_ids: the part category's templates, None while provisional."""

    def __init__(
        self,
        quantities: ParameterQuantities,
        starter_supplier_key: str,
        supplier_category_name: str | None,
        category_template_ids: frozenset[int] | None,
    ):
        self.quantities = quantities
        self.starter_supplier_key = starter_supplier_key
        self.supplier_category_name = supplier_category_name
        self.category_template_ids = category_template_ids
        self.templates_by_name = {
            comparable_supplier_name(each.name): each for each in quantities.offered_templates.values()
        }

    @property
    def provisional(self) -> bool:
        return self.category_template_ids is None

    def in_category(self, template: ParameterTemplate | None) -> bool | None:
        """None while provisional or for no template."""
        if self.category_template_ids is None or template is None:
            return None
        return template.pk in self.category_template_ids

    def _starter_alias_template_name(self, parameter_name: str) -> str | None:
        starter_template = electronics_starter_tree().template_for_supplier_alias(
            self.starter_supplier_key, parameter_name, self.supplier_category_name
        )
        return starter_template.name if starter_template is not None else None

    def redirect_target(self, parameter_name: str) -> AutomaticMatch | None:
        canonical = self.quantities.canonical_of_merged_name(parameter_name)
        if canonical is not None:
            return AutomaticMatch(ParameterResolution.MERGED_NAME, canonical)
        starter_name = self._starter_alias_template_name(parameter_name)
        template = self.templates_by_name.get(comparable_supplier_name(starter_name)) if starter_name else None
        return AutomaticMatch(ParameterResolution.STARTER_ALIAS, template) if template is not None else None

    def exact_name_template(self, parameter_name: str) -> ParameterTemplate | None:
        template = self.templates_by_name.get(comparable_supplier_name(parameter_name))
        return None if template is None or self.quantities.is_merged_duplicate(template) else template

    def quantity_key_of_parameter(self, parameter_name: str) -> str | None:
        redirect = self.redirect_target(parameter_name)
        if redirect is not None:
            return self.quantities.key_of(redirect.template)
        starter_name = self._starter_alias_template_name(parameter_name)
        if starter_name is not None:
            return starter_quantity_key(starter_name)
        exact = self.exact_name_template(parameter_name)
        if exact is not None:
            return self.quantities.key_of(exact)
        starter_template = electronics_starter_tree().template_of_quantity_named(parameter_name)
        return starter_quantity_key(starter_template.name) if starter_template is not None else None

    def _single_category_template_of_quantity(self, parameter_name: str) -> ParameterTemplate | None:
        key = self.quantity_key_of_parameter(parameter_name)
        if key is None:
            return None
        same = [
            template
            for template_id in self.category_template_ids
            if (template := self.quantities.offered_templates.get(template_id)) is not None
            and not self.quantities.is_merged_duplicate(template)
            and self.quantities.key_of(template) == key
        ]
        return same[0] if len(same) == 1 else None

    def match_in_category(self, parameter_name: str) -> AutomaticMatch | None:
        """Steps 1 to 3 with a category; None while provisional or when none applies."""
        if self.provisional:
            return None
        redirect = self.redirect_target(parameter_name)
        if redirect is not None and self.in_category(redirect.template):
            return redirect
        exact = self.exact_name_template(parameter_name)
        if exact is not None and self.in_category(exact):
            return AutomaticMatch(ParameterResolution.NAME_MATCH, exact)
        same_quantity = self._single_category_template_of_quantity(parameter_name)
        if same_quantity is not None:
            return AutomaticMatch(ParameterResolution.SAME_QUANTITY, same_quantity)
        return None

    def remembered_lookup_needed(self, parameter_name: str) -> bool:
        if self.provisional:
            return self.redirect_target(parameter_name) is None and self.exact_name_template(parameter_name) is None
        return self.match_in_category(parameter_name) is None

    def automatic_match(self, parameter_name: str, remembered_mapping) -> AutomaticMatch:
        """remembered_mapping: the parameter's RememberedParameterMapping, or None."""
        remembered = (
            AutomaticMatch(
                ParameterResolution.REMEMBERED_SKIP if remembered_mapping.skips else ParameterResolution.REMEMBERED,
                remembered_mapping.template,
                remembered_mapping.entry,
            )
            if remembered_mapping is not None
            else None
        )
        in_category = self.match_in_category(parameter_name)
        if in_category is not None:
            return in_category
        if remembered is not None and not self.provisional:
            if remembered.template is None or self.in_category(remembered.template):
                return remembered
        redirect = self.redirect_target(parameter_name)
        if redirect is not None:
            return redirect
        exact = self.exact_name_template(parameter_name)
        if exact is not None:
            return AutomaticMatch(ParameterResolution.NAME_MATCH, exact)
        return remembered or UNMATCHED
