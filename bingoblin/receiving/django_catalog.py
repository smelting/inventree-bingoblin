"""InventreeCatalog over the InvenTree database, and the remembered manufacturer choices store.

Database lookups are deliberately loose (icontains) and then narrowed in Python to exact equality after trimming
whitespace, so the result never depends on the database's collation (MySQL compares case-insensitively).

Remembered manufacturer choices live in this plugin's PluginConfig.metadata under REMEMBERED_CHOICES_METADATA_KEY,
as {"<DigiKey manufacturer id>": {company_id, digikey_manufacturer_name, chosen_by_username, chosen_at}}. They survive
restarts and plugin reloads, and are removed through DELETE /plugin/bingoblin/remembered-manufacturers/<id>/.

The DigiKey supplier company is the DIGIKEY_SUPPLIER_COMPANY plugin setting when set. Unset, it is the only supplier
company whose name, case-folded with everything but letters and digits removed, contains "digikey" ("DigiKey",
"Digi-Key Electronics"...); several such companies are reported as unclear rather than chosen between.

Both the store and the catalog are bound to one supplier (suppliers/supplier_profiles.py): an LCSC catalog finds the
LCSC supplier company the same way (LCSC_SUPPLIER_COMPANY, else the only supplier named like "lcsc") and keeps its
remembered choices, keyed by LCSC's brand id, under its own metadata key.
"""

import re

from django.db import transaction

from company.models import Company, ManufacturerPart, SupplierPart
from part.models import Part
from plugin.models import PluginConfig

from ..scanner.scanned_label import Supplier
from ..suppliers.supplier_profiles import profile_of

from .inventree_catalog import (
    CompanyRecord,
    DigiKeySupplierResolution,
    ManufacturerPartRecord,
    PartRecord,
    RememberedManufacturerChoice,
    SupplierPartRecord,
)

REMEMBERED_CHOICES_METADATA_KEY = 'remembered_manufacturer_choices'


def web_url_or_none(instance) -> str | None:
    try:
        return instance.get_absolute_url()
    except Exception:
        return None


def company_record(company: Company) -> CompanyRecord:
    return CompanyRecord(
        company_id=company.pk,
        name=company.name,
        description=company.description or '',
        website=company.website or '',
        is_manufacturer=bool(company.is_manufacturer),
        is_supplier=bool(company.is_supplier),
        active=bool(company.active),
        web_url=web_url_or_none(company),
    )


def part_record(part: Part) -> PartRecord:
    return PartRecord(
        part_id=part.pk,
        name=part.name,
        full_name=part.full_name,
        ipn=part.IPN or None,
        description=part.description or '',
        active=bool(part.active),
        web_url=web_url_or_none(part),
    )


def manufacturer_part_record(manufacturer_part: ManufacturerPart) -> ManufacturerPartRecord:
    return ManufacturerPartRecord(
        manufacturer_part_id=manufacturer_part.pk,
        manufacturer=company_record(manufacturer_part.manufacturer),
        manufacturer_part_number=manufacturer_part.MPN,
        part=part_record(manufacturer_part.part),
        web_url=web_url_or_none(manufacturer_part),
    )


def supplier_part_record(supplier_part: SupplierPart) -> SupplierPartRecord:
    return SupplierPartRecord(
        supplier_part_id=supplier_part.pk,
        supplier=company_record(supplier_part.supplier),
        sku=supplier_part.SKU,
        part=part_record(supplier_part.part),
        manufacturer_part=manufacturer_part_record(supplier_part.manufacturer_part)
        if supplier_part.manufacturer_part
        else None,
        active=bool(supplier_part.active),
        web_url=web_url_or_none(supplier_part),
    )


def _letters_and_digits_case_folded(text: str) -> str:
    return re.sub(r'[^0-9a-z]', '', text.casefold())


def remembered_choice_from_metadata(digikey_manufacturer_id: str, stored: object) -> RememberedManufacturerChoice | None:
    """None for an entry that is not well formed; such an entry is never applied."""
    if not isinstance(stored, dict) or not str(digikey_manufacturer_id).isdigit():
        return None
    company_id = stored.get('company_id')
    if isinstance(company_id, bool) or not isinstance(company_id, int):
        return None
    return RememberedManufacturerChoice(
        digikey_manufacturer_id=int(digikey_manufacturer_id),
        digikey_manufacturer_name=str(stored.get('digikey_manufacturer_name') or ''),
        company_id=company_id,
        chosen_by_username=stored.get('chosen_by_username'),
        chosen_at_iso8601=str(stored.get('chosen_at') or ''),
    )


class RememberedManufacturerChoices:
    """Read and write the remembered choices on one PluginConfig row; each write holds a row lock."""

    def __init__(self, plugin_slug: str, supplier: Supplier = Supplier.DIGIKEY):
        self.plugin_slug = plugin_slug
        self.supplier = supplier
        self.metadata_key = profile_of(supplier).remembered_manufacturers_metadata_key

    def _stored_choices(self, plugin_config: PluginConfig | None) -> dict:
        if plugin_config is None:
            return {}
        stored = plugin_config.get_metadata(self.metadata_key, {})
        return stored if isinstance(stored, dict) else {}

    def _write_stored_choices(self, plugin_config: PluginConfig, stored: dict) -> None:
        """Writes only the metadata column, so a concurrent change to the plugin's other fields is not overwritten."""
        metadata = dict(plugin_config.metadata or {})
        metadata[self.metadata_key] = stored
        PluginConfig.objects.filter(pk=plugin_config.pk).update(metadata=metadata)

    def all_choices(self) -> tuple[RememberedManufacturerChoice, ...]:
        stored = self._stored_choices(PluginConfig.objects.filter(key=self.plugin_slug).first())
        choices = (remembered_choice_from_metadata(key, value) for key, value in stored.items())
        return tuple(sorted((each for each in choices if each), key=lambda each: each.digikey_manufacturer_id))

    def choice_for(self, digikey_manufacturer_id: int) -> RememberedManufacturerChoice | None:
        stored = self._stored_choices(PluginConfig.objects.filter(key=self.plugin_slug).first())
        key = str(digikey_manufacturer_id)
        return remembered_choice_from_metadata(key, stored[key]) if key in stored else None

    def remember(self, choice: RememberedManufacturerChoice) -> None:
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().get(key=self.plugin_slug)
            stored = dict(self._stored_choices(plugin_config))
            stored[str(choice.digikey_manufacturer_id)] = {
                'company_id': choice.company_id,
                'digikey_manufacturer_name': choice.digikey_manufacturer_name,
                'chosen_by_username': choice.chosen_by_username,
                'chosen_at': choice.chosen_at_iso8601,
            }
            self._write_stored_choices(plugin_config, stored)

    def forget(self, digikey_manufacturer_id: int) -> bool:
        """True when a choice was stored for that id."""
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().filter(key=self.plugin_slug).first()
            stored = dict(self._stored_choices(plugin_config))
            if stored.pop(str(digikey_manufacturer_id), None) is None:
                return False
            self._write_stored_choices(plugin_config, stored)
            return True


class DjangoInventreeCatalog:
    """digikey_supplier_company_setting is the raw supplier company setting value (a pk, or empty) of the remembered
    choices' supplier: DIGIKEY_SUPPLIER_COMPANY, or LCSC_SUPPLIER_COMPANY for an LCSC catalog."""

    def __init__(self, remembered_choices: RememberedManufacturerChoices, digikey_supplier_company_setting: object):
        self.remembered_choices = remembered_choices
        self.digikey_supplier_company_setting = digikey_supplier_company_setting
        self.supplier_profile = profile_of(remembered_choices.supplier)

    def manufacturers(self) -> tuple[CompanyRecord, ...]:
        return tuple(company_record(each) for each in Company.objects.filter(is_manufacturer=True).order_by('pk'))

    def company(self, company_id: int) -> CompanyRecord | None:
        company = Company.objects.filter(pk=company_id).first()
        return company_record(company) if company else None

    def manufacturer_parts_with_manufacturer_part_number(
        self, manufacturer_part_number: str
    ) -> tuple[ManufacturerPartRecord, ...]:
        wanted = manufacturer_part_number.strip()
        rows = ManufacturerPart.objects.filter(MPN__icontains=wanted).select_related('manufacturer', 'part')
        return tuple(manufacturer_part_record(each) for each in rows.order_by('pk') if (each.MPN or '').strip() == wanted)

    def manufacturer_parts_with_manufacturer_part_number_ignoring_case(
        self, manufacturer_part_number: str
    ) -> tuple[ManufacturerPartRecord, ...]:
        wanted = manufacturer_part_number.strip().lower()
        if not wanted:
            return ()
        rows = ManufacturerPart.objects.filter(MPN__icontains=wanted).select_related('manufacturer', 'part')
        return tuple(
            manufacturer_part_record(each) for each in rows.order_by('pk') if (each.MPN or '').strip().lower() == wanted
        )

    def supplier_parts_with_skus(
        self, supplier_company_id: int, skus: tuple[str, ...]
    ) -> tuple[SupplierPartRecord, ...]:
        wanted = {each.strip() for each in skus if each and each.strip()}
        found = {}
        for sku in wanted:
            rows = SupplierPart.objects.filter(supplier_id=supplier_company_id, SKU__icontains=sku).select_related(
                'supplier', 'part', 'manufacturer_part__manufacturer', 'manufacturer_part__part'
            )
            for each in rows:
                if (each.SKU or '').strip() in wanted:
                    found[each.pk] = each
        return tuple(supplier_part_record(found[pk]) for pk in sorted(found))

    def digikey_supplier(self) -> DigiKeySupplierResolution:
        """The supplier company of this catalog's supplier (DigiKey's, despite the name, for DigiKey only)."""
        supplier_name = self.supplier_profile.name
        raw_setting = self.digikey_supplier_company_setting
        setting = str(getattr(raw_setting, 'pk', raw_setting) or '').strip()
        if setting:
            company = Company.objects.filter(pk=setting).first() if setting.isdigit() else None
            if company is None or not company.is_supplier:
                return DigiKeySupplierResolution(
                    None,
                    None,
                    problem=(
                        f'The {supplier_name} supplier company set in Admin Center > Plugins > BinGoblin (id {setting}) '
                        'no longer exists or is not a supplier. Set it again.'
                    ),
                )
            return DigiKeySupplierResolution(company_record(company), 'setting')
        named_like_digikey = tuple(
            company_record(each)
            for each in Company.objects.filter(is_supplier=True).order_by('pk')
            if self.supplier_profile.company_name_token in _letters_and_digits_case_folded(each.name)
        )
        if len(named_like_digikey) > 1:
            return DigiKeySupplierResolution(
                None,
                None,
                problem=(
                    f'{len(named_like_digikey)} supplier companies are named like {supplier_name} '
                    f'({", ".join(each.name for each in named_like_digikey)}). Choose the {supplier_name} supplier company '
                    'in Admin Center > Plugins > BinGoblin.'
                ),
                unclear_between=named_like_digikey,
            )
        if named_like_digikey:
            return DigiKeySupplierResolution(named_like_digikey[0], 'name')
        return DigiKeySupplierResolution(None, None)

    def remembered_manufacturer_choice(self, digikey_manufacturer_id: int) -> RememberedManufacturerChoice | None:
        return self.remembered_choices.choice_for(digikey_manufacturer_id)

    def remember_manufacturer_choice(self, choice: RememberedManufacturerChoice) -> None:
        self.remembered_choices.remember(choice)

    def forget_manufacturer_choice(self, digikey_manufacturer_id: int) -> bool:
        return self.remembered_choices.forget(digikey_manufacturer_id)
