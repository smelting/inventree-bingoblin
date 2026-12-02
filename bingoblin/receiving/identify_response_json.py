"""The /identify/ response contract (docs/api/identify.md): every top-level key is always present.

Sections that do not apply to an outcome are null (objects) or empty lists, never missing.
"""

from ..suppliers.digikey_api.conflict_resolution import (
    AppliedConflictResolution,
    ConflictResolutionChoice,
    applied_resolution_for,
)
from ..suppliers.digikey_api.identity_check import IdentityConflict, PackagingVariantDifference
from ..suppliers.digikey_api.label_lookup import (
    LabelLookupOutcome,
    LabelLookupResult,
    RejectedFollowUpChoice,
    candidate_key_for_product,
)
from ..suppliers.digikey_api.products import DigiKeyProduct
from ..suppliers.digikey_api.rate_limit import RateLimitStatus
from .identify_label import IdentifyOutcome, IdentifyResult
from .inventree_catalog import (
    CompanyRecord,
    ManufacturerPartRecord,
    PartRecord,
    RememberedManufacturerChoice,
    SupplierPartRecord,
)
from .inventree_matching import InventreeConflict, InventreeMatch, MatchRejectedChoice
from .mpn_search_report import MpnSearchReport, data_source_key_for


def digikey_product_json(product: DigiKeyProduct) -> dict:
    return {
        'manufacturer_name': product.manufacturer.name,
        'digikey_manufacturer_id': product.manufacturer.manufacturer_id,
        'manufacturer_part_number': product.manufacturer_product_number,
        'product_description': product.product_description,
        'detailed_description': product.detailed_description,
        'datasheet_url': product.datasheet_url,
        'product_url': product.product_url,
        'product_status': product.product_status_text,
        'is_discontinued': product.is_discontinued,
        'is_end_of_life': product.is_end_of_life,
        'date_last_buy_chance': product.date_last_buy_chance,
        'digikey_product_numbers': [
            {'digikey_product_number': each.digikey_product_number, 'package_type_name': each.package_type_name}
            for each in product.variations
        ],
        'category_path': [
            {'digikey_category_id': each.category_id, 'name': each.name} for each in product.category_path
        ],
        'photo_url': product.photo_url,
    }


def rate_limit_json(rate_limit: RateLimitStatus | None) -> dict | None:
    if rate_limit is None:
        return None
    return {
        'burst_limit_per_minute': rate_limit.burst_limit_per_minute,
        'burst_remaining': rate_limit.burst_remaining,
        'daily_limit': rate_limit.daily_limit,
        'daily_remaining': rate_limit.daily_remaining,
        'retry_after_seconds': rate_limit.retry_after_seconds,
    }


def applied_conflict_resolution_json(resolution: AppliedConflictResolution | None) -> dict | None:
    if resolution is None:
        return None
    return {
        'choice': resolution.choice.value,
        'chosen_value': resolution.chosen_value,
        'bag_checked': resolution.bag_checked,
    }


def packaging_variant_json(difference: PackagingVariantDifference | None) -> dict | None:
    if difference is None:
        return None
    return {
        'explanation': difference.explanation,
        'label_packaging': difference.label_packaging.short_name,
        'digikey_part_number': difference.digikey_part_number,
        'digikey_packaging': difference.digikey_packaging.short_name,
        'usual_choice': ConflictResolutionChoice.LABEL.value,
    }


def identity_conflict_json(
    conflict: IdentityConflict, applied_resolutions: tuple[AppliedConflictResolution, ...] = ()
) -> dict:
    """field, is_serious, needs_bag_check_confirmation and allows_typed_value tell the card how to offer the row;
    resolution is the user's choice the server accepted for it, or null."""
    return {
        'kind': conflict.kind.value,
        'field': conflict.field.value,
        'label_value': conflict.label_value,
        'digikey_values': list(conflict.digikey_values),
        'message': conflict.message,
        'is_serious': conflict.is_serious,
        'needs_bag_check_confirmation': conflict.needs_bag_check_confirmation,
        'allows_typed_value': conflict.allows_typed_value,
        'packaging_variant': packaging_variant_json(conflict.packaging_variant),
        'resolution': applied_conflict_resolution_json(applied_resolution_for(applied_resolutions, conflict.kind)),
    }


def company_json(company: CompanyRecord | None) -> dict | None:
    if company is None:
        return None
    return {
        'company_id': company.company_id,
        'name': company.name,
        'description': company.description,
        'website': company.website,
        'is_manufacturer': company.is_manufacturer,
        'is_supplier': company.is_supplier,
        'active': company.active,
        'web_url': company.web_url,
    }


def part_json(part: PartRecord) -> dict:
    return {
        'part_id': part.part_id,
        'name': part.name,
        'full_name': part.full_name,
        'ipn': part.ipn,
        'description': part.description,
        'active': part.active,
        'web_url': part.web_url,
    }


def manufacturer_part_json(manufacturer_part: ManufacturerPartRecord | None) -> dict | None:
    if manufacturer_part is None:
        return None
    return {
        'manufacturer_part_id': manufacturer_part.manufacturer_part_id,
        'manufacturer_part_number': manufacturer_part.manufacturer_part_number,
        'manufacturer': company_json(manufacturer_part.manufacturer),
        'part': part_json(manufacturer_part.part),
        'web_url': manufacturer_part.web_url,
    }


def supplier_part_json(supplier_part: SupplierPartRecord) -> dict:
    return {
        'supplier_part_id': supplier_part.supplier_part_id,
        'sku': supplier_part.sku,
        'supplier': company_json(supplier_part.supplier),
        'part': part_json(supplier_part.part),
        'manufacturer_part': manufacturer_part_json(supplier_part.manufacturer_part),
        'active': supplier_part.active,
        'web_url': supplier_part.web_url,
    }


def remembered_choice_json(choice: RememberedManufacturerChoice | None) -> dict | None:
    if choice is None:
        return None
    return {
        'digikey_manufacturer_id': choice.digikey_manufacturer_id,
        'digikey_manufacturer_name': choice.digikey_manufacturer_name,
        'company_id': choice.company_id,
        'chosen_by_username': choice.chosen_by_username,
        'chosen_at': choice.chosen_at_iso8601,
    }


def inventree_conflict_json(conflict: InventreeConflict) -> dict:
    return {
        'kind': conflict.kind.value,
        'supplier_part': supplier_part_json(conflict.supplier_part),
        'inventree_manufacturer_name': conflict.inventree_manufacturer_name,
        'inventree_manufacturer_part_number': conflict.inventree_manufacturer_part_number,
        'digikey_manufacturer_name': conflict.digikey_manufacturer_name,
        'digikey_manufacturer_part_number': conflict.digikey_manufacturer_part_number,
        'message': conflict.message,
    }


def rejected_choice_json(rejected: RejectedFollowUpChoice | MatchRejectedChoice) -> dict:
    return {'choice': str(rejected.choice), 'sent_value': rejected.sent_value, 'message': rejected.message}


def digikey_section_json(lookup: LabelLookupResult | None, outcome: IdentifyOutcome) -> dict | None:
    if lookup is None:
        return None
    check = lookup.identity_check
    matched_variation = check.verified_identity.matched_variation if check.verified_identity else None
    return {
        'verified': lookup.outcome is LabelLookupOutcome.VERIFIED,
        'resolved_by_user': lookup.is_resolved_by_user,
        'looked_up_by': check.looked_up_by.value if check.looked_up_by else None,
        'looked_up_value': check.looked_up_value,
        'explanation': check.explanation,
        'label_sku_unknown_to_digikey': lookup.label_sku_unknown_to_digikey,
        'searched_manufacturer_part_number': lookup.searched_manufacturer_part_number,
        'searched_manufacturer_part_number_source': (
            lookup.searched_manufacturer_part_number_source.value
            if lookup.searched_manufacturer_part_number_source
            else None
        ),
        'manual_mpn_entry_offered': outcome in (IdentifyOutcome.DIGIKEY_NOT_FOUND, IdentifyOutcome.MOUSER_NOT_FOUND),
        'product': digikey_product_json(check.digikey_product) if check.digikey_product else None,
        'matched_digikey_product_number': matched_variation.digikey_product_number if matched_variation else None,
        'matched_package_type_name': matched_variation.package_type_name if matched_variation else None,
        'supplier_prices': matched_variation.prices.as_json()
        if matched_variation is not None and matched_variation.prices is not None
        else None,
        'candidates': [
            {'candidate_key': candidate_key_for_product(each), **digikey_product_json(each)}
            for each in lookup.candidates
        ],
        'exact_match_count': lookup.exact_match_count,
        'exact_match_manufacturer_names': list(lookup.exact_match_manufacturer_names),
        'candidate_list_may_be_incomplete': lookup.candidate_list_may_be_incomplete,
    }


def manufacturer_section_json(match: InventreeMatch | None) -> dict | None:
    if match is None:
        return None
    return {
        'resolution': match.manufacturer_resolution.value,
        'company': company_json(match.manufacturer),
        'remembered_choice': remembered_choice_json(match.remembered_choice),
        'options': [
            {
                'company': company_json(each.company),
                'similarity': each.similarity,
                'is_similar': each.is_similar,
                'is_exact_name_match': each.is_exact_name_match,
            }
            for each in match.manufacturer_options
        ],
        'new_manufacturer_allowed': match.new_manufacturer_allowed,
        'label_manufacturer_name_to_confirm': match.label_manufacturer_name_to_confirm,
    }


def inventree_section_json(match: InventreeMatch | None) -> dict | None:
    if match is None:
        return None
    return {
        'matched_parts': [manufacturer_part_json(each) for each in match.matched_parts],
        'chosen_part': manufacturer_part_json(match.chosen_part),
        'same_manufacturer_part_number_under_other_manufacturers': [
            manufacturer_part_json(each) for each in match.same_manufacturer_part_number_under_other_manufacturers
        ],
        'digikey_supplier': company_json(match.digikey_supplier),
        'digikey_supplier_parts': [supplier_part_json(each) for each in match.digikey_supplier_parts],
        'unclear_digikey_suppliers': [company_json(each) for each in match.unclear_digikey_suppliers],
    }


def identify_result_json(result: IdentifyResult) -> dict:
    lookup, match = result.lookup, result.match
    error = result.digikey_error
    return {
        'outcome': result.outcome.value,
        'message': result.message,
        'label': result.label.as_json_dict(),
        'digikey': digikey_section_json(lookup, result.outcome),
        'identity_conflicts': [
            identity_conflict_json(each, lookup.applied_conflict_resolutions) for each in lookup.identity_check.conflicts
        ]
        if lookup
        else [],
        'lifecycle_notices': list(lookup.identity_check.lifecycle_notices) if lookup else [],
        'manufacturer': manufacturer_section_json(match),
        'inventree': inventree_section_json(match),
        'inventree_conflicts': [inventree_conflict_json(each) for each in match.conflicts] if match else [],
        'notices': [*(lookup.notices if lookup else ()), *(match.notices if match else ())],
        'rejected_choices': [
            rejected_choice_json(each)
            for each in (
                *(lookup.rejected_choices if lookup else ()),
                *(match.rejected_choices if match else ()),
                *(result.mpn_search.rejected_choices if result.mpn_search else ()),
            )
        ],
        'digikey_error': None
        if error is None
        else {
            'error_type': error.error_type,
            'error_text': error.error_text,
            'http_status': error.http_status,
            'request_id': error.request_id,
            'retry_after_seconds': error.retry_after_seconds,
        },
        'rate_limit': rate_limit_json(result.rate_limit),
        'mpn_search': mpn_search_json(result.mpn_search),
    }


def mpn_search_product_json(product: DigiKeyProduct) -> dict:
    return {
        **digikey_product_json(product),
        'supplier': product.supplier.value,
        'data_source_key': data_source_key_for(product),
    }


def mpn_search_json(report: MpnSearchReport | None) -> dict | None:
    """Null unless the scan was a manufacturer part number search (docs/api/identify.md, "Manufacturer part number
    search")."""
    if report is None:
        return None
    return {
        'typed_manufacturer_part_number': report.typed_manufacturer_part_number,
        'sources': [
            {
                'supplier': each.supplier.value,
                'status': each.status.value,
                'message': each.message,
                'returned_every_match': each.returned_every_match,
                'products': [mpn_search_product_json(product) for product in each.products],
            }
            for each in report.sources
        ],
        'every_source_answered_without_doubt': report.every_source_answered_without_doubt,
        'manufacturers': [
            {
                'key': group.key,
                'name': group.manufacturer_name,
                'company': company_json(group.company),
                'inventree_parts': [manufacturer_part_json(each) for each in group.inventree_parts],
                'products': [mpn_search_product_json(each) for each in group.products_in_data_source_order],
            }
            for group in report.groups
        ],
        'chosen_manufacturer_key': report.chosen_group.key if report.chosen_group else None,
        'manufacturer_chosen_by_user': report.group_chosen_by_user,
        'data_source_key': data_source_key_for(report.data_source_product) if report.data_source_product else None,
        'data_source_supplier': report.data_source_supplier.value if report.data_source_supplier else None,
        'typed_manufacturer_name': report.typed_manufacturer_name,
        'identified_by_hand': report.identified_by_hand,
        'supplier_part_options': [
            {
                'key': each.key,
                'supplier': each.supplier.value,
                'sku': each.sku,
                'packaging': each.packaging,
                'ticked': each.ticked,
            }
            for each in report.supplier_part_options
        ],
    }
