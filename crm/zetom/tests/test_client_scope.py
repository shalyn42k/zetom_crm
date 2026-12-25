# claude
"""Clients reached from a request: the client rights apply, and a client is
only editable through a request it is linked to."""

import itertools

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.clients.models import Client
from crm.users.models import Permission, Role
from crm.zetom.models import RequestClientLink, RequestMain, StepNote

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

BASE_REQ = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@zetom.pl",
}


_counter = itertools.count(1)


def make_user(name, codes):
    """Staff user whose own role carries exactly `codes` and sees all requests."""
    name = f"{name}{next(_counter)}"
    role = Role.objects.create(
        code=f"role_{name}",
        name=name,
        request_scope=Role.RequestScope.ALL,
    )
    role.permissions.set(Permission.objects.filter(code__in=codes))
    user = User.objects.create_user(name, f"{name}@zetom.pl", "x", is_staff=True)
    profile = user.profile
    profile.role = role
    profile.otp_exempt = True
    profile.save()
    return user


@override_settings(STORAGES=_SIMPLE_STATIC)
class ClientScopeTests(TestCase):
    def setUp(self):
        self.req = RequestMain.objects.create(**BASE_REQ)
        self.linked = Client.objects.create(
            first_name="Anna",
            last_name="Nowak",
            email="anna@zetom.pl",
        )
        self.other = Client.objects.create(first_name="Ewa", last_name="Obca")
        RequestClientLink.objects.create(request=self.req, client=self.linked)

    def _login(self, *codes):
        self.client.force_login(make_user("scoped", codes))

    def _url(self, name, *args):
        return reverse(f"admin:zetom_requestmain_{name}", args=[self.req.pk, *args])

    # link_client_json
    def test_link_needs_view_clients(self):
        self._login("view_requests", "edit_requests")
        resp = self.client.post(self._url("link_client_json", self.other.pk))
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(
            RequestClientLink.objects.filter(
                request=self.req, client=self.other
            ).exists()
        )

    def test_link_works_with_view_clients(self):
        self._login("view_requests", "edit_requests", "view_clients")
        resp = self.client.post(self._url("link_client_json", self.other.pk))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(
            RequestClientLink.objects.filter(
                request=self.req, client=self.other
            ).exists()
        )

    # edit_client_json
    def test_edit_form_needs_view_clients(self):
        self._login("view_requests", "edit_requests")
        resp = self.client.get(self._url("edit_client_json", self.linked.pk))
        self.assertEqual(resp.status_code, 403)

    def test_edit_form_only_for_a_linked_client(self):
        self._login("view_requests", "edit_requests", "view_clients")
        resp = self.client.get(self._url("edit_client_json", self.other.pk))
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get(self._url("edit_client_json", self.linked.pk))
        self.assertEqual(resp.status_code, 200)

    # save_client_json
    def test_save_needs_edit_clients(self):
        self._login("view_requests", "edit_requests", "view_clients")
        resp = self.client.post(
            self._url("save_client_json", self.linked.pk),
            {"first_name": "Zmiana"},
        )
        self.assertEqual(resp.status_code, 403)
        self.linked.refresh_from_db()
        self.assertEqual(self.linked.first_name, "Anna")

    def test_save_only_for_a_linked_client(self):
        self._login("view_requests", "edit_requests", "edit_clients")
        resp = self.client.post(
            self._url("save_client_json", self.other.pk),
            {"first_name": "Zmiana"},
        )
        self.assertEqual(resp.status_code, 404)
        self.other.refresh_from_db()
        self.assertEqual(self.other.first_name, "Ewa")

    def test_save_rejects_a_bad_email_and_keeps_the_client(self):
        self._login("view_requests", "edit_requests", "edit_clients")
        resp = self.client.post(
            self._url("save_client_json", self.linked.pk),
            {"first_name": "Zmiana", "last_name": "Nowak", "email": "to-nie-jest-mail"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(resp.json()["ok"])
        self.linked.refresh_from_db()
        self.assertEqual(self.linked.first_name, "Anna")
        self.assertEqual(self.linked.email, "anna@zetom.pl")

    def test_save_works_for_a_linked_client(self):
        self._login("view_requests", "edit_requests", "edit_clients")
        resp = self.client.post(
            self._url("save_client_json", self.linked.pk),
            {"first_name": "Zmiana", "last_name": "Nowak", "email": "nowy@zetom.pl"},
        )
        self.assertEqual(resp.status_code, 200)
        self.linked.refresh_from_db()
        self.assertEqual(self.linked.first_name, "Zmiana")

    # create_client_json
    def test_create_needs_edit_clients(self):
        self._login("view_requests", "edit_requests", "view_clients")
        before = Client.objects.count()
        resp = self.client.post(self._url("create_client_json"))
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Client.objects.count(), before)

    # response_add (popup in the add form)
    def _add(self, payload):
        return self.client.post(
            reverse("admin:zetom_requestmain_add"),
            {**BASE_REQ, "source": "manual", **payload},
        )

    def test_popup_steps_are_skipped_without_client_rights(self):
        self._login("view_requests", "edit_requests")
        clients_before = Client.objects.count()
        self._add({"popup_client_ids": [self.other.pk], "popup_create_new": "1"})
        new = RequestMain.objects.exclude(pk=self.req.pk).get()
        self.assertFalse(RequestClientLink.objects.filter(request=new).exists())
        self.assertEqual(Client.objects.count(), clients_before)

    def test_popup_steps_work_with_client_rights(self):
        self._login("view_requests", "edit_requests", "view_clients", "edit_clients")
        self._add({"popup_client_ids": [self.other.pk]})
        new = RequestMain.objects.exclude(pk=self.req.pk).get()
        self.assertTrue(
            RequestClientLink.objects.filter(request=new, client=self.other).exists()
        )

    # ?client= prefill on the add form
    def test_prefill_needs_view_clients(self):
        url = reverse("admin:zetom_requestmain_add") + f"?client={self.linked.pk}"
        self._login("view_requests", "edit_requests")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertNotEqual(
            resp.context["adminform"].form.initial.get("first_name"), "Anna"
        )
        self._login("view_requests", "edit_requests", "view_clients")
        resp = self.client.get(url)
        self.assertEqual(
            resp.context["adminform"].form.initial.get("first_name"), "Anna"
        )

    # step note: the chosen person must belong to the request
    def _note(self, person):
        return self.client.post(
            self._url("step_note_create"),
            {
                "kind": StepNote.Kind.CONTACT,
                "channel": StepNote.Channel.CALL,
                "action": "Rozmowa",
                "text": "Test",
                "contacted_at": "2026-08-24T12:00",
                "person": person.pk,
            },
        )

    def test_step_note_person_must_belong_to_the_request(self):
        self._login("view_requests", "edit_requests")
        resp = self._note(self.other)
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(StepNote.objects.exists())

    def test_step_note_with_a_linked_person_is_created(self):
        self._login("view_requests", "edit_requests")
        resp = self._note(self.linked)
        self.assertEqual(resp.status_code, 302)
        ct = ContentType.objects.get_for_model(RequestMain)
        self.assertTrue(
            StepNote.objects.filter(
                target_content_type=ct,
                target_object_id=self.req.pk,
                person=self.linked,
            ).exists()
        )


@override_settings(STORAGES=_SIMPLE_STATIC)
class ClientCreateNeedsRequestRightTests(TestCase):
    def test_attaching_to_a_request_needs_edit_requests(self):
        req = RequestMain.objects.create(**BASE_REQ)
        self.client.force_login(
            make_user("clientonly", ["view_requests", "edit_clients"])
        )
        resp = self.client.post(
            reverse("admin:clients_client_create"),
            {
                "kind": "osoba",
                "first_name": "Anna",
                "last_name": "Nowak",
                "req_type": "main",
                "req_pk": req.pk,
            },
            HTTP_HOST="127.0.0.1",
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(Client.objects.exists())
        self.assertFalse(RequestClientLink.objects.exists())
