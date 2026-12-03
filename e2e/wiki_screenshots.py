"""Takes the screenshots of the BinGoblin wiki on the real BinGoblin page, from dummy data only.

Not a test: pytest collects only test_*.py, so the browser tests in CI never run it, and it skips itself unless
WIKI_SCREENSHOT_OUTPUT_DIRECTORY names the directory the PNGs go to. Run it with scripts/take_wiki_screenshots.sh.

DigiKey is the recorded fake (e2e/fake_digikey_api.py), which also answers the hand-written 1500 pF capacitor in
e2e/wiki_screenshot_digikey_responses/. The browser never reaches DigiKey's photo host either: the photo thumbnails
are answered with a drawing of a chip capacitor. Order numbers 1K10000001 and 10K200000002 and the 12Z values are
dummies; the user is the throwaway test admin. Everything arranged or written is deleted again afterwards.

test_take_label_digikey_conflict_screenshots takes the label-versus-DigiKey scenes on their own page (select it
with -k label_digikey_conflict). In the main test one scene follows the next, as on a shop floor: receive the
capacitor bag (plan, then received card), a garbled scan, a stock check of the same bag, a part check after its parameters were aged by hand, a part check of a bag whose part
does not exist, an LCSC bag (received, then a label whose MPN LCSC does not confirm), an LCSC MLCC bag whose category
asks for one parameter more than LCSC and DigiKey know (asked, typed in, received), then the page's other tabs and
the plugin's settings in InvenTree's admin center. The Starter categories tab has its own scene on a database without
the capacitor catalog: a hand-made non-structural Capacitors and a Resistance template in kohm, then the tree created
at the top level, then Resistors / Thermistors as an older tree left it, showing what a newer tree adds; what it
created is deleted again.

LCSC is the recorded fake too (e2e/fake_lcsc_api.py, answering the recorded C17168 and C1525); its photo host is answered in the
browser with a drawing of a chip resistor. The LCSC label's sales order and pick batch are the dummies of SITE_LCSC.

test_take_mouser_screenshots takes the Mouser scenes on their own page (select it with -k mouser): a TCAN332DR bag
whose label says "TI" while Mouser says "Texas Instruments" (the confirmation, the plan, the received card), the same
bag scanned again, and the plugin's settings with the Mouser rows. Mouser is the fake (e2e/fake_mouser_api.py) with
its fake key; its photo host is answered in the browser with a drawing of an SOIC. The label's purchase order, line,
sales order and lot are the dummies of barcode_payloads.

test_take_pricing_screenshots (select it with -k pricing) receives the capacitor bag for its price table (the hand-
written capacitor's made-up prices) and its received card, then presses Refresh now on Settings › Pricing with the
refresh on for DigiKey only and InvenTree's schedule integration on (no worker runs it): the recorded
RMCF0805FT33R0CT-ND is refreshed, the recorded obsolete 296-15799-1-ND and the dummy BGX7900-ND are flagged. Last,
InvenTree's own Supplier Pricing panel of the capacitor's supplier part. Both settings are put back afterwards.

test_take_ti_label_screenshots (select it with -k ti_label) scans a TL082IDR bag with TI's own 2D label: the DigiKey
packaging pick, the plan, the received card, then a TI part number DigiKey does not list. DigiKey answers from the
synthetic keyword_search_TL082IDR; the ship trace code and lot are the dummies of barcode_payloads.ti_label_fields.
"""

import dataclasses
import io
import os
from pathlib import Path

import pytest
from fake_mouser_api import FAKE_MOUSER_SEARCH_API_KEY
from PIL import Image, ImageDraw
from playwright.sync_api import expect
from receive_page_driver import ReceivePageDriver
from test_receive_page_category_parameters import MLCC_MANUFACTURER_NAME, MLCC_MANUFACTURER_PART_NUMBER, MLCC_SCAN
from test_receive_page_check_mode import check_panel, choose_scan_mode, press_check_apply, wait_for_check_answer
from test_receive_page_receive import (
    choose_page_location,
    pick_category,
    pick_from_select,
    press_receive,
    received_stock_item_id,
    receive_panel,
    scan,
    wait_for_receive_answer,
)

from bingoblin.tests import barcode_payloads

OUTPUT_DIRECTORY_ENVIRONMENT_VARIABLE = 'WIKI_SCREENSHOT_OUTPUT_DIRECTORY'
VIEWPORT = {'width': 1280, 'height': 900}
SETTINGS_SCENE_VIEWPORT_HEIGHT = 1600
DEVICE_SCALE_FACTOR = 1
PNG_PALETTE_COLOR_COUNT = 256
CROP_MARGIN_PIXELS = 12

CAPACITOR_DIGIKEY_PART_NUMBER = '399-C0805C152K5RACTUCT-ND'
CAPACITOR_MANUFACTURER_PART_NUMBER = 'C0805C152K5RACTU'
CAPACITOR_MANUFACTURER_NAME = 'KEMET'
CAPACITOR_LABEL_QUANTITY = 4000
CAPACITOR_COUNTED_QUANTITY = 3650
CAPACITOR_LABEL_FIELDS = (
    f'P{CAPACITOR_DIGIKEY_PART_NUMBER}',
    f'1P{CAPACITOR_MANUFACTURER_PART_NUMBER}',
    f'30P{CAPACITOR_DIGIKEY_PART_NUMBER}',
    'K',
    '1K10000001',
    '10K200000002',
    '9D2436',
    '1TE2436100001',
    '11K1',
    '4LMX',
    f'Q{CAPACITOR_LABEL_QUANTITY}',
    '11ZPICK',
    '12Z1000001',
    '13Z999999',
    '20Z' + '0' * 64,
)
CAPACITOR_SCAN = (
    '[)>' + barcode_payloads.RS + '06' + barcode_payloads.GS + barcode_payloads.GS.join(CAPACITOR_LABEL_FIELDS)
    + barcode_payloads.RS + barcode_payloads.EOT
)
GARBLED_SCAN = barcode_payloads.SITE_DIGIKEY_RNCP_180R_TRUNCATED_SHIFTED_TAIL
PART_NOT_IN_INVENTREE_SCAN = barcode_payloads.SITE_DIGIKEY_RMCF_33R0
PART_NOT_IN_INVENTREE_MANUFACTURER_NAME = 'Stackpole Electronics Inc'
PART_NOT_IN_INVENTREE_MANUFACTURER_PART_NUMBER = 'RMCF0805FT33R0'
OBSOLETE_CUT_TAPE_SCAN = barcode_payloads.OBSOLETE_CUT_TAPE_TPS72325DBVT
OBSOLETE_CUT_TAPE_MANUFACTURER_NAME = 'Texas Instruments'
OBSOLETE_CUT_TAPE_MANUFACTURER_PART_NUMBER = 'TPS72325DBVT'

LCSC_SCAN = barcode_payloads.SITE_LCSC
LCSC_MANUFACTURER_PART_NUMBER = '0402WGF0000TCE'
LCSC_MANUFACTURER_NAME = 'UNI-ROYAL'
LCSC_SCAN_WITH_ANOTHER_MPN = LCSC_SCAN.replace(f'pm:{LCSC_MANUFACTURER_PART_NUMBER}', 'pm:0402WGF1000TCE')
LCSC_SUPPLIER_NAME = 'LCSC'
LCSC_SUPPLIER_SETTING_KEY = 'LCSC_SUPPLIER_COMPANY'
RESISTOR_CATEGORY_NAME = 'Chip resistors'
RESISTOR_TEMPLATE_UNITS_BY_NAME = {'Resistance': 'ohm', 'Power': 'W'}
RESISTOR_CATEGORY_TEMPLATE_NAMES = ('Resistance', 'Power', 'Voltage Rating', 'Tolerance')
LCSC_PHOTO_HOST_ROUTE = '**://assets.lcsc.com/**'
MOUSER_PHOTO_HOST_ROUTE = '**://www.mouser.com/**'
MOUSER_SCAN = barcode_payloads.MOUSER_TCAN332DR
MOUSER_MANUFACTURER_PART_NUMBER = 'TCAN332DR'
MOUSER_SUPPLIER_NAME = 'Mouser'
MOUSER_SUPPLIER_SETTING_KEY = 'MOUSER_SUPPLIER_COMPANY'
MOUSER_KEY_SETTING_KEY = 'MOUSER_SEARCH_API_KEY'
MOUSER_CATEGORY_NAME = 'CAN transceivers'
TI_SCAN = barcode_payloads.TI_TL082IDR_BACKTICK_SEPARATED
TI_NO_DIGIKEY_MATCH_SCAN = barcode_payloads.TI_NO_DIGIKEY_MATCH
TI_MANUFACTURER_PART_NUMBER = 'TL082IDR'
TI_CUT_TAPE_DIGIKEY_PART_NUMBER = '296-00000-1-ND'
TI_CATEGORY_NAME = 'Operational amplifiers'
DIGIKEY_SUPPLIER_NAME = 'DigiKey'
DIGIKEY_SUPPLIER_SETTING_KEY = 'DIGIKEY_SUPPLIER_COMPANY'
TOP_CATEGORY_NAME = 'Capacitors'
CATEGORY_NAME = 'Ceramic'
LOCATION_NAME = 'Shelf A'
EXISTING_STOCK_DRAWER_NAME = 'Drawer 3'
RECEIVING_BENCH_NAME = 'Receiving bench'
WIKI_TEMPLATE_UNITS_BY_NAME = {
    'Capacitance': 'F',
    'Voltage Rating': 'V',
    'Tolerance': '',
    'Temp Coefficient': '',
    'Package': '',
    'Mounting': '',
    'ESR': 'ohm',
    'Operating Temperature': '',
}
CATEGORY_TEMPLATE_NAMES = ('Capacitance', 'Voltage Rating', 'ESR')
MLCC_CATEGORY_NAME = 'MLCC'
MLCC_CATEGORY_TEMPLATE_NAMES = (
    'Capacitance',
    'Tolerance',
    'Voltage Rating',
    'Temp Coefficient',
    'Package',
    'Mounting',
    'Operating Temperature',
)
MLCC_OPERATING_TEMPERATURE = '-55°C ~ 125°C'
DIGIKEY_PARAMETER_MAPPINGS_PICKED_ON_THE_CARD = {
    14: 'Voltage Rating',
    17: 'Temp Coefficient',
    16: 'Package',
    69: 'Mounting',
}
PART_CHECK_AGED_VALUES = {'Capacitance': '1500 pF', 'Tolerance': '±20%'}
PART_CHECK_MISSING_TEMPLATE_NAME = 'Voltage Rating'
DIGIKEY_PHOTO_HOST_ROUTE = '**://mm.digikey.com/**'
PARAMETERS_PATH = '/api/parameter/'
USER_SETTINGS_PATH = '/api/settings/user/'
DISPLAY_HISTORY_TAB_SETTING_KEY = 'DISPLAY_HISTORY_TAB'
PART_FILL_PANEL_KEY = 'bingoblin-part-fill'
PART_PAGE_MOUSER_SKU = '80-C0805C152K5RAC'
PART_PAGE_AGED_VALUES = {'Capacitance': '1500 pF', 'Tolerance': '±20%'}


@dataclasses.dataclass
class WikiCatalog:
    """The REST client and what the scenes arranged: the category, location and part parameter templates by name."""

    rest_api: object
    category: dict
    resistor_category: dict
    mlcc_category: dict
    location: dict
    templates_by_name: dict[str, dict]


class ScreenshotWriter:
    """Saves each screenshot as <output directory>/<name>.png, reduced to a 256-colour palette to keep files small."""

    def __init__(self, output_directory: Path):
        self.output_directory = output_directory
        self.output_directory.mkdir(parents=True, exist_ok=True)

    def save_image(self, image, name: str) -> Path:
        palette_image = image.convert('RGB').quantize(
            colors=PNG_PALETTE_COLOR_COUNT, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
        )
        path = self.output_directory / f'{name}.png'
        palette_image.save(path, format='PNG', optimize=True)
        return path

    def save(self, target, name: str) -> Path:
        """target is a Playwright page (its viewport) or locator (cropped to its own box)."""
        return self.save_image(Image.open(io.BytesIO(target.screenshot(animations='disabled'))), name)

    def save_top_of(self, container, last_included, name: str) -> Path:
        """The container from its top down to the bottom of last_included (inside it), plus a small margin, so the
        long identify details below a card's action panel are left out."""
        container.scroll_into_view_if_needed()
        whole = Image.open(io.BytesIO(container.screenshot(animations='disabled')))
        container_box = container.bounding_box()
        last_included_box = last_included.bounding_box()
        cropped_height = last_included_box['y'] + last_included_box['height'] - container_box['y'] + CROP_MARGIN_PIXELS
        cropped_height_in_image = round(min(cropped_height * DEVICE_SCALE_FACTOR, whole.height))
        return self.save_image(whole.crop((0, 0, whole.width, cropped_height_in_image)), name)


HIDE_INVENTREE_NOTICES_STYLE = (
    '.mantine-Notifications-root, [class*="Indicator-indicator"] { display: none !important; }'
)
HIDE_SUPERUSER_ALERT_SCRIPT = """
for (const title of document.querySelectorAll('[class*="Alert-title"]')) {
  if (title.textContent.includes('Superuser Mode')) title.closest('[class*="Alert-root"]').style.display = 'none';
}
"""


def tidy_inventree_page(page) -> None:
    """Hides InvenTree's toasts, the notification count and the superuser warning of the throwaway admin, and moves
    the pointer away so no hover state shows."""
    page.add_style_tag(content=HIDE_INVENTREE_NOTICES_STYLE)
    page.evaluate(HIDE_SUPERUSER_ALERT_SCRIPT)
    page.mouse.move(VIEWPORT['width'] - 5, VIEWPORT['height'] - 5)


def chip_photo_jpeg(body_colour: tuple[int, int, int]) -> bytes:
    """A plain drawing of an 0805 chip of body_colour, standing in for a supplier's product photo in the browser."""
    photo = Image.new('RGB', (300, 300), (255, 255, 255))
    drawing = ImageDraw.Draw(photo)
    drawing.rounded_rectangle((60, 105, 240, 195), radius=8, fill=body_colour)
    drawing.rounded_rectangle((52, 100, 100, 200), radius=6, fill=(200, 200, 205), outline=(150, 150, 158), width=2)
    drawing.rounded_rectangle((200, 100, 248, 200), radius=6, fill=(200, 200, 205), outline=(150, 150, 158), width=2)
    encoded = io.BytesIO()
    photo.save(encoded, format='JPEG', quality=90)
    return encoded.getvalue()


def soic_photo_jpeg() -> bytes:
    """A plain drawing of an SOIC-8, standing in for Mouser's product photo in the browser."""
    photo = Image.new('RGB', (300, 300), (255, 255, 255))
    drawing = ImageDraw.Draw(photo)
    for pin in range(4):
        left = 88 + pin * 34
        drawing.rectangle((left, 70, left + 16, 104), fill=(200, 200, 205), outline=(150, 150, 158))
        drawing.rectangle((left, 196, left + 16, 230), fill=(200, 200, 205), outline=(150, 150, 158))
    drawing.rounded_rectangle((70, 100, 230, 200), radius=6, fill=(32, 32, 36))
    drawing.ellipse((84, 176, 96, 188), fill=(70, 70, 76))
    encoded = io.BytesIO()
    photo.save(encoded, format='JPEG', quality=90)
    return encoded.getvalue()


def answer_supplier_photos_with_drawings(context) -> None:
    """DigiKey's photos are a chip capacitor, LCSC's a chip resistor, Mouser's an SOIC."""
    capacitor_photo = chip_photo_jpeg((196, 160, 112))
    resistor_photo = chip_photo_jpeg((40, 40, 44))
    soic_photo = soic_photo_jpeg()
    context.route(
        MOUSER_PHOTO_HOST_ROUTE, lambda route: route.fulfill(status=200, body=soic_photo, content_type='image/jpeg')
    )
    context.route(
        DIGIKEY_PHOTO_HOST_ROUTE, lambda route: route.fulfill(status=200, body=capacitor_photo, content_type='image/jpeg')
    )
    context.route(
        LCSC_PHOTO_HOST_ROUTE, lambda route: route.fulfill(status=200, body=resistor_photo, content_type='image/jpeg')
    )


def delete_everything_the_scenes_may_have_written(rest_api) -> None:
    for manufacturer_part_number in (
        CAPACITOR_MANUFACTURER_PART_NUMBER,
        PART_NOT_IN_INVENTREE_MANUFACTURER_PART_NUMBER,
        LCSC_MANUFACTURER_PART_NUMBER,
        OBSOLETE_CUT_TAPE_MANUFACTURER_PART_NUMBER,
        MLCC_MANUFACTURER_PART_NUMBER,
        MOUSER_MANUFACTURER_PART_NUMBER,
        TI_MANUFACTURER_PART_NUMBER,
    ):
        rest_api.delete_parts_with_manufacturer_part_number(manufacturer_part_number)
    rest_api.delete_companies_named(
        CAPACITOR_MANUFACTURER_NAME,
        PART_NOT_IN_INVENTREE_MANUFACTURER_NAME,
        DIGIKEY_SUPPLIER_NAME,
        LCSC_MANUFACTURER_NAME,
        LCSC_SUPPLIER_NAME,
        OBSOLETE_CUT_TAPE_MANUFACTURER_NAME,
        MLCC_MANUFACTURER_NAME,
        MOUSER_SUPPLIER_NAME,
    )
    rest_api.delete_part_categories_named(
        TOP_CATEGORY_NAME, CATEGORY_NAME, MLCC_CATEGORY_NAME, RESISTOR_CATEGORY_NAME, MOUSER_CATEGORY_NAME, TI_CATEGORY_NAME
    )
    rest_api.delete_stock_locations_named(LOCATION_NAME, EXISTING_STOCK_DRAWER_NAME, RECEIVING_BENCH_NAME)
    rest_api.set_plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY, '')
    rest_api.set_plugin_setting(LCSC_SUPPLIER_SETTING_KEY, '')
    rest_api.set_plugin_setting(MOUSER_SUPPLIER_SETTING_KEY, '')
    rest_api.set_plugin_setting(MOUSER_KEY_SETTING_KEY, '')
    rest_api.forget_every_remembered_category_choice()
    rest_api.forget_every_remembered_manufacturer_choice()
    rest_api.delete_parameter_templates_named(*WIKI_TEMPLATE_UNITS_BY_NAME, *RESISTOR_TEMPLATE_UNITS_BY_NAME)
    rest_api.forget_every_remembered_parameter_mapping()


@pytest.fixture
def screenshot_writer() -> ScreenshotWriter:
    output_directory = os.environ.get(OUTPUT_DIRECTORY_ENVIRONMENT_VARIABLE)
    if not output_directory:
        pytest.skip(f'wiki screenshots are taken only when {OUTPUT_DIRECTORY_ENVIRONMENT_VARIABLE} is set')
    return ScreenshotWriter(Path(output_directory).resolve())


@pytest.fixture
def wiki_catalog(screenshot_writer, inventree_test_data, fake_digikey_credentials) -> WikiCatalog:
    """A DigiKey supplier, the capacitor's and the resistor's manufacturers, Capacitors / Ceramic with Capacitance,
    Voltage Rating and an ESR that a ceramic capacitor has no value for attached, the location Shelf A, and the part
    parameter templates of the wiki's starter set for capacitors; for the LCSC bag, Chip resistors with Resistance,
    Power, Voltage Rating and Tolerance attached, and no LCSC supplier (the receive creates it); for the LCSC MLCC bag,
    Capacitors / MLCC with seven templates and its manufacturer Samsung Electro-Mechanics."""
    rest_api = inventree_test_data
    delete_everything_the_scenes_may_have_written(rest_api)
    digikey_supplier = rest_api.create(
        '/api/company/',
        {'name': DIGIKEY_SUPPLIER_NAME, 'is_manufacturer': False, 'is_supplier': True, 'description': 'Distributor'},
    )
    rest_api.set_plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY, str(digikey_supplier['pk']))
    rest_api.create_company(CAPACITOR_MANUFACTURER_NAME)
    rest_api.create_company(PART_NOT_IN_INVENTREE_MANUFACTURER_NAME)
    rest_api.create_company(OBSOLETE_CUT_TAPE_MANUFACTURER_NAME)
    rest_api.create_company(MLCC_MANUFACTURER_NAME)
    top_category = rest_api.create('/api/part/category/', {'name': TOP_CATEGORY_NAME, 'description': 'Capacitors'})
    category = rest_api.create(
        '/api/part/category/', {'name': CATEGORY_NAME, 'description': 'MLCC', 'parent': top_category['pk']}
    )
    templates_by_name = {
        name: rest_api.create_part_parameter_template(name, units=units) for name, units in WIKI_TEMPLATE_UNITS_BY_NAME.items()
    }
    for template_name in CATEGORY_TEMPLATE_NAMES:
        rest_api.create(
            '/api/part/category/parameters/',
            {'category': category['pk'], 'template': templates_by_name[template_name]['pk'], 'default_value': ''},
        )
    mlcc_category = rest_api.create(
        '/api/part/category/', {'name': MLCC_CATEGORY_NAME, 'description': 'MLCC from LCSC', 'parent': top_category['pk']}
    )
    for template_name in MLCC_CATEGORY_TEMPLATE_NAMES:
        rest_api.create(
            '/api/part/category/parameters/',
            {'category': mlcc_category['pk'], 'template': templates_by_name[template_name]['pk'], 'default_value': ''},
        )
    templates_by_name |= {
        name: rest_api.create_part_parameter_template(name, units=units)
        for name, units in RESISTOR_TEMPLATE_UNITS_BY_NAME.items()
    }
    resistor_category = rest_api.create(
        '/api/part/category/', {'name': RESISTOR_CATEGORY_NAME, 'description': 'Thick film chip resistors'}
    )
    for template_name in RESISTOR_CATEGORY_TEMPLATE_NAMES:
        rest_api.create(
            '/api/part/category/parameters/',
            {'category': resistor_category['pk'], 'template': templates_by_name[template_name]['pk'], 'default_value': ''},
        )
    catalog = WikiCatalog(
        rest_api=rest_api,
        category=category,
        resistor_category=resistor_category,
        mlcc_category=mlcc_category,
        location=rest_api.create('/api/stock/location/', {'name': LOCATION_NAME, 'description': 'Small parts drawers'}),
        templates_by_name=templates_by_name,
    )
    yield catalog
    delete_everything_the_scenes_may_have_written(rest_api)


@pytest.fixture
def wiki_page(wiki_catalog, browser, inventree_server_url, logged_in_storage_state) -> ReceivePageDriver:
    context = browser.new_context(
        storage_state=logged_in_storage_state, viewport=VIEWPORT, device_scale_factor=DEVICE_SCALE_FACTOR
    )
    answer_supplier_photos_with_drawings(context)
    driver = ReceivePageDriver.open(context.new_page(), inventree_server_url)
    yield driver
    context.close()


@pytest.fixture
def stock_history_tab_shown(inventree_rest_api) -> None:
    """InvenTree 1.7 shows a stock item's tracking entries on its History tab only while the user setting
    DISPLAY_HISTORY_TAB is on; it is turned on for the screenshot and put back afterwards."""
    setting_path = f'{USER_SETTINGS_PATH}{DISPLAY_HISTORY_TAB_SETTING_KEY}/'
    value_before = inventree_rest_api.request('GET', setting_path)['value']
    inventree_rest_api.request('PATCH', setting_path, json={'value': True})
    yield
    inventree_rest_api.request('PATCH', setting_path, json={'value': value_before})


def save_card_down_to(receive_page, screenshot_writer, attempt_number: int, last_included_selector: str, name: str) -> None:
    tidy_inventree_page(receive_page.page)
    card = receive_page.scan_card(attempt_number)
    screenshot_writer.save_top_of(card, card.locator(last_included_selector).first, name)


def save_whole_card(receive_page, screenshot_writer, attempt_number: int, name: str) -> None:
    tidy_inventree_page(receive_page.page)
    card = receive_page.scan_card(attempt_number)
    card.scroll_into_view_if_needed()
    screenshot_writer.save(card, name)


def save_viewport_from_the_top(page, screenshot_writer, name: str) -> None:
    page.evaluate('window.scrollTo(0, 0)')
    tidy_inventree_page(page)
    screenshot_writer.save(page, name)


def save_viewport_down_to(page, last_included, screenshot_writer, name: str) -> None:
    """The viewport from the top of the page down to the bottom of last_included, so a short tab has no blank tail."""
    page.evaluate('window.scrollTo(0, 0)')
    tidy_inventree_page(page)
    last_included_box = last_included.bounding_box()
    clipped_height = min(last_included_box['y'] + last_included_box['height'] + CROP_MARGIN_PIXELS * 2, VIEWPORT['height'])
    clip = {'x': 0, 'y': 0, 'width': VIEWPORT['width'], 'height': clipped_height}
    screenshot_writer.save_image(Image.open(io.BytesIO(page.screenshot(clip=clip, animations='disabled'))), name)


def visible_tab_panel(page):
    return page.get_by_role('tabpanel').filter(visible=True).last


def map_digikey_parameters_on_the_card(receive_page, attempt_number: int) -> None:
    panel = receive_panel(receive_page, attempt_number)
    panel.locator('button[data-plan-parameters-not-filled-toggle]').click()
    for digikey_parameter_id, template_name in DIGIKEY_PARAMETER_MAPPINGS_PICKED_ON_THE_CARD.items():
        template_units = WIKI_TEMPLATE_UNITS_BY_NAME[template_name]
        pick_from_select(
            receive_page.page,
            panel.locator(f'input[data-plan-parameter-picker="{digikey_parameter_id}"]'),
            f'Map to {template_name} ({template_units})' if template_units else f'Map to {template_name}',
        )
        panel.locator(f'[data-plan-parameter="{template_name}"][data-plan-parameter-resolution="chosen"]').wait_for(
            state='visible', timeout=20_000
        )
    toggle = panel.locator('button[data-plan-parameters-not-filled-toggle]')
    if toggle.count():
        toggle.click()


def leave_the_rest_of_the_category_parameters_empty(card_or_panel) -> None:
    """Ticks "Leave the rest empty" under the category parameters, when the card asks about any."""
    leave_empty = card_or_panel.locator('input[data-category-parameters-leave-empty]')
    if leave_empty.count():
        leave_empty.check()


def receive_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> int:
    """The scan page, the capacitor's receive plan and its received card; the received stock item's id."""
    choose_page_location(receive_page, catalog.location)
    look_up_button = receive_page.page.get_by_role('button', name='Look up')
    save_viewport_down_to(receive_page.page, look_up_button, screenshot_writer, 'scan-page-receive-mode')
    scan(receive_page, CAPACITOR_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    map_digikey_parameters_on_the_card(receive_page, 1)
    pick_category(receive_page, 1, catalog.category)
    card = receive_page.wait_for_outcome(1, 'new_part')
    card.locator(f'[data-category-parameters="{catalog.category["pk"]}"]').wait_for(state='visible', timeout=20_000)
    leave_the_rest_of_the_category_parameters_empty(card)
    receive_page.scan_input.click()
    save_viewport_from_the_top(receive_page.page, screenshot_writer, 'hero-scan-page-with-receive-plan')
    save_card_down_to(receive_page, screenshot_writer, 1, 'button[data-receive-submit]', 'receive-plan-new-part')
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    save_card_down_to(receive_page, screenshot_writer, 1, '[data-received-details]', 'receive-received-card')
    return received_stock_item_id(receive_page, 1)


def garbled_scan_scene(receive_page, screenshot_writer) -> None:
    receive_page.scan_input.click()
    scan(receive_page, GARBLED_SCAN)
    receive_page.page.get_by_text('Garbled scan — rescan this label').wait_for(timeout=10_000)
    save_whole_card(receive_page, screenshot_writer, 2, 'garbled-scan-card')


def stock_check_scenes(receive_page, screenshot_writer, stock_item_id: int) -> None:
    choose_scan_mode(receive_page, 'Stock check', 'stock_check')
    scan(receive_page, CAPACITOR_SCAN)
    receive_page.wait_for_outcome(3, 'add_stock_to_existing_part')
    panel = check_panel(receive_page, 3, 'stock_check')
    panel.locator(f'input[data-stock-check-candidate="{stock_item_id}"]').wait_for()
    panel.locator('input[data-stock-check-count-input]').fill(str(CAPACITOR_COUNTED_QUANTITY))
    save_card_down_to(receive_page, screenshot_writer, 3, 'button[data-check-apply="stock_check"]', 'stock-check-count')
    press_check_apply(receive_page, 3, 'stock_check')
    wait_for_check_answer(receive_page, 3, 'counted')
    save_card_down_to(receive_page, screenshot_writer, 3, '[data-check-result="counted"]', 'stock-check-counted')


def stock_history_scene(receive_page, screenshot_writer, stock_item_id: int) -> None:
    page = receive_page.page.context.new_page()
    page.goto(f'{receive_page.server_url}/web/stock/item/{stock_item_id}/history')
    page.get_by_text('Counted by the BinGoblin plugin').first.wait_for(timeout=30_000)
    save_viewport_from_the_top(page, screenshot_writer, 'stock-check-inventree-history')
    page.close()


def age_the_received_part_for_a_part_check(catalog: WikiCatalog) -> None:
    """Capacitance written the old way, another Tolerance, no Voltage Rating and no image, as on a part received
    before 0.4.1."""
    rest_api = catalog.rest_api
    part = rest_api.parts_with_manufacturer_part_number(CAPACITOR_MANUFACTURER_PART_NUMBER)[0]
    parameters = rest_api.request(
        'GET', PARAMETERS_PATH, params={'model_type': 'part.part', 'model_id': part['pk'], 'template_detail': True}
    )
    for parameter in parameters:
        template_name = parameter['template_detail']['name']
        if template_name in PART_CHECK_AGED_VALUES:
            rest_api.request('PATCH', f'{PARAMETERS_PATH}{parameter["pk"]}/', json={'data': PART_CHECK_AGED_VALUES[template_name]})
        elif template_name == PART_CHECK_MISSING_TEMPLATE_NAME:
            rest_api.request('DELETE', f'{PARAMETERS_PATH}{parameter["pk"]}/')
    rest_api.request('PATCH', f'/api/part/{part["pk"]}/', json={'image': None})


def part_check_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    age_the_received_part_for_a_part_check(catalog)
    choose_scan_mode(receive_page, 'Part check', 'part_check')
    scan(receive_page, CAPACITOR_SCAN)
    receive_page.wait_for_outcome(4, 'add_stock_to_existing_part')
    panel = check_panel(receive_page, 4, 'part_check')
    panel.locator('[data-check-parameter="Capacitance"]').wait_for()
    for folded_group_toggle in panel.locator('button[data-check-parameters-toggle]').all():
        folded_group_toggle.click()
    leave_the_rest_of_the_category_parameters_empty(panel)
    save_card_down_to(receive_page, screenshot_writer, 4, 'button[data-check-apply="part_check"]', 'part-check-preview')
    press_check_apply(receive_page, 4, 'part_check')
    wait_for_check_answer(receive_page, 4, 'checked')
    save_card_down_to(receive_page, screenshot_writer, 4, '[data-check-result="checked"]', 'part-check-applied')


def part_not_found_scene(receive_page, screenshot_writer) -> None:
    scan(receive_page, PART_NOT_IN_INVENTREE_SCAN)
    receive_page.scan_card(5).locator('[data-check-switch-to-receive]').wait_for(state='visible', timeout=20_000)
    save_card_down_to(receive_page, screenshot_writer, 5, '[data-check-blocked-reason]', 'part-check-part-not-found')


def lcsc_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    """The LCSC bag verified by LCSC, its receive plan and received card, then a label whose MPN LCSC contradicts."""
    choose_scan_mode(receive_page, 'Receive', 'receive')
    scan(receive_page, LCSC_SCAN)
    card = receive_page.wait_for_outcome(6, 'choose_manufacturer')
    save_card_down_to(receive_page, screenshot_writer, 6, 'button[data-new-manufacturer]', 'lcsc-verified-choose-manufacturer')
    card.locator('button[data-new-manufacturer]').click()
    receive_page.wait_for_outcome(6, 'new_part')
    pick_category(receive_page, 6, catalog.resistor_category)
    card = receive_page.wait_for_outcome(6, 'new_part')
    card.locator(f'[data-category-parameters="{catalog.resistor_category["pk"]}"]').wait_for(state='visible', timeout=20_000)
    leave_the_rest_of_the_category_parameters_empty(card)
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 6, 'button[data-receive-submit]', 'lcsc-receive-plan')
    press_receive(receive_page, 6)
    wait_for_receive_answer(receive_page, 6, 'received')
    save_card_down_to(receive_page, screenshot_writer, 6, '[data-received-details]', 'lcsc-received-card')
    receive_page.scan_input.click()
    scan(receive_page, LCSC_SCAN_WITH_ANOTHER_MPN)
    receive_page.wait_for_outcome(7, 'identity_conflict')
    save_whole_card(receive_page, screenshot_writer, 7, 'lcsc-identity-conflict')


def category_parameters_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    """The LCSC MLCC bag in Capacitors / MLCC, the category starter categories suggest for it: LCSC fills five of its seven templates, DigiKey fills Mounting as a
    fallback (through the mapping picked on the capacitor's card), and Receive waits for Operating Temperature; once it
    is typed in, the received card says where each value came from."""
    scan(receive_page, MLCC_SCAN)
    card = receive_page.wait_for_outcome(8, 'new_part')
    card.locator('button[data-category-confirm-suggestion]').click()
    expect(receive_page.scan_card(8)).to_have_attribute('data-lookup-busy', 'false', timeout=20_000)
    section = card.locator(f'[data-category-parameters="{catalog.mlcc_category["pk"]}"]')
    section.wait_for(state='visible', timeout=20_000)
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 8, 'button[data-receive-submit]', 'category-parameters-asked')
    section.locator('input[data-category-parameter-input="Operating Temperature"]').fill(MLCC_OPERATING_TEMPERATURE)
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 8, 'button[data-receive-submit]', 'category-parameters-typed')
    press_receive(receive_page, 8)
    wait_for_receive_answer(receive_page, 8, 'received')
    save_card_down_to(receive_page, screenshot_writer, 8, '[data-received-details]', 'category-parameters-received')


def tab_scenes(receive_page, screenshot_writer) -> None:
    page = receive_page.page
    receive_page.open_tab('Parameter mapping', tab_focuses_an_input=False)
    page.locator('[data-remembered-parameter-mapping]').first.wait_for(state='visible')
    save_viewport_down_to(page, visible_tab_panel(page), screenshot_writer, 'tab-parameter-mapping')
    receive_page.open_tab('Remembered categories', tab_focuses_an_input=False)
    page.get_by_text(CATEGORY_NAME).filter(visible=True).first.wait_for(state='visible')
    save_viewport_down_to(page, visible_tab_panel(page), screenshot_writer, 'tab-remembered-categories')
    receive_page.open_scanner_setup_tab()
    save_viewport_down_to(page, visible_tab_panel(page), screenshot_writer, 'tab-scanner-setup')
    page.get_by_role('button', name='Configure step by step').click()
    page.locator('[data-wizard-phase="set"]').wait_for(timeout=10_000)
    page.locator('svg[data-code128-content]:visible').first.wait_for()
    save_viewport_down_to(page, visible_tab_panel(page), screenshot_writer, 'tab-scanner-setup-step')


def plugin_settings_scene(receive_page, screenshot_writer) -> None:
    """Only the Plugin Settings section of the plugin's drawer in InvenTree's admin center, in a viewport tall enough
    for the whole section to show inside the drawer."""
    page = receive_page.page
    page.set_viewport_size({'width': VIEWPORT['width'], 'height': SETTINGS_SCENE_VIEWPORT_HEIGHT})
    page.goto(f'{receive_page.server_url}/web/settings/admin/plugin/bingoblin/')
    drawer = page.get_by_role('dialog')
    drawer.get_by_text('Keep empty category parameters').wait_for(timeout=30_000)
    drawer.get_by_text('Plugin Information').click()
    drawer.get_by_text('Package Name:').wait_for(state='hidden')
    tidy_inventree_page(page)
    settings_section = drawer.locator('[class*="Accordion-item"]').filter(has_text='Keep empty category parameters')
    screenshot_writer.save(settings_section, 'plugin-settings')
    page.set_viewport_size(VIEWPORT)


STARTER_EXISTING_FAMILY_NAME = 'Capacitors'
STARTER_CONFLICTING_TEMPLATE = ('Resistance', 'kohm')
STARTER_CREATE_TIMEOUT_MS = 60_000
STARTER_UPDATED_LEAF_PATH = 'Resistors/Thermistors'
STARTER_COMMON_TEMPLATE_NAMES = ('Package / Case', 'Mounting Type', 'Operating Temperature')


@pytest.fixture
def starter_categories_page(screenshot_writer, inventree_test_data, browser, inventree_server_url, logged_in_storage_state):
    """A hand-made top-level Capacitors that is not structural and a Resistance template in kohm; afterwards every
    template and top-level category that was not there before is deleted, categories with their children."""
    rest_api = inventree_test_data
    delete_everything_the_scenes_may_have_written(rest_api)
    template_ids_before = {each['pk'] for each in rest_api.request('GET', '/api/parameter/template/')}
    top_level_category_ids_before = {
        each['pk'] for each in rest_api.request('GET', '/api/part/category/', params={'top_level': True})
    }
    rest_api.create('/api/part/category/', {'name': STARTER_EXISTING_FAMILY_NAME, 'description': 'Capacitors'})
    rest_api.create_part_parameter_template(*STARTER_CONFLICTING_TEMPLATE)
    context = browser.new_context(
        storage_state=logged_in_storage_state, viewport=VIEWPORT, device_scale_factor=DEVICE_SCALE_FACTOR
    )
    driver = ReceivePageDriver.open(context.new_page(), inventree_server_url)
    yield driver
    context.close()
    for category in rest_api.request('GET', '/api/part/category/', params={'top_level': True}):
        if category['pk'] not in top_level_category_ids_before:
            rest_api.delete_object(f'/api/part/category/{category["pk"]}/')
    for template in rest_api.request('GET', '/api/parameter/template/'):
        if template['pk'] not in template_ids_before:
            rest_api.delete_object(f'/api/parameter/template/{template["pk"]}/')


def starter_categories_scenes(receive_page, screenshot_writer) -> None:
    page = receive_page.page
    receive_page.open_tab('Starter categories', tab_focuses_an_input=False)
    page.locator('[data-starter-family="Resistors"]').wait_for()
    page.locator('[data-starter-leaf-expand="Resistors/SMD"]').click()
    page.locator('[data-starter-leaf-templates="Resistors/SMD"]').wait_for()
    save_viewport_from_the_top(page, screenshot_writer, 'starter-categories-tab')

    page.locator('[data-starter-make-structural]').first.check()
    page.locator('[data-starter-create]').click()
    confirm = page.locator('[data-starter-confirm]')
    confirm.wait_for()
    tidy_inventree_page(page)
    screenshot_writer.save(confirm, 'starter-categories-confirm')

    confirm.locator('[data-starter-confirm-create]').click()
    result = page.locator('[data-starter-result="applied"]')
    result.wait_for(timeout=STARTER_CREATE_TIMEOUT_MS)
    page.wait_for_function(
        '() => document.querySelector(\'[data-starter-leaf="Resistors/Through-Hole"] [data-starter-status]\')'
        '.dataset.starterStatus === "conflict"'
    )
    save_viewport_down_to(page, page.locator('[data-starter-family]').nth(1), screenshot_writer, 'starter-categories-result')


def create_starter_leaf(page, leaf_path: str) -> None:
    page.locator(f'[data-starter-leaf-checkbox="{leaf_path}"]').check()
    page.locator('[data-starter-create]').click()
    confirm = page.locator('[data-starter-confirm]')
    confirm.wait_for()
    confirm.locator('[data-starter-confirm-create]').click()
    page.locator('[data-starter-result="applied"]').wait_for(timeout=STARTER_CREATE_TIMEOUT_MS)


def starter_update_scenes(receive_page, rest_api, screenshot_writer) -> None:
    """A newer tree meeting Resistors / Thermistors made by an older one: the leaf, created with only the common three
    linked, as 0.11.0 shipped it, shows the templates a Create would add, and the confirm step names them. The kohm
    Resistance of the first scenes is put back to ohm first, so the new links are plain additions, not conflicts."""
    page = receive_page.page
    resistance = next(
        each for each in rest_api.request('GET', '/api/parameter/template/') if each['name'] == STARTER_CONFLICTING_TEMPLATE[0]
    )
    rest_api.request('PATCH', f'/api/parameter/template/{resistance["pk"]}/', json={'units': 'ohm'})
    page.reload()
    receive_page.open_tab('Starter categories', tab_focuses_an_input=False)
    page.locator('[data-starter-family="Resistors"]').wait_for()
    create_starter_leaf(page, STARTER_UPDATED_LEAF_PATH)
    thermistors = next(
        each
        for each in rest_api.request('GET', '/api/part/category/', params={'name': STARTER_UPDATED_LEAF_PATH.split('/')[1]})
        if each['pathstring'].endswith(STARTER_UPDATED_LEAF_PATH)
    )
    templates_by_id = {each['pk']: each['name'] for each in rest_api.request('GET', '/api/parameter/template/')}
    for link in rest_api.request('GET', '/api/part/category/parameters/', params={'category': thermistors['pk']}):
        if templates_by_id[link['template']] not in STARTER_COMMON_TEMPLATE_NAMES:
            rest_api.delete_object(f'/api/part/category/parameters/{link["pk"]}/')

    page.reload()
    receive_page.open_tab('Starter categories', tab_focuses_an_input=False)
    page.locator(f'[data-starter-leaf-additions="{STARTER_UPDATED_LEAF_PATH}"]').wait_for()
    page.locator(f'[data-starter-leaf-checkbox="{STARTER_UPDATED_LEAF_PATH}"]').check()
    page.locator(f'[data-starter-leaf-expand="{STARTER_UPDATED_LEAF_PATH}"]').click()
    page.locator(f'[data-starter-leaf-templates="{STARTER_UPDATED_LEAF_PATH}"]').wait_for()
    tidy_inventree_page(page)
    screenshot_writer.save(page.locator('[data-starter-family="Resistors"]'), 'starter-categories-update')

    page.locator('[data-starter-create]').click()
    confirm = page.locator('[data-starter-confirm]')
    confirm.locator('[data-starter-existing-additions]').wait_for()
    tidy_inventree_page(page)
    screenshot_writer.save(confirm, 'starter-categories-update-confirm')


def test_take_starter_categories_screenshots(starter_categories_page, inventree_test_data, screenshot_writer):
    starter_categories_scenes(starter_categories_page, screenshot_writer)
    starter_update_scenes(starter_categories_page, inventree_test_data, screenshot_writer)


def label_digikey_conflict_scenes(receive_page, screenshot_writer) -> None:
    """The obsolete cut-tape bag: the blocked card with nothing chosen, then the plan once the label's number is
    chosen. Nothing is received."""
    choose_scan_mode(receive_page, 'Receive', 'receive')
    scan(receive_page, OBSOLETE_CUT_TAPE_SCAN)
    card = receive_page.wait_for_outcome(1, 'identity_conflict')
    save_card_down_to(
        receive_page, screenshot_writer, 1, 'button[data-conflict-resolution-submit]', 'label-digikey-conflict-blocked'
    )
    card.locator('input[data-conflict-choice="label"]').check()
    card.locator('button[data-conflict-resolution-submit]').click()
    receive_page.wait_for_outcome(1, 'new_part')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 1, 'button[data-receive-submit]', 'label-digikey-conflict-resolved')


def existing_stock_hint_scene(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    """The capacitor already in stock on Shelf A and in Drawer 3, scanned again while the page's location is the
    receiving bench: the card's "Already in stock" box with its notice and Receive into buttons. Nothing is received."""
    rest_api = catalog.rest_api
    manufacturer = rest_api.companies_named(CAPACITOR_MANUFACTURER_NAME)[0]
    supplier = rest_api.companies_named(DIGIKEY_SUPPLIER_NAME)[0]
    part = rest_api.create_part('KEMET 1.5nF 0805 capacitor', ipn='CAP-1N5-0805')
    manufacturer_part = rest_api.create_manufacturer_part(part['pk'], manufacturer['pk'], CAPACITOR_MANUFACTURER_PART_NUMBER)
    rest_api.create_supplier_part(part['pk'], supplier['pk'], CAPACITOR_DIGIKEY_PART_NUMBER, manufacturer_part['pk'])
    drawer = rest_api.create_stock_location(EXISTING_STOCK_DRAWER_NAME)
    bench = rest_api.create_stock_location(RECEIVING_BENCH_NAME)
    rest_api.request('POST', '/api/stock/', json={'part': part['pk'], 'quantity': 3650, 'location': catalog.location['pk']})
    rest_api.request('POST', '/api/stock/', json={'part': part['pk'], 'quantity': 400, 'location': drawer['pk']})
    receive_page.page.reload()
    choose_page_location(receive_page, bench)
    scan(receive_page, CAPACITOR_SCAN)
    receive_page.wait_for_outcome(1, 'add_stock_to_existing_part')
    receive_page.scan_card(1).locator('[data-existing-stock]').wait_for(state='visible')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 1, '[data-existing-stock]', 'receive-existing-stock-hint')


def part_page_fill_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    """The capacitor as a part made by hand in InvenTree, with a DigiKey and a Mouser supplier part, its Capacitance
    written the old way, another Tolerance and no photo: the panel on its part page with the source picker open, the
    preview, and the part after Apply."""
    rest_api = catalog.rest_api
    manufacturer = rest_api.companies_named(CAPACITOR_MANUFACTURER_NAME)[0]
    digikey_supplier = rest_api.companies_named(DIGIKEY_SUPPLIER_NAME)[0]
    mouser_supplier = rest_api.create_company(MOUSER_SUPPLIER_NAME, is_manufacturer=False, is_supplier=True)
    part = rest_api.create(
        '/api/part/',
        {
            'name': 'KEMET 1.5nF 0805 capacitor',
            'IPN': 'CAP-1N5-0805',
            'description': 'Ceramic capacitor',
            'category': catalog.category['pk'],
            'component': True,
            'purchaseable': True,
        },
    )
    manufacturer_part = rest_api.create_manufacturer_part(part['pk'], manufacturer['pk'], CAPACITOR_MANUFACTURER_PART_NUMBER)
    rest_api.create_supplier_part(part['pk'], digikey_supplier['pk'], CAPACITOR_DIGIKEY_PART_NUMBER, manufacturer_part['pk'])
    rest_api.create_supplier_part(part['pk'], mouser_supplier['pk'], PART_PAGE_MOUSER_SKU, manufacturer_part['pk'])
    existing_parameters = rest_api.request(
        'GET', PARAMETERS_PATH, params={'model_type': 'part.part', 'model_id': part['pk'], 'template_detail': True}
    )
    existing_by_name = {each['template_detail']['name']: each for each in existing_parameters}
    for template_name, value in PART_PAGE_AGED_VALUES.items():
        if template_name in existing_by_name:
            rest_api.request('PATCH', f'{PARAMETERS_PATH}{existing_by_name[template_name]["pk"]}/', json={'data': value})
        else:
            rest_api.create_part_parameter(part['pk'], catalog.templates_by_name[template_name]['pk'], value)

    page = receive_page.page.context.new_page()
    page.goto(f'{receive_page.page.url.split("/web/")[0]}/web/part/{part["pk"]}/{PART_FILL_PANEL_KEY}')
    panel = page.locator(f'[data-part-fill-panel="{part["pk"]}"]')
    panel.wait_for(state='visible', timeout=30_000)
    page.locator('[data-part-fill-source-picker]').click()
    page.get_by_role('option').first.wait_for()
    tidy_inventree_page(page)
    screenshot_writer.save(page, 'part-page-fill-sources')
    page.keyboard.press('Escape')

    panel.locator('button[data-part-fill-preview]').click()
    check = panel.locator('[data-check-panel="part_check"]')
    check.wait_for(state='visible', timeout=30_000)
    check.locator('[data-check-parameter="Capacitance"]').wait_for()
    for folded_group_toggle in check.locator('button[data-check-parameters-toggle]').all():
        folded_group_toggle.click()
    leave_the_rest_of_the_category_parameters_empty(check)
    tidy_inventree_page(page)
    screenshot_writer.save_top_of(panel, panel.locator('button[data-check-apply="part_check"]'), 'part-page-fill-preview')

    check.locator('button[data-check-apply="part_check"]').click()
    panel.locator('[data-check-result="checked"]').wait_for(state='visible', timeout=30_000)
    tidy_inventree_page(page)
    page.evaluate('window.scrollTo(0, 0)')
    screenshot_writer.save(page, 'part-page-fill-applied')
    page.close()


def test_take_part_page_screenshots(wiki_catalog, wiki_page, screenshot_writer):
    part_page_fill_scenes(wiki_page, wiki_catalog, screenshot_writer)


def test_take_existing_stock_hint_screenshot(wiki_catalog, wiki_page, screenshot_writer):
    existing_stock_hint_scene(wiki_page, wiki_catalog, screenshot_writer)


def test_take_label_digikey_conflict_screenshots(wiki_catalog, wiki_page, screenshot_writer):
    label_digikey_conflict_scenes(wiki_page, screenshot_writer)


def test_take_wiki_screenshots(wiki_catalog, wiki_page, screenshot_writer, stock_history_tab_shown):
    stock_item_id = receive_scenes(wiki_page, wiki_catalog, screenshot_writer)
    garbled_scan_scene(wiki_page, screenshot_writer)
    stock_check_scenes(wiki_page, screenshot_writer, stock_item_id)
    stock_history_scene(wiki_page, screenshot_writer, stock_item_id)
    part_check_scenes(wiki_page, wiki_catalog, screenshot_writer)
    part_not_found_scene(wiki_page, screenshot_writer)
    lcsc_scenes(wiki_page, wiki_catalog, screenshot_writer)
    category_parameters_scenes(wiki_page, wiki_catalog, screenshot_writer)
    tab_scenes(wiki_page, screenshot_writer)
    plugin_settings_scene(wiki_page, screenshot_writer)


@pytest.fixture
def mouser_can_category(wiki_catalog) -> dict:
    """The fake Mouser key set and CAN transceivers created before the page opens, which lists categories on load; an
    LCSC supplier set as the LCSC supplier company, so plugin-settings shows every supplier's company filled in."""
    wiki_catalog.rest_api.set_plugin_setting(MOUSER_KEY_SETTING_KEY, FAKE_MOUSER_SEARCH_API_KEY)
    lcsc_supplier = wiki_catalog.rest_api.create(
        '/api/company/', {'name': LCSC_SUPPLIER_NAME, 'is_manufacturer': False, 'is_supplier': True}
    )
    wiki_catalog.rest_api.set_plugin_setting(LCSC_SUPPLIER_SETTING_KEY, str(lcsc_supplier['pk']))
    return wiki_catalog.rest_api.create(
        '/api/part/category/', {'name': MOUSER_CATEGORY_NAME, 'description': 'Interface ICs'}
    )


def mouser_scenes(receive_page, catalog: WikiCatalog, can_category: dict, screenshot_writer) -> None:
    """The TCAN332DR bag: the label's "TI" confirmed as Mouser's "Texas Instruments", the plan, the received card, the
    same bag scanned again, then the plugin's settings (plugin-settings, now with the Mouser rows)."""
    choose_page_location(receive_page, catalog.location)
    choose_scan_mode(receive_page, 'Receive', 'receive')
    scan(receive_page, MOUSER_SCAN)
    card = receive_page.wait_for_outcome(1, 'choose_manufacturer')
    receive_page.scan_input.click()
    save_whole_card(receive_page, screenshot_writer, 1, 'mouser-confirm-manufacturer')
    card.locator(f'[data-manufacturer-option="{OBSOLETE_CUT_TAPE_MANUFACTURER_NAME}"]').get_by_role(
        'button', name=OBSOLETE_CUT_TAPE_MANUFACTURER_NAME
    ).click()
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, can_category)
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 1, 'button[data-receive-submit]', 'mouser-receive-plan')
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    save_card_down_to(receive_page, screenshot_writer, 1, '[data-received-details]', 'mouser-received-card')
    receive_page.scan_input.click()
    scan(receive_page, MOUSER_SCAN)
    receive_page.wait_for_outcome(2, 'add_stock_to_existing_part')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 2, '[data-previous-receipts]', 'mouser-already-received')
    plugin_settings_scene(receive_page, screenshot_writer)


def test_take_mouser_screenshots(wiki_catalog, mouser_can_category, wiki_page, screenshot_writer):
    mouser_scenes(wiki_page, wiki_catalog, mouser_can_category, screenshot_writer)


@pytest.fixture
def ti_amplifier_category(wiki_catalog) -> dict:
    """Operational amplifiers, created before the page opens, which lists categories on load."""
    return wiki_catalog.rest_api.create(
        '/api/part/category/', {'name': TI_CATEGORY_NAME, 'description': 'Op amps'}
    )


def ti_label_scenes(receive_page, catalog: WikiCatalog, amplifier_category: dict, screenshot_writer) -> None:
    """A TL082IDR bag with TI's own 2D label, scanned with backticks for its separators: the DigiKey packaging pick,
    the plan after picking Cut Tape, the received card, then a TI part number DigiKey does not list."""
    choose_page_location(receive_page, catalog.location)
    choose_scan_mode(receive_page, 'Receive', 'receive')
    scan(receive_page, TI_SCAN)
    card = receive_page.wait_for_outcome(1, 'new_part')
    receive_page.scan_input.click()
    save_whole_card(receive_page, screenshot_writer, 1, 'ti-label-packaging-pick')
    card.locator(f'[data-variant-option="{TI_CUT_TAPE_DIGIKEY_PART_NUMBER}"]').click()
    pick_category(receive_page, 1, amplifier_category)
    receive_page.wait_for_outcome(1, 'new_part')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 1, 'button[data-receive-submit]', 'ti-label-receive-plan')
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 1, '[data-received-details]', 'ti-label-received-card')
    scan(receive_page, TI_NO_DIGIKEY_MATCH_SCAN)
    receive_page.wait_for_outcome(2, 'ti_no_digikey_match')
    receive_page.scan_input.click()
    save_whole_card(receive_page, screenshot_writer, 2, 'ti-label-no-digikey-match')


def test_take_ti_label_screenshots(wiki_catalog, ti_amplifier_category, wiki_page, screenshot_writer):
    ti_label_scenes(wiki_page, wiki_catalog, ti_amplifier_category, screenshot_writer)


QUANTITY_SCAN = '{pbn:PICK0000000031,on:SO00000000031,pc:C307339,pm:CL05B473KB5VPNC,qty:1000,mc:,cc:1,pdi:10000031}'
QUANTITY_MANUFACTURER_PART_NUMBER = 'CL05B473KB5VPNC'
QUANTITY_STARTER_TEMPLATE_UNITS_BY_NAME = {
    'Capacitance': 'F',
    'Tolerance': '',
    'Voltage - Rated': 'V',
    'Temperature Coefficient': '',
    'Package / Case': '',
    'Mounting Type': '',
    'Operating Temperature': '',
}
QUANTITY_DUPLICATE_TEMPLATE_UNITS_BY_NAME = {'Package': '', 'Voltage Rating': 'V'}
DUPLICATE_PACKAGE_PARTS = (
    ('CAP 100n 0402 X7R', '0402', None),
    ('CAP 1u 0603 X5R', '0603', '0603'),
    ('CAP 10u 0805 X5R', '0805', '1206'),
    ('RES 10k 0402 1%', '0402', None),
)


@pytest.fixture
def quantity_catalog(screenshot_writer, inventree_test_data, fake_digikey_credentials) -> WikiCatalog:
    """Capacitors / MLCC with the seven starter templates of the MLCC leaf, Samsung Electro-Mechanics, Shelf A, and
    the LCSC-named "Package" and "Voltage Rating" beside them, as an earlier receive left them. Four older parts hold a
    "Package" value: two with "Package / Case" empty, one with the same value in both, one with another value."""
    rest_api = inventree_test_data
    delete_everything_the_scenes_may_have_written(rest_api)
    rest_api.forget_every_merged_parameter_template()
    rest_api.delete_parts_with_manufacturer_part_number(QUANTITY_MANUFACTURER_PART_NUMBER)
    rest_api.delete_parameter_templates_named(*QUANTITY_STARTER_TEMPLATE_UNITS_BY_NAME, *QUANTITY_DUPLICATE_TEMPLATE_UNITS_BY_NAME)
    rest_api.create_company(MLCC_MANUFACTURER_NAME)
    top_category = rest_api.create('/api/part/category/', {'name': TOP_CATEGORY_NAME, 'description': 'Capacitors'})
    mlcc_category = rest_api.create(
        '/api/part/category/', {'name': MLCC_CATEGORY_NAME, 'description': 'MLCC', 'parent': top_category['pk']}
    )
    templates_by_name = {
        name: rest_api.create_part_parameter_template(name, units=units)
        for name, units in (QUANTITY_STARTER_TEMPLATE_UNITS_BY_NAME | QUANTITY_DUPLICATE_TEMPLATE_UNITS_BY_NAME).items()
    }
    for template_name in QUANTITY_STARTER_TEMPLATE_UNITS_BY_NAME:
        rest_api.create(
            '/api/part/category/parameters/',
            {'category': mlcc_category['pk'], 'template': templates_by_name[template_name]['pk'], 'default_value': ''},
        )
    for part_name, package, package_case in DUPLICATE_PACKAGE_PARTS:
        part = rest_api.create_part(part_name)
        rest_api.create_part_parameter(part['pk'], templates_by_name['Package']['pk'], package)
        if package_case is not None:
            rest_api.create_part_parameter(part['pk'], templates_by_name['Package / Case']['pk'], package_case)
    yield WikiCatalog(
        rest_api=rest_api,
        category=mlcc_category,
        resistor_category=mlcc_category,
        mlcc_category=mlcc_category,
        location=rest_api.create('/api/stock/location/', {'name': LOCATION_NAME, 'description': 'Small parts drawers'}),
        templates_by_name=templates_by_name,
    )
    rest_api.delete_parts_with_manufacturer_part_number(QUANTITY_MANUFACTURER_PART_NUMBER)
    delete_everything_the_scenes_may_have_written(rest_api)
    rest_api.delete_parameter_templates_named(*QUANTITY_STARTER_TEMPLATE_UNITS_BY_NAME, *QUANTITY_DUPLICATE_TEMPLATE_UNITS_BY_NAME)


@pytest.fixture
def quantity_page(quantity_catalog, browser, inventree_server_url, logged_in_storage_state) -> ReceivePageDriver:
    context = browser.new_context(
        storage_state=logged_in_storage_state, viewport=VIEWPORT, device_scale_factor=DEVICE_SCALE_FACTOR
    )
    answer_supplier_photos_with_drawings(context)
    driver = ReceivePageDriver.open(context.new_page(), inventree_server_url)
    yield driver
    context.close()


def one_template_per_quantity_scene(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    """The reported LCSC MLCC card, corrected: LCSC's "Package" and "Voltage Rating" fill the category's "Package /
    Case" and "Voltage - Rated", not the templates of those names; DigiKey fills only Mounting Type and Operating
    Temperature."""
    choose_page_location(receive_page, catalog.location)
    choose_scan_mode(receive_page, 'Receive', 'receive')
    scan(receive_page, QUANTITY_SCAN)
    card = receive_page.wait_for_outcome(1, 'new_part')
    card.locator('button[data-category-confirm-suggestion]').click()
    expect(card).to_have_attribute('data-identify-busy', 'false', timeout=20_000)
    card.locator(f'[data-category-parameters="{catalog.mlcc_category["pk"]}"]').wait_for(state='visible', timeout=20_000)
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 1, 'button[data-receive-submit]', 'one-template-per-quantity-card')


def duplicate_parameters_scene(receive_page, screenshot_writer) -> None:
    """Settings › Duplicate parameters: the list, and the merge preview of "Package" with nothing ticked."""
    page = receive_page.page
    receive_page.open_tab('Duplicate parameters', tab_focuses_an_input=False)
    page.locator('[data-preview-merge="Package"]').click()
    page.locator('[data-merge-preview]').wait_for()
    tidy_inventree_page(page)
    panel = visible_tab_panel(page)
    panel.scroll_into_view_if_needed()
    screenshot_writer.save_top_of(panel, panel.locator('[data-merge-preview]'), 'duplicate-parameters-merge-preview')


def test_take_one_template_per_quantity_screenshots(quantity_catalog, quantity_page, screenshot_writer):
    one_template_per_quantity_scene(quantity_page, quantity_catalog, screenshot_writer)
    duplicate_parameters_scene(quantity_page, screenshot_writer)


MPN_SEARCH_ONE_MANUFACTURER_MPN = 'BGX7001-Q1'
MPN_SEARCH_TWO_MANUFACTURERS_MPN = 'BGX7002'
MPN_SEARCH_UNLISTED_MPN = 'BGX9999'
MPN_SEARCH_MANUFACTURER_NAMES = ('Acme Semiconductor', 'Globex Devices')
MPN_SEARCH_TICKED_OPTION = 'Mouser|999-BGX7001-Q1'


@pytest.fixture
def mpn_search_manufacturers(wiki_catalog):
    """Both dummy manufacturers of the hand-written searches (e2e/mpn_search_responses/) and the fake Mouser key, set
    before the page opens; every part of their MPNs is deleted before and after."""
    rest_api = wiki_catalog.rest_api

    def delete_mpn_search_parts_and_manufacturers():
        for manufacturer_part_number in (
            MPN_SEARCH_ONE_MANUFACTURER_MPN,
            MPN_SEARCH_TWO_MANUFACTURERS_MPN,
            MPN_SEARCH_UNLISTED_MPN,
        ):
            rest_api.delete_parts_with_manufacturer_part_number(manufacturer_part_number)
        rest_api.delete_companies_named(*MPN_SEARCH_MANUFACTURER_NAMES)

    delete_mpn_search_parts_and_manufacturers()
    rest_api.set_plugin_setting(MOUSER_KEY_SETTING_KEY, FAKE_MOUSER_SEARCH_API_KEY)
    for name in MPN_SEARCH_MANUFACTURER_NAMES:
        rest_api.create_company(name)
    yield
    delete_mpn_search_parts_and_manufacturers()


def search_manufacturer_part_number_on_the_page(receive_page, manufacturer_part_number: str, then_press_enter=True):
    page = receive_page.page
    page.locator('input[data-manual-supplier-select]').click()
    page.get_by_role('option', name='Manufacturer part number', exact=True).click()
    mpn_input = page.locator('input[data-manual-sku-input]')
    mpn_input.fill(manufacturer_part_number)
    if then_press_enter:
        mpn_input.press('Enter')


def mpn_search_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> None:
    """The manual entry set to "Manufacturer part number", an MPN two manufacturers make, one only Acme makes (its plan
    with the Mouser supplier part ticked, then the received card) and one no supplier lists."""
    page = receive_page.page
    choose_page_location(receive_page, catalog.location)
    choose_scan_mode(receive_page, 'Receive', 'receive')
    search_manufacturer_part_number_on_the_page(receive_page, MPN_SEARCH_ONE_MANUFACTURER_MPN, then_press_enter=False)
    look_up_button = page.get_by_role('button', name='Look up')
    save_viewport_down_to(page, look_up_button, screenshot_writer, 'mpn-search-entry')
    page.locator('input[data-manual-sku-input]').fill('')

    search_manufacturer_part_number_on_the_page(receive_page, MPN_SEARCH_TWO_MANUFACTURERS_MPN)
    receive_page.wait_for_outcome(1, 'mpn_search_choose_manufacturer')
    receive_page.scan_input.click()
    save_whole_card(receive_page, screenshot_writer, 1, 'mpn-search-pick-manufacturer')

    search_manufacturer_part_number_on_the_page(receive_page, MPN_SEARCH_ONE_MANUFACTURER_MPN)
    card = receive_page.wait_for_outcome(2, 'new_part')
    card.locator(f'[data-mpn-supplier-part-option="{MPN_SEARCH_TICKED_OPTION}"] input').click()
    expect(card.locator('[data-receive-plan-row="mpn_supplier_part"]')).to_have_count(1, timeout=20_000)
    pick_category(receive_page, 2, catalog.resistor_category)
    card = receive_page.wait_for_outcome(2, 'new_part')
    leave_the_rest_of_the_category_parameters_empty(card)
    card.locator('input[data-receive-quantity-input]').fill('100')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 2, 'button[data-receive-submit]', 'mpn-search-receive-plan')
    press_receive(receive_page, 2)
    wait_for_receive_answer(receive_page, 2, 'received')
    receive_page.scan_input.click()
    save_card_down_to(receive_page, screenshot_writer, 2, '[data-received-details]', 'mpn-search-received-card')

    search_manufacturer_part_number_on_the_page(receive_page, MPN_SEARCH_UNLISTED_MPN)
    receive_page.wait_for_outcome(3, 'mpn_search_no_match')
    receive_page.scan_input.click()
    save_whole_card(receive_page, screenshot_writer, 3, 'mpn-search-no-match')


def test_take_mpn_search_screenshots(wiki_catalog, mpn_search_manufacturers, wiki_page, screenshot_writer):
    mpn_search_scenes(wiki_page, wiki_catalog, screenshot_writer)


PRICING_GLOBAL_SCHEDULE_SETTING_PATH = '/api/settings/global/ENABLE_PLUGINS_SCHEDULE/'
PRICING_REFRESH_SETTINGS_FOR_THE_SCENE = {
    'PRICE_REFRESH_ENABLED': ('True', 'False'),
    'PRICE_REFRESH_MOUSER': ('False', 'True'),
    'PRICE_REFRESH_LCSC': ('False', 'True'),
}
PRICING_RETIRED_MANUFACTURER_PART_NUMBER = 'BGX7900'
PRICING_RETIRED_DIGIKEY_PART_NUMBER = 'BGX7900-ND'
PRICING_RETIRED_MANUFACTURER_NAME = 'Acme Semiconductor'


@pytest.fixture
def price_refresh_on(wiki_catalog, inventree_rest_api):
    """The refresh on for DigiKey only and InvenTree's schedule integration on (it registers the refresh task, so the
    tab shows the next run; no worker runs it here); both put back afterwards. Three more DigiKey supplier parts: the
    recorded RMCF0805FT33R0CT-ND (priced), the recorded obsolete 296-15799-1-ND that DigiKey now lists as a reel, and
    the dummy BGX7900-ND DigiKey does not know."""
    rest_api = wiki_catalog.rest_api
    schedule_before = rest_api.request('GET', PRICING_GLOBAL_SCHEDULE_SETTING_PATH)['value']
    rest_api.request('PATCH', PRICING_GLOBAL_SCHEDULE_SETTING_PATH, json={'value': True})
    for key, (scene_value, _) in PRICING_REFRESH_SETTINGS_FOR_THE_SCENE.items():
        rest_api.set_plugin_setting(key, scene_value)
    digikey_supplier_id = int(rest_api.plugin_setting(DIGIKEY_SUPPLIER_SETTING_KEY))
    retired_manufacturer = rest_api.create_company(PRICING_RETIRED_MANUFACTURER_NAME)
    for manufacturer_name, manufacturer_part_number, sku in (
        (PART_NOT_IN_INVENTREE_MANUFACTURER_NAME, PART_NOT_IN_INVENTREE_MANUFACTURER_PART_NUMBER, 'RMCF0805FT33R0CT-ND'),
        (OBSOLETE_CUT_TAPE_MANUFACTURER_NAME, OBSOLETE_CUT_TAPE_MANUFACTURER_PART_NUMBER, '296-15799-1-ND'),
        (PRICING_RETIRED_MANUFACTURER_NAME, PRICING_RETIRED_MANUFACTURER_PART_NUMBER, PRICING_RETIRED_DIGIKEY_PART_NUMBER),
    ):
        manufacturer = (
            retired_manufacturer
            if manufacturer_name == PRICING_RETIRED_MANUFACTURER_NAME
            else rest_api.companies_named(manufacturer_name)[0]
        )
        part = rest_api.create_part(manufacturer_part_number)
        manufacturer_part = rest_api.create_manufacturer_part(part['pk'], manufacturer['pk'], manufacturer_part_number)
        rest_api.create_supplier_part(part['pk'], digikey_supplier_id, sku, manufacturer_part['pk'])
    yield
    for key, (_, default_value) in PRICING_REFRESH_SETTINGS_FOR_THE_SCENE.items():
        rest_api.set_plugin_setting(key, default_value)
    rest_api.request('PATCH', PRICING_GLOBAL_SCHEDULE_SETTING_PATH, json={'value': schedule_before})
    rest_api.delete_parts_with_manufacturer_part_number(PRICING_RETIRED_MANUFACTURER_PART_NUMBER)


def pricing_receive_scenes(receive_page, catalog: WikiCatalog, screenshot_writer) -> int:
    """The capacitor bag's card with DigiKey's price table, then the received card saying what it saved; the id of the
    capacitor's DigiKey supplier part."""
    choose_page_location(receive_page, catalog.location)
    scan(receive_page, CAPACITOR_SCAN)
    receive_page.wait_for_outcome(1, 'new_part')
    pick_category(receive_page, 1, catalog.category)
    card = receive_page.wait_for_outcome(1, 'new_part')
    leave_the_rest_of_the_category_parameters_empty(card)
    card.locator('[data-price-table]').wait_for(state='visible')
    receive_page.scan_input.click()
    tidy_inventree_page(receive_page.page)
    price_table = card.locator('[data-price-table]')
    price_table.scroll_into_view_if_needed()
    screenshot_writer.save_image(
        Image.open(io.BytesIO(price_table.locator('..').screenshot(animations='disabled'))), 'pricing-card-price-table'
    )
    press_receive(receive_page, 1)
    wait_for_receive_answer(receive_page, 1, 'received')
    save_card_down_to(receive_page, screenshot_writer, 1, '[data-received-details]', 'pricing-received-card')
    [supplier_part] = catalog.rest_api.supplier_parts_with_sku(CAPACITOR_DIGIKEY_PART_NUMBER)
    return supplier_part['pk']


def pricing_tab_scene(receive_page, screenshot_writer) -> None:
    page = receive_page.page
    receive_page.open_tab('Pricing', tab_focuses_an_input=False)
    tab = page.locator('[data-pricing-tab]')
    tab.wait_for(state='visible', timeout=15_000)
    tab.locator('[data-pricing-refresh-now]').click()
    tab.locator('[data-pricing-notice]').wait_for(state='visible', timeout=60_000)
    tab.locator('[data-pricing-flagged-row]').first.wait_for(state='visible')
    page.mouse.move(0, 0)
    page.set_viewport_size({'width': VIEWPORT['width'], 'height': SETTINGS_SCENE_VIEWPORT_HEIGHT})
    tidy_inventree_page(page)
    screenshot_writer.save(visible_tab_panel(page), 'pricing-tab')
    page.set_viewport_size(VIEWPORT)


def inventree_price_breaks_scene(receive_page, screenshot_writer, supplier_part_id: int) -> None:
    """InvenTree's own supplier part page, on its price breaks: where the saved prices live."""
    page = receive_page.page
    page.goto(f'{receive_page.server_url}/web/purchasing/supplier-part/{supplier_part_id}/pricing')
    page.locator('tbody tr').nth(6).wait_for(state='visible', timeout=30_000)
    tidy_inventree_page(page)
    save_viewport_from_the_top(page, screenshot_writer, 'pricing-inventree-price-breaks')


def test_take_pricing_screenshots(wiki_catalog, price_refresh_on, wiki_page, screenshot_writer):
    capacitor_supplier_part_id = pricing_receive_scenes(wiki_page, wiki_catalog, screenshot_writer)
    pricing_tab_scene(wiki_page, screenshot_writer)
    inventree_price_breaks_scene(wiki_page, screenshot_writer, capacitor_supplier_part_id)
