import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Snapshot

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
