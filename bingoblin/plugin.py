"""Plugin registration: settings, the scan, identify, receive, check, part fill, picker, remembered-choice and
starter-category endpoints, the receiving page route and its navigation entry, and the part page's fill panel."""

from django.urls import path

from part.models import Part
from plugin import InvenTreePlugin
from plugin.mixins import ScheduleMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin
from users.permissions import check_user_role

from . import PLUGIN_VERSION
from .api.catalog_views import (
    ParameterTemplateListView,
    PartCategoryListView,
    RememberedCategoryDetailView,
    RememberedCategoryListView,
    RememberedParameterMappingDetailView,
    RememberedParameterMappingListView,
    StockLocationListView,
)
from .api.identify_views import (
    IdentifyLabelView,
    RememberedManufacturerChoiceDetailView,
    RememberedManufacturerChoiceListView,
)
from .api.check_views import PartCheckView, StockCheckView
from .api.duplicate_parameter_views import (
    DuplicateParameterDeleteView,
    DuplicateParameterForgetView,
    DuplicateParameterListView,
    DuplicateParameterMergeView,
    DuplicateParameterPreviewView,
)
from .api.part_fill_views import PartFillApplyView, PartFillPreviewView, PartFillSourcesView
from .api.pricing_views import PriceRefreshNowView, PriceRefreshStatusView
from .api.receive_views import ReceiveView
from .api.scan_views import ScanBarcodeView
from .api.starter_category_views import StarterCategoryApplyView, StarterCategoryPlanView
from .pricing.price_refresh import (
    PRICE_REFRESH_ENABLED_SETTING,
    PRICE_REFRESH_INTERVAL_CHOICES,
    PRICE_REFRESH_INTERVAL_DAYS_SETTING,
    PRICE_REFRESH_SUPPLIER_SETTINGS,
    PRICE_REFRESH_TASK_FUNCTION,
    PRICE_REFRESH_TASK_KEY,
    PRICE_REFRESH_WAKE_MINUTES,
    RefreshTrigger,
    run_price_refresh,
)
from .scanner.scanned_label import Supplier
from .suppliers.digikey_api.client_provider import DigiKeyClientProvider, digikey_client_provider
from .suppliers.digikey_api.credentials import DigiKeyCredentials
from .suppliers.lcsc_api.client import LcscApiClient, LcscClientProvider, lcsc_client_provider
from .suppliers.mouser_api.client import MouserClientProvider, MouserLookupClient, mouser_client_provider
from .suppliers.product_photos import ProductPhotoDownloader, product_photo_downloader
from .suppliers.supplier_profiles import (
    DIGIKEY_SUPPLIER_COMPANY_SETTING,
    LCSC_SUPPLIER_COMPANY_SETTING,
    MOUSER_SUPPLIER_COMPANY_SETTING,
    profile_of,
)

RECEIVE_PAGE_ROUTE_PATH = 'receive'
PART_FILL_PANEL_KEY = 'bingoblin-part-fill'
DIGIKEY_CLIENT_ID_SETTING = 'DIGIKEY_CLIENT_ID'
DIGIKEY_CLIENT_SECRET_SETTING = 'DIGIKEY_CLIENT_SECRET'
LCSC_LOOKUPS_SETTING = 'LCSC_LOOKUPS'
MOUSER_LOOKUPS_SETTING = 'MOUSER_LOOKUPS'
MOUSER_SEARCH_API_KEY_SETTING = 'MOUSER_SEARCH_API_KEY'
DOWNLOAD_PART_PHOTOS_SETTING = 'DOWNLOAD_PART_PHOTOS'
KEEP_EMPTY_CATEGORY_PARAMETERS_SETTING = 'KEEP_EMPTY_CATEGORY_PARAMETERS'


class BinGoblinPlugin(ScheduleMixin, SettingsMixin, UrlsMixin, UserInterfaceMixin, InvenTreePlugin):
    """Receive loose DigiKey, Mouser and LCSC component bags into stock by USB barcode scanner, no purchase order."""

    NAME = 'BinGoblin'
    SLUG = 'bingoblin'
    TITLE = 'BinGoblin'
    DESCRIPTION = 'Scan the bags from your DigiKey, Mouser and LCSC orders and receive the parts into InvenTree stock'
    VERSION = PLUGIN_VERSION
    MIN_VERSION = '1.7.0'
    AUTHOR = 'Nick Sorensen'
    PUBLISH_DATE = '2026-12-02'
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
        LCSC_LOOKUPS_SETTING: {
            'name': 'Look up LCSC parts',
            'description': 'Identify LCSC bags with LCSC\'s public product data (wmsc.lcsc.com, no account or key). '
            'Off: LCSC bags are not identified',
            'validator': bool,
            'default': True,
        },
        LCSC_SUPPLIER_COMPANY_SETTING: {
            'name': 'LCSC supplier company',
            'description': 'The supplier company that is LCSC. Leave empty to use the only supplier named like LCSC',
            'model': 'company.company',
            'model_filters': {'is_supplier': True},
        },
        MOUSER_LOOKUPS_SETTING: {
            'name': 'Look up Mouser parts',
            'description': 'Identify Mouser bags with Mouser\'s Search API (needs the Mouser Search API key below). '
            'Off: Mouser bags are not identified',
            'validator': bool,
            'default': True,
        },
        MOUSER_SEARCH_API_KEY_SETTING: {
            'name': 'Mouser Search API key',
            'description': 'Your Mouser Search API key (mouser.com, My Account > APIs; Mouser emails it)',
            'default': '',
            'protected': True,
        },
        MOUSER_SUPPLIER_COMPANY_SETTING: {
            'name': 'Mouser supplier company',
            'description': 'The supplier company that is Mouser. Leave empty to use the only supplier named like '
            'Mouser',
            'model': 'company.company',
            'model_filters': {'is_supplier': True},
        },
        DOWNLOAD_PART_PHOTOS_SETTING: {
            'name': 'Add product photos to parts',
            'description': 'When a receive creates a new part, download the supplier\'s product photo and set it as '
            'the part image. An existing part only gets one when a part check offers it and you tick it',
            'validator': bool,
            'default': True,
        },
        KEEP_EMPTY_CATEGORY_PARAMETERS_SETTING: {
            'name': 'Keep empty category parameters',
            'description': 'Keep category parameters that the supplier has no value for (empty) on new parts',
            'validator': bool,
            'default': False,
        },
        PRICE_REFRESH_ENABLED_SETTING: {
            'name': 'Refresh supplier prices',
            'description': 'Keep the price breaks of your DigiKey, Mouser and LCSC supplier parts up to date in the '
            'background, a small batch every half hour within each supplier\'s request quota. Needs InvenTree\'s '
            '"Enable schedule integration" (Admin Center > Plugins)',
            'validator': bool,
            'default': False,
        },
        PRICE_REFRESH_INTERVAL_DAYS_SETTING: {
            'name': 'Price refresh interval',
            'description': 'How old a supplier part\'s prices may get before the refresh asks the supplier again',
            'choices': PRICE_REFRESH_INTERVAL_CHOICES,
            'default': '1',
        },
        PRICE_REFRESH_SUPPLIER_SETTINGS[Supplier.DIGIKEY]: {
            'name': 'Refresh DigiKey prices',
            'description': 'Include DigiKey supplier parts in the price refresh (uses the DigiKey API app above)',
            'validator': bool,
            'default': True,
        },
        PRICE_REFRESH_SUPPLIER_SETTINGS[Supplier.MOUSER]: {
            'name': 'Refresh Mouser prices',
            'description': 'Include Mouser supplier parts in the price refresh (uses the Mouser Search API key above)',
            'validator': bool,
            'default': True,
        },
        PRICE_REFRESH_SUPPLIER_SETTINGS[Supplier.LCSC]: {
            'name': 'Refresh LCSC prices',
            'description': 'Include LCSC supplier parts in the price refresh',
            'validator': bool,
            'default': True,
        },
    }

    SCHEDULED_TASKS = {
        PRICE_REFRESH_TASK_KEY: {
            'func': PRICE_REFRESH_TASK_FUNCTION,
            'schedule': 'I',
            'minutes': PRICE_REFRESH_WAKE_MINUTES,
        },
    }

    def refresh_supplier_prices_on_schedule(self) -> dict:
        """InvenTree's scheduler calls this every PRICE_REFRESH_WAKE_MINUTES (pricing/price_refresh.py)."""
        return run_price_refresh(self, RefreshTrigger.SCHEDULE)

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

    def supplier_company_setting(self, supplier) -> object:
        return self.get_setting(profile_of(supplier).supplier_company_setting_key)

    def lcsc_client_provider(self) -> LcscClientProvider:
        """The process-wide provider, as this module imported it; tests replace its transport_factory."""
        return lcsc_client_provider

    def lcsc_client(self) -> LcscApiClient | None:
        """The process-wide LCSC client, or None while the LCSC_LOOKUPS setting is off."""
        if not bool(self.get_setting(LCSC_LOOKUPS_SETTING)):
            return None
        return self.lcsc_client_provider().client()

    def mouser_client_provider(self) -> MouserClientProvider:
        """The process-wide provider, as this module imported it; tests replace its transport_factory."""
        return mouser_client_provider

    def mouser_client(self) -> MouserLookupClient | None:
        """The process-wide Mouser client bound to the MOUSER_SEARCH_API_KEY setting (a blank key is reported when a
        Mouser bag is looked up), or None while the MOUSER_LOOKUPS setting is off."""
        if not bool(self.get_setting(MOUSER_LOOKUPS_SETTING)):
            return None
        return self.mouser_client_provider().lookup_client(str(self.get_setting(MOUSER_SEARCH_API_KEY_SETTING) or ''))

    def download_part_photos_setting(self) -> bool:
        return bool(self.get_setting(DOWNLOAD_PART_PHOTOS_SETTING))

    def keep_empty_category_parameters_setting(self) -> bool:
        return bool(self.get_setting(KEEP_EMPTY_CATEGORY_PARAMETERS_SETTING))

    def product_photo_downloader(self) -> ProductPhotoDownloader:
        """The process-wide downloader; tests replace its session_factory so no photo is fetched from the network."""
        return product_photo_downloader

    def set_digikey_supplier_company_setting(self, company, user) -> None:
        self.set_setting(DIGIKEY_SUPPLIER_COMPANY_SETTING, company.pk, user=user)

    def set_supplier_company_setting(self, supplier, company, user) -> None:
        self.set_setting(profile_of(supplier).supplier_company_setting_key, company.pk, user=user)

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
            path('pricing/status/', PriceRefreshStatusView.as_view(plugin=self), name='pricing-status'),
            path('pricing/refresh/', PriceRefreshNowView.as_view(plugin=self), name='pricing-refresh'),
            path('stock-check/', StockCheckView.as_view(plugin=self), name='stock-check'),
            path('part-check/', PartCheckView.as_view(plugin=self), name='part-check'),
            path('part-fill/<int:part_id>/', PartFillSourcesView.as_view(plugin=self), name='part-fill-sources'),
            path('part-fill/<int:part_id>/preview/', PartFillPreviewView.as_view(plugin=self), name='part-fill-preview'),
            path('part-fill/<int:part_id>/apply/', PartFillApplyView.as_view(plugin=self), name='part-fill-apply'),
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
            path(
                'parameter-templates/',
                ParameterTemplateListView.as_view(plugin=self),
                name='parameter-templates',
            ),
            path(
                'remembered-parameter-mappings/',
                RememberedParameterMappingListView.as_view(plugin=self),
                name='remembered-parameter-mappings',
            ),
            path(
                'remembered-parameter-mappings/<int:digikey_parameter_id>/',
                RememberedParameterMappingDetailView.as_view(plugin=self),
                name='remembered-parameter-mapping',
            ),
            path('parameter-duplicates/', DuplicateParameterListView.as_view(plugin=self), name='parameter-duplicates'),
            path(
                'parameter-duplicates/preview/',
                DuplicateParameterPreviewView.as_view(plugin=self),
                name='parameter-duplicates-preview',
            ),
            path(
                'parameter-duplicates/merge/',
                DuplicateParameterMergeView.as_view(plugin=self),
                name='parameter-duplicates-merge',
            ),
            path(
                'parameter-duplicates/delete/',
                DuplicateParameterDeleteView.as_view(plugin=self),
                name='parameter-duplicates-delete',
            ),
            path(
                'parameter-duplicates/forget/',
                DuplicateParameterForgetView.as_view(plugin=self),
                name='parameter-duplicates-forget',
            ),
            path(
                'starter-categories/plan/',
                StarterCategoryPlanView.as_view(plugin=self),
                name='starter-categories-plan',
            ),
            path(
                'starter-categories/apply/',
                StarterCategoryApplyView.as_view(plugin=self),
                name='starter-categories-apply',
            ),
        ]

    def get_ui_routes(self, request, context, **kwargs):
        return [
            {
                'key': 'bingoblin-receive',
                'title': 'BinGoblin',
                'source': self.plugin_static_file('ReceivePage.js:renderReceivePage'),
                'options': {'path': RECEIVE_PAGE_ROUTE_PATH},
            }
        ]

    def get_ui_panels(self, request, context, **kwargs):
        """The "Fill from supplier" panel on InvenTree's part page, for a user who may view parts, on a part that is
        purchaseable or has a manufacturer or supplier part (an assembly built in house has no supplier to fill from)."""
        context = context or {}
        if context.get('target_model') != 'part' or not str(context.get('target_id') or '').isdigit():
            return []
        if not check_user_role(request.user, 'part', 'view'):
            return []
        part = Part.objects.filter(pk=int(context['target_id'])).first()
        if part is None or not (part.purchaseable or part.manufacturer_parts.exists() or part.supplier_parts.exists()):
            return []
        return [
            {
                'key': PART_FILL_PANEL_KEY,
                'title': 'Fill from supplier',
                'description': 'Fill this part\'s parameters and photo from DigiKey, Mouser or LCSC',
                'icon': 'ti:wand:outline',
                'source': self.plugin_static_file('PartFillPanel.js:renderPartFillPanel'),
            }
        ]

    def get_ui_navigation_items(self, request, context, **kwargs):
        return [
            {
                'key': 'bingoblin-receive',
                'title': 'BinGoblin',
                'icon': 'ti:barcode:outline',
                'options': {'url': f'plugin/{self.SLUG}/{RECEIVE_PAGE_ROUTE_PATH}'},
            }
        ]
