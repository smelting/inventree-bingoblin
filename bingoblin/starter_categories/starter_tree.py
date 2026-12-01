"""The starter category tree shipped in this package (electronics.json), read into frozen dataclasses.

The file holds "categories" and "templates". A category entry has its path ("Family" or "Family/Leaf"; a name never
contains "/"), description, structural flag, an optional flag (the page leaves an optional leaf unticked) and the names
of the parameter templates linked to it. A template entry has its name, units (an InvenTree unit with no prefix, or ""
for a text template), description and choices (the allowed values; absent or [] = any value).

The tree has exactly two levels: families, then their leaves. Every family (every category with children) is
structural and every leaf is not, so parts can only be filed in leaves. Templates sit on leaves only, because InvenTree
1.7 copies a parent category's templates to every child category. starter_tree_from_json refuses a file that breaks
the structural rule, puts templates on a family, names a template it does not define, lists a leaf before its family,
or repeats a path or a template name (names compare case-insensitively, as InvenTree's do).
"""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ELECTRONICS_STARTER_TREE_FILE = Path(__file__).with_name('electronics.json')
CATEGORY_PATH_SEPARATOR = '/'


class StarterTreeFileError(ValueError):
    """The tree file breaks one of the rules in this module's docstring."""


@dataclass(frozen=True)
class StarterTemplate:
    name: str
    units: str
    description: str
    choices: tuple[str, ...]


@dataclass(frozen=True)
class StarterCategory:
    """family_name is None for a family; template_names are in the file's order."""

    name: str
    family_name: str | None
    description: str
    structural: bool
    optional: bool
    template_names: tuple[str, ...]

    @property
    def path(self) -> str:
        return self.name if self.family_name is None else f'{self.family_name}{CATEGORY_PATH_SEPARATOR}{self.name}'

    @property
    def is_family(self) -> bool:
        return self.family_name is None


@dataclass(frozen=True)
class StarterFamily:
    category: StarterCategory
    leaves: tuple[StarterCategory, ...]


@dataclass(frozen=True)
class StarterTree:
    name: str
    description: str
    families: tuple[StarterFamily, ...]
    templates: tuple[StarterTemplate, ...]

    def template_named(self, name: str) -> StarterTemplate:
        return self._templates_by_lowercase_name()[name.lower()]

    def _templates_by_lowercase_name(self) -> dict[str, StarterTemplate]:
        return {each.name.lower(): each for each in self.templates}

    @property
    def leaves(self) -> tuple[StarterCategory, ...]:
        return tuple(leaf for family in self.families for leaf in family.leaves)

    def leaves_by_path(self) -> dict[str, StarterCategory]:
        return {leaf.path: leaf for leaf in self.leaves}


def _text(entry: dict, key: str, where: str, required: bool = True) -> str:
    value = entry.get(key, None if required else '')
    if not isinstance(value, str) or (required and not value.strip()):
        raise StarterTreeFileError(f'{where}: "{key}" must be a non-empty text')
    return value.strip()


def _starter_template(entry: object, index: int) -> StarterTemplate:
    where = f'template {index}'
    if not isinstance(entry, dict):
        raise StarterTreeFileError(f'{where} is not an object')
    choices = entry.get('choices', [])
    if not isinstance(choices, list) or not all(isinstance(each, str) and each.strip() for each in choices):
        raise StarterTreeFileError(f'{where}: "choices" must be a list of non-empty texts')
    if any(',' in each for each in choices):
        raise StarterTreeFileError(f'{where}: a choice cannot contain a comma (InvenTree separates choices by commas)')
    return StarterTemplate(
        name=_text(entry, 'name', where),
        units=_text(entry, 'units', where, required=False),
        description=_text(entry, 'description', where, required=False),
        choices=tuple(each.strip() for each in choices),
    )


def _starter_category(entry: object, index: int) -> StarterCategory:
    where = f'category {index}'
    if not isinstance(entry, dict):
        raise StarterTreeFileError(f'{where} is not an object')
    path_names = [each.strip() for each in _text(entry, 'path', where).split(CATEGORY_PATH_SEPARATOR)]
    if len(path_names) not in (1, 2) or not all(path_names):
        raise StarterTreeFileError(f'{where}: path must be "Family" or "Family/Leaf"')
    template_names = entry.get('templates', [])
    if not isinstance(template_names, list) or not all(isinstance(each, str) for each in template_names):
        raise StarterTreeFileError(f'{where}: "templates" must be a list of template names')
    if not isinstance(entry.get('structural', False), bool) or not isinstance(entry.get('optional', False), bool):
        raise StarterTreeFileError(f'{where}: "structural" and "optional" must be true or false')
    return StarterCategory(
        name=path_names[-1],
        family_name=path_names[0] if len(path_names) == 2 else None,
        description=_text(entry, 'description', where, required=False),
        structural=entry.get('structural', False),
        optional=entry.get('optional', False),
        template_names=tuple(each.strip() for each in template_names),
    )


def starter_tree_from_json(document: object) -> StarterTree:
    """Raises StarterTreeFileError when the document breaks a rule of this module's docstring."""
    if not isinstance(document, dict):
        raise StarterTreeFileError('the tree file is not an object')
    templates = [_starter_template(each, index) for index, each in enumerate(document.get('templates') or [])]
    template_lowercase_names = [each.name.lower() for each in templates]
    if len(set(template_lowercase_names)) != len(template_lowercase_names):
        raise StarterTreeFileError('two templates share a name (names compare case-insensitively)')

    leaves_by_family_name: dict[str, list[StarterCategory]] = {}
    families: list[StarterCategory] = []
    seen_lowercase_paths: set[str] = set()
    for index, entry in enumerate(document.get('categories') or []):
        category = _starter_category(entry, index)
        if category.path.lower() in seen_lowercase_paths:
            raise StarterTreeFileError(f'category "{category.path}" is listed twice')
        seen_lowercase_paths.add(category.path.lower())
        unknown_template_names = [each for each in category.template_names if each.lower() not in template_lowercase_names]
        if unknown_template_names:
            raise StarterTreeFileError(f'category "{category.path}" names undefined templates {unknown_template_names}')
        if len({each.lower() for each in category.template_names}) != len(category.template_names):
            raise StarterTreeFileError(f'category "{category.path}" names a template twice')
        if category.is_family and not category.structural:
            raise StarterTreeFileError(f'family "{category.path}" must be structural')
        if not category.is_family and category.structural:
            raise StarterTreeFileError(f'leaf "{category.path}" must not be structural; parts are filed in leaves')
        if category.is_family:
            if category.template_names:
                raise StarterTreeFileError(
                    f'family "{category.path}" has templates; InvenTree would copy them to every leaf'
                )
            families.append(category)
            leaves_by_family_name[category.name] = []
        elif category.family_name not in leaves_by_family_name:
            raise StarterTreeFileError(f'leaf "{category.path}" comes before its family')
        else:
            leaves_by_family_name[category.family_name].append(category)

    return StarterTree(
        name=_text(document, 'name', 'tree'),
        description=_text(document, 'description', 'tree', required=False),
        families=tuple(
            StarterFamily(category=family, leaves=tuple(leaves_by_family_name[family.name])) for family in families
        ),
        templates=tuple(templates),
    )


@cache
def electronics_starter_tree() -> StarterTree:
    """The shipped tree, read once per process."""
    with ELECTRONICS_STARTER_TREE_FILE.open(encoding='utf-8') as tree_file:
        return starter_tree_from_json(json.load(tree_file))
