"""The ?supplier= query parameter of the remembered-choice endpoints, and their listings over every supplier.

Remembered manufacturers, categories and parameter mappings are kept per supplier (supplier_profiles.py), because their
ids are that supplier's own. A listing has every identified supplier's rows, DigiKey's first, each with its supplier's
name in 'supplier'; a DELETE names the supplier with ?supplier=LCSC and means DigiKey without it, as before LCSC.
"""

from rest_framework.response import Response

from ..scanner.scanned_label import Supplier
from ..suppliers.supplier_profiles import IDENTIFIED_SUPPLIERS, identified_supplier_named


def supplier_of_request_or_error_response(request) -> Supplier | Response:
    named = request.query_params.get('supplier')
    supplier = identified_supplier_named(named)
    if supplier is None:
        known = ', '.join(each.value for each in IDENTIFIED_SUPPLIERS)
        return Response({'error': f'"{named}" is not a supplier BinGoblin identifies ({known}).'}, status=400)
    return supplier


def listing_of_every_supplier(rows_of_supplier) -> list[dict]:
    """rows_of_supplier(supplier) gives one supplier's rows; each row is returned with 'supplier' first."""
    return [
        {'supplier': supplier.value, **row} for supplier in IDENTIFIED_SUPPLIERS for row in rows_of_supplier(supplier)
    ]
