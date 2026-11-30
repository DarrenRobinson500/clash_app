import hmac
import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Snapshot

MAX_PAYLOAD_BYTES = 64 * 1024


def _bot_authorised(request):
    # The bot sends "Authorization: Bearer <BOT_TOKEN>". No token configured
    # means the endpoint is closed, never open.
    expected = settings.BOT_TOKEN
    header = request.headers.get("Authorization", "")
    if not expected or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):], expected)


@csrf_exempt  # authenticated by token, not by session cookie
@require_POST
def api_status(request):
    """Bot -> server: store one status snapshot."""
    if not _bot_authorised(request):
        return JsonResponse({"error": "unauthorised"}, status=401)
    if len(request.body) > MAX_PAYLOAD_BYTES:
        return JsonResponse({"error": "payload too large"}, status=413)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "invalid JSON"}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({"error": "expected a JSON object"}, status=400)

    snapshot = Snapshot.objects.create(data=data)
    Snapshot.prune()
    return JsonResponse({"ok": True, "id": snapshot.id})


def _snapshot_dict(snapshot):
    if snapshot is None:
        return None
    return {"received": snapshot.received.isoformat(), "data": snapshot.data}


@login_required
def dashboard(request):
    return render(request, "monitor/dashboard.html")


@login_required
@require_GET
def latest(request):
    """Dashboard polls this for the newest snapshot."""
    return JsonResponse({"snapshot": _snapshot_dict(Snapshot.objects.first())})
