# claude
"""Trash and archive pages: a view-only role can open them but not change
anything; restoring still works with its own right; cancelled requests are
not reachable through the request action endpoints."""

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.status_manager.services.statuses import RequestStatus
from crm.zetom import models as zm
from crm.zetom.tests.test_client_scope import make_user

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

BASE = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@zetom.pl",
}


@override_settings(STORAGES=_SIMPLE_STATIC)
class TrashViewOnlyTests(TestCase):
    def setUp(self):
        self.req = zm.RequestMain.objects.create(**BASE)
        self.req.delete()
        self.lead = zm.RequestNull.objects.create(**BASE)
        self.lead.delete()
        self.cancelled = zm.RequestMain.objects.create(**BASE)
        zm.RequestMain.objects.filter(pk=self.cancelled.pk).update(
            status=RequestStatus.cancelled,
        )
        self.cancelled_lead = zm.RequestNull.objects.create(**BASE)
        zm.RequestNull.objects.filter(pk=self.cancelled_lead.pk).update(
            status=RequestStatus.cancelled,
        )

    def _login(self, *codes):
        self.client.force_login(make_user("trash", codes))

    def test_trash_page_opens_for_view_only_role(self):
        self._login("view_requests")
        for name, obj in (
            ("zetom_deletedrequest_change", self.req),
            ("zetom_deletedvalidationrequest_change", self.lead),
            ("zetom_cancelledrequest_change", self.cancelled),
            ("zetom_cancelledvalidationrequest_change", self.cancelled_lead),
        ):
            with self.subTest(page=name):
                resp = self.client.get(reverse(f"admin:{name}", args=[obj.pk]))
                self.assertEqual(resp.status_code, 200)

    def test_lists_of_leads_are_named(self):
        self._login("view_requests")
        for name, title in (
            ("zetom_deletedvalidationrequest_changelist", "Deleted Validation Requests"),
            ("zetom_cancelledvalidationrequest_changelist", "Cancelled Validation Requests"),
        ):
            with self.subTest(page=name):
                resp = self.client.get(reverse(f"admin:{name}"), headers={"accept-language": "en"})
                self.assertContains(resp, title)
                self.assertNotContains(resp, "to view")

    def test_post_to_trash_form_changes_nothing(self):
        self._login("view_requests")
        for name, obj in (
            ("zetom_deletedrequest_change", self.req),
            ("zetom_deletedvalidationrequest_change", self.lead),
            ("zetom_cancelledrequest_change", self.cancelled),
            ("zetom_cancelledvalidationrequest_change", self.cancelled_lead),
        ):
            with self.subTest(page=name):
                resp = self.client.post(
                    reverse(f"admin:{name}", args=[obj.pk]),
                    {"first_name": "Zmieniony", "status": RequestStatus.active},
                )
                self.assertEqual(resp.status_code, 403)
        self.assertTrue(
            zm.DeletedRequest.deleted_objects.filter(pk=self.req.pk).exists()
        )
        self.assertFalse(zm.RequestMain.objects.filter(pk=self.req.pk).exists())
        self.assertFalse(zm.RequestNull.objects.filter(pk=self.lead.pk).exists())
        self.assertEqual(
            zm.CancelledRequest.objects.get(pk=self.cancelled.pk).status,
            RequestStatus.cancelled,
        )
        self.assertEqual(
            zm.RequestNull.objects.get(pk=self.cancelled_lead.pk).status,
            RequestStatus.cancelled,
        )
        self.assertEqual(
            zm.DeletedRequest.deleted_objects.get(pk=self.req.pk).first_name,
            "Jan",
        )

    def test_restore_still_works_with_its_own_right(self):
        self._login("view_requests", "change_request_status")
        resp = self.client.post(
            reverse("admin:zetom_deletedrequest_restore", args=[self.req.pk]),
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(zm.RequestMain.objects.filter(pk=self.req.pk).exists())

    def test_restore_is_refused_without_its_right(self):
        self._login("view_requests")
        self.client.post(
            reverse("admin:zetom_deletedrequest_restore", args=[self.req.pk]),
        )
        self.assertFalse(zm.RequestMain.objects.filter(pk=self.req.pk).exists())


@override_settings(STORAGES=_SIMPLE_STATIC)
class CancelledRequestActionsTests(TestCase):
    def setUp(self):
        self.req = zm.RequestMain.objects.create(**BASE)
        zm.RequestMain.objects.filter(pk=self.req.pk).update(
            status=RequestStatus.cancelled
        )
        self.admin = User.objects.create_superuser("root", "r@zetom.pl", "x")
        self.client.force_login(self.admin)

    # claude — people, review and mail go through their own lookups
    def test_people_review_and_mail_on_a_cancelled_request_are_refused(self):
        person = User.objects.create_user("jan", "jan@example.com", "x", is_staff=True)
        self.req.assigned_to.add(person)
        for name, data, *extra in (
            ("assign_user", {"user_id": self.admin.pk}),
            ("unassign_user", {}, person.pk),
            ("set_owner", {}, person.pk),
            ("unset_owner", {}, person.pk),
            ("request_review", {"note": "x", "recipient_ids": [person.pk]}),
            ("resolve_review", {"decision": "approve"}),
            ("mail_freeform", {"subject": "Hi", "body": "Hi"}),
            ("mail_document", {"kind": "oferta", "document_id": 1}),
        ):
            with self.subTest(name):
                response = self.client.post(
                    reverse(f"admin:zetom_requestmain_{name}", args=[self.req.pk, *extra]), data)
                if response.status_code == 302:
                    self.assertEqual(response.url, reverse("admin:zetom_requestmain_changelist"))
                else:
                    self.assertEqual(response.status_code, 403)
        self.assertEqual(list(self.req.assigned_to.all()), [person])
        self.assertFalse(self.req.owners.exists())
        self.assertEqual(mail.outbox, [])

    def test_actions_on_a_cancelled_request_are_refused(self):
        for name in ("oferta_action", "add_department"):
            with self.subTest(action=name):
                resp = self.client.post(
                    reverse(f"admin:zetom_requestmain_{name}", args=[self.req.pk]),
                    {"dept_code": "DEPARTMENT_0"},
                )
                self.assertEqual(
                    resp.url,
                    reverse("admin:zetom_requestmain_changelist"),
                )
        self.assertFalse(zm.Oferta.objects.filter(from_main=self.req).exists())
        self.req.refresh_from_db()
        self.assertEqual(self.req.departments, [])
        self.assertEqual(self.req.status, RequestStatus.cancelled)

    def test_actions_on_an_active_request_still_work(self):
        active = zm.RequestMain.objects.create(**BASE)
        resp = self.client.post(
            reverse("admin:zetom_requestmain_oferta_action", args=[active.pk]),
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(zm.Oferta.objects.filter(from_main=active).exists())
