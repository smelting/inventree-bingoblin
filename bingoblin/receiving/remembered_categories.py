"""Remembered part-category choices: which InvenTree category the user picked for each DigiKey category.

They live in this plugin's PluginConfig.metadata under REMEMBERED_CATEGORIES_METADATA_KEY, next to (and independent of)
the remembered manufacturer choices, as {"<DigiKey category id>": {category_id, digikey_category_name,
chosen_by_username, chosen_at}}. Every write is a read-modify-write of that one key inside a transaction holding a
select_for_update lock on the PluginConfig row, and updates only the metadata column.

LCSC choices are a separate store under their own key (suppliers/supplier_profiles.py), keyed by LCSC's catalogId;
the "digikey_" field names stand for the supplier whose category it is.
"""

from django.db import transaction
from django.utils import timezone

from part.models import PartCategory
from plugin.models import PluginConfig

from ..scanner.scanned_label import Supplier
from ..suppliers.supplier_profiles import profile_of

REMEMBERED_CATEGORIES_METADATA_KEY = 'remembered_categories'


def category_json(category: PartCategory) -> dict:
    return {
        'category_id': category.pk,
        'pathstring': category.pathstring,
        'structural': bool(category.structural),
    }


class RememberedCategoryChoices:
    """DigiKey category id -> InvenTree PartCategory choices stored on the PluginConfig row of plugin_slug."""

    def __init__(self, plugin_slug: str, supplier: Supplier = Supplier.DIGIKEY):
        """supplier picks the store: its ids are that supplier's (supplier_profiles.py names each one's key)."""
        self.plugin_slug = plugin_slug
        self.supplier = supplier
        self.metadata_key = profile_of(supplier).remembered_categories_metadata_key

    def _stored_from(self, plugin_config: PluginConfig | None) -> dict:
        if plugin_config is None:
            return {}
        stored = (plugin_config.metadata or {}).get(self.metadata_key, {})
        return stored if isinstance(stored, dict) else {}

    @staticmethod
    def _stored_category_id(entry: object) -> int | None:
        category_id = entry.get('category_id') if isinstance(entry, dict) else None
        return None if isinstance(category_id, bool) or not isinstance(category_id, int) else category_id

    def _write_stored(self, plugin_config: PluginConfig, stored: dict) -> None:
        metadata = dict(plugin_config.metadata or {})
        metadata[self.metadata_key] = stored
        PluginConfig.objects.filter(pk=plugin_config.pk).update(metadata=metadata)

    def _read_stored(self) -> dict:
        return self._stored_from(PluginConfig.objects.filter(key=self.plugin_slug).first())

    def usable_category_for(self, digikey_category_id: int) -> PartCategory | None:
        """The remembered category when it still exists and is not structural; otherwise the stale entry is dropped."""
        key = str(digikey_category_id)
        if key not in self._read_stored():
            return None
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().filter(key=self.plugin_slug).first()
            stored = dict(self._stored_from(plugin_config))
            if key not in stored:
                return None
            category_id = self._stored_category_id(stored[key])
            category = PartCategory.objects.filter(pk=category_id).first() if category_id is not None else None
            if category is not None and not category.structural:
                return category
            del stored[key]
            self._write_stored(plugin_config, stored)
            return None

    def remember(self, digikey_category_id: int, digikey_category_name: str, category: PartCategory, user) -> None:
        """Overwrites any earlier choice for that DigiKey category."""
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().get(key=self.plugin_slug)
            stored = dict(self._stored_from(plugin_config))
            stored[str(digikey_category_id)] = {
                'category_id': category.pk,
                'digikey_category_name': digikey_category_name,
                'chosen_by_username': user.get_username() if user is not None else None,
                'chosen_at': timezone.now().isoformat(),
            }
            self._write_stored(plugin_config, stored)

    def listing(self) -> list[dict]:
        """Every well-formed entry by DigiKey category id; category is null when deleted, with category_is_usable."""
        stored = self._read_stored()
        entries = {int(key): value for key, value in stored.items() if str(key).isdigit() and isinstance(value, dict)}
        category_ids = {self._stored_category_id(value) for value in entries.values()} - {None}
        categories = PartCategory.objects.in_bulk(category_ids)
        listing = []
        for digikey_category_id in sorted(entries):
            entry = entries[digikey_category_id]
            category = categories.get(self._stored_category_id(entry))
            listing.append(
                {
                    'digikey_category_id': digikey_category_id,
                    'digikey_category_name': str(entry.get('digikey_category_name') or ''),
                    'category': category_json(category) if category else None,
                    'category_is_usable': bool(category and not category.structural),
                    'chosen_by_username': entry.get('chosen_by_username'),
                    'chosen_at': str(entry.get('chosen_at') or ''),
                }
            )
        return listing

    def forget(self, digikey_category_id: int) -> bool:
        """True when a choice was stored for that id."""
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().filter(key=self.plugin_slug).first()
            stored = dict(self._stored_from(plugin_config))
            if stored.pop(str(digikey_category_id), None) is None:
                return False
            self._write_stored(plugin_config, stored)
            return True
