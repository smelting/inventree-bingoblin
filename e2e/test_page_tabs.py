"""The BinGoblin page's navigation: the InvenTree nav item and page title, Scan as the default tab with the mode
toggle, every settings sub-tab under Settings, and old remembered tab values that still open their tab."""

import pytest

SETTINGS_SUB_TABS = (
    ('Scanner setup', 'scanner-setup'),
    ('Remembered manufacturers', 'remembered-manufacturers'),
    ('Remembered categories', 'remembered-categories'),
    ('Parameter mapping', 'parameter-mapping'),
    ('Starter categories', 'starter-categories'),
    ('Duplicate parameters', 'duplicate-parameters'),
    ('Pricing', 'pricing'),
)


def page_content(page):
    """The BinGoblin page itself, without InvenTree's own navigation tabs around it."""
    return page.get_by_role('heading', name='BinGoblin', exact=True).locator('..')


def selected_tab_names(page) -> list[str]:
    return page_content(page).locator('[role="tab"][aria-selected="true"]:visible').all_inner_texts()


def reload_page(receive_page) -> None:
    receive_page.page.reload()
    receive_page.page.get_by_role('tab', name='Settings', exact=True).wait_for(timeout=30_000)


def test_the_navigation_item_and_the_page_title_read_bingoblin(receive_page):
    page = receive_page.page
    assert page.get_by_role('heading', name='BinGoblin', exact=True).is_visible()
    assert page.get_by_role('tab', name='BinGoblin', exact=True).is_visible()
    assert page.get_by_text('Scan & Receive').count() == 0


def test_scan_is_the_default_tab_with_the_mode_toggle(receive_page):
    page = receive_page.page
    assert selected_tab_names(page) == ['Scan']
    assert [tab.inner_text() for tab in page_content(page).get_by_role('tab').all()] == ['Scan', 'Settings']
    toggle = page.locator('[data-scan-mode-toggle]')
    assert toggle.is_visible()
    for mode_title in ('Receive', 'Stock check', 'Part check'):
        assert toggle.get_by_text(mode_title, exact=True).is_visible()
    assert not page.get_by_role('tab', name='Scanner setup').is_visible()


@pytest.mark.parametrize(('tab_name', 'tab_value'), SETTINGS_SUB_TABS)
def test_each_settings_sub_tab_opens_under_settings(receive_page, tab_name, tab_value):
    page = receive_page.page
    receive_page.open_tab(tab_name, tab_focuses_an_input=False)
    assert selected_tab_names(page) == ['Settings', tab_name]
    assert page.url.endswith(f'#settings/{tab_value}')


def test_the_settings_tab_lists_every_sub_tab_and_scan_comes_back(receive_page):
    page = receive_page.page
    page.get_by_role('tab', name='Settings', exact=True).click()
    for tab_name, _ in SETTINGS_SUB_TABS:
        assert page.get_by_role('tab', name=tab_name, exact=True).is_visible()
    receive_page.open_tab('Receive')
    assert selected_tab_names(page) == ['Scan']
    assert page.locator('[data-scan-mode-toggle]').is_visible()


@pytest.mark.parametrize(('tab_name', 'tab_value'), SETTINGS_SUB_TABS)
def test_an_old_tab_value_in_the_url_hash_opens_that_tab_under_settings(receive_page, tab_name, tab_value):
    page = receive_page.page
    page.evaluate('value => { window.location.hash = value }', tab_value)
    page.get_by_role('tab', name=tab_name, exact=True).wait_for(state='visible')
    assert selected_tab_names(page) == ['Settings', tab_name]


@pytest.mark.parametrize(('tab_name', 'tab_value'), SETTINGS_SUB_TABS)
def test_an_old_tab_value_in_local_storage_opens_that_tab_under_settings(receive_page, tab_name, tab_value):
    page = receive_page.page
    page.evaluate('value => window.localStorage.setItem("bingoblin:tab", value)', tab_value)
    reload_page(receive_page)
    assert selected_tab_names(page) == ['Settings', tab_name]
    page.evaluate('window.localStorage.removeItem("bingoblin:tab")')


def test_the_old_receive_tab_value_and_garbage_open_scan(receive_page):
    page = receive_page.page
    for stored_value in ('receive', 'no-such-tab'):
        page.evaluate('value => window.localStorage.setItem("bingoblin:tab", value)', stored_value)
        reload_page(receive_page)
        assert selected_tab_names(page) == ['Scan']
    page.evaluate('window.localStorage.removeItem("bingoblin:tab")')


def test_a_link_to_a_settings_sub_tab_opens_it_without_a_reload(receive_page):
    page = receive_page.page
    page.evaluate('window.location.hash = "#settings/remembered-manufacturers"')
    page.get_by_role('tab', name='Remembered manufacturers', exact=True).wait_for(state='visible')
    assert selected_tab_names(page) == ['Settings', 'Remembered manufacturers']
