# claude — the windows of the client pages: the common window (templates/admin/
# _dialog.html) with ordinary named fields, sent by static/js/dialog.js.
import json
from html import unescape
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from crm.clients.models import Client, Company, CompanyPersonLink

from .test_client_create import _view_only_user

TEMPLATES = Path(settings.BASE_DIR) / "crm/clients/templates/admin/clients"


# claude
class ClientWindowsTests(TestCase):
    def setUp(self):
        admin = User.objects.create_superuser("root", "r@r.pl", "pass12345")
        admin.profile.otp_exempt = True
        admin.profile.save()
        self.client.force_login(admin)
        self.company = Company.objects.create(
            name="Firma <Test>", nip="5260250274", type_supplier=""
        )
        self.person = Client.objects.create(
            first_name="Jan",
            last_name="O'Testowy",
            phone="+48501502503",
            email="jan@example.com",
        )
        self.link = CompanyPersonLink.objects.create(
            company=self.company,
            person=self.person,
            position='Szef "A"',
            is_primary=True,
        )

    def _page(self, name, *args):
        return self.client.get(
            reverse(f"admin:clients_{name}", args=args), HTTP_HOST="127.0.0.1"
        )

    def _fills(self, resp):
        html = resp.content.decode()
        return [
            json.loads(unescape(part.split('"', 1)[0]))
            for part in html.split('data-fill="')[1:]
        ]

    def test_no_window_of_its_own_and_no_browser_question(self):
        for path in TEMPLATES.rglob("*.html"):
            text = path.read_text()
            for old in ('class="overlay"', "window.confirm", "x-model"):
                with self.subTest(file=path.name, old=old):
                    self.assertNotIn(old, text)

    def test_person_card_windows(self):
        resp = self._page("client_change", self.person.pk)
        for window in ("cl-person", "cl-attach", "cl-link"):
            self.assertContains(
                resp, f'<dialog class="z-dialog z-dialog--m" id="{window}"'
            )
            self.assertContains(resp, f'data-open="{window}"')
        self.assertContains(resp, 'name="first_name" type="text" value="Jan"')
        self.assertContains(resp, 'name="last_name" type="text" value="O&#x27;Testowy"')
        self.assertEqual(
            self._fills(resp), [{"position": 'Szef "A"', "is_primary": True}]
        )
        self.assertContains(
            resp,
            reverse(
                "admin:clients_client_company_link_detach",
                args=[self.person.pk, self.link.pk],
            ),
        )

    def test_company_card_windows(self):
        resp = self._page("company_change", self.company.pk)
        for window in ("co-basic", "co-details", "co-person", "co-person-edit"):
            self.assertContains(
                resp, f'<dialog class="z-dialog z-dialog--m" id="{window}"'
            )
            self.assertContains(resp, f'data-open="{window}"')
        self.assertContains(resp, 'value="Firma &lt;Test&gt;"')
        self.assertContains(resp, 'name="section" value="podstawowe"')
        self.assertContains(resp, 'name="section" value="szczegolowe"')
        self.assertEqual(
            self._fills(resp),
            [
                {
                    "first_name": "Jan",
                    "last_name": "O'Testowy",
                    "phone": "+48 501 502 503",
                    "email": "jan@example.com",
                    "position": 'Szef "A"',
                    "is_primary": True,
                }
            ],
        )

    # the person stays in the base: the question must not speak of deleting them
    def test_taking_a_person_off_says_what_goes(self):
        for resp in (
            self._page("client_change", self.person.pk),
            self._page("company_change", self.company.pk),
        ):
            self.assertContains(resp, "data-ask=")
            self.assertNotContains(resp, "usunąć tę osobę")
        self.client.post(
            reverse(
                "admin:clients_company_person_delete",
                args=[self.company.pk, self.link.pk],
            )
        )
        self.assertTrue(Client.objects.filter(pk=self.person.pk).exists())
        self.assertFalse(CompanyPersonLink.objects.exists())

    def test_viewer_gets_no_windows(self):
        self.client.force_login(_view_only_user())
        for resp in (
            self._page("client_change", self.person.pk),
            self._page("company_change", self.company.pk),
            self._page("client_changelist"),
        ):
            self.assertEqual(resp.status_code, 200)
            self.assertNotContains(resp, "data-json")
            self.assertNotContains(resp, 'id="cl-')
            self.assertNotContains(resp, 'id="co-')
            self.assertNotContains(resp, 'data-open="c')

    # every field the server reads has its place in the window, by the same name
    def test_new_client_window_names_match_the_server(self):
        from crm.clients.views import _COMPANY_SECTIONS

        html = self._page("client_changelist").content.decode()
        window = html.split('id="cl-new"', 1)[1].split("</dialog>", 1)[0]
        for name in (
            "kind",
            "first_name",
            "last_name",
            "req_type",
            "req_pk",
            *sum(_COMPANY_SECTIONS.values(), ()),
        ):
            with self.subTest(name=name):
                self.assertIn(f'name="{name}"', window)

    def test_a_person_needs_a_name(self):
        saves = (
            self._url("company_person_add", self.company.pk),
            self._url("company_person_edit", self.company.pk, self.link.pk),
            self._url("client_person_save", self.person.pk),
        )
        for url in saves:
            with self.subTest(url):
                data = {"first_name": " ", "last_name": "", "email": "x@example.com"}
                resp = self.client.post(url, data, HTTP_HOST="127.0.0.1")
                self.assertEqual(resp.status_code, 400)
                self.assertEqual(resp.json()["error"], "Enter a first or last name.")
        self.assertEqual(Client.objects.count(), 1)
        self.person.refresh_from_db()
        self.assertEqual(self.person.first_name, "Jan")

    def _url(self, name, *args):
        return reverse(f"admin:clients_{name}", args=args)

    # the question lives in the script: without it the button does nothing
    def test_detaching_waits_for_the_script(self):
        for page in (
            self._page("client_change", self.person.pk),
            self._page("company_change", self.company.pk),
        ):
            self.assertContains(
                page,
                '<button type="submit" disabled data-with-script class="opbtn del"',
            )
        script = Path(settings.BASE_DIR, "static/js/dialog.js").read_text()
        self.assertIn('$$("[data-with-script]")', script)

    # a check of the source, there is no browser in the test suite
    def test_a_new_list_of_requests_drops_the_choice_that_is_gone(self):
        script = Path(
            settings.BASE_DIR, "crm/clients/static/clients/js/client_windows.js"
        ).read_text()
        self.assertIn("if (same) same.checked = true; else noRequest(form);", script)
