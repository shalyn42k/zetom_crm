# claude
"""Client card of a request, `*_json` addresses (to-do line 101): refusal
without the right or on a request the user cannot see, and unlinking a client."""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.clients.models import Client
from crm.users.models import Permission, Role
from crm.zetom.models import RequestClientLink, RequestMain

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

CLIENT_CODES = ["view_requests", "view_clients", "edit_clients"]
ALL_CODES = [*CLIENT_CODES, "edit_requests"]


# claude
@override_settings(STORAGES=_SIMPLE_STATIC)
class ClientJsonAccessTests(TestCase):
    def setUp(self):
        self.req = RequestMain.objects.create(**BASE_REQ)
        self.linked = Client.objects.create(
            first_name="Anna", last_name="Nowak", email="anna@zetom.pl"
        )
        self.other = Client.objects.create(first_name="Ewa", last_name="Lis")
        RequestClientLink.objects.create(request=self.req, client=self.linked)

    def _login(self, codes, scope=Role.RequestScope.ALL):
        """Staff user whose role carries exactly `codes`."""
        role = Role.objects.create(code="role_t", name="t", request_scope=scope)
        role.permissions.set(Permission.objects.filter(code__in=codes))
        self.assertEqual(role.permissions.count(), len(codes))
        user = User.objects.create_user("t", "t@zetom.pl", "x", is_staff=True)
        user.profile.role = role
        user.profile.otp_exempt = True
        user.profile.save()
        self.client.force_login(user)

    def _url(self, name, *args):
        return reverse(
            f"admin:zetom_requestmain_{name}_client_json", args=[self.req.pk, *args]
        )

    def _links(self):
        return set(RequestClientLink.objects.values_list("request_id", "client_id"))

    def _assert_all_refused(self):
        links, clients = self._links(), Client.objects.count()
        calls = [
            ("link", self.client.post, [self.other.pk], {}),
            ("unlink", self.client.post, [self.linked.pk], {}),
            ("create", self.client.post, [], {}),
            ("edit", self.client.get, [self.linked.pk], {}),
            ("save", self.client.post, [self.linked.pk], {"first_name": "Zmiana"}),
        ]
        for name, method, args, data in calls:
            with self.subTest(name):
                response = method(self._url(name, *args), data)
                self.assertEqual(response.status_code, 403)
                body = response.json()
                self.assertFalse(body["ok"])
                self.assertEqual(set(body), {"ok", "error"})  # no client data
                self.assertEqual(self._links(), links)
                self.assertEqual(Client.objects.count(), clients)
                self.linked.refresh_from_db()
                self.assertEqual(self.linked.first_name, "Anna")

    def test_refused_without_edit_requests(self):
        self._login(CLIENT_CODES)
        self._assert_all_refused()

    def test_refused_on_a_request_the_user_cannot_see(self):
        self._login(ALL_CODES, scope=Role.RequestScope.ASSIGNED)
        self._assert_all_refused()

    def test_unlink_removes_only_this_link(self):
        self._login(ALL_CODES)
        second = RequestMain.objects.create(**BASE_REQ)
        RequestClientLink.objects.create(request=self.req, client=self.other)
        RequestClientLink.objects.create(request=second, client=self.linked)

        response = self.client.post(self._url("unlink", self.linked.pk))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(
            self._links(),
            {(self.req.pk, self.other.pk), (second.pk, self.linked.pk)},
        )
        self.assertTrue(Client.objects.filter(pk=self.linked.pk).exists())

    def test_unlink_by_get_changes_nothing(self):
        self._login(ALL_CODES)
        links = self._links()
        response = self.client.get(self._url("unlink", self.linked.pk))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(self._links(), links)
