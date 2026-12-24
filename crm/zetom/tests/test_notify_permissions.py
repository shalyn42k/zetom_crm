# claude
# To-do line 43: every place where a user sends a notification checks a
# permission. The "Send mail" buttons (send_documents), "Request review"
# (request_review) and "Resolve review" (per-request rule) are covered by
# test_permission_matrix.py and test_per_req_routes.py. This file covers the
# reminder addressee in the work log: a colleague needs send_staff_messages,
# a role needs message_roles (test_reminder_notify.py), the client needs
# send_client_messages, and a colleague above one's own level cannot be picked.
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from crm.users.models import Permission, Role
from crm.zetom.models import RequestMain, StepNote

User = get_user_model()
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


# claude
def _user(username, role):
    user = User.objects.create_user(
        username, f"{username}@zetom.pl", "x", is_staff=True
    )
    user.profile.role = Role.objects.get(code=role)
    user.profile.save()
    return user


# claude
@override_settings(STORAGES=_SIMPLE_STATIC)
class ReminderAddresseePermissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spec = _user("spec", "specialist")
        cls.mate = _user("mate", "specialist")
        cls.boss = _user("boss", "admin")
        cls.main = RequestMain.objects.create(
            phone="+48501600300", email="jan@client.pl"
        )
        cls.main.assigned_to.add(cls.spec, cls.mate)

    def setUp(self):
        self.client.force_login(self.spec)
        self.url = reverse(
            "admin:zetom_requestmain_step_note_create", args=[self.main.pk]
        )
        soon = timezone.localtime() + timezone.timedelta(hours=1)
        self.base = {
            "kind": "reminder",
            "next_contact_at": soon.strftime("%Y-%m-%dT%H:%M"),
            "action": "Call back",
        }

    def _without(self, code):
        Role.objects.get(code="specialist").permissions.remove(
            Permission.objects.get(code=code)
        )

    def _post(self, **data):
        return self.client.post(self.url, {**self.base, **data})

    def test_colleague_needs_send_staff_messages(self):
        self._without("send_staff_messages")
        response = self._post(notify="users", notify_users=[self.mate.pk])
        self.assertEqual(response.status_code, 403)
        self.assertFalse(StepNote.objects.exists())

    def test_client_needs_send_client_messages(self):
        self._without("send_client_messages")
        response = self._post(notify="client", client_email="jan@client.pl")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(StepNote.objects.exists())

    def test_colleague_above_own_level_cannot_be_picked(self):
        response = self._post(notify="users", notify_users=[self.boss.pk])
        self.assertEqual(response.status_code, 403)
        self.assertFalse(StepNote.objects.exists())

    def test_with_the_permission_the_reminder_is_saved(self):
        response = self._post(notify="users", notify_users=[self.mate.pk])
        self.assertEqual(response.status_code, 302)
        note = StepNote.objects.get()
        self.assertEqual(list(note.notify_users.all()), [self.mate])
