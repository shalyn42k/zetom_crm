# claude
# To-do line 79: /users/2fa/backup-codes/ had no test. A guest goes to the
# login page; the codes show once, from the session, and a second visit
# goes back to the 2FA gate. Test only: the module belongs to another team.
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


# claude
@override_settings(STORAGES=_SIMPLE_STATIC)
class OtpBackupCodesViewTests(TestCase):
    def setUp(self):
        self.url = reverse("otp_backup_codes")

    def test_guest_goes_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("otp_gate", response.url)

    def test_codes_show_once(self):
        user = get_user_model().objects.create_user(
            "u", "u@zetom.pl", "x", is_staff=True
        )
        self.client.force_login(user)
        session = self.client.session
        session["otp_setup_codes"] = ["11111111", "22222222"]
        session.save()

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "11111111")

        again = self.client.get(self.url)
        self.assertRedirects(again, reverse("otp_gate"), fetch_redirect_response=False)
