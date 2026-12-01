"""GET /plugin/bingoblin/starter-categories/plan/ and POST /plugin/bingoblin/starter-categories/apply/
(docs/api/starter-categories.md): preview and create the starter category tree (starter_categories/).

The plan reads only and is open to every signed-in user; it says which permissions an apply would still need. The
apply trusts nothing from the preview: it takes the selected leaf paths and the parent, plans again and creates what is
missing inside one transaction that first locks this plugin's PluginConfig row (select_for_update), as a receive does,
so two applies run one after the other and the second finds what the first created. A refusal answers 200 with its
outcome and writes nothing; so does any unexpected error (outcome apply_failed, all rolled back). 400 only for a
malformed body or plan query.

The apply changes an existing category only when the body's make_structural_category_ids names it (the page's "Make
structural" tick): the chosen parent or an existing non-structural family of the selection, made structural if
InvenTree allows it. Any other id is refused as selection_invalid with ineligible_category_ids, and nothing is written.

Idempotency: the page sends an apply_id per click of "Create selected" and keeps it across retries. An apply_id this
user already applied is answered with that first result (replayed true) and creates nothing; it is looked for before
the permission check and again under the lock. An apply_id another user applied is refused.
"""

import logging

from django.db import transaction
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from part.models import PartCategory
from plugin.models import PluginConfig

from ..starter_categories.starter_apply import (
    APPLY_ID_MAXIMUM_LENGTH,
    IneligibleStructuralChange,
    StarterApplyRecords,
    apply_starter_selection,
    missing_starter_permissions,
    recorded_starter_apply_result,
    starter_applied_message,
    starter_apply_result_json,
    unknown_leaf_paths,
)
from ..starter_categories.starter_plan import starter_plan_for, starter_plan_json
from ..starter_categories.starter_tree import electronics_starter_tree

logger = logging.getLogger('bingoblin')

MAXIMUM_SELECTED_LEAF_PATHS = 500
REPLAYED_APPLY_NOTICE = (
    'This Create had already been done by an earlier attempt whose answer was lost; this is that result, and nothing '
    'was created again.'
)


class StarterPlanQuerySerializer(serializers.Serializer):
    parent_category_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)


class StarterApplyRequestSerializer(serializers.Serializer):
    apply_id = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=APPLY_ID_MAXIMUM_LENGTH
    )
    parent_category_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    selected_leaf_paths = serializers.ListField(
        child=serializers.CharField(max_length=300), allow_empty=True, max_length=MAXIMUM_SELECTED_LEAF_PATHS
    )
    make_structural_category_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list, max_length=MAXIMUM_SELECTED_LEAF_PATHS
    )


class _StarterApplyRefused(Exception):
    def __init__(self, outcome: str, message: str, **extra):
        super().__init__(message)
        self.outcome = outcome
        self.message = message
        self.extra = extra


def refused_response(outcome: str, message: str, **extra) -> Response:
    return Response({'outcome': outcome, 'message': message, **extra})


def _error_text(error: Exception) -> str:
    messages = getattr(error, 'messages', None)
    return '; '.join(str(each) for each in messages) if messages else (str(error) or type(error).__name__)


def applied_response(result, apply_id: str | None, replayed: bool) -> Response:
    return Response(
        {
            'outcome': 'applied',
            'message': starter_applied_message(result),
            'apply_id': apply_id,
            'replayed': replayed,
            'notices': [REPLAYED_APPLY_NOTICE] if replayed else [],
            **starter_apply_result_json(result),
        }
    )


class StarterCategoryPlanView(APIView):
    """GET ?parent_category_id=: the plan (create / exists / conflict for everything) plus missing_permissions."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        query = StarterPlanQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        parent_category_id = query.validated_data.get('parent_category_id')
        parent_category = None
        if parent_category_id is not None:
            parent_category = PartCategory.objects.filter(pk=parent_category_id).first()
            if parent_category is None:
                return Response({'error': f'There is no part category {parent_category_id}.'}, status=400)
        missing_permissions = missing_starter_permissions(request.user)
        return Response(
            {
                **starter_plan_json(starter_plan_for(electronics_starter_tree(), parent_category)),
                'missing_permissions': missing_permissions,
                'can_apply': not missing_permissions,
            }
        )


class StarterCategoryApplyView(APIView):
    """POST {apply_id, parent_category_id, selected_leaf_paths}: create what the selected leaves need and is missing."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        apply_request = StarterApplyRequestSerializer(data=request.data)
        apply_request.is_valid(raise_exception=True)
        attributes = apply_request.validated_data
        apply_id = (attributes.get('apply_id') or '').strip() or None
        username = request.user.get_username()
        records = StarterApplyRecords(self.plugin.SLUG)

        try:
            replayed = self.replayed_apply_or_none(records, apply_id, username)
            if replayed is not None:
                return replayed
            missing_permissions = missing_starter_permissions(request.user)
            if missing_permissions:
                raise _StarterApplyRefused(
                    'permission_denied',
                    f'Creating the starter categories needs {" and ".join(missing_permissions)} in InvenTree.',
                    missing_permissions=missing_permissions,
                )
            tree = electronics_starter_tree()
            unknown = unknown_leaf_paths(tree, attributes['selected_leaf_paths'])
            if unknown:
                raise _StarterApplyRefused(
                    'selection_invalid',
                    f'These are not leaves of the starter tree: {", ".join(unknown)}. Reload the tab.',
                    unknown_leaf_paths=unknown,
                )
            with transaction.atomic():
                PluginConfig.objects.select_for_update().filter(key=self.plugin.SLUG).first()
                replayed = self.replayed_apply_or_none(records, apply_id, username)
                if replayed is not None:
                    return replayed
                parent_category = self.parent_category_or_refusal(attributes.get('parent_category_id'))
                result = apply_starter_selection(
                    tree,
                    parent_category,
                    attributes['selected_leaf_paths'],
                    attributes['make_structural_category_ids'],
                )
                records.record(apply_id, username, result)
        except _StarterApplyRefused as refusal:
            return refused_response(refusal.outcome, refusal.message, **refusal.extra)
        except IneligibleStructuralChange as ineligible:
            return refused_response(
                'selection_invalid',
                'Only the chosen parent and existing families of the selected leaves can be made structural. Reload the tab.',
                ineligible_category_ids=ineligible.category_ids,
            )
        except Exception as error:
            logger.exception('bingoblin: creating the starter categories failed; nothing was created')
            return refused_response(
                'apply_failed', f'InvenTree refused the starter categories, so nothing was created: {_error_text(error)}'
            )

        logger.info(
            'bingoblin: %s created starter categories (%s categories, %s templates, %s category parameters; %s made '
            'structural)',
            username,
            len(result.created_categories),
            len(result.created_templates),
            len(result.created_links),
            len(result.made_structural),
        )
        return applied_response(result, apply_id, replayed=False)

    @staticmethod
    def parent_category_or_refusal(parent_category_id: int | None) -> PartCategory | None:
        if parent_category_id is None:
            return None
        parent_category = PartCategory.objects.filter(pk=parent_category_id).first()
        if parent_category is None:
            raise _StarterApplyRefused(
                'parent_category_missing',
                f'The category to create the tree under (id {parent_category_id}) no longer exists. Pick another.',
            )
        return parent_category

    @staticmethod
    def replayed_apply_or_none(records: StarterApplyRecords, apply_id: str | None, username: str) -> Response | None:
        entry = records.recorded(apply_id)
        if entry is None:
            return None
        if entry.get('username') != username:
            raise _StarterApplyRefused(
                'apply_failed', 'This apply id belongs to another user\'s Create, so nothing was created. Try again.'
            )
        return applied_response(recorded_starter_apply_result(entry), apply_id, replayed=True)
