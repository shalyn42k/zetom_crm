# claude — limits on POST /zetom/api/site-request/: body size, wrong-token
# counter per client address, hourly cap on accepted requests.
import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.zetom.models import RequestNull, RequestSource

TOKEN = "test-intake-token"
URL = "zetom:site_request"

PAYLOAD = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "32 256 92 57",
    "email": "jan@firma.pl",
    "company_name": "Firma Sp. z o.o.",
    "message": "Prośba o wycenę wzorcowania.",
}


@override_settings(SITE_INTAKE_TOKEN=TOKEN)
@patch("crm.zetom.views.send_notification_to_staff")
class SiteIntakeLimitsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def post(self, payload=PAYLOAD, token=TOKEN, **extra):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.client.post(
            reverse(URL),
            data=json.dumps(payload),
            content_type="application/json",
            **headers,
            **extra,
        )

    @override_settings(SITE_INTAKE_TOKEN="")
    def test_disabled_address_is_404_for_any_body_and_any_count(self, notify):
        big = {**PAYLOAD, "message": "x" * 100_000}
        self.assertEqual(self.post(big, token="").status_code, 404)
        for _ in range(12):
            self.assertEqual(self.post(token="nope").status_code, 404)

    @override_settings(SITE_INTAKE_MAX_BYTES=100)
    def test_oversized_body_is_413(self, notify):
        response = self.post()
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json(), {"error": "too large"})
        self.assertFalse(RequestNull.objects.exists())

    @override_settings(SITE_INTAKE_MAX_BYTES=100)
    def test_oversized_body_is_413_before_token_check(self, notify):
        self.assertEqual(self.post(token="nope").status_code, 413)

    @override_settings(TRUST_CF_CONNECTING_IP=True)
    def test_wrong_tokens_block_that_address_only(self, notify):
        ip = {"HTTP_CF_CONNECTING_IP": "203.0.113.5"}
        for _ in range(10):
            self.assertEqual(self.post(token="nope", **ip).status_code, 401)
        blocked = self.post(token="nope", **ip)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json(), {"error": "too many requests"})
        self.assertEqual(blocked["Retry-After"], "3600")
        self.assertEqual(self.post(**ip).status_code, 429)
        self.assertFalse(RequestNull.objects.exists())
        other = self.post(HTTP_CF_CONNECTING_IP="203.0.113.6")
        self.assertEqual(other.status_code, 201)

    @override_settings(TRUST_CF_CONNECTING_IP=True)
    def test_wrong_token_is_logged_without_the_token(self, notify):
        with self.assertLogs("crm.zetom", level="WARNING") as logs:
            self.post(token="secret-guess", HTTP_CF_CONNECTING_IP="203.0.113.7")
        text = "\n".join(logs.output)
        self.assertIn("203.0.113.7", text)
        self.assertNotIn("secret-guess", text)

    @override_settings(TRUST_CF_CONNECTING_IP=False)
    def test_no_block_without_trusted_address_header(self, notify):
        for _ in range(12):
            self.assertEqual(self.post(token="nope").status_code, 401)
        self.assertEqual(self.post().status_code, 201)

    @override_settings(SITE_INTAKE_MAX_PER_HOUR=2)
    def test_hourly_cap_on_accepted_requests(self, notify):
        self.assertEqual(self.post({**PAYLOAD, "email": "a@x.pl"}).status_code, 201)
        second = {**PAYLOAD, "email": "b@x.pl"}
        self.assertEqual(self.post(second).status_code, 201)
        third = self.post({**PAYLOAD, "email": "c@x.pl"})
        self.assertEqual(third.status_code, 429)
        self.assertEqual(third["Retry-After"], "3600")
        self.assertEqual(RequestNull.objects.count(), 2)
        again = self.post(second)
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["duplicate"])

    @override_settings(SITE_INTAKE_MAX_PER_HOUR=1)
    def test_cap_counts_deleted_and_other_sources_do_not_count(self, notify):
        RequestNull.objects.create(
            **{**PAYLOAD, "email": "m@x.pl"}, source=RequestSource.MANUAL
        )
        first = self.post({**PAYLOAD, "email": "a@x.pl"})
        self.assertEqual(first.status_code, 201)
        RequestNull.objects.get(pk=first.json()["id"]).delete()
        self.assertEqual(self.post({**PAYLOAD, "email": "b@x.pl"}).status_code, 429)
