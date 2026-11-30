"""Pickers for the Receive page (part categories, stock locations, parameter templates), the remembered category
choices and the remembered parameter mappings."""

from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from part.models import PartCategory
from stock.models import StockLocation

from ..receiving.remembered_categories import RememberedCategoryChoices
from ..receiving.remembered_parameter_mappings import (
    RememberedParameterMappings,
    parameter_template_json,
    part_parameter_templates,
)


def tree_node_rows(model, id_key: str) -> list[dict]:
    """One query; sorted by the stored pathstring, which InvenTree maintains on every save."""
    rows = model.objects.order_by('pathstring', 'pk').values('pk', 'pathstring', 'structural', 'parent_id')
    return [
        {id_key: row['pk'], 'pathstring': row['pathstring'], 'structural': bool(row['structural']), 'parent_id': row['parent_id']}
        for row in rows
    ]


class PartCategoryListView(APIView):
    """GET: {"categories": [{category_id, pathstring, structural, parent_id}]} sorted by pathstring."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        return Response({'categories': tree_node_rows(PartCategory, 'category_id')})


class StockLocationListView(APIView):
    """GET: {"locations": [{location_id, pathstring, structural, parent_id}]} sorted by pathstring."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        return Response({'locations': tree_node_rows(StockLocation, 'location_id')})


class RememberedCategoryListView(APIView):
    """GET: every remembered category choice with its category (null when deleted) and whether it would still be used."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        return Response({'remembered_categories': RememberedCategoryChoices(self.plugin.SLUG).listing()})


class RememberedCategoryDetailView(APIView):
    """DELETE: forget the choice for one DigiKey category id; 204, or 404 when none was remembered."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def delete(self, request, digikey_category_id: int, *args, **kwargs):
        if RememberedCategoryChoices(self.plugin.SLUG).forget(digikey_category_id):
            return Response(status=204)
        return Response(
            {'error': f'No category choice is remembered for DigiKey category id {digikey_category_id}.'},
            status=404,
        )


class ParameterTemplateListView(APIView):
    """GET: {"parameter_templates": [{parameter_template_id, name, units, description, checkbox, choices,
    model_type}]} sorted by name: the enabled templates for parts (model type Part or none), the only ones a receive
    fills."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        templates = part_parameter_templates().select_related('model_type', 'selectionlist').order_by('name', 'pk')
        return Response({'parameter_templates': [parameter_template_json(each) for each in templates]})


class RememberedParameterMappingListView(APIView):
    """GET: every remembered parameter mapping, with its template (null for a skip, or when gone) and whether it is
    still used."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        return Response({'remembered_parameter_mappings': RememberedParameterMappings(self.plugin.SLUG).listing()})


class RememberedParameterMappingDetailView(APIView):
    """DELETE: forget the mapping of one DigiKey ParameterId; 204, or 404 when none was remembered."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def delete(self, request, digikey_parameter_id: int, *args, **kwargs):
        if RememberedParameterMappings(self.plugin.SLUG).forget(digikey_parameter_id):
            return Response(status=204)
        return Response(
            {'error': f'No parameter mapping is remembered for DigiKey parameter id {digikey_parameter_id}.'},
            status=404,
        )
