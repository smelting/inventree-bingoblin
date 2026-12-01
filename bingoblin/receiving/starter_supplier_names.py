"""What the starter tree's supplier names (starter_categories/electronics.json) do in a receive. supplier is the starter
tree's key for the label's supplier (SupplierProfile.starter_supplier_key): 'digikey', 'lcsc' or 'mouser'.

Starter alias (starter_alias_template_for): a supplier parameter whose name is not a template's name, is not picked on
the card, but equals (trimmed, case-insensitive) one of that supplier's aliases of a starter template fills the
InvenTree template with the starter template's name, when the user has one that is enabled and offered for parts. A
scoped alias counts only when supplier_category_name, the part's supplier category (DigiKey's category, LCSC's
catalogName), is one of its supplier categories, and is looked up before the global aliases. A template is never
created here; without that template the parameter stays unmatched.

Suggested category (starter_category_suggestion_for): when a new part's supplier category has no remembered InvenTree
category, the starter leaves whose supplier_categories list that supplier category name are looked up in InvenTree by
path: a category whose path is "Family/Leaf" or ends in "/Family/Leaf" (the tree created under a parent category),
case-insensitive. Exactly one existing, non-structural such category is suggested; none or
several (DigiKey and LCSC file rectifiers and Schottky diodes alike under "Single Diodes") suggest nothing. A
suggestion only preselects the card's picker: the receive files the part there only when the user confirms it with
the pick, which is then remembered like any pick.
"""

from dataclasses import dataclass

from django.db.models import Q

from common.models import ParameterTemplate
from part.models import PartCategory

from ..starter_categories.starter_tree import comparable_supplier_name, electronics_starter_tree

def starter_alias_template_for(
    supplier: str,
    parameter_name: str,
    offered_templates_by_comparable_name: dict[str, ParameterTemplate],
    supplier_category_name: str | None = None,
) -> ParameterTemplate | None:
    """offered_templates_by_comparable_name maps comparable_supplier_name(template.name) to the templates a receive
    may fill."""
    starter_template = electronics_starter_tree().template_for_supplier_alias(
        supplier, parameter_name, supplier_category_name
    )
    if starter_template is None:
        return None
    return offered_templates_by_comparable_name.get(comparable_supplier_name(starter_template.name))


@dataclass(frozen=True)
class StarterCategorySuggestion:
    category: PartCategory
    starter_leaf_path: str


def starter_category_suggestion_for(supplier: str, supplier_category_name: str) -> StarterCategorySuggestion | None:
    leaves = electronics_starter_tree().leaves_listing_supplier_category(supplier, supplier_category_name)
    suggestions = [
        StarterCategorySuggestion(category=category, starter_leaf_path=leaf.path)
        for leaf in leaves
        for category in PartCategory.objects.filter(
            Q(pathstring__iexact=leaf.path) | Q(pathstring__iendswith=f'/{leaf.path}'), structural=False
        )
    ]
    return suggestions[0] if len(suggestions) == 1 else None
