"""Settings › Duplicate parameters (docs/api/duplicate-parameters.md): list duplicate templates, preview and apply a
merge into the canonical template, and delete a duplicate nothing uses any more (receiving/duplicate_parameter_templates.py).

GET parameter-duplicates/ lists them for any signed-in user, with what the user may do. POST
parameter-duplicates/preview/ reads only. POST parameter-duplicates/merge/ needs part.change; it trusts nothing from
the page but the part ids and the action shown for each, plans those parts again inside one transaction that first
locks this plugin's PluginConfig row, and writes only what is still as shown. POST parameter-duplicates/delete/ needs a
staff user (InvenTree lets only staff change parameter templates) and the template's exact name as confirm_name. POST
parameter-duplicates/forget/ needs part.change and drops the merge record of one duplicate name, so that name no
longer fills the canonical template on later scans. A
refusal answers 200 with its outcome and writes nothing; 400 only for a malformed body.
"""

from django.db import transaction
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from plugin.models import PluginConfig
from users.permissions import check_user_role

from ..receiving.duplicate_parameter_templates import (
    MAXIMUM_MERGE_PREVIEW_PARTS,
    MergeAction,
    delete_unused_duplicate_template,
    duplicate_of,
    duplicate_parameter_templates,
    duplicate_template_json,
    merge_counts_of,
    merge_duplicate_template,
    merge_preview_for,
    merge_result_json,
    merge_row_json,
)
from ..receiving.merged_parameter_templates import MergedParameterTemplates


def _permissions_json(user) -> dict:
    return {
        'may_merge': check_user_role(user, 'part', 'change'),
        'may_relink_categories': check_user_role(user, 'part_category', 'change'),
        'may_delete_templates': bool(user.is_staff),
    }


def _not_a_duplicate(template_id: int) -> Response:
    return Response(
        {
            'outcome': 'not_a_duplicate',
            'message': f'Parameter template {template_id} is not a duplicate of another template (any more).',
        }
    )


class DuplicateTemplateSerializer(serializers.Serializer):
    duplicate_template_id = serializers.IntegerField(min_value=1)


class ShownMergeRowSerializer(serializers.Serializer):
    part_id = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=[each.value for each in MergeAction])


class MergeRequestSerializer(serializers.Serializer):
    duplicate_template_id = serializers.IntegerField(min_value=1)
    canonical_template_id = serializers.IntegerField(min_value=1)
    parts = ShownMergeRowSerializer(many=True, max_length=MAXIMUM_MERGE_PREVIEW_PARTS)


class DeleteRequestSerializer(serializers.Serializer):
    duplicate_template_id = serializers.IntegerField(min_value=1)
    confirm_name = serializers.CharField(allow_blank=True, max_length=250)


class ForgetRequestSerializer(serializers.Serializer):
    duplicate_name = serializers.CharField(max_length=250)


class DuplicateParameterListView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        return Response(
            {
                'duplicates': [duplicate_template_json(each) for each in duplicate_parameter_templates(self.plugin.SLUG)],
                'merged': MergedParameterTemplates(self.plugin.SLUG).listing(),
                **_permissions_json(request.user),
            }
        )


class DuplicateParameterPreviewView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        body = DuplicateTemplateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        duplicate = duplicate_of(self.plugin.SLUG, body.validated_data['duplicate_template_id'])
        if duplicate is None:
            return _not_a_duplicate(body.validated_data['duplicate_template_id'])
        rows = merge_preview_for(duplicate.duplicate, duplicate.canonical)
        return Response(
            {
                'outcome': 'preview',
                **duplicate_template_json(duplicate),
                'rows': [merge_row_json(each) for each in rows],
                'counts': merge_counts_of(rows),
                **_permissions_json(request.user),
            }
        )


class DuplicateParameterMergeView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        body = MergeRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        if not check_user_role(request.user, 'part', 'change'):
            return Response(
                {'outcome': 'permission_denied', 'message': 'Merging needs the InvenTree permission part.change.'}
            )
        with transaction.atomic():
            PluginConfig.objects.select_for_update().get(key=self.plugin.SLUG)
            duplicate = duplicate_of(self.plugin.SLUG, body.validated_data['duplicate_template_id'])
            if duplicate is None:
                return _not_a_duplicate(body.validated_data['duplicate_template_id'])
            if duplicate.canonical.pk != body.validated_data['canonical_template_id']:
                return Response(
                    {
                        'outcome': 'canonical_changed',
                        'message': f'"{duplicate.duplicate.name}" now merges into "{duplicate.canonical.name}"; '
                        'preview again.',
                    }
                )
            result = merge_duplicate_template(
                self.plugin.SLUG,
                duplicate.duplicate,
                duplicate.canonical,
                {each['part_id']: each['action'] for each in body.validated_data['parts']},
                request.user,
                may_change_categories=check_user_role(request.user, 'part_category', 'change'),
            )
        after = duplicate_of(self.plugin.SLUG, duplicate.duplicate.pk)
        return Response(
            {
                'outcome': 'merged',
                **merge_result_json(result),
                'duplicate': duplicate_template_json(after) if after is not None else None,
            }
        )


class DuplicateParameterDeleteView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        body = DeleteRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        if not request.user.is_staff:
            return Response(
                {
                    'outcome': 'permission_denied',
                    'message': 'Only staff users may delete parameter templates in InvenTree.',
                }
            )
        with transaction.atomic():
            duplicate = duplicate_of(self.plugin.SLUG, body.validated_data['duplicate_template_id'])
            if duplicate is None:
                return _not_a_duplicate(body.validated_data['duplicate_template_id'])
            if body.validated_data['confirm_name'].strip() != duplicate.duplicate.name:
                return Response(
                    {
                        'outcome': 'not_confirmed',
                        'message': f'Type the template\'s name "{duplicate.duplicate.name}" to delete it.',
                    }
                )
            refusal = delete_unused_duplicate_template(duplicate)
        if refusal is not None:
            return Response({'outcome': 'still_used', 'message': refusal})
        return Response(
            {
                'outcome': 'deleted',
                'message': f'Deleted the parameter template "{duplicate.duplicate.name}".',
            }
        )


class DuplicateParameterForgetView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        body = ForgetRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        duplicate_name = body.validated_data['duplicate_name']
        if not check_user_role(request.user, 'part', 'change'):
            return Response(
                {'outcome': 'permission_denied', 'message': 'Forgetting a merge needs the InvenTree permission part.change.'}
            )
        if not MergedParameterTemplates(self.plugin.SLUG).forget(duplicate_name):
            return Response({'outcome': 'not_found', 'message': f'No merge of "{duplicate_name}" is remembered.'})
        return Response(
            {
                'outcome': 'forgotten',
                'message': f'Forgot the merge of "{duplicate_name}": later scans match that name as before.',
            }
        )
