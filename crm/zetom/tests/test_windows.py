# claude
"""The one window of the CRM ({% dialog %}) and the windows of a request."""

from typing import ClassVar

from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from crm.clients.models import Client
from crm.notification.models import Notification, NotificationKind
from crm.status_manager.services.statuses import Status
from crm.users.models import Permission, Role
from crm.zetom.models import Oferta, RequestClientLink, RequestMain

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


class DialogTagTests(SimpleTestCase):
    def _render(self, tag, body="<p>{{ word }}</p>"):
        page = Template(
            "{% load shell %}{% dialog " + tag + " %}" + body + "{% enddialog %}"
        )
        return page.render(
            Context({"word": "<b>", "title": 'A & "B"', "csrf_token": "tok"})
        )

    def test_a_window_with_a_form(self):
        html = self._render(
            '"w" title action="/go/" main="Send" about=word danger=True mark="data-x"'
        )
        self.assertIn('id="w"', html)
        self.assertIn('action="/go/" novalidate data-x>', html)
        self.assertIn('value="tok"', html)
        self.assertIn("A &amp; &quot;B&quot;", html)
        self.assertIn('<p id="w-about">&lt;b&gt;</p>', html)
        self.assertIn("<p>&lt;b&gt;</p>", html)
        self.assertIn("z-btn--danger", html)

    def test_a_window_to_read_has_one_button_and_no_form(self):
        html = self._render('"w" title')
        self.assertNotIn("<form", html)
        self.assertNotIn('type="submit"', html)


@override_settings(STORAGES=_SIMPLE_STATIC)
class RequestWindowsTests(TestCase):
    """A window is on the page only for those who may use it."""

    WINDOWS: ClassVar[dict[str, str]] = {
        "rm-letter": "send_documents",
        "rm-review": "request_review",
        "rm-cancel": "change_request_status",
        "rm-delete": "delete_requests",
        "rm-link": "view_clients",
    }

    def setUp(self):
        self.main = RequestMain.objects.create(
            phone="+48501600300", email="jan@client.pl", message="Dzień dobry"
        )
        self.url = reverse("admin:zetom_requestmain_change", args=[self.main.pk])

    def _page(self, codes):
        role = Role.objects.create(
            name="r", code=f"r{Role.objects.count()}", level=10, request_scope="all"
        )
        role.permissions.set(
            Permission.objects.filter(code__in=["view_requests", *codes])
        )
        user = get_user_model().objects.create_user(
            f"u{role.pk}", password="x", is_staff=True
        )
        user.profile.role = role
        user.profile.save()
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_each_window_needs_its_right(self):
        codes = {"edit_requests", *self.WINDOWS.values()}
        full = self._page(codes)
        for window, code in self.WINDOWS.items():
            with self.subTest(window=window):
                self.assertIn('<dialog class="z-dialog z-dialog--', full)
                self.assertIn(f'id="{window}"', full)
                self.assertIn(f'data-open="{window}"', full)
                less = self._page(codes - {code})
                self.assertNotIn(f'id="{window}"', less)
                self.assertNotIn(f'data-open="{window}"', less)

    def test_edit_client_window_needs_the_right_to_edit_clients(self):
        less = self._page({"edit_requests", "view_clients"})
        self.assertNotIn('id="rm-edit"', less)
        full = self._page({"edit_requests", "view_clients", "edit_clients"})
        self.assertIn('id="rm-edit"', full)

    def test_unlinking_does_not_need_the_client_base(self):
        client = Client.objects.create(
            first_name="Ewa", last_name="Bąk", phone="+48501600301"
        )
        RequestClientLink.objects.create(request=self.main, client=client)
        html = self._page({"edit_requests"})
        self.assertIn(f'js-unlink-client" data-client="{client.pk}"', html)
        self.assertNotIn(f'js-edit-client" data-client="{client.pk}"', html)
        url = reverse(
            "admin:zetom_requestmain_unlink_client_json", args=[self.main.pk, client.pk]
        )
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertFalse(RequestClientLink.objects.exists())
        self.assertNotIn("js-unlink-client", self._page(set()))

    def test_a_document_window_names_the_number_and_the_company(self):
        offer = Oferta.objects.create(
            from_main=self.main, phone="+48501600300", company_name="Acme"
        )
        self.client.force_login(
            get_user_model().objects.create_superuser("root", "r@zetom.pl", "x")
        )
        html = self.client.get(
            reverse("admin:zetom_oferta_change", args=[offer.pk])
        ).content.decode()
        about = html.split('id="doc-ask-about">')[1].split("</p>")[0]
        self.assertIn(f"{offer.pk:04d}", about)
        self.assertTrue(about.endswith(" · Acme"), about)

    def test_resolve_window_needs_an_open_review_and_the_right(self):
        self.assertNotIn('id="rm-resolve"', self._page({"resolve_review"}))
        boss = get_user_model().objects.create_superuser("asks", "a@zetom.pl", "x")
        Notification.objects.create(
            recipient=boss,
            actor=boss,
            kind=NotificationKind.REVIEW_REQUEST,
            target=self.main,
        )
        full = self._page({"resolve_review"})
        self.assertIn('id="rm-resolve"', full)
        self.assertIn('data-open="rm-resolve"', full)
        self.assertNotIn('id="rm-resolve"', self._page({"request_review"}))

    def test_a_client_is_edited_and_created_only_with_the_right(self):
        self.assertNotIn('value="new"', self._page({"edit_requests", "view_clients"}))
        self.assertIn(
            'value="new"', self._page({"edit_requests", "view_clients", "edit_clients"})
        )

    def test_only_a_document_in_progress_goes_to_staff(self):
        self.client.force_login(
            get_user_model().objects.create_superuser("boss", "b@zetom.pl", "x")
        )
        offer = Oferta.objects.create(from_main=self.main, phone="+48501600300")
        self.assertNotContains(self.client.get(self.url), 'data-kind="oferta"')
        Oferta.objects.filter(pk=offer.pk).update(status=Status.in_progress)
        self.assertContains(
            self.client.get(self.url), f'value="{offer.pk}" data-kind="oferta" checked'
        )

    def test_the_letter_shows_what_the_client_wrote(self):
        self.assertIn(
            '<blockquote tabindex="0">Dzień dobry</blockquote>',
            self._page({"send_documents"}),
        )
