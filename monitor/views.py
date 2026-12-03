import hmac
import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Command, HeroLevel, Setting, Snapshot

MAX_PAYLOAD_BYTES = 64 * 1024
MAX_RESULT_CHARS = 2000


def _bot_authorised(request):
    # The bot sends "Authorization: Bearer <BOT_TOKEN>". No token configured
    # means the endpoint is closed, never open.
    expected = settings.BOT_TOKEN
    header = request.headers.get("Authorization", "")
    if not expected or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):], expected)


def _json_body(request):
    """Parsed JSON object from the request body, or a JsonResponse error."""
    if len(request.body) > MAX_PAYLOAD_BYTES:
        return None, JsonResponse({"error": "payload too large"}, status=413)
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None, JsonResponse({"error": "invalid JSON"}, status=400)
    if not isinstance(data, dict):
        return None, JsonResponse({"error": "expected a JSON object"}, status=400)
    return data, None


def _unauthorised():
    return JsonResponse({"error": "unauthorised"}, status=401)


# ---- Bot API (token auth) ----

@csrf_exempt  # authenticated by token, not by session cookie
@require_POST
def api_status(request):
    """Bot -> server: store one status snapshot."""
    if not _bot_authorised(request):
        return _unauthorised()
    data, error = _json_body(request)
    if error:
        return error
    snapshot = Snapshot.objects.create(data=data)
    Snapshot.prune()
    return JsonResponse({"ok": True, "id": snapshot.id, "settings": Setting.current()})


@csrf_exempt
@require_POST
def api_settings(request):
    """Bot -> server: current settings (fetched just before the bot decides how to wait)."""
    if not _bot_authorised(request):
        return _unauthorised()
    return JsonResponse({"settings": Setting.current()})


@csrf_exempt
@require_POST
def api_claim(request):
    """Bot -> server: claim the oldest pending command, if any.

    One at a time: the bot runs it, reports the result, then claims the next,
    so a cancel on the dashboard still works for everything behind it.
    """
    if not _bot_authorised(request):
        return _unauthorised()
    # Optional {"only": ["wait", ...]}: claim only those actions. The bot uses
    # this between jobs, where it acts on a Wait but doesn't start anything else.
    data, error = _json_body(request)
    if error:
        return error
    only = data.get("only")
    if only is not None and not (isinstance(only, list) and all(isinstance(a, str) for a in only)):
        return JsonResponse({"error": "'only' must be a list of action ids"}, status=400)
    Command.expire_stale_claims()
    with transaction.atomic():
        pending = Command.objects.select_for_update().filter(status=Command.PENDING)
        if only is not None:
            pending = pending.filter(action__in=only)
        command = pending.order_by("created").first()
        if command is None:
            return JsonResponse({"command": None})
        command.status = Command.CLAIMED
        command.claimed_at = timezone.now()
        command.save(update_fields=["status", "claimed_at"])
    return JsonResponse({"command": command.as_dict()})


@csrf_exempt
@require_POST
def api_result(request, command_id):
    """Bot -> server: report how a claimed command went."""
    if not _bot_authorised(request):
        return _unauthorised()
    data, error = _json_body(request)
    if error:
        return error
    command = get_object_or_404(Command, id=command_id)
    if command.status != Command.CLAIMED:
        return JsonResponse({"error": f"command is {command.status}, not claimed"}, status=409)
    command.status = Command.DONE if data.get("ok") else Command.FAILED
    command.result = str(data.get("message", ""))[:MAX_RESULT_CHARS]
    command.finished_at = timezone.now()
    command.save(update_fields=["status", "result", "finished_at"])
    Command.prune()
    return JsonResponse({"ok": True})


# ---- Dashboard (login) ----

def _snapshot_dict(snapshot):
    if snapshot is None:
        return None
    return {"received": snapshot.received.isoformat(), "data": snapshot.data}


@login_required
def dashboard(request):
    return render(request, "monitor/dashboard.html", {
        "heroes": [{"id": key, "label": label} for key, label in HeroLevel.HEROES],
    })


@login_required
@require_GET
def latest(request):
    """Dashboard polls this for the newest snapshot and recent commands."""
    Command.expire_stale_claims()
    return JsonResponse({
        "snapshot": _snapshot_dict(Snapshot.objects.first()),
        "commands": [c.as_dict() for c in Command.objects.all()[:5]],
        "settings": Setting.current(),
    })


@login_required
@require_POST
def setting_save(request):
    """Change one setting: {key, value}. Only known keys; value must match the default's type."""
    data, error = _json_body(request)
    if error:
        return error
    key, value = data.get("key"), data.get("value")
    if key not in Setting.DEFAULTS:
        return JsonResponse({"error": f"unknown setting {key!r}"}, status=400)
    if type(value) is not type(Setting.DEFAULTS[key]):
        return JsonResponse({"error": f"{key} must be {type(Setting.DEFAULTS[key]).__name__}"}, status=400)
    Setting.objects.update_or_create(key=key, defaults={"value": value})
    return JsonResponse({"settings": Setting.current()})


def _advertised(snapshot):
    """The actions and accounts the bot said it supports in its last report."""
    data = snapshot.data if snapshot else {}
    actions = {a.get("id"): a for a in data.get("actions", []) if isinstance(a, dict)}
    accounts = [a for a in data.get("accounts", []) if isinstance(a, str)]
    return actions, accounts


@login_required
@require_POST
def command_create(request):
    """Queue a command. Only actions (and accounts) the bot has advertised are
    accepted; the bot checks again against its own list before running."""
    data, error = _json_body(request)
    if error:
        return error
    actions, accounts = _advertised(Snapshot.objects.first())
    action_id = data.get("action")
    account = data.get("account") or ""
    action = actions.get(action_id)
    if action is None:
        return JsonResponse({"error": f"unknown action {action_id!r}"}, status=400)
    if action.get("per_account"):
        if account not in accounts:
            return JsonResponse({"error": f"unknown account {account!r}"}, status=400)
    else:
        account = ""
    if Command.objects.filter(status=Command.PENDING).count() >= Command.MAX_PENDING:
        return JsonResponse({"error": "too many commands already waiting"}, status=429)

    label = action.get("label") or action_id
    if account:
        label = f"{label} ({account})"
    command = Command.objects.create(action=action_id, account=account, label=label[:120])
    return JsonResponse({"command": command.as_dict()}, status=201)


@login_required
@require_POST
def command_cancel(request, command_id):
    with transaction.atomic():
        command = get_object_or_404(Command.objects.select_for_update(), id=command_id)
        if command.status != Command.PENDING:
            return JsonResponse({"error": f"command is already {command.status}"}, status=409)
        command.status = Command.CANCELLED
        command.finished_at = timezone.now()
        command.save(update_fields=["status", "finished_at"])
    return JsonResponse({"command": command.as_dict()})


# ---- Hero levels (entered on the dashboard) ----

def _hero_dict(level):
    return {"current": level.current, "target": level.target}


@login_required
@require_GET
def heroes(request):
    """All saved hero levels: {account: {hero: {current, target}}}."""
    result = {}
    for level in HeroLevel.objects.all():
        result.setdefault(level.account, {})[level.hero] = _hero_dict(level)
    return JsonResponse({"heroes": result})


@login_required
@require_POST
def hero_save(request):
    """Save one value: {account, hero, field: "current"|"target", value: int|null}."""
    data, error = _json_body(request)
    if error:
        return error
    account = data.get("account")
    hero = data.get("hero")
    field = data.get("field")
    value = data.get("value")

    _, accounts = _advertised(Snapshot.objects.first())
    if account not in accounts:
        return JsonResponse({"error": f"unknown account {account!r}"}, status=400)
    if hero not in dict(HeroLevel.HEROES):
        return JsonResponse({"error": f"unknown hero {hero!r}"}, status=400)
    if field not in ("current", "target"):
        return JsonResponse({"error": f"unknown field {field!r}"}, status=400)
    # bool is a subclass of int in Python, so rule it out explicitly
    if value is not None and (isinstance(value, bool) or not isinstance(value, int)
                              or not 0 <= value <= HeroLevel.MAX_LEVEL):
        return JsonResponse({"error": f"level must be a whole number from 0 to {HeroLevel.MAX_LEVEL}"},
                            status=400)

    level, _ = HeroLevel.objects.get_or_create(account=account, hero=hero)
    setattr(level, field, value)
    level.save(update_fields=[field, "updated"])
    return JsonResponse({"account": account, "hero": hero, **_hero_dict(level)})
