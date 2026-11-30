"""Plugin registration: settings, the scan, identify, receive, picker and remembered-choice endpoints, the receiving
page route and its navigation entry."""

from django.urls import path

from plugin import InvenTreePlugin
from plugin.mixins import SettingsMixin, UrlsMixin, UserInterfaceMixin

from . import PLUGIN_VERSION
from .api.catalog_views import (
    PartCategoryListView,
    RememberedCategoryDetailView,
    RememberedCategoryListView,
    StockLocationListView,
)
from .api.identify_views import (
    IdentifyLabelView,
    RememberedManufacturerChoiceDetailView,
    RememberedManufacturerChoiceListView,
)
from .api.receive_views import ReceiveView
from .api.scan_views import ScanBarcodeView
from .suppliers.digikey_api.client_provider import DigiKeyClientProvider, digikey_client_provider
from .suppliers.digikey_api.credentials import DigiKeyCredentials

RECEIVE_PAGE_ROUTE_PATH = 'receive'
DIGIKEY_CLIENT_ID_SETTING = 'DIGIKEY_CLIENT_ID'
DIGIKEY_CLIENT_SECRET_SETTING = 'DIGIKEY_CLIENT_SECRET'
DIGIKEY_SUPPLIER_COMPANY_SETTING = 'DIGIKEY_SUPPLIER_COMPANY'


class BinGoblinPlugin(SettingsMixin, UrlsMixin, UserInterfaceMixin, InvenTreePlugin):
    """Receive loose DigiKey, Mouser and LCSC component bags into stock by USB barcode scanner, no purchase order."""

    NAME = 'BinGoblin'
    SLUG = 'bingoblin'
    TITLE = 'BinGoblin'
    DESCRIPTION = 'Scan the bags from your DigiKey, Mouser and LCSC orders and receive the parts into InvenTree stock'
    VERSION = PLUGIN_VERSION
    MIN_VERSION = '1.7.0'
    AUTHOR = 'Nick Sorensen'
    PUBLISH_DATE = '2026-11-29'
    WEBSITE = 'https://github.com/smelting/inventree-bingoblin'
    LICENSE = 'MIT'

    SETTINGS = {
        DIGIKEY_CLIENT_ID_SETTING: {
            'name': 'DigiKey client ID',
            'description': 'Client ID of your DigiKey API app (developer.digikey.com, Production, Product '
            'Information v4)',
            'default': '',
            'protected': True,
        },
        DIGIKEY_CLIENT_SECRET_SETTING: {
            'name': 'DigiKey client secret',
            'description': 'Client secret of the same DigiKey API app',
            'default': '',
            'protected': True,
        },
        DIGIKEY_SUPPLIER_COMPANY_SETTING: {
            'name': 'DigiKey supplier company',
            'description': 'The supplier company that is DigiKey. Leave empty to use the only supplier named like '
            'DigiKey',
            'model': 'company.company',
            'model_filters': {'is_supplier': True},
        },
    }

    def digikey_credentials(self) -> DigiKeyCredentials | None:
        """None unless both the client ID and the client secret are set (whitespace around them is ignored)."""
        client_id = str(self.get_setting(DIGIKEY_CLIENT_ID_SETTING) or '').strip()
        client_secret = str(self.get_setting(DIGIKEY_CLIENT_SECRET_SETTING) or '').strip()
        if not client_id or not client_secret:
            return None
        return DigiKeyCredentials(client_id=client_id, client_secret=client_secret)

    def digikey_client_provider(self) -> DigiKeyClientProvider:
        """The process-wide provider; a plugin reload re-imports this module, so a new one (and token) comes with it."""
        return digikey_client_provider

    def digikey_supplier_company_setting(self) -> object:
        return self.get_setting(DIGIKEY_SUPPLIER_COMPANY_SETTING)

    def set_digikey_supplier_company_setting(self, company, user) -> None:
        self.set_setting(DIGIKEY_SUPPLIER_COMPANY_SETTING, company.pk, user=user)

    def setup_urls(self):
        return [
            path('scan/', ScanBarcodeView.as_view(), name='scan'),
            path('identify/', IdentifyLabelView.as_view(plugin=self), name='identify'),
            path(
                'remembered-manufacturers/',
                RememberedManufacturerChoiceListView.as_view(plugin=self),
                name='remembered-manufacturers',
            ),
            path(
                'remembered-manufacturers/<int:digikey_manufacturer_id>/',
                RememberedManufacturerChoiceDetailView.as_view(plugin=self),
                name='remembered-manufacturer',
            ),
            path('receive/', ReceiveView.as_view(plugin=self), name='receive'),
            path('part-categories/', PartCategoryListView.as_view(plugin=self), name='part-categories'),
            path('stock-locations/', StockLocationListView.as_view(plugin=self), name='stock-locations'),
            path(
                'remembered-categories/',
                RememberedCategoryListView.as_view(plugin=self),
                name='remembered-categories',
            ),
            path(
                'remembered-categories/<int:digikey_category_id>/',
                RememberedCategoryDetailView.as_view(plugin=self),
                name='remembered-category',
            ),
        ]

    def get_ui_routes(self, request, context, **kwargs):
        return [
            {
                'key': 'bingoblin-receive',
                'title': 'Scan & Receive',
                'source': self.plugin_static_file('ReceivePage.js:renderReceivePage'),
                'options': {'path': RECEIVE_PAGE_ROUTE_PATH},
            }
        ]

    def get_ui_navigation_items(self, request, context, **kwargs):
        return [
            {
                'key': 'bingoblin-receive',
                'title': 'Scan & Receive',
                'icon': 'ti:barcode:outline',
                'options': {'url': f'plugin/{self.SLUG}/{RECEIVE_PAGE_ROUTE_PATH}'},
            }
        ]
