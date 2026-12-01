"""Remembered parameter mappings: which InvenTree parameter template a DigiKey parameter fills, or that it is skipped.

A DigiKey parameter whose name matches no template exactly is mapped once by the user on the receive card; the pick is
remembered when that receive commits, keyed by DigiKey's ParameterId (stable across products, unlike the parameter's
text). The mappings live in this plugin's PluginConfig.metadata under REMEMBERED_PARAMETER_MAPPINGS_METADATA_KEY as
{"<ParameterId>": {parameter_template_id (null = skip it always), digikey_parameter_name, chosen_by_username,
chosen_at}}. Every write is a read-modify-write of that one key inside a transaction holding a select_for_update lock
on the PluginConfig row, and updates only the metadata column (as receiving/remembered_categories.py does).

LCSC mappings are a separate store under their own key (suppliers/supplier_profiles.py), keyed by LCSC's parameter
id (the number in its paramCode); the "digikey_" field names stand for the supplier whose parameter it is.

A mapping to a template is usable only while that template exists, is enabled and is offered for parts (its model
type is Part, or none); usable_mappings_for drops every other one when it is next needed.
"""

from dataclasses import dataclass

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from common.models import ParameterTemplate
from part.models import Part
from plugin.models import PluginConfig

from ..scanner.scanned_label import Supplier
from ..suppliers.supplier_profiles import profile_of

REMEMBERED_PARAMETER_MAPPINGS_METADATA_KEY = 'remembered_parameter_mappings'


def part_parameter_templates():
    """The templates a part parameter may use: enabled, with model type Part or none (none applies to every model)."""
    part_content_type = ContentType.objects.get_for_model(Part)
    return ParameterTemplate.objects.filter(enabled=True).filter(
        Q(model_type__isnull=True) | Q(model_type=part_content_type)
    )


def parameter_template_json(template: ParameterTemplate) -> dict:
    """choices are the allowed values (comma-separated choices or the active selection list entries); [] = any."""
    return {
        'parameter_template_id': template.pk,
        'name': template.name,
        'units': template.units or '',
        'description': template.description or '',
        'checkbox': bool(template.checkbox),
        'choices': list(template.get_choices()),
        'model_type': template.model_type.model if template.model_type_id else None,
    }


@dataclass(frozen=True)
class RememberedParameterMapping:
    """template None means the user chose to skip this DigiKey parameter always; entry is its listing() row."""

    digikey_parameter_id: int
    template: ParameterTemplate | None
    entry: dict

    @property
    def skips(self) -> bool:
        return self.template is None


class RememberedParameterMappings:
    """DigiKey ParameterId -> InvenTree ParameterTemplate (or skip) stored on the PluginConfig row of plugin_slug."""

    def __init__(self, plugin_slug: str, supplier: Supplier = Supplier.DIGIKEY):
        """supplier picks the store: its ids are that supplier's (supplier_profiles.py names each one's key)."""
        self.plugin_slug = plugin_slug
        self.supplier = supplier
        self.metadata_key = profile_of(supplier).remembered_parameter_mappings_metadata_key

    def _stored_from(self, plugin_config: PluginConfig | None) -> dict:
        if plugin_config is None:
            return {}
        stored = (plugin_config.metadata or {}).get(self.metadata_key, {})
        return stored if isinstance(stored, dict) else {}

    @staticmethod
    def _stored_template_id(entry: object) -> int | None:
        template_id = entry.get('parameter_template_id') if isinstance(entry, dict) else None
        return None if isinstance(template_id, bool) or not isinstance(template_id, int) else template_id

    @staticmethod
    def _well_formed(entry: object) -> bool:
        return isinstance(entry, dict) and (
            entry.get('parameter_template_id') is None
            or RememberedParameterMappings._stored_template_id(entry) is not None
        )

    def _write_stored(self, plugin_config: PluginConfig, stored: dict) -> None:
        metadata = dict(plugin_config.metadata or {})
        metadata[self.metadata_key] = stored
        PluginConfig.objects.filter(pk=plugin_config.pk).update(metadata=metadata)

    def _read_stored(self) -> dict:
        return self._stored_from(PluginConfig.objects.filter(key=self.plugin_slug).first())

    @staticmethod
    def _entry_json(digikey_parameter_id: int, entry: dict, template: ParameterTemplate | None) -> dict:
        skip = entry.get('parameter_template_id') is None
        return {
            'digikey_parameter_id': digikey_parameter_id,
            'digikey_parameter_name': str(entry.get('digikey_parameter_name') or ''),
            'skip': skip,
            'template': parameter_template_json(template) if template is not None else None,
            'template_is_usable': skip or template is not None,
            'chosen_by_username': entry.get('chosen_by_username'),
            'chosen_at': str(entry.get('chosen_at') or ''),
        }

    def usable_mappings_for(self, digikey_parameter_ids) -> dict[int, RememberedParameterMapping]:
        """The remembered mapping of each id that has a usable one; mappings to a template that was deleted, disabled
        or is no longer offered for parts (and malformed entries) among those ids are dropped."""
        wanted_keys = {str(each) for each in digikey_parameter_ids}
        if not wanted_keys & set(self._read_stored()):
            return {}
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().filter(key=self.plugin_slug).first()
            stored = dict(self._stored_from(plugin_config))
            present = {key: stored[key] for key in wanted_keys if key in stored}
            template_ids = {self._stored_template_id(entry) for entry in present.values()} - {None}
            usable_templates = part_parameter_templates().in_bulk(template_ids)
            usable: dict[int, RememberedParameterMapping] = {}
            stale_keys = []
            for key, entry in present.items():
                template = usable_templates.get(self._stored_template_id(entry))
                maps_to_a_missing_template = entry.get('parameter_template_id') is not None and template is None
                if not self._well_formed(entry) or maps_to_a_missing_template:
                    stale_keys.append(key)
                    continue
                digikey_parameter_id = int(key)
                usable[digikey_parameter_id] = RememberedParameterMapping(
                    digikey_parameter_id, template, self._entry_json(digikey_parameter_id, entry, template)
                )
            if stale_keys:
                for key in stale_keys:
                    del stored[key]
                self._write_stored(plugin_config, stored)
            return usable

    def remember(
        self, digikey_parameter_id: int, digikey_parameter_name: str, template: ParameterTemplate | None, user
    ) -> None:
        """Overwrites any earlier mapping of that DigiKey parameter; template None remembers "skip it always"."""
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().get(key=self.plugin_slug)
            stored = dict(self._stored_from(plugin_config))
            stored[str(digikey_parameter_id)] = {
                'parameter_template_id': template.pk if template is not None else None,
                'digikey_parameter_name': digikey_parameter_name,
                'chosen_by_username': user.get_username() if user is not None else None,
                'chosen_at': timezone.now().isoformat(),
            }
            self._write_stored(plugin_config, stored)

    def listing(self) -> list[dict]:
        """Every well-formed mapping by DigiKey ParameterId; template is null for a skip and for a template that is
        gone, disabled or no longer for parts, and template_is_usable says which."""
        stored = self._read_stored()
        entries = {
            int(key): value for key, value in stored.items() if str(key).isdigit() and self._well_formed(value)
        }
        template_ids = {self._stored_template_id(value) for value in entries.values()} - {None}
        usable_templates = part_parameter_templates().in_bulk(template_ids)
        return [
            self._entry_json(
                digikey_parameter_id,
                entries[digikey_parameter_id],
                usable_templates.get(self._stored_template_id(entries[digikey_parameter_id])),
            )
            for digikey_parameter_id in sorted(entries)
        ]

    def forget(self, digikey_parameter_id: int) -> bool:
        """True when a mapping was stored for that id."""
        with transaction.atomic():
            plugin_config = PluginConfig.objects.select_for_update().filter(key=self.plugin_slug).first()
            stored = dict(self._stored_from(plugin_config))
            if stored.pop(str(digikey_parameter_id), None) is None:
                return False
            self._write_stored(plugin_config, stored)
            return True
