"""Settings › Pricing (docs/api/pricing.md): the periodic price refresh's state, and "Refresh now".

GET pricing/status/ answers any signed-in user with pricing/price_refresh.py's price_refresh_status_json plus
may_refresh_now. POST pricing/refresh/ needs a staff user and runs one budgeted batch at once, exactly as the scheduler
would (the same settings, quota and lock), answering when it is done with the run's summary and the new status. A
refusal answers 200 with its outcome and runs nothing.
"""

from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from ..pricing.price_refresh import RefreshTrigger, price_refresh_status_json, run_price_refresh


def _status_json(plugin, user) -> dict:
    return {**price_refresh_status_json(plugin), 'may_refresh_now': bool(user.is_staff)}


class PriceRefreshStatusView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def get(self, request, *args, **kwargs):
        return Response(_status_json(self.plugin, request.user))


class PriceRefreshNowView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    plugin = None

    def post(self, request, *args, **kwargs):
        if not request.user.is_staff:
            return Response(
                {'outcome': 'permission_denied', 'message': 'Only a staff user can start a price refresh.'}
            )
        run = run_price_refresh(self.plugin, RefreshTrigger.MANUAL)
        return Response(
            {
                'outcome': 'refreshed' if run.get('ran') else 'not_run',
                'message': run.get('message', ''),
                'run': run if run.get('ran') else None,
                'status': _status_json(self.plugin, request.user),
            }
        )
