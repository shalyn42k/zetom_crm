# claude
"""Client cards, the client list and the stale-request reminder show only the
requests (and notes about them) that the viewing user may see."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from crm.clients.models import Client, Company, CompanyPersonLink
from crm.notification.models import Notification
from crm.notification.services import stale_request_reminders as stale
from crm.users.models import Permission, Role
from crm.zetom.models import Oferta, RequestClientLink, RequestMain, StepNote
from crm.zetom.services.step_notes import create_step_note

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

BASE_REQ = {"phone": "+48501600300", "email": "jan@zetom.pl"}
HOST = {"HTTP_HOST": "127.0.0.1"}


def _specialist(name, departments):
    user = User.objects.create_user(name, f"{name}@zetom.pl", "x", is_staff=True)
    profile = user.profile
    profile.role = Role.objects.get(code="specialist")
    profile.departments = departments
    profile.otp_exempt = True
    profile.save()
    return user


def _note(request_obj, person, text, author):
    return create_step_note(
        author=author,
        kind=StepNote.Kind.CONTACT,
        text=text,
        person=person,
        channel=StepNote.Channel.CALL,
        contacted_at=timezone.now(),
        target=request_obj,
    )


@override_settings(STORAGES=_SIMPLE_STATIC)
class ClientCardVisibilityTests(TestCase):
    def setUp(self):
        self.person = Client.objects.create(first_name="Jan", last_name="Kowalski")
        self.company = Company.objects.create(name="Zetom")
        CompanyPersonLink.objects.create(company=self.company, person=self.person)

        self.req_a = RequestMain.objects.create(
            departments=["DEPARTMENT_0"],
            company=self.company,
            **BASE_REQ,
        )
        self.req_b = RequestMain.objects.create(
            departments=["DEPARTMENT_1"],
            company=self.company,
            **BASE_REQ,
        )
        self.doc_b = Oferta.objects.create(
            departments=["DEPARTMENT_1"],
            from_main=self.req_b,
            **BASE_REQ,
        )
        for obj in (self.req_a, self.req_b):
            RequestClientLink.objects.create(request=obj, client=self.person)
        self.doc_b.clients.add(self.person)
        self.admin = User.objects.create_superuser("root", "r@zetom.pl", "x")
        _note(self.req_a, self.person, "note-visible-a", self.admin)
        _note(self.req_b, self.person, "note-hidden-b", self.admin)
        _note(self.doc_b, self.person, "note-hidden-doc-b", self.admin)
        StepNote.objects.create(
            author=self.admin,
            person=self.person,
            kind=StepNote.Kind.CONTACT,
            text="note-on-client",
            channel=StepNote.Channel.CALL,
            contacted_at=timezone.now(),
        )

        self.specialist = _specialist("spec_a", ["DEPARTMENT_0"])

    def _person_ctx(self, user):
        self.client.force_login(user)
        resp = self.client.get(
            reverse("admin:clients_client_change", args=[self.person.pk]),
            **HOST,
        )
        self.assertEqual(resp.status_code, 200)
        return resp

    def _company_ctx(self, user):
        self.client.force_login(user)
        resp = self.client.get(
            reverse("admin:clients_company_change", args=[self.company.pk]),
            **HOST,
        )
        self.assertEqual(resp.status_code, 200)
        return resp

    def test_person_card_hides_requests_and_notes_of_other_departments(self):
        resp = self._person_ctx(self.specialist)
        urls = [row["url"] for row in resp.context["zgloszenia"]]
        self.assertEqual(
            urls,
            [reverse("admin:zetom_requestmain_change", args=[self.req_a.pk])],
        )
        self.assertEqual(resp.context["total_requests"], 1)
        texts = {row["summary"] for row in resp.context["historia"]}
        self.assertEqual(texts, {"note-visible-a", "note-on-client"})
        self.assertEqual(
            {n.text for n in resp.context["step_notes"]},
            {"note-visible-a", "note-on-client"},
        )

    def test_person_card_shows_everything_to_admin(self):
        resp = self._person_ctx(self.admin)
        self.assertEqual(len(resp.context["zgloszenia"]), 3)
        self.assertEqual(resp.context["total_requests"], 3)
        self.assertEqual(len(resp.context["historia"]), 4)

    def test_company_card_hides_requests_and_notes_of_other_departments(self):
        resp = self._company_ctx(self.specialist)
        urls = [row["url"] for row in resp.context["zgloszenia"]]
        self.assertEqual(
            urls,
            [reverse("admin:zetom_requestmain_change", args=[self.req_a.pk])],
        )
        texts = {row["summary"] for row in resp.context["historia"]}
        self.assertEqual(texts, {"note-visible-a", "note-on-client"})

    def test_company_card_shows_everything_to_admin(self):
        resp = self._company_ctx(self.admin)
        self.assertEqual(len(resp.context["zgloszenia"]), 2)
        self.assertEqual(len(resp.context["historia"]), 4)

    def test_list_counts_cover_only_visible_documents(self):
        self.client.force_login(self.specialist)
        resp = self.client.get(reverse("admin:clients_client_changelist"), **HOST)
        rows = {row["kind"]: row for row in resp.context["rows"]}
        self.assertEqual(rows["person"]["zgloszenia_count"], 1)
        self.assertEqual(rows["company"]["zgloszenia_count"], 1)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("admin:clients_client_changelist"), **HOST)
        rows = {row["kind"]: row for row in resp.context["rows"]}
        self.assertEqual(rows["person"]["zgloszenia_count"], 3)
        self.assertEqual(rows["company"]["zgloszenia_count"], 2)

    def test_no_requests_without_the_right_to_view_them(self):
        role = Role.objects.create(
            code="clients_only", name="c", request_scope=Role.RequestScope.ALL
        )
        role.permissions.set(Permission.objects.filter(code="view_clients"))
        user = _specialist("clients_only", [])
        user.profile.role = role
        user.profile.save()

        person = self._person_ctx(user).context
        self.assertEqual(person["zgloszenia"], [])
        self.assertEqual(person["total_requests"], 0)
        company = self._company_ctx(user).context
        self.assertEqual(company["zgloszenia"], [])
        for context in (person, company):
            texts = {row["summary"] for row in context["historia"]}
            self.assertEqual(texts, {"note-on-client"})
        resp = self.client.get(reverse("admin:clients_client_changelist"), **HOST)
        counts = [row["zgloszenia_count"] for row in resp.context["rows"]]
        self.assertEqual(counts, [0, 0])

    def test_note_cannot_target_a_request_the_user_does_not_see(self):
        role = Role.objects.create(
            code="editor_a", name="e", request_scope=Role.RequestScope.DEPARTMENTS
        )
        role.permissions.set(
            Permission.objects.filter(
                code__in=["view_clients", "edit_clients", "view_requests"]
            )
        )
        self.specialist.profile.role = role
        self.specialist.profile.save()
        self.client.force_login(self.specialist)
        url = reverse("admin:clients_client_step_note_create", args=[self.person.pk])
        for request_obj, saved in ((self.req_b, False), (self.req_a, True)):
            text = f"note-for-{request_obj.pk}"
            self.client.post(
                url,
                {
                    "kind": "contact",
                    "channel": "call",
                    "text": text,
                    "target": request_obj.pk,
                },
                **HOST,
            )
            self.assertEqual(StepNote.objects.filter(text=text).exists(), saved)


class StaleReminderVisibilityTests(TestCase):
    def test_reminder_goes_only_to_people_who_can_see_the_request(self):
        specialist = _specialist("spec_a", ["DEPARTMENT_0"])
        admin = User.objects.create_superuser("root", "r@zetom.pl", "x")
        req_b = RequestMain.objects.create(departments=["DEPARTMENT_1"], **BASE_REQ)
        RequestMain.objects.filter(pk=req_b.pk).update(
            created_at=timezone.now() - timedelta(days=30),
        )
        with self.settings(STALE_REQUEST_REMINDER_EPOCH="2000-01-01"):
            created = stale.process_stale_requests()
        self.assertEqual(created, 1)
        recipients = set(Notification.objects.values_list("recipient_id", flat=True))
        self.assertIn(admin.pk, recipients)
        self.assertNotIn(specialist.pk, recipients)

    def test_no_reminder_without_the_right_to_view_requests(self):
        role = Role.objects.create(
            code="edit_only", name="e", request_scope=Role.RequestScope.ALL
        )
        role.permissions.set(Permission.objects.filter(code="edit_requests"))
        user = _specialist("edit_only", [])
        user.profile.role = role
        user.profile.save()
        req = RequestMain.objects.create(**BASE_REQ)
        RequestMain.objects.filter(pk=req.pk).update(
            created_at=timezone.now() - timedelta(days=30),
        )
        with self.settings(STALE_REQUEST_REMINDER_EPOCH="2000-01-01"):
            stale.process_stale_requests()
        self.assertFalse(Notification.objects.filter(recipient=user).exists())
