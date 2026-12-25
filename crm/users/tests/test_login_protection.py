# claude — first 2FA binding and the limit of failed logins per account.
from datetime import timedelta

from axes.models import AccessAttempt
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from crm.users.models import TrustedDevice
from crm.users.otp_trust import COOKIE_NAME, _hash_token

User = get_user_model()

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def _code(device):
    return f"{totp(device.bin_key):06d}"


@override_settings(STORAGES=_SIMPLE_STATIC)
class FirstBindingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("jan", "jan@zetom.pl", "pass12345", is_staff=True)
        self.url = reverse("otp_gate")

    def _session(self):
        client = Client()
        client.force_login(self.user)
        return client

    def test_each_session_gets_its_own_secret(self):
        first, second = self._session(), self._session()
        secret = first.get(self.url).context["secret"]
        self.assertEqual(first.get(self.url).context["secret"], secret)
        self.assertNotEqual(second.get(self.url).context["secret"], secret)

    def test_code_of_one_session_does_not_fit_another(self):
        first, second = self._session(), self._session()
        first.get(self.url)
        device = TOTPDevice.objects.get(user=self.user)
        second.get(self.url)
        second.post(self.url, {"token": _code(device)})
        self.assertFalse(TOTPDevice.objects.filter(confirmed=True).exists())
        self.assertEqual(first.post(self.url, {"token": _code(device)}).status_code, 302)
        self.assertEqual(TOTPDevice.objects.get(user=self.user), device)

    def test_second_session_cannot_bind_after_the_first(self):
        first, second = self._session(), self._session()
        first.get(self.url)
        mine = TOTPDevice.objects.get(user=self.user)
        second.get(self.url)
        other = TOTPDevice.objects.exclude(pk=mine.pk).get(user=self.user)
        first.post(self.url, {"token": _code(mine)})
        response = second.post(self.url, {"token": _code(other)})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "users/otp_verify.html")
        self.assertEqual(list(TOTPDevice.objects.filter(user=self.user)), [mine])

    def test_expired_attempt_shows_a_new_code(self):
        client = self._session()
        client.get(self.url)
        device = TOTPDevice.objects.get(user=self.user)
        TOTPDevice.objects.update(created_at=timezone.now() - timedelta(hours=2))
        response = client.post(self.url, {"token": _code(device)}, follow=True)
        self.assertFalse(TOTPDevice.objects.filter(confirmed=True).exists())
        self.assertFalse(TOTPDevice.objects.filter(pk=device.pk).exists())
        self.assertEqual(len(response.context["messages"]), 1)

    def test_post_without_opening_the_page_binds_nothing(self):
        response = self._session().post(self.url, {"token": "123456"})
        self.assertNotEqual(response.status_code, 500)
        self.assertFalse(TOTPDevice.objects.filter(confirmed=True).exists())


@override_settings(
    STORAGES=_SIMPLE_STATIC,
    TRUST_CF_CONNECTING_IP=True,
    AUTHENTICATION_BACKENDS=[
        "axes.backends.AxesStandaloneBackend", "django.contrib.auth.backends.ModelBackend",
    ],
)
class LoginLimitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("jan", "jan@zetom.pl", "pass12345", is_staff=True)
        self.other = User.objects.create_user("ola", "ola@zetom.pl", "pass12345", is_staff=True)
        self.url = reverse("admin:login")

    def _login(self, ip, password="pass12345", username="jan", client=None):
        return (client or Client()).post(
            self.url, {"username": username, "password": password}, headers={"cf-connecting-ip": ip},
        )

    def _attack(self, addresses=6, per_address=5, when=None):
        for n in range(addresses):
            AccessAttempt.objects.create(
                username="jan", ip_address=f"10.0.0.{n}", user_agent="x", failures_since_start=per_address,
                get_data="", post_data="",
            )
        if when:  # attempt_time is set by the model on creation
            AccessAttempt.objects.update(attempt_time=when)

    def _trusted(self, user):
        device = TrustedDevice.objects.create(
            user=user, token_hash=_hash_token("tok"), expires_at=timezone.now() + timedelta(days=1),
        )
        client = Client()
        client.cookies[COOKIE_NAME] = f"{device.pk}.tok"
        return client

    def test_five_failures_from_one_address_still_lock_that_address_only(self):
        for _n in range(5):
            self._login("10.1.1.1", "bad")
        self.assertEqual(self._login("10.1.1.1").status_code, 429)
        self.assertEqual(self._login("10.1.1.2").status_code, 302)

    def test_many_addresses_lock_the_account(self):
        self._attack()
        self.assertEqual(self._login("10.2.2.2").status_code, 429)
        self.assertEqual(self._login("10.2.2.2", username="ola").status_code, 302)

    def test_below_the_limit_nothing_happens(self):
        self._attack(addresses=5)
        self.assertEqual(self._login("10.2.2.2").status_code, 302)

    def test_old_failures_do_not_count(self):
        self._attack(when=timezone.now() - timedelta(minutes=61))
        self.assertEqual(self._login("10.2.2.2").status_code, 302)

    def test_known_browser_gets_in_during_an_attack(self):
        self._attack()
        self.assertEqual(self._login("10.2.2.2", client=self._trusted(self.user)).status_code, 302)

    def test_browser_known_for_someone_else_does_not_help(self):
        self._attack()
        self.assertEqual(self._login("10.2.2.2", client=self._trusted(self.other)).status_code, 429)

    def test_known_browser_is_still_limited_itself(self):
        client = self._trusted(self.user)
        for _n in range(5):
            self._login("10.2.2.2", "bad", client=client)
        self.assertEqual(self._login("10.2.2.2", client=client).status_code, 429)
