"""The Starter categories tab: the recommended leaves created under a picked parent in one confirmed Create, checked
through InvenTree's own REST API (categories, parameter templates and the links between them); a second look finds
everything existing. The tree goes under a parent category of the test's own, and every template the Create made is
deleted afterwards, so other tests never meet them."""

import json
import re
import uuid

import pytest
from inventree_rest_api import PARAMETER_TEMPLATES_PATH

from bingoblin.starter_categories.starter_tree import electronics_starter_tree

CATEGORIES_PATH = '/api/part/category/'
CATEGORY_PARAMETERS_PATH = '/api/part/category/parameters/'
CREATE_TIMEOUT_MS = 60_000


@pytest.fixture
def starter_parent_category(inventree_test_data):
    """A fresh parent for the tree; templates the Create adds are deleted after, the parent with its children."""
    template_ids_before = {each['pk'] for each in inventree_test_data.request('GET', PARAMETER_TEMPLATES_PATH)}
    parent = inventree_test_data.create_part_category(f'e2e starter {uuid.uuid4().hex[:8]}')
    yield parent
    for template in inventree_test_data.request('GET', PARAMETER_TEMPLATES_PATH):
        if template['pk'] not in template_ids_before:
            inventree_test_data.delete_object(f'{PARAMETER_TEMPLATES_PATH}{template["pk"]}/')


def pick_parent(page, parent_name: str) -> None:
    picker = page.locator('[data-starter-parent-picker]')
    picker.click()
    picker.fill(parent_name)
    page.get_by_role('option', name=parent_name, exact=True).click()
    page.wait_for_function(
        'name => document.querySelector("[data-starter-parent-picker]").value === name', arg=parent_name
    )


def test_create_selected_builds_the_recommended_tree_under_the_picked_parent(
    receive_page, inventree_test_data, starter_parent_category
):
    tree = electronics_starter_tree()
    recommended_leaves = [leaf for leaf in tree.leaves if not leaf.optional]
    recommended_family_names = {leaf.family_name for leaf in recommended_leaves}
    page = receive_page.page
    receive_page.open_tab('Starter categories', tab_focuses_an_input=False)
    page.locator('[data-starter-family="Resistors"]').wait_for()

    pick_parent(page, starter_parent_category['name'])
    optional_leaf = next(leaf for leaf in tree.leaves if leaf.optional)
    assert not page.locator(f'[data-starter-leaf-checkbox="{optional_leaf.path}"]').is_checked()
    page.locator('[data-starter-leaf-expand="Capacitors/MLCC"]').click()
    mlcc_templates = page.locator('[data-starter-leaf-templates="Capacitors/MLCC"] [data-starter-template]')
    assert mlcc_templates.count() == len(tree.leaves_by_path()['Capacitors/MLCC'].template_names)

    page.locator('[data-starter-create]').click()
    confirm = page.locator('[data-starter-confirm]')
    confirm.wait_for()
    assert confirm.locator('[data-starter-summary-row="Categories"] [data-starter-summary-create]').inner_text() == str(
        len(recommended_family_names) + len(recommended_leaves)
    )
    confirm.locator('[data-starter-confirm-create]').click()
    page.locator('[data-starter-result="applied"]').wait_for(timeout=CREATE_TIMEOUT_MS)

    created_categories = inventree_test_data.request(
        'GET', CATEGORIES_PATH, params={'parent': starter_parent_category['pk'], 'cascade': True}
    )
    created_pathstrings = {each['pathstring'] for each in created_categories}
    prefix = f'{starter_parent_category["name"]}/'
    assert created_pathstrings == {prefix + name for name in recommended_family_names} | {
        prefix + leaf.path for leaf in recommended_leaves
    }
    families = [each for each in created_categories if each['level'] == starter_parent_category['level'] + 1]
    assert all(each['structural'] for each in families)

    templates_by_lowercase_name = {
        each['name'].lower(): each for each in inventree_test_data.request('GET', PARAMETER_TEMPLATES_PATH)
    }
    for template_name in {name for leaf in recommended_leaves for name in leaf.template_names}:
        assert template_name.lower() in templates_by_lowercase_name, template_name
    assert templates_by_lowercase_name['resistance']['units'] == 'ohm'

    category_ids_by_pathstring = {each['pathstring']: each['pk'] for each in created_categories}
    for leaf in recommended_leaves:
        links = inventree_test_data.request(
            'GET', CATEGORY_PARAMETERS_PATH, params={'category': category_ids_by_pathstring[prefix + leaf.path]}
        )
        assert sorted(each['template'] for each in links) == sorted(
            templates_by_lowercase_name[name.lower()]['pk'] for name in leaf.template_names
        ), leaf.path

    mlcc_badges = page.locator('[data-starter-leaf="Capacitors/MLCC"] [data-starter-status]')
    page.wait_for_function(
        'path => document.querySelector(`[data-starter-leaf="${path}"] [data-starter-status]`).dataset.starterStatus'
        ' === "exists"',
        arg='Capacitors/MLCC',
    )
    assert mlcc_badges.first.get_attribute('data-starter-status') == 'exists'


def test_a_lost_answer_is_retried_with_the_same_apply_id_and_shows_the_replayed_result(
    receive_page, inventree_test_data, starter_parent_category
):
    page = receive_page.page
    sent_apply_ids = []
    answers_to_lose = [1]

    def lose_the_first_answer(route):
        sent_apply_ids.append(json.loads(route.request.post_data)['apply_id'])
        response = route.fetch()
        if answers_to_lose:
            answers_to_lose.pop()
            route.abort('connectionreset')
            return
        route.fulfill(response=response)

    page.route(re.compile(r'/starter-categories/apply/'), lose_the_first_answer)
    receive_page.open_tab('Starter categories', tab_focuses_an_input=False)
    page.locator('[data-starter-family="Resistors"]').wait_for()
    pick_parent(page, starter_parent_category['name'])
    page.get_by_role('button', name='None', exact=True).click()
    page.locator('[data-starter-leaf-checkbox="Resistors/SMD"]').check()
    page.locator('[data-starter-create]').click()
    page.locator('[data-starter-confirm-create]').click()
    page.locator('[data-starter-result="applied"]').wait_for(timeout=CREATE_TIMEOUT_MS)

    assert len(sent_apply_ids) == 2
    assert sent_apply_ids[0] == sent_apply_ids[1]
    created_categories = inventree_test_data.request(
        'GET', CATEGORIES_PATH, params={'parent': starter_parent_category['pk'], 'cascade': True}
    )
    prefix = f'{starter_parent_category["name"]}/'
    assert {each['pathstring'] for each in created_categories} == {prefix + 'Resistors', prefix + 'Resistors/SMD'}
    assert 'nothing was created again' in page.locator('[data-starter-result="applied"]').inner_text()
