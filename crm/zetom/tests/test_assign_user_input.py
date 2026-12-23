# claude
# To-do line 47: a non-numeric user_id posted to "assign user" gives a message
# and a redirect back to the request, not a 500.
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.zetom.models import RequestMain

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


# claude
@override_settings(STORAGES=_SIMPLE_STATIC)
class AssignUserBadInputTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("admin", "a@a.pl", "x")
        cls.main = RequestMain.objects.create(phone="+48501600300", email="a@b.pl")

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("admin:zetom_requestmain_assign_user", args=[self.main.pk])
        self.back = reverse("admin:zetom_requestmain_change", args=[self.main.pk])

    def test_non_numeric_user_id_gives_message_not_500(self):
        for bad in ("abc", "1; DROP", "1.5", " "):
            with self.subTest(user_id=bad):
                response = self.client.post(self.url, {"user_id": bad})
                self.assertRedirects(response, self.back, fetch_redirect_response=False)
                texts = [str(m) for m in get_messages(response.wsgi_request)]
                self.assertTrue(texts, "an error message is shown")
        self.assertFalse(self.main.assigned_to.exists())

    def test_numeric_user_id_still_assigns(self):
        user = get_user_model().objects.create_user("spec", "s@s.pl", "x")
        response = self.client.post(self.url, {"user_id": str(user.pk)})
        self.assertRedirects(response, self.back, fetch_redirect_response=False)
        self.assertTrue(self.main.assigned_to.filter(pk=user.pk).exists())
