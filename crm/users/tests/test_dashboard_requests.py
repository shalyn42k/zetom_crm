# claude
"""The dashboard lists only the requests the person can open."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from crm.users.models import Role
from crm.users.templatetags.admin_dashboard import dashboard_personal_requests
from crm.zetom.models import RequestMain, StepNote


class DashboardRequestsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "anna", password="x", is_staff=True
        )
        self.user.profile.role = Role.objects.get(code="specialist")
        self.user.profile.save()
        self.main = RequestMain.objects.create(
            phone="+48501600300", email="jan@client.pl"
        )
        self.main.assigned_to.add(self.user)

    def _listed(self):
        return [item["object"] for item in dashboard_personal_requests(self.user)]

    def test_the_list_follows_the_visibility_of_requests(self):
        for kind in (StepNote.Kind.CONTACT, StepNote.Kind.REMINDER):
            StepNote.objects.create(
                author=self.user,
                target=self.main,
                kind=kind,
                text="t",
                contacted_at=timezone.now(),
                next_contact_at=timezone.now(),
            )
        self.assertEqual(self._listed(), [self.main])
        self.main.assigned_to.remove(self.user)
        self.assertEqual(self._listed(), [])
        self.main.assigned_to.add(self.user)
        self.assertEqual(self._listed(), [self.main])
