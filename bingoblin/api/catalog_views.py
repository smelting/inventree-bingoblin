"""Pickers for the Receive page (part categories, stock locations, parameter templates), the remembered category
choices and the remembered parameter mappings."""

from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from part.models import PartCategory
from stock.models import StockLocation

from ..receiving.remembered_categories import RememberedCategoryChoices
from .supplier_query import listing_of_every_supplier, supplier_of_request_or_error_response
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
    """GET: every remembered category choice of every supplier, with its supplier, its category (null when deleted)
    and whether it would still be used."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        listing = listing_of_every_supplier(
            lambda supplier: RememberedCategoryChoices(self.plugin.SLUG, supplier).listing()
        )
        return Response({'remembered_categories': listing})


class RememberedCategoryDetailView(APIView):
    """DELETE: forget the choice for one category id of the ?supplier= (DigiKey without it); 204, or 404 when none
    was remembered."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def delete(self, request, digikey_category_id: int, *args, **kwargs):
        supplier = supplier_of_request_or_error_response(request)
        if isinstance(supplier, Response):
            return supplier
        if RememberedCategoryChoices(self.plugin.SLUG, supplier).forget(digikey_category_id):
            return Response(status=204)
        return Response(
            {'error': f'No category choice is remembered for {supplier.value} category id {digikey_category_id}.'},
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
    """GET: every remembered parameter mapping of every supplier, with its supplier, its template (null for a skip, or
    when gone) and whether it is still used."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        listing = listing_of_every_supplier(
            lambda supplier: RememberedParameterMappings(self.plugin.SLUG, supplier).listing()
        )
        return Response({'remembered_parameter_mappings': listing})


class RememberedParameterMappingDetailView(APIView):
    """DELETE: forget the mapping of one parameter id of the ?supplier= (DigiKey without it); 204, or 404 when none
    was remembered."""

    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def delete(self, request, digikey_parameter_id: int, *args, **kwargs):
        supplier = supplier_of_request_or_error_response(request)
        if isinstance(supplier, Response):
            return supplier
        if RememberedParameterMappings(self.plugin.SLUG, supplier).forget(digikey_parameter_id):
            return Response(status=204)
        return Response(
            {'error': f'No parameter mapping is remembered for {supplier.value} parameter id {digikey_parameter_id}.'},
            status=404,
        )
