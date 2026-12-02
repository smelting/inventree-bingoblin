"""Merged parameter templates: "this duplicate template's name means that canonical template", remembered per merge.

A merge (receiving/duplicate_parameter_templates.py) moves the parts' values from a duplicate template (LCSC's
"Package") to its canonical one ("Package / Case") and records it here, in this plugin's PluginConfig.metadata under
MERGED_PARAMETER_TEMPLATES_METADATA_KEY, keyed by the duplicate's comparable name (trimmed, case-insensitive):
{duplicate_name, duplicate_template_id, canonical_template_id, canonical_name, merged_by_username, merged_at,
moved_count, removed_count, conflict_count, history}. history lists every merge of that name (newest last) with the
same who / when / counts, so the record is also the audit trail. Writes are read-modify-write of that key under a
select_for_update lock on the PluginConfig row, updating only the metadata column.

What a record does afterwards (receiving/parameter_template_matching.py): a supplier parameter named like the duplicate
fills the canonical template, never the duplicate (resolution merged_name), and both templates count as one quantity.
A record whose canonical template is gone, disabled or no longer for parts does nothing; forget removes a record.
"""

from django.db import transaction
from django.utils import timezone

from common.models import ParameterTemplate
from plugin.models import PluginConfig

from ..starter_categories.starter_tree import comparable_supplier_name
from .remembered_parameter_mappings import part_parameter_templates

MERGED_PARAMETER_TEMPLATES_METADATA_KEY = 'merged_parameter_templates'


def _whole_number_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class MergedParameterTemplates:
    """The merge records stored on the PluginConfig row of plugin_slug."""

    def __init__(self, plugin_slug: str):
        self.plugin_slug = plugin_slug

    @staticmethod
    def _stored_from(plugin_config: PluginConfig | None) -> dict:
        if plugin_config is None:
            return {}
        stored = (plugin_config.metadata or {}).get(MERGED_PARAMETER_TEMPLATES_METADATA_KEY, {})
        return stored if isinstance(stored, dict) else {}

    def _read_stored(self) -> dict:
        return self._stored_from(PluginConfig.objects.filter(key=self.plugin_slug).first())

    @staticmethod
    def _write_stored(plugin_config: PluginConfig, stored: dict) -> None:
        metadata = dict(plugin_config.metadata or {})
        metadata[MERGED_PARAMETER_TEMPLATES_METADATA_KEY] = stored
        PluginConfig.objects.filter(pk=plugin_config.pk).update(metadata=metadata)

    def canonical_template_ids_by_merged_name(self) -> dict[str, int]:
        """Comparable duplicate name -> canonical template id, for every well-formed record."""
        return {
            comparable_supplier_name(key): template_id
            for key, entry in self._read_stored().items()
            if isinstance(entry, dict)
            and (template_id := _whole_number_or_none(entry.get('canonical_template_id'))) is not None
        }

    def record(
        self,
        duplicate_template: ParameterTemplate,
        canonical_template: ParameterTemplate,
        user,
        *,
        moved_count: int,
        removed_count: int,
        conflict_count: int,
    ) -> dict:
        """Stores (or updates) the record of duplicate_template's name and returns it."""
        merge = {
            'merged_by_username': user.get_username() if user is not None else None,
            'merged_at': timezone.now().isoformat(),
            'moved_count': moved_count,
            'removed_count': removed_count,
            'conflict_count': conflict_count,
        }
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().get(key=self.plugin_slug)
            stored = dict(self._stored_from(plugin_config))
            key = comparable_supplier_name(duplicate_template.name)
            earlier = stored.get(key) if isinstance(stored.get(key), dict) else {}
            history = [each for each in earlier.get('history') or [] if isinstance(each, dict)]
            stored[key] = {
                'duplicate_name': duplicate_template.name,
                'duplicate_template_id': duplicate_template.pk,
                'canonical_template_id': canonical_template.pk,
                'canonical_name': canonical_template.name,
                **merge,
                'history': [*history, {**merge, 'canonical_template_id': canonical_template.pk}],
            }
            self._write_stored(plugin_config, stored)
            return stored[key]

    def listing(self) -> list[dict]:
        """Every well-formed record, by duplicate name; canonical_is_usable says whether its canonical template still
        exists, is enabled and is for parts."""
        records = {
            key: entry
            for key, entry in self._read_stored().items()
            if isinstance(entry, dict) and _whole_number_or_none(entry.get('canonical_template_id')) is not None
        }
        usable_ids = set(
            part_parameter_templates()
            .filter(pk__in={entry['canonical_template_id'] for entry in records.values()})
            .values_list('pk', flat=True)
        )
        return [
            {
                'duplicate_name': str(entry.get('duplicate_name') or key),
                'duplicate_template_id': _whole_number_or_none(entry.get('duplicate_template_id')),
                'canonical_template_id': entry['canonical_template_id'],
                'canonical_name': str(entry.get('canonical_name') or ''),
                'canonical_is_usable': entry['canonical_template_id'] in usable_ids,
                'merged_by_username': entry.get('merged_by_username'),
                'merged_at': str(entry.get('merged_at') or ''),
                'moved_count': _whole_number_or_none(entry.get('moved_count')) or 0,
                'removed_count': _whole_number_or_none(entry.get('removed_count')) or 0,
                'conflict_count': _whole_number_or_none(entry.get('conflict_count')) or 0,
            }
            for key, entry in sorted(records.items())
        ]

    def forget(self, duplicate_name: str) -> bool:
        """True when a record was stored for that name."""
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().filter(key=self.plugin_slug).first()
            stored = dict(self._stored_from(plugin_config))
            if stored.pop(comparable_supplier_name(duplicate_name), None) is None:
                return False
            self._write_stored(plugin_config, stored)
            return True
