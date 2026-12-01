"""The Mouser lookup for one label, giving the same LabelLookupResult the DigiKey and LCSC lookups give.

It is DigiKey's flow (LabelLookupFlow) with Mouser's wording: a label Mouser part number (P in Mouser's form) is looked
up first and must name exactly that Mouser part number; otherwise, or when Mouser does not know it, the label's MPN
(1P) or one the user typed is searched, keeping only parts whose ManufacturerPartNumber is exactly that MPN. One such
part is VERIFIED; several Mouser part numbers for the MPN are candidates the user picks from, never one picked for
them. A label MPN that differs from Mouser's is a CONFLICT the user resolves explicitly (conflict_resolution.py).

A garbled scan makes no request. Every MouserApiError other than not-found propagates to the caller.
"""

from ...scanner.scanned_label import Supplier
from ..digikey_api.label_lookup import LabelLookupFlow, LabelLookupRequest, LabelLookupResult
from .client import MouserLookupClient
from .errors import MouserProductNotFoundError


def look_up_label_with_mouser(request: LabelLookupRequest, client: MouserLookupClient) -> LabelLookupResult:
    return LabelLookupFlow(request, client, Supplier.MOUSER, MouserProductNotFoundError).run()
