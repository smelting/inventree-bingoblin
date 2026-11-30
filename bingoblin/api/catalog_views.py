"""Pickers for the Receive page (part categories, stock locations) and the remembered category choices."""

from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from part.models import PartCategory
from stock.models import StockLocation

from ..receiving.remembered_categories import RememberedCategoryChoices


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
