"""POST /identify/ without Django: from the server's own decode of a label to one IdentifyOutcome.

Checks run in this order, the first that stops the scan deciding the outcome: garbled scan, a supplier BinGoblin does
not identify, the supplier's lookup being impossible (no DigiKey credentials, LCSC or Mouser lookups switched off, no
Mouser API key), the
supplier's lookup (errors become distinct outcomes, never exceptions), label-versus-supplier identity (blocking until
the user resolved every conflict explicitly), then matching to InvenTree. Every follow-up answer the user sends,
conflict resolutions included, is re-validated against a fresh lookup.

DigiKey, LCSC and Mouser labels take the same path after their lookup: every lookup gives a LabelLookupResult whose
product says which supplier answered (suppliers/lcsc_api/label_lookup.py, suppliers/mouser_api/label_lookup.py). A
Mouser label's 1V manufacturer name goes into the matching as well (inventree_matching.py), which must agree with
Mouser's manufacturer.

A TI 2D label (BarcodeFormat.TI_2D_LABEL) is a DigiKey label without a DigiKey part number: it is looked up by its
TI part number (1P) with manufacturer Texas Instruments (suppliers/digikey_api/ti_label_lookup.py). No exact match is
TI_NO_DIGIKEY_MATCH and nothing is received; DigiKey's daily reserve refusing the search is DIGIKEY_RATE_LIMITED.

A typed manufacturer part number (BarcodeFormat.MPN_SEARCH) is looked up by receiving/mpn_search.py instead: every
configured supplier is searched, the user picks the manufacturer and the data source, and the request then carries the
search report (mpn_search) and a label naming the data source's supplier. Its matching never looks at supplier parts.
"""

import logging
from dataclasses import dataclass, replace
from enum import StrEnum

from ..scanner.scanned_label import BarcodeFormat, ScannedLabel, Supplier
from ..suppliers.digikey_api.client_provider import DigiKeyClientProvider
from ..suppliers.digikey_api.credentials import DigiKeyCredentials
from ..suppliers.digikey_api.errors import (
    DigiKeyApiError,
    DigiKeyAuthenticationError,
    DigiKeyMalformedResponseError,
    DigiKeyRateLimitedError,
    DigiKeyRequestRejectedError,
    DigiKeyServerError,
    DigiKeyTransportError,
)
from ..suppliers.digikey_api.conflict_resolution import RequestedConflictResolution
from ..suppliers.digikey_api.identity_check import label_identity_claim_from_scanned_label
from ..suppliers.digikey_api.label_lookup import (
    LabelLookupOutcome,
    LabelLookupRequest,
    LabelLookupResult,
    look_up_label_with_digikey,
)
from ..suppliers.digikey_api.rate_limit import RateLimitStatus
from ..suppliers.digikey_api.ti_label_lookup import TiLookupKeptInReserveError, look_up_ti_label_with_digikey
from ..suppliers.lcsc_api.client import LcscApiClient
from ..suppliers.lcsc_api.errors import (
    LcscApiError,
    LcscMalformedResponseError,
    LcscRateLimitedError,
    LcscServerError,
    LcscTransportError,
)
from ..suppliers.lcsc_api.label_lookup import look_up_label_with_lcsc
from ..suppliers.mouser_api.client import MouserLookupClient
from ..suppliers.mouser_api.errors import (
    MouserApiError,
    MouserApiKeyNotSetError,
    MouserAuthenticationError,
    MouserMalformedResponseError,
    MouserRateLimitedError,
    MouserRequestRejectedError,
    MouserServerError,
    MouserTransportError,
)
from ..suppliers.mouser_api.label_lookup import look_up_label_with_mouser
from ..suppliers.mouser_api.products import mouser_name_id
from .inventree_catalog import InventreeCatalog
from .inventree_matching import (
    InventreeMatch,
    InventreeMatchOutcome,
    ManufacturerChoice,
    VerifiedComponent,
    match_component_to_inventree,
)
from .mpn_search_report import MpnSearchReport

logger = logging.getLogger('bingoblin')

CREDENTIALS_NOT_SET_MESSAGE = (
    'DigiKey API credentials are not set — add them in Admin Center > Plugins > BinGoblin'
)
LCSC_LOOKUPS_OFF_MESSAGE = (
    'LCSC lookups are switched off in Admin Center > Plugins > BinGoblin, so this LCSC bag cannot be identified.'
)
MOUSER_LOOKUPS_OFF_MESSAGE = (
    'Mouser lookups are switched off in Admin Center > Plugins > BinGoblin, so this Mouser bag cannot be identified.'
)
TI_CREDENTIALS_NOT_SET_MESSAGE = (
    'A TI label is received as a DigiKey part, found by its TI part number, but DigiKey API credentials are not set — '
    'add them in Admin Center > Plugins > BinGoblin'
)
MOUSER_API_KEY_NOT_SET_MESSAGE = (
    'The Mouser Search API key is not set — add it in Admin Center > Plugins > BinGoblin'
)


class IdentifyOutcome(StrEnum):
    REFUSED_GARBLED_SCAN = 'refused_garbled_scan'
    NOTHING_TO_LOOK_UP = 'nothing_to_look_up'
    SUPPLIER_NOT_SUPPORTED = 'supplier_not_supported'
    CREDENTIALS_NOT_SET = 'credentials_not_set'
    DIGIKEY_AUTHENTICATION_FAILED = 'digikey_authentication_failed'
    DIGIKEY_RATE_LIMITED = 'digikey_rate_limited'
    DIGIKEY_UNREACHABLE = 'digikey_unreachable'
    DIGIKEY_SERVER_ERROR = 'digikey_server_error'
    DIGIKEY_REQUEST_REJECTED = 'digikey_request_rejected'
    DIGIKEY_MALFORMED_RESPONSE = 'digikey_malformed_response'
    DIGIKEY_NOT_FOUND = 'digikey_not_found'
    LCSC_LOOKUPS_OFF = 'lcsc_lookups_off'
    LCSC_RATE_LIMITED = 'lcsc_rate_limited'
    LCSC_UNREACHABLE = 'lcsc_unreachable'
    LCSC_SERVER_ERROR = 'lcsc_server_error'
    LCSC_MALFORMED_RESPONSE = 'lcsc_malformed_response'
    LCSC_NOT_FOUND = 'lcsc_not_found'
    MOUSER_LOOKUPS_OFF = 'mouser_lookups_off'
    MOUSER_API_KEY_NOT_SET = 'mouser_api_key_not_set'
    MOUSER_AUTHENTICATION_FAILED = 'mouser_authentication_failed'
    MOUSER_RATE_LIMITED = 'mouser_rate_limited'
    MOUSER_UNREACHABLE = 'mouser_unreachable'
    MOUSER_SERVER_ERROR = 'mouser_server_error'
    MOUSER_REQUEST_REJECTED = 'mouser_request_rejected'
    MOUSER_MALFORMED_RESPONSE = 'mouser_malformed_response'
    MOUSER_NOT_FOUND = 'mouser_not_found'
    CHOOSE_DIGIKEY_CANDIDATE = 'choose_digikey_candidate'
    TOO_MANY_MATCHES = 'too_many_matches'
    IDENTITY_CONFLICT = 'identity_conflict'
    DIGIKEY_SUPPLIER_COMPANY_UNCLEAR = 'digikey_supplier_company_unclear'
    INVENTREE_CONFLICT = 'inventree_conflict'
    CHOOSE_MANUFACTURER = 'choose_manufacturer'
    CHOOSE_EXISTING_PART = 'choose_existing_part'
    ADD_STOCK_TO_EXISTING_PART = 'add_stock_to_existing_part'
    NEW_PART = 'new_part'
    MPN_SEARCH_CHOOSE_MANUFACTURER = 'mpn_search_choose_manufacturer'
    MPN_SEARCH_NO_MATCH = 'mpn_search_no_match'
    TI_NO_DIGIKEY_MATCH = 'ti_no_digikey_match'


LOOKUP_OUTCOME_TO_IDENTIFY_OUTCOME = {
    LabelLookupOutcome.REFUSED_GARBLED_SCAN: IdentifyOutcome.REFUSED_GARBLED_SCAN,
    LabelLookupOutcome.NOTHING_TO_LOOK_UP: IdentifyOutcome.NOTHING_TO_LOOK_UP,
    LabelLookupOutcome.NOT_FOUND: IdentifyOutcome.DIGIKEY_NOT_FOUND,
    LabelLookupOutcome.CHOOSE_CANDIDATE: IdentifyOutcome.CHOOSE_DIGIKEY_CANDIDATE,
    LabelLookupOutcome.TOO_MANY_MATCHES: IdentifyOutcome.TOO_MANY_MATCHES,
    LabelLookupOutcome.CONFLICT: IdentifyOutcome.IDENTITY_CONFLICT,
}
MATCH_OUTCOME_TO_IDENTIFY_OUTCOME = {each: IdentifyOutcome(each.value) for each in InventreeMatchOutcome}
DIGIKEY_ERROR_OUTCOMES: tuple[tuple[type[DigiKeyApiError], IdentifyOutcome, str], ...] = (
    (
        DigiKeyAuthenticationError,
        IdentifyOutcome.DIGIKEY_AUTHENTICATION_FAILED,
        'DigiKey refused the plugin\'s credentials. Check the DigiKey client ID and secret in Admin Center > '
        'Plugins > BinGoblin, and that the DigiKey app is subscribed to Product Information v4.',
    ),
    (
        DigiKeyRateLimitedError,
        IdentifyOutcome.DIGIKEY_RATE_LIMITED,
        'DigiKey\'s request limit is reached. Wait and scan again.',
    ),
    (
        DigiKeyTransportError,
        IdentifyOutcome.DIGIKEY_UNREACHABLE,
        'DigiKey did not answer (network error or timeout). Check the server\'s internet connection and scan again.',
    ),
    (DigiKeyServerError, IdentifyOutcome.DIGIKEY_SERVER_ERROR, 'DigiKey had an internal error. Scan again later.'),
    (
        DigiKeyMalformedResponseError,
        IdentifyOutcome.DIGIKEY_MALFORMED_RESPONSE,
        'DigiKey answered with data the plugin cannot read, so nothing was verified.',
    ),
    (
        DigiKeyRequestRejectedError,
        IdentifyOutcome.DIGIKEY_REQUEST_REJECTED,
        'DigiKey rejected the lookup as invalid.',
    ),
    (DigiKeyApiError, IdentifyOutcome.DIGIKEY_SERVER_ERROR, 'The DigiKey lookup failed.'),
)
LCSC_ERROR_OUTCOMES: tuple[tuple[type[LcscApiError], IdentifyOutcome, str], ...] = (
    (LcscRateLimitedError, IdentifyOutcome.LCSC_RATE_LIMITED, 'Too many LCSC lookups in a short time. Wait and scan again.'),
    (
        LcscTransportError,
        IdentifyOutcome.LCSC_UNREACHABLE,
        'LCSC did not answer (network error or timeout). Check the server\'s internet connection and scan again.',
    ),
    (LcscServerError, IdentifyOutcome.LCSC_SERVER_ERROR, 'LCSC\'s lookup failed on LCSC\'s side. Scan again later.'),
    (
        LcscMalformedResponseError,
        IdentifyOutcome.LCSC_MALFORMED_RESPONSE,
        'LCSC answered with data the plugin cannot read (LCSC may have changed it), so nothing was verified.',
    ),
    (LcscApiError, IdentifyOutcome.LCSC_SERVER_ERROR, 'The LCSC lookup failed.'),
)

MOUSER_ERROR_OUTCOMES: tuple[tuple[type[MouserApiError], IdentifyOutcome, str], ...] = (
    (MouserApiKeyNotSetError, IdentifyOutcome.MOUSER_API_KEY_NOT_SET, MOUSER_API_KEY_NOT_SET_MESSAGE),
    (
        MouserAuthenticationError,
        IdentifyOutcome.MOUSER_AUTHENTICATION_FAILED,
        'Mouser refused the plugin\'s API key. Check the Mouser Search API key in Admin Center > Plugins > BinGoblin.',
    ),
    (
        MouserRateLimitedError,
        IdentifyOutcome.MOUSER_RATE_LIMITED,
        'Too many Mouser lookups (Mouser allows 30 a minute and 1,000 a day). Wait and scan again.',
    ),
    (
        MouserTransportError,
        IdentifyOutcome.MOUSER_UNREACHABLE,
        'Mouser did not answer (network error or timeout). Check the server\'s internet connection and scan again.',
    ),
    (MouserServerError, IdentifyOutcome.MOUSER_SERVER_ERROR, 'Mouser\'s lookup failed on Mouser\'s side. Scan again later.'),
    (
        MouserMalformedResponseError,
        IdentifyOutcome.MOUSER_MALFORMED_RESPONSE,
        'Mouser answered with data the plugin cannot read (Mouser may have changed it), so nothing was verified.',
    ),
    (MouserRequestRejectedError, IdentifyOutcome.MOUSER_REQUEST_REJECTED, 'Mouser rejected the lookup as invalid.'),
    (MouserApiError, IdentifyOutcome.MOUSER_SERVER_ERROR, 'The Mouser lookup failed.'),
)


@dataclass(frozen=True)
class ParameterTemplateChoice:
    """The user's pick for one DigiKey parameter (by ParameterId): an InvenTree parameter template's id, or None to
    skip it always (receiving/part_parameters.py)."""

    digikey_parameter_id: int
    parameter_template_id: int | None


@dataclass(frozen=True)
class IdentifyRequest:
    """label is the server's own decode; everything else is the user's follow-up answers, all re-validated.
    part_category_id is the category picked on the card, as sent; category_parameter_values are the values typed for
    the category's parameter templates as (template id, text), '' clearing a proposed value
    (receiving/category_parameters.py).

    The mpn_* answers belong to a manufacturer part number search: the manufacturer group picked, the product whose
    data fills the card, a manufacturer typed by hand when no supplier knows the MPN, and the supplier parts ticked to
    be added. mpn_search is the server's own search report, set by receiving/mpn_search.py, never by the client."""

    label: ScannedLabel
    typed_manufacturer_part_number: str | None = None
    digikey_candidate_key: str | None = None
    narrow_by_manufacturer_name: str | None = None
    manufacturer_choice: ManufacturerChoice | None = None
    manufacturer_part_choice: int | None = None
    username: str | None = None
    digikey_variant_product_number: str | None = None
    parameter_template_choices: tuple[ParameterTemplateChoice, ...] = ()
    conflict_resolutions: tuple[RequestedConflictResolution, ...] = ()
    part_category_id: object = None
    category_parameter_values: tuple[tuple[int, str], ...] = ()
    leave_missing_parameters_empty: bool = False
    mpn_manufacturer_key: str | None = None
    mpn_data_source_key: str | None = None
    mpn_typed_manufacturer_name: str | None = None
    mpn_supplier_part_keys: tuple[str, ...] = ()
    mpn_search: MpnSearchReport | None = None


@dataclass(frozen=True)
class DigiKeyErrorReport:
    """error_text is the client's message, which already has every credential and token redacted."""

    error_type: str
    error_text: str
    http_status: int | None
    request_id: str | None
    retry_after_seconds: int | None


@dataclass(frozen=True)
class IdentifyResult:
    outcome: IdentifyOutcome
    message: str
    label: ScannedLabel
    lookup: LabelLookupResult | None = None
    match: InventreeMatch | None = None
    digikey_error: DigiKeyErrorReport | None = None
    rate_limit: RateLimitStatus | None = None
    mpn_search: MpnSearchReport | None = None


def verified_component_from_lookup(lookup: LabelLookupResult, label: ScannedLabel) -> VerifiedComponent:
    """The manufacturer is always the supplier's; the MPN is the supplier's unless the user resolved an MPN conflict
    otherwise. A Mouser label's 1V name comes along when it is not Mouser's name exactly, with its derived id, so the
    matching makes the two agree."""
    product = lookup.verified_product
    skus = tuple(dict.fromkeys(each for each in (label.supplier_sku, *product.digikey_product_numbers) if each))
    label_manufacturer_name = (label.manufacturer_name or '').strip() if product.supplier is Supplier.MOUSER else ''
    label_name_differs = bool(label_manufacturer_name) and label_manufacturer_name != product.manufacturer.name.strip()
    return VerifiedComponent(
        digikey_manufacturer_id=product.manufacturer.manufacturer_id,
        digikey_manufacturer_name=product.manufacturer.name,
        manufacturer_part_number=lookup.manufacturer_part_number_for_inventree,
        digikey_skus=skus,
        supplier=product.supplier,
        label_manufacturer_name=label_manufacturer_name if label_name_differs else None,
        label_manufacturer_id=mouser_name_id(label_manufacturer_name) if label_name_differs else None,
        found_by_manufacturer_part_number_search=label.barcode_format is BarcodeFormat.MPN_SEARCH,
    )


def _digikey_error_result(error: DigiKeyApiError, label: ScannedLabel) -> IdentifyResult:
    outcome, operator_text = next(
        (outcome, text) for error_class, outcome, text in DIGIKEY_ERROR_OUTCOMES if isinstance(error, error_class)
    )
    rate_limit = error.rate_limit if isinstance(error, DigiKeyRateLimitedError) else None
    retry_after = rate_limit.retry_after_seconds if rate_limit else None
    if retry_after is not None:
        operator_text = f'{operator_text} DigiKey asks to wait {retry_after} s.'
    logger.warning('bingoblin: DigiKey lookup failed (%s): %s', type(error).__name__, error)
    return IdentifyResult(
        outcome=outcome,
        message=operator_text,
        label=label,
        digikey_error=DigiKeyErrorReport(
            error_type=type(error).__name__,
            error_text=str(error),
            http_status=error.status_code,
            request_id=error.request_id,
            retry_after_seconds=retry_after,
        ),
        rate_limit=rate_limit,
    )


def _lcsc_error_result(error: LcscApiError, label: ScannedLabel) -> IdentifyResult:
    outcome, operator_text = next(
        (outcome, text) for error_class, outcome, text in LCSC_ERROR_OUTCOMES if isinstance(error, error_class)
    )
    retry_after = error.retry_after_seconds if isinstance(error, LcscRateLimitedError) else None
    if retry_after is not None:
        operator_text = f'{operator_text} Wait {retry_after} s.'
    logger.warning('bingoblin: LCSC lookup failed (%s): %s', type(error).__name__, error)
    return IdentifyResult(
        outcome=outcome,
        message=operator_text,
        label=label,
        digikey_error=DigiKeyErrorReport(
            error_type=type(error).__name__,
            error_text=str(error),
            http_status=error.status_code,
            request_id=None,
            retry_after_seconds=retry_after,
        ),
    )


def _mouser_error_result(error: MouserApiError, label: ScannedLabel) -> IdentifyResult:
    outcome, operator_text = next(
        (outcome, text) for error_class, outcome, text in MOUSER_ERROR_OUTCOMES if isinstance(error, error_class)
    )
    retry_after = error.retry_after_seconds if isinstance(error, MouserRateLimitedError) else None
    if retry_after is not None:
        operator_text = f'{operator_text} Wait {retry_after} s.'
    if not isinstance(error, MouserApiKeyNotSetError):
        logger.warning('bingoblin: Mouser lookup failed (%s): %s', type(error).__name__, error)
    return IdentifyResult(
        outcome=outcome,
        message=operator_text,
        label=label,
        digikey_error=DigiKeyErrorReport(
            error_type=type(error).__name__,
            error_text=str(error),
            http_status=error.status_code,
            request_id=None,
            retry_after_seconds=retry_after,
        ),
    )


def _lookup_request_of(request: IdentifyRequest) -> LabelLookupRequest:
    return LabelLookupRequest(
        claim=label_identity_claim_from_scanned_label(request.label),
        typed_manufacturer_part_number=request.typed_manufacturer_part_number,
        chosen_candidate_key=request.digikey_candidate_key,
        manufacturer_name_filter=request.narrow_by_manufacturer_name,
        conflict_resolutions=request.conflict_resolutions,
    )


def _look_up_mouser_label(
    request: IdentifyRequest, mouser_client: MouserLookupClient | None
) -> IdentifyResult | LabelLookupResult:
    label = request.label
    if mouser_client is None:
        return IdentifyResult(IdentifyOutcome.MOUSER_LOOKUPS_OFF, MOUSER_LOOKUPS_OFF_MESSAGE, label)
    try:
        lookup = look_up_label_with_mouser(_lookup_request_of(request), mouser_client)
    except MouserApiError as error:
        return _mouser_error_result(error, label)
    if lookup.outcome is LabelLookupOutcome.NOT_FOUND:
        return IdentifyResult(IdentifyOutcome.MOUSER_NOT_FOUND, lookup.identity_check.explanation, label, lookup=lookup)
    if lookup.outcome is not LabelLookupOutcome.VERIFIED:
        return IdentifyResult(
            LOOKUP_OUTCOME_TO_IDENTIFY_OUTCOME[lookup.outcome], lookup.identity_check.explanation, label, lookup=lookup
        )
    return lookup


def _look_up_lcsc_label(request: IdentifyRequest, lcsc_client: LcscApiClient | None) -> IdentifyResult | LabelLookupResult:
    label = request.label
    if lcsc_client is None:
        return IdentifyResult(IdentifyOutcome.LCSC_LOOKUPS_OFF, LCSC_LOOKUPS_OFF_MESSAGE, label)
    lookup_request = LabelLookupRequest(
        claim=label_identity_claim_from_scanned_label(label),
        typed_manufacturer_part_number=request.typed_manufacturer_part_number,
        chosen_candidate_key=request.digikey_candidate_key,
        manufacturer_name_filter=request.narrow_by_manufacturer_name,
        conflict_resolutions=request.conflict_resolutions,
    )
    try:
        lookup = look_up_label_with_lcsc(lookup_request, lcsc_client)
    except LcscApiError as error:
        return _lcsc_error_result(error, label)
    if lookup.outcome is LabelLookupOutcome.NOT_FOUND:
        return IdentifyResult(IdentifyOutcome.LCSC_NOT_FOUND, lookup.identity_check.explanation, label, lookup=lookup)
    if lookup.outcome is not LabelLookupOutcome.VERIFIED:
        return IdentifyResult(
            LOOKUP_OUTCOME_TO_IDENTIFY_OUTCOME[lookup.outcome], lookup.identity_check.explanation, label, lookup=lookup
        )
    return lookup


def _look_up_ti_label(
    request: IdentifyRequest, credentials: DigiKeyCredentials | None, client_provider: DigiKeyClientProvider
) -> IdentifyResult | LabelLookupResult:
    label = request.label
    if credentials is None:
        return IdentifyResult(IdentifyOutcome.CREDENTIALS_NOT_SET, TI_CREDENTIALS_NOT_SET_MESSAGE, label)
    try:
        lookup = look_up_ti_label_with_digikey(_lookup_request_of(request), client_provider.client_for(credentials))
    except TiLookupKeptInReserveError as refusal:
        return IdentifyResult(IdentifyOutcome.DIGIKEY_RATE_LIMITED, str(refusal), label)
    except DigiKeyApiError as error:
        return _digikey_error_result(error, label)
    if lookup.outcome is LabelLookupOutcome.VERIFIED:
        return lookup
    outcome = (
        IdentifyOutcome.TI_NO_DIGIKEY_MATCH
        if lookup.outcome is LabelLookupOutcome.NOT_FOUND
        else LOOKUP_OUTCOME_TO_IDENTIFY_OUTCOME[lookup.outcome]
    )
    return IdentifyResult(
        outcome, lookup.identity_check.explanation, label, lookup=lookup, rate_limit=lookup.rate_limit
    )


def look_up_label_for_identify(
    request: IdentifyRequest,
    credentials: DigiKeyCredentials | None,
    client_provider: DigiKeyClientProvider,
    lcsc_client: LcscApiClient | None = None,
    mouser_client: MouserLookupClient | None = None,
) -> IdentifyResult | LabelLookupResult:
    """Every check before matching to InvenTree: the finished IdentifyResult when one stops the scan, otherwise the
    VERIFIED supplier lookup. POST /receive/ runs matching separately, inside its database lock.

    lcsc_client is None while LCSC lookups are switched off (the LCSC_LOOKUPS plugin setting), mouser_client while
    Mouser lookups are (MOUSER_LOOKUPS); a Mouser client without a key answers mouser_api_key_not_set."""
    label = request.label
    if label.scan_is_garbled:
        return IdentifyResult(
            IdentifyOutcome.REFUSED_GARBLED_SCAN,
            'The scan is garbled, so nothing from it is looked up. Rescan the label.',
            label,
        )
    if label.barcode_format is BarcodeFormat.TI_2D_LABEL:
        return _look_up_ti_label(request, credentials, client_provider)
    if label.supplier is Supplier.LCSC:
        return _look_up_lcsc_label(request, lcsc_client)
    if label.supplier is Supplier.MOUSER:
        return _look_up_mouser_label(request, mouser_client)
    if label.supplier is not Supplier.DIGIKEY:
        return IdentifyResult(
            IdentifyOutcome.SUPPLIER_NOT_SUPPORTED,
            f'{label.supplier.value} lookups are not supported; only DigiKey, LCSC and Mouser parts are identified.',
            label,
        )
    if credentials is None:
        return IdentifyResult(IdentifyOutcome.CREDENTIALS_NOT_SET, CREDENTIALS_NOT_SET_MESSAGE, label)

    lookup_request = LabelLookupRequest(
        claim=label_identity_claim_from_scanned_label(label),
        typed_manufacturer_part_number=request.typed_manufacturer_part_number,
        chosen_candidate_key=request.digikey_candidate_key,
        manufacturer_name_filter=request.narrow_by_manufacturer_name,
        conflict_resolutions=request.conflict_resolutions,
    )
    try:
        lookup = look_up_label_with_digikey(lookup_request, client_provider.client_for(credentials))
    except DigiKeyApiError as error:
        return _digikey_error_result(error, label)

    if lookup.outcome is not LabelLookupOutcome.VERIFIED:
        return IdentifyResult(
            LOOKUP_OUTCOME_TO_IDENTIFY_OUTCOME[lookup.outcome],
            lookup.identity_check.explanation,
            label,
            lookup=lookup,
            rate_limit=lookup.rate_limit,
        )
    return lookup


def match_verified_lookup_to_inventree(
    request: IdentifyRequest,
    lookup: LabelLookupResult,
    catalog: InventreeCatalog,
    now_iso8601: str,
) -> IdentifyResult:
    label = request.label
    match = match_component_to_inventree(
        verified_component_from_lookup(lookup, label),
        catalog,
        manufacturer_choice=request.manufacturer_choice,
        manufacturer_part_choice=request.manufacturer_part_choice,
        username=request.username,
        now_iso8601=now_iso8601,
    )
    logger.info(
        'bingoblin: %s %s identified as %s',
        label.supplier_sku or '',
        lookup.manufacturer_part_number_for_inventree,
        match.outcome.value,
    )
    return IdentifyResult(
        MATCH_OUTCOME_TO_IDENTIFY_OUTCOME[match.outcome],
        match.explanation,
        label,
        lookup=lookup,
        match=match,
        rate_limit=lookup.rate_limit,
        mpn_search=request.mpn_search,
    )


def identify_label(
    request: IdentifyRequest,
    credentials: DigiKeyCredentials | None,
    client_provider: DigiKeyClientProvider,
    catalog: InventreeCatalog,
    now_iso8601: str,
    lcsc_client: LcscApiClient | None = None,
    mouser_client: MouserLookupClient | None = None,
) -> IdentifyResult:
    """catalog must be the one of the label's supplier (its supplier company and remembered manufacturers)."""
    looked_up = look_up_label_for_identify(request, credentials, client_provider, lcsc_client, mouser_client)
    if isinstance(looked_up, IdentifyResult):
        return looked_up
    return match_verified_lookup_to_inventree(request, looked_up, catalog, now_iso8601)
