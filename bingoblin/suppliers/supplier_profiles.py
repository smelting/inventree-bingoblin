"""What differs between the suppliers whose bags BinGoblin identifies, in one place; the flow itself is shared.

For each supplier: the InvenTree supplier company BinGoblin finds (by its plugin setting, else the only supplier
company whose name, case-folded with everything but letters and digits removed, contains company_name_token) or
creates (company_name, company_website); the receipt metadata field and receipt-key prefix that name its part number;
the PluginConfig.metadata keys of its remembered manufacturers, categories and parameter mappings; and
starter_supplier_key, its key in the starter tree's aliases and supplier_categories (starter_categories/electronics.json).

DigiKey keeps the keys it had before LCSC existed, so what a user remembered stays remembered. Every other supplier's
stores are separate keys, because the ids in them are that supplier's own: LCSC's manufacturer 99 is not DigiKey's.
Mouser sends no ids at all, so its ids are derived from its exact names (suppliers/mouser_api/products.py).
"""

from dataclasses import dataclass

from ..scanner.scanned_label import Supplier

DIGIKEY_SUPPLIER_COMPANY_SETTING = 'DIGIKEY_SUPPLIER_COMPANY'
LCSC_SUPPLIER_COMPANY_SETTING = 'LCSC_SUPPLIER_COMPANY'
MOUSER_SUPPLIER_COMPANY_SETTING = 'MOUSER_SUPPLIER_COMPANY'


@dataclass(frozen=True)
class SupplierProfile:
    supplier: Supplier
    company_name: str
    company_website: str
    company_name_token: str
    supplier_company_setting_key: str
    product_number_metadata_field: str
    receipt_key_prefix: str
    remembered_manufacturers_metadata_key: str
    remembered_categories_metadata_key: str
    remembered_parameter_mappings_metadata_key: str
    starter_supplier_key: str

    @property
    def name(self) -> str:
        return self.supplier.value


DIGIKEY_PROFILE = SupplierProfile(
    supplier=Supplier.DIGIKEY,
    company_name='DigiKey',
    company_website='https://www.digikey.com',
    company_name_token='digikey',
    supplier_company_setting_key=DIGIKEY_SUPPLIER_COMPANY_SETTING,
    product_number_metadata_field='digikey_product_number',
    receipt_key_prefix='digikey',
    remembered_manufacturers_metadata_key='remembered_manufacturer_choices',
    remembered_categories_metadata_key='remembered_categories',
    remembered_parameter_mappings_metadata_key='remembered_parameter_mappings',
    starter_supplier_key='digikey',
)
LCSC_PROFILE = SupplierProfile(
    supplier=Supplier.LCSC,
    company_name='LCSC',
    company_website='https://www.lcsc.com',
    company_name_token='lcsc',
    supplier_company_setting_key=LCSC_SUPPLIER_COMPANY_SETTING,
    product_number_metadata_field='lcsc_product_number',
    receipt_key_prefix='lcsc',
    remembered_manufacturers_metadata_key='remembered_manufacturer_choices_lcsc',
    remembered_categories_metadata_key='remembered_categories_lcsc',
    remembered_parameter_mappings_metadata_key='remembered_parameter_mappings_lcsc',
    starter_supplier_key='lcsc',
)
MOUSER_PROFILE = SupplierProfile(
    supplier=Supplier.MOUSER,
    company_name='Mouser',
    company_website='https://www.mouser.com',
    company_name_token='mouser',
    supplier_company_setting_key=MOUSER_SUPPLIER_COMPANY_SETTING,
    product_number_metadata_field='mouser_product_number',
    receipt_key_prefix='mouser',
    remembered_manufacturers_metadata_key='remembered_manufacturer_choices_mouser',
    remembered_categories_metadata_key='remembered_categories_mouser',
    remembered_parameter_mappings_metadata_key='remembered_parameter_mappings_mouser',
    starter_supplier_key='mouser',
)
SUPPLIER_PROFILES = {each.supplier: each for each in (DIGIKEY_PROFILE, LCSC_PROFILE, MOUSER_PROFILE)}
IDENTIFIED_SUPPLIERS = tuple(SUPPLIER_PROFILES)


def profile_of(supplier: Supplier) -> SupplierProfile:
    """KeyError for a supplier BinGoblin does not identify."""
    return SUPPLIER_PROFILES[supplier]


def identified_supplier_named(name: str | None) -> Supplier | None:
    """The identified supplier whose name is exactly name ('DigiKey', 'LCSC', 'Mouser'), DigiKey for None; None otherwise."""
    if name is None:
        return Supplier.DIGIKEY
    return next((each for each in IDENTIFIED_SUPPLIERS if each.value == name), None)
