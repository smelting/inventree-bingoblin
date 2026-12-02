"""The check_plan of an /identify/ answer sent with check_mode (docs/api/check.md section 1), and the same plan the
apply endpoints build again under their lock.

CheckPlan joins the identified part (check_identification.py) with the stock check or part check plan of the mode.
The plan is None while the identify outcome still stops or asks (the card shows that outcome as for Receive).
missing_permissions lists the InvenTree permission the mode's Apply needs and the user lacks (stock.change for a
stock check, part.change for a part check); the plan is shown anyway, with Apply refused.
"""

from dataclasses import dataclass

from part.models import Part
from users.permissions import check_user_role

from ..receiving.identify_label import IdentifyRequest, IdentifyResult
from ..receiving.identify_response_json import manufacturer_part_json, part_json, rejected_choice_json, supplier_part_json
from ..receiving.remembered_parameter_mappings import RememberedParameterMappings
from ..suppliers.digikey_api.conflict_resolution import AppliedConflictResolution
from .check_identification import CheckedPartIdentification, CheckMode, checked_part_identification
from ..receiving.digikey_parameter_fallback import digikey_fallback_asker
from ..receiving.part_parameters import parameter_quantities_for
from .part_check import PartCheckPlan, part_check_plan_for, part_check_plan_json, with_category_parameters_of_part
from .stock_check import StockCheckPlan, stock_check_plan_for, stock_check_plan_json

PERMISSION_BY_CHECK_MODE = {CheckMode.STOCK_CHECK: ('stock', 'change'), CheckMode.PART_CHECK: ('part', 'change')}


@dataclass(frozen=True)
class CheckPlan:
    """part is None exactly when identification.not_checkable_reason is set (or the part was deleted meanwhile)."""

    mode: CheckMode
    identification: CheckedPartIdentification
    part: Part | None
    missing_permissions: tuple[str, ...]
    stock_check: StockCheckPlan | None = None
    part_check: PartCheckPlan | None = None
    identity_conflict_resolutions: tuple[AppliedConflictResolution, ...] = ()

    @property
    def blocked_reason(self) -> str | None:
        if self.identification.not_checkable_reason:
            return self.identification.not_checkable_reason
        if self.part is None:
            return 'The identified part no longer exists in InvenTree. Scan again.'
        if self.stock_check is not None:
            return self.stock_check.blocked_reason
        return None


def missing_check_permissions(mode: CheckMode, user) -> tuple[str, ...]:
    ruleset, permission = PERMISSION_BY_CHECK_MODE[mode]
    return () if check_user_role(user, ruleset, permission) else (f'{ruleset}.{permission}',)


def check_plan_for(
    result: IdentifyResult,
    identify_request: IdentifyRequest,
    mode: CheckMode,
    plugin,
    user,
    accepted_category_proposal_ids: set[int] | None = None,
) -> CheckPlan | None:
    """accepted_category_proposal_ids: the category parameter proposals the part check's Apply ticked (None while
    only showing the plan: every proposal counts as ticked)."""
    identification = checked_part_identification(result)
    if identification is None:
        return None
    part = Part.objects.filter(pk=identification.part_id).first() if identification.part_id is not None else None
    stock_check = None
    part_check = None
    if part is not None and mode is CheckMode.STOCK_CHECK:
        stock_check = stock_check_plan_for(part, result.label)
    if part is not None and mode is CheckMode.PART_CHECK:
        part_check = part_check_plan_for(
            part,
            result.lookup.verified_product,
            result.label.supplier,
            identify_request.parameter_template_choices,
            RememberedParameterMappings(plugin.SLUG, result.label.supplier),
            download_part_photos=plugin.download_part_photos_setting(),
        )
        product = result.lookup.verified_product
        part_check = with_category_parameters_of_part(
            part_check,
            dict(identify_request.category_parameter_values),
            leave_missing_empty=identify_request.leave_missing_parameters_empty,
            digikey_fallback_for=digikey_fallback_asker(
                plugin,
                supplier=result.label.supplier,
                manufacturer_part_number=product.manufacturer_product_number,
                supplier_manufacturer_name=product.manufacturer.name,
                inventree_manufacturer_company_id=result.match.manufacturer.company_id
                if result.match is not None and result.match.manufacturer is not None
                else None,
            ),
            accepted_proposal_template_ids=accepted_category_proposal_ids,
            quantities=parameter_quantities_for(plugin.SLUG),
        )
    return CheckPlan(
        mode=mode,
        identification=identification,
        part=part,
        missing_permissions=missing_check_permissions(mode, user),
        stock_check=stock_check,
        part_check=part_check,
        identity_conflict_resolutions=result.lookup.applied_conflict_resolutions if result.lookup else (),
    )


def check_plan_json(plan: CheckPlan | None) -> dict | None:
    if plan is None:
        return None
    identification = plan.identification
    return {
        'mode': plan.mode.value,
        'part': part_json(identification.manufacturer_part.part) if identification.manufacturer_part else None,
        'identified_by': identification.identified_by.value if identification.identified_by else None,
        'manufacturer_part': manufacturer_part_json(identification.manufacturer_part),
        'supplier_part': supplier_part_json(identification.supplier_part) if identification.supplier_part else None,
        'blocked_reason': plan.blocked_reason,
        'offer_receive': identification.offer_receive,
        'missing_permissions': list(plan.missing_permissions),
        'stock_check': stock_check_plan_json(plan.stock_check) if plan.stock_check is not None else None,
        'part_check': part_check_plan_json(plan.part_check) if plan.part_check is not None else None,
    }


def add_check_plan_to_identify_json(identify_json: dict, plan: CheckPlan | None) -> dict:
    identify_json['check_plan'] = check_plan_json(plan)
    if plan is not None and plan.part_check is not None:
        identify_json['rejected_choices'].extend(rejected_choice_json(each) for each in plan.part_check.rejected_choices)
    return identify_json
