"""Plugin registration: the scan endpoint, the receiving page route and its navigation entry."""

from django.urls import path

from plugin import InvenTreePlugin
from plugin.mixins import UrlsMixin, UserInterfaceMixin

from . import PLUGIN_VERSION
from .api.scan_views import ScanBarcodeView

RECEIVE_PAGE_ROUTE_PATH = 'receive'


class ScanImportPlugin(UrlsMixin, UserInterfaceMixin, InvenTreePlugin):
    """Receive loose DigiKey, Mouser and LCSC component bags into stock by USB barcode scanner, no purchase order."""

    NAME = 'ScanImport'
    SLUG = 'scan-import'
    TITLE = 'Scan & Import'
    DESCRIPTION = 'Scan supplier component bags with a USB barcode scanner and receive them into stock'
    VERSION = PLUGIN_VERSION
    MIN_VERSION = '1.7.0'

    def setup_urls(self):
        return [path('scan/', ScanBarcodeView.as_view(), name='scan')]

    def get_ui_routes(self, request, context, **kwargs):
        return [
            {
                'key': 'scan-import-receive',
                'title': 'Scan & Receive',
                'source': self.plugin_static_file('ReceivePage.js:renderReceivePage'),
                'options': {'path': RECEIVE_PAGE_ROUTE_PATH},
            }
        ]

    def get_ui_navigation_items(self, request, context, **kwargs):
        return [
            {
                'key': 'scan-import-receive',
                'title': 'Scan & Receive',
                'icon': 'ti:barcode:outline',
                'options': {'url': f'plugin/{self.SLUG}/{RECEIVE_PAGE_ROUTE_PATH}'},
            }
        ]
