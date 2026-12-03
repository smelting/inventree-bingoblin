"""DigiKey as a second source for the category parameters that an LCSC or Mouser bag's own supplier left empty.

When: only for a bag whose supplier is not DigiKey, only for the category templates nothing else filled
(category_parameters.py asks only then), only with DigiKey credentials set, and only while DigiKey's last reported
daily quota keeps DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE requests for identifying DigiKey bags. A search answered from
the client's keyword search cache (DigiKeyApiClient.cached_keyword_search) spends nothing, so a re-scan of the same
part never asks twice within the hour.

Identity, never fuzzy: one keyword search for the exact manufacturer part number. A product counts only when
- its ManufacturerProductNumber is exactly that MPN (both trimmed), and
- its manufacturer is the same company: DigiKey's manufacturer name is exactly the supplier's (trimmed), or it
  resolves to the InvenTree company the supplier's manufacturer resolved to, as a DigiKey bag's manufacturer would
  resolve (the one InvenTree manufacturer with exactly DigiKey's name, else the remembered DigiKey manufacturer pick
  for its id).
A search page that does not hold every product DigiKey found is refused rather than guessed from. Several products
that count (packaging variants DigiKey lists apart) give a template a value only when every one of them gives the same
stored value.

Values: DigiKey's parameters are matched to templates and turned into stored text exactly as for a DigiKey bag
(part_parameters.py, with DigiKey's starter aliases and DigiKey's remembered mappings), with the wanted templates as
the category: a DigiKey parameter fills a wanted template of its quantity before any other template. Only parameters are taken: the
part's name, manufacturer, MPN and supplier parts never come from here, and no DigiKey supplier part is created.

Every way it can end is a DigiKeyFallbackStatus with a one-line message for the card; none of them blocks the receive.
"""

from dataclasses import dataclass, field
from enum import StrEnum

from common.models import ParameterTemplate

from ..scanner.scanned_label import Supplier
from ..suppliers.digikey_api.client_provider import DigiKeyClientProvider
from ..suppliers.digikey_api.credentials import DigiKeyCredentials
from ..suppliers.digikey_api.errors import DigiKeyApiError, DigiKeyRateLimitedError
from ..suppliers.digikey_api.identity_check import exact_manufacturer_part_number_matches
from ..suppliers.digikey_api.products import DigiKeyManufacturer, DigiKeyProduct
from ..suppliers.digikey_api.rate_limit import DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE
from .django_catalog import DjangoInventreeCatalog, RememberedManufacturerChoices
from .inventree_catalog import InventreeCatalog
from .part_parameters import part_parameter_plan_for
from .remembered_parameter_mappings import RememberedParameterMappings


class DigiKeyFallbackStatus(StrEnum):
    NOT_NEEDED = 'not_needed'
    FILLED = 'filled'
    NO_VALUES = 'no_values'
    NO_CREDENTIALS = 'no_credentials'
    QUOTA_LOW = 'quota_low'
    NO_EXACT_MATCH = 'no_exact_match'
    FAILED = 'failed'


@dataclass(frozen=True)
class DigiKeyFallbackValue:
    """value is the stored text, as a DigiKey bag of the part would store it; digikey_parameter_name is DigiKey's
    ParameterText it came from."""

    parameter_template_id: int
    value: str
    digikey_parameter_name: str


@dataclass(frozen=True)
class DigiKeyFallbackResult:
    status: DigiKeyFallbackStatus
    message: str | None = None
    values_by_template_id: dict[int, DigiKeyFallbackValue] = field(default_factory=dict)

    @property
    def asked(self) -> bool:
        return self.status is not DigiKeyFallbackStatus.NOT_NEEDED


NOT_NEEDED = DigiKeyFallbackResult(DigiKeyFallbackStatus.NOT_NEEDED)


def _trimmed(text: str | None) -> str:
    return (text or '').strip()


def digikey_manufacturer_is_same_company(
    digikey_manufacturer: DigiKeyManufacturer,
    supplier_manufacturer_name: str,
    inventree_manufacturer_company_id: int | None,
    digikey_catalog: InventreeCatalog,
) -> bool:
    """Exact trimmed name equality with the supplier's manufacturer, else DigiKey's manufacturer resolves (exact
    InvenTree name, else the remembered DigiKey pick) to inventree_manufacturer_company_id; never a similar name."""
    digikey_name = _trimmed(digikey_manufacturer.name)
    if digikey_name and digikey_name == _trimmed(supplier_manufacturer_name):
        return True
    if inventree_manufacturer_company_id is None:
        return False
    exact_name_matches = [each for each in digikey_catalog.manufacturers() if _trimmed(each.name) == digikey_name]
    if exact_name_matches:
        return len(exact_name_matches) == 1 and exact_name_matches[0].company_id == inventree_manufacturer_company_id
    remembered = digikey_catalog.remembered_manufacturer_choice(digikey_manufacturer.manufacturer_id)
    return remembered is not None and remembered.company_id == inventree_manufacturer_company_id


def _stored_values_by_template_id(
    product: DigiKeyProduct, wanted_template_ids: set[int], digikey_mappings: RememberedParameterMappings
) -> dict[int, DigiKeyFallbackValue]:
    plan = part_parameter_plan_for(
        product.parameters,
        (),
        digikey_mappings,
        may_write_part_parameters=True,
        category_template_ids=frozenset(wanted_template_ids),
    )
    return {
        entry.template.pk: DigiKeyFallbackValue(entry.template.pk, entry.value, entry.digikey_parameter.parameter_text)
        for entry in plan.entries
        if entry.will_fill and entry.template.pk in wanted_template_ids
    }


def values_every_product_agrees_on(
    products: tuple[DigiKeyProduct, ...], wanted_template_ids: set[int], digikey_mappings: RememberedParameterMappings
) -> tuple[dict[int, DigiKeyFallbackValue], tuple[int, ...]]:
    """(the values every product gives alike, the template ids some product gives and the others give otherwise)."""
    per_product = [_stored_values_by_template_id(each, wanted_template_ids, digikey_mappings) for each in products]
    offered_ids = sorted({template_id for values in per_product for template_id in values})
    agreed, disagreeing = {}, []
    for template_id in offered_ids:
        values = [each.get(template_id) for each in per_product]
        if all(value is not None and value.value == values[0].value for value in values):
            agreed[template_id] = values[0]
        else:
            disagreeing.append(template_id)
    return agreed, tuple(disagreeing)


class DigiKeyParameterFallback:
    """digikey_catalog resolves DigiKey manufacturers (DigiKey's remembered manufacturer picks); digikey_mappings are
    DigiKey's remembered parameter mappings. credentials None means none are set."""

    def __init__(
        self,
        credentials: DigiKeyCredentials | None,
        client_provider: DigiKeyClientProvider,
        digikey_catalog: InventreeCatalog,
        digikey_mappings: RememberedParameterMappings,
    ):
        self.credentials = credentials
        self.client_provider = client_provider
        self.digikey_catalog = digikey_catalog
        self.digikey_mappings = digikey_mappings

    def values_for(
        self,
        *,
        supplier: Supplier,
        manufacturer_part_number: str,
        supplier_manufacturer_name: str,
        inventree_manufacturer_company_id: int | None,
        wanted_templates: tuple[ParameterTemplate, ...],
    ) -> DigiKeyFallbackResult:
        mpn = _trimmed(manufacturer_part_number)
        if supplier is Supplier.DIGIKEY or not wanted_templates or not mpn:
            return NOT_NEEDED
        if self.credentials is None:
            return DigiKeyFallbackResult(
                DigiKeyFallbackStatus.NO_CREDENTIALS,
                'DigiKey was not asked for the missing values: no DigiKey credentials are set in the plugin settings.',
            )
        client = self.client_provider.client_for(self.credentials)
        lookup = client.cached_keyword_search_or_none(mpn)
        if lookup is None:
            daily_remaining = client.last_rate_limit.daily_remaining if client.last_rate_limit else None
            if daily_remaining is not None and daily_remaining < DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE:
                return DigiKeyFallbackResult(
                    DigiKeyFallbackStatus.QUOTA_LOW,
                    f'DigiKey was not asked for the missing values: only {daily_remaining} DigiKey requests are left '
                    'today, kept for identifying DigiKey bags.',
                )
            try:
                lookup = client.cached_keyword_search(mpn)
            except DigiKeyRateLimitedError:
                return DigiKeyFallbackResult(
                    DigiKeyFallbackStatus.QUOTA_LOW,
                    'DigiKey was not asked for the missing values: DigiKey\'s rate limit is reached for now.',
                )
            except DigiKeyApiError as error:
                return DigiKeyFallbackResult(
                    DigiKeyFallbackStatus.FAILED, f'DigiKey could not be asked for the missing values: {error}'
                )
        return self._values_from_search(
            lookup.result, mpn, supplier_manufacturer_name, inventree_manufacturer_company_id, wanted_templates
        )

    def _values_from_search(
        self, search_result, mpn, supplier_manufacturer_name, inventree_manufacturer_company_id, wanted_templates
    ) -> DigiKeyFallbackResult:
        if search_result.is_truncated:
            return DigiKeyFallbackResult(
                DigiKeyFallbackStatus.NO_EXACT_MATCH,
                f'DigiKey found more products for "{mpn}" than one answer holds, so it filled nothing.',
            )
        exact_mpn = exact_manufacturer_part_number_matches(mpn, search_result)
        same_company = tuple(
            each
            for each in exact_mpn
            if digikey_manufacturer_is_same_company(
                each.manufacturer, supplier_manufacturer_name, inventree_manufacturer_company_id, self.digikey_catalog
            )
        )
        if not same_company:
            other_names = sorted({_trimmed(each.manufacturer.name) for each in exact_mpn})
            return DigiKeyFallbackResult(
                DigiKeyFallbackStatus.NO_EXACT_MATCH,
                f'DigiKey lists "{mpn}" only by {", ".join(other_names)}, not by {supplier_manufacturer_name}, so it '
                'filled nothing.'
                if other_names
                else f'DigiKey has no part numbered exactly "{mpn}", so it filled nothing.',
            )
        templates_by_id = {each.pk: each for each in wanted_templates}
        agreed, disagreeing = values_every_product_agrees_on(same_company, set(templates_by_id), self.digikey_mappings)
        disagreement_text = (
            f' Its listings disagree on {", ".join(templates_by_id[each].name for each in disagreeing)}, so '
            f'{"that is" if len(disagreeing) == 1 else "those are"} left to you.'
            if disagreeing
            else ''
        )
        manufacturer_name = _trimmed(same_company[0].manufacturer.name)
        if not agreed:
            return DigiKeyFallbackResult(
                DigiKeyFallbackStatus.NO_VALUES,
                f'DigiKey lists "{mpn}" by {manufacturer_name} but has no value for the missing parameters.'
                + disagreement_text,
            )
        return DigiKeyFallbackResult(
            DigiKeyFallbackStatus.FILLED,
            f'DigiKey filled {len(agreed)} of {len(wanted_templates)} missing parameter'
            f'{"" if len(wanted_templates) == 1 else "s"} from its listing of "{mpn}" by {manufacturer_name}.'
            + disagreement_text,
            agreed,
        )


def digikey_parameter_fallback_for_plugin(plugin) -> DigiKeyParameterFallback:
    """With the plugin's DigiKey credentials and DigiKey's own remembered manufacturer picks and parameter mappings."""
    return DigiKeyParameterFallback(
        plugin.digikey_credentials(),
        plugin.digikey_client_provider(),
        DjangoInventreeCatalog(
            RememberedManufacturerChoices(plugin.SLUG, Supplier.DIGIKEY), plugin.supplier_company_setting(Supplier.DIGIKEY)
        ),
        RememberedParameterMappings(plugin.SLUG, Supplier.DIGIKEY),
    )


def digikey_fallback_asker(
    plugin,
    *,
    supplier: Supplier,
    manufacturer_part_number: str,
    supplier_manufacturer_name: str,
    inventree_manufacturer_company_id: int | None,
):
    """The callable category_parameter_plan_for asks with the templates nothing else fills."""
    fallback = digikey_parameter_fallback_for_plugin(plugin)

    def values_for_templates(wanted_templates: tuple[ParameterTemplate, ...]) -> DigiKeyFallbackResult:
        return fallback.values_for(
            supplier=supplier,
            manufacturer_part_number=manufacturer_part_number,
            supplier_manufacturer_name=supplier_manufacturer_name,
            inventree_manufacturer_company_id=inventree_manufacturer_company_id,
            wanted_templates=wanted_templates,
        )

    return values_for_templates
