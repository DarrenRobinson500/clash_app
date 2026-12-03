import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Command, HeroLevel, Setting, Snapshot

TOKEN = "test-token"


@override_settings(BOT_TOKEN=TOKEN)
class ApiStatusTests(TestCase):
    def post(self, body, token=TOKEN):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.client.post(reverse("api_status"), data=body,
                                content_type="application/json", **headers)

    def test_valid_post_is_stored(self):
        response = self.post(json.dumps({"account": "sinner", "status_lines": ["a", "b"]}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Snapshot.objects.get().data["account"], "sinner")

    def test_wrong_or_missing_token_rejected(self):
        self.assertEqual(self.post("{}", token="nope").status_code, 401)
        self.assertEqual(self.post("{}", token=None).status_code, 401)
        self.assertFalse(Snapshot.objects.exists())

    @override_settings(BOT_TOKEN="")
    def test_no_configured_token_means_closed(self):
        self.assertEqual(self.post("{}", token="").status_code, 401)

    def test_bad_payloads_rejected(self):
        self.assertEqual(self.post("not json").status_code, 400)
        self.assertEqual(self.post("[1, 2]").status_code, 400)
        self.assertEqual(self.post(json.dumps({"x": "y" * 70000})).status_code, 413)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(reverse("api_status")).status_code, 405)

    def test_prune_keeps_newest(self):
        for i in range(Snapshot.KEEP + 5):
            Snapshot.objects.create(data={"i": i})
        Snapshot.prune()
        self.assertEqual(Snapshot.objects.count(), Snapshot.KEEP)
        self.assertEqual(Snapshot.objects.first().data["i"], Snapshot.KEEP + 4)


class DashboardTests(TestCase):
    def test_requires_login(self):
        for name in ("dashboard", "latest"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("login"), response["Location"])

    def test_latest_returns_newest_snapshot(self):
        user = get_user_model().objects.create_user("me", password="pw-for-tests-123")
        self.client.force_login(user)
        self.assertIsNone(self.client.get(reverse("latest")).json()["snapshot"])
        Snapshot.objects.create(data={"account": "daz"})
        Snapshot.objects.create(data={"account": "ragnar"})
        self.assertEqual(self.client.get(reverse("latest")).json()["snapshot"]["data"]["account"], "ragnar")
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)


ADVERTISED = {
    "accounts": ["ragnar", "sinner"],
    "actions": [
        {"id": "attack", "label": "Home attack", "short": "Home", "group": "Attack", "per_account": True},
        {"id": "detect_location", "label": "Detect location", "per_account": False},
    ],
}


@override_settings(BOT_TOKEN=TOKEN)
class CommandTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("me", password="pw-for-tests-123")
        self.client.force_login(self.user)
        Snapshot.objects.create(data=ADVERTISED)

    def create(self, action, account=""):
        return self.client.post(reverse("command_create"), data=json.dumps({"action": action, "account": account}),
                                content_type="application/json")

    def bot(self, name, *args, body="{}", token=TOKEN):
        return self.client.post(reverse(name, args=args), data=body, content_type="application/json",
                                HTTP_AUTHORIZATION=f"Bearer {token}")

    def test_full_lifecycle(self):
        response = self.create("attack", "sinner")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["command"]["label"], "Home attack (sinner)")

        claimed = self.bot("api_claim").json()["command"]
        self.assertEqual((claimed["action"], claimed["account"], claimed["status"]), ("attack", "sinner", "claimed"))
        self.assertIsNone(self.bot("api_claim").json()["command"])  # nothing else waiting

        result = self.bot("api_result", claimed["id"], body=json.dumps({"ok": True, "message": "3 attacks"}))
        self.assertEqual(result.status_code, 200)
        command = Command.objects.get()
        self.assertEqual((command.status, command.result), ("done", "3 attacks"))
        # Can't report twice
        self.assertEqual(self.bot("api_result", command.id, body='{"ok": false}').status_code, 409)

    def test_failure_result(self):
        self.create("detect_location")
        claimed = self.bot("api_claim").json()["command"]
        self.assertEqual(claimed["account"], "")
        self.bot("api_result", claimed["id"], body=json.dumps({"ok": False, "message": "boom"}))
        self.assertEqual(Command.objects.get().status, "failed")

    def test_claims_oldest_first(self):
        self.create("attack", "ragnar")
        self.create("attack", "sinner")
        self.assertEqual(self.bot("api_claim").json()["command"]["account"], "ragnar")

    def test_claim_only_some_actions(self):
        self.create("attack", "ragnar")
        self.create("detect_location")
        only = json.dumps({"only": ["detect_location"]})
        claimed = self.bot("api_claim", body=only).json()["command"]
        self.assertEqual(claimed["action"], "detect_location")  # skips the older attack
        self.assertIsNone(self.bot("api_claim", body=only).json()["command"])
        self.assertEqual(Command.objects.get(action="attack").status, "pending")
        self.assertEqual(self.bot("api_claim", body='{"only": "wait"}').status_code, 400)

    def test_only_advertised_actions_and_accounts(self):
        self.assertEqual(self.create("rm_rf").status_code, 400)
        self.assertEqual(self.create("attack", "nobody").status_code, 400)
        self.assertEqual(self.create("attack", "").status_code, 400)
        self.assertFalse(Command.objects.exists())

    def test_global_action_ignores_account(self):
        self.create("detect_location", "sinner")
        self.assertEqual(Command.objects.get().account, "")

    def test_pending_limit(self):
        for _ in range(Command.MAX_PENDING):
            self.assertEqual(self.create("attack", "ragnar").status_code, 201)
        self.assertEqual(self.create("attack", "ragnar").status_code, 429)

    def test_cancel(self):
        command_id = self.create("attack", "ragnar").json()["command"]["id"]
        self.assertEqual(self.client.post(reverse("command_cancel", args=[command_id])).status_code, 200)
        self.assertIsNone(self.bot("api_claim").json()["command"])  # cancelled isn't claimed
        self.assertEqual(self.client.post(reverse("command_cancel", args=[command_id])).status_code, 409)

    def test_cannot_cancel_running(self):
        command_id = self.create("attack", "ragnar").json()["command"]["id"]
        self.bot("api_claim")
        self.assertEqual(self.client.post(reverse("command_cancel", args=[command_id])).status_code, 409)

    def test_stale_claim_expires(self):
        command_id = self.create("attack", "ragnar").json()["command"]["id"]
        self.bot("api_claim")
        Command.objects.filter(id=command_id).update(claimed_at=timezone.now() - Command.CLAIM_TIMEOUT - timedelta(minutes=1))
        self.client.get(reverse("latest"))
        self.assertEqual(Command.objects.get().status, "failed")

    def test_bot_endpoints_need_token(self):
        command_id = self.create("attack", "ragnar").json()["command"]["id"]
        self.assertEqual(self.bot("api_claim", token="nope").status_code, 401)
        self.assertEqual(self.bot("api_result", command_id, token="nope").status_code, 401)
        self.assertEqual(Command.objects.get().status, "pending")

    def test_dashboard_endpoints_need_login(self):
        self.client.logout()
        self.assertEqual(self.create("attack", "ragnar").status_code, 302)
        self.assertFalse(Command.objects.exists())

    def test_latest_includes_commands(self):
        self.create("attack", "ragnar")
        commands = self.client.get(reverse("latest")).json()["commands"]
        self.assertEqual([c["status"] for c in commands], ["pending"])


class HeroLevelTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("me", password="pw-for-tests-123")
        self.client.force_login(user)
        Snapshot.objects.create(data=ADVERTISED)

    def save(self, **body):
        body = {"account": "sinner", "hero": "king", "field": "current", "value": 5, **body}
        return self.client.post(reverse("hero_save"), data=json.dumps(body), content_type="application/json")

    def test_save_and_load(self):
        self.assertEqual(self.save().status_code, 200)
        response = self.save(field="target", value=90)
        self.assertEqual(response.json(), {"account": "sinner", "hero": "king", "current": 5, "target": 90})
        self.save(value=6)  # e.g. the +1 button
        heroes = self.client.get(reverse("heroes")).json()["heroes"]
        self.assertEqual(heroes, {"sinner": {"king": {"current": 6, "target": 90}}})
        self.assertEqual(HeroLevel.objects.count(), 1)

    def test_clearing_a_value(self):
        self.save()
        self.assertIsNone(self.save(value=None).json()["current"])

    def test_rejects_bad_input(self):
        for body in ({"account": "nobody"}, {"hero": "goblin"}, {"field": "id"},
                     {"value": -1}, {"value": 1000}, {"value": 2.5}, {"value": "7"}, {"value": True}):
            with self.subTest(body=body):
                self.assertEqual(self.save(**body).status_code, 400)
        self.assertFalse(HeroLevel.objects.exists())

    def test_login_required(self):
        self.client.logout()
        self.assertEqual(self.save().status_code, 302)
        self.assertEqual(self.client.get(reverse("heroes")).status_code, 302)

    def test_dashboard_lists_heroes(self):
        page = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn('id="hero-list"', page)
        self.assertIn('"Champ"', page)


@override_settings(BOT_TOKEN=TOKEN)
class SettingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("me", password="pw-for-tests-123")
        self.client.force_login(self.user)

    def save(self, **body):
        return self.client.post(reverse("setting_save"), data=json.dumps(body), content_type="application/json")

    def bot(self, name, body="{}"):
        return self.client.post(reverse(name), data=body, content_type="application/json",
                                HTTP_AUTHORIZATION=f"Bearer {TOKEN}")

    def test_default_off_and_toggle(self):
        self.assertEqual(self.client.get(reverse("latest")).json()["settings"], {"donate_watch": False})
        self.assertEqual(self.save(key="donate_watch", value=True).json()["settings"]["donate_watch"], True)
        # The bot sees it in the report reply and from the settings endpoint
        self.assertTrue(self.bot("api_status", '{"account": "sinner"}').json()["settings"]["donate_watch"])
        self.assertTrue(self.bot("api_settings").json()["settings"]["donate_watch"])
        self.save(key="donate_watch", value=False)
        self.assertFalse(self.bot("api_settings").json()["settings"]["donate_watch"])
        self.assertEqual(Setting.objects.count(), 1)

    def test_rejects_bad_input(self):
        self.assertEqual(self.save(key="format_disk", value=True).status_code, 400)
        self.assertEqual(self.save(key="donate_watch", value="yes").status_code, 400)
        self.assertEqual(self.save(key="donate_watch", value=1).status_code, 400)
        self.assertFalse(Setting.objects.exists())

    def test_auth(self):
        self.client.logout()
        self.assertEqual(self.save(key="donate_watch", value=True).status_code, 302)
        response = self.client.post(reverse("api_settings"), HTTP_AUTHORIZATION="Bearer nope")
        self.assertEqual(response.status_code, 401)
