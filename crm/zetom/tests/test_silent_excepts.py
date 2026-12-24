# claude
# To-do line 53: places that swallowed every exception with `pass` still do
# not block the main action, but now write the error to the log.
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.notification.models import Notification, NotificationKind
from crm.notification.utils import target_url
from crm.zetom.models import DepartmentsVariants, RequestMain, RequestNull

BASE = {"phone": "+48501600300", "email": "jan@zetom.pl"}
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


# claude
def _boom(*args, **kwargs):
    raise RuntimeError("boom")


# claude
@override_settings(STORAGES=_SIMPLE_STATIC)
class SilentExceptsAreLoggedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser("admin", "a@a.pl", "x")

    def setUp(self):
        self.client.force_login(self.user)

    def test_restore_logs_failed_notification_and_still_restores(self):
        rn = RequestNull.objects.create(**BASE)
        rn.delete()
        url = reverse("admin:zetom_deletedvalidationrequest_restore", args=[rn.pk])
        with (
            patch(
                "crm.notification.services.request_restore.notify_validation_request_restored",
                side_effect=_boom,
            ),
            self.assertLogs("crm.zetom.admin.deletedvalidationrequest", "ERROR"),
        ):
            response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(RequestNull.objects.filter(pk=rn.pk).exists())

    def test_approve_logs_failed_notification_and_still_approves(self):
        rn = RequestNull.objects.create(**BASE)
        url = reverse("admin:zetom_requestnull_validate", args=[rn.pk])
        with (
            patch(
                "crm.zetom.admin.requestnull_validate.send_notification_approve_null",
                side_effect=_boom,
            ),
            self.assertLogs("crm.zetom.admin.requestnull_validate", "ERROR"),
        ):
            response = self.client.post(
                url,
                {
                    "departments": [DepartmentsVariants.choices[0][0]],
                    "owners": [self.user.pk],
                },
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(RequestMain.objects.count(), 1)

    def test_target_url_logs_broken_get_absolute_url_and_falls_back(self):
        main = RequestMain.objects.create(**BASE)
        n = Notification.objects.create(
            recipient=self.user,
            kind=NotificationKind.REMINDER,
            template_name="x.txt",
            target=main,
        )
        with (
            patch.object(RequestMain, "get_absolute_url", _boom, create=True),
            self.assertLogs("crm.notification.utils", "WARNING"),
        ):
            url = target_url(n)
        self.assertEqual(url, reverse("admin:zetom_requestmain_change", args=[main.pk]))
