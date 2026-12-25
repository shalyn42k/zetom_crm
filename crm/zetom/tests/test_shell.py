# claude
"""The menu, the header and the title around every screen."""

import re

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from crm.clients.models import Client, Company
from crm.users.models import Role
from crm.zetom.models import Oferta, RequestMain, RequestNull

User = get_user_model()

BASE = {
    "first_name": "Jan", "last_name": "Kowalski", "phone": "+48501600300",
    "email": "jan@client.pl", "company_name": "Acme", "departments": ["DEPARTMENT_0"],
}


def heading(response):
    """Text of the page title and the link back (or None)."""
    head = re.search(r'(?s)<div class="zs-head">.*?</h1>', response.content.decode())[0]
    title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.search(r"(?s)<h1>.*</h1>", head)[0])).strip()
    back = re.search(r'class="zs-back" href="([^"]+)"', head)
    return title, back and back[1]


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
    LANGUAGE_CODE="en",
)
class ShellTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = User.objects.create_superuser("root", "root@zetom.pl", "x")
        cls.specialist = User.objects.create_user("spec", password="x", is_staff=True)
        cls.specialist.profile.role = Role.objects.get(code="specialist")
        cls.specialist.profile.departments = ["DEPARTMENT_0"]
        cls.specialist.profile.save()
        cls.main = RequestMain.objects.create(**BASE)
        cls.oferta = Oferta.objects.create(from_main=cls.main, **BASE)

    def get(self, url, user=None, language="en"):
        self.client.force_login(user or self.root)
        response = self.client.get(url, HTTP_ACCEPT_LANGUAGE=language)
        self.assertEqual(response.status_code, 200, url)
        return response

    def test_a_page_of_the_menu_is_called_like_its_menu_item(self):
        for name, title in (
            ("admin:index", "Hello, root"),
            ("notification:inbox", "Inbox"),
            ("admin:zetom_requestnull_changelist", "New requests"),
            ("admin:zetom_requestmain_changelist", "Requests"),
            ("admin:zetom_oferta_changelist", "Offers"),
            ("admin:clients_client_changelist", "Clients"),
        ):
            with self.subTest(name):
                self.assertEqual(heading(self.get(reverse(name))), (title, None))

    def test_a_page_inside_leads_back_to_its_list(self):
        person = Client.objects.create(first_name="Anna", last_name="Nowak", email="anna@client.pl")
        company = Company.objects.create(name="Acme", nip="1234563218")
        clients = reverse("admin:clients_client_changelist")
        for url, back in (
            (reverse("admin:zetom_oferta_change", args=[self.oferta.pk]),
             reverse("admin:zetom_requestmain_change", args=[self.main.pk])),
            (reverse("admin:zetom_requestmain_change", args=[self.main.pk]),
             reverse("admin:zetom_requestmain_changelist")),
            (reverse("admin:clients_client_change", args=[person.pk]), clients),
            (reverse("admin:clients_company_change", args=[company.pk]), clients),
        ):
            with self.subTest(url):
                self.assertEqual(heading(self.get(url))[1], back)

    def test_every_page_has_a_title(self):
        for name in ("user_profile_edit", "admin:users_task_add", "admin:zetom_requestmain_add"):
            with self.subTest(name):
                self.assertTrue(heading(self.get(reverse(name)))[0])

    def test_a_page_shows_one_title(self):
        """A page with a title of its own hides the one of the header."""
        trashed = RequestMain.objects.create(**BASE)
        trashed.status = "deleted"
        trashed.save()
        trashed.delete()
        for url in (
            reverse("admin:auth_user_change", args=[self.specialist.pk]),
            reverse("admin:zetom_requestmain_change", args=[self.main.pk]),
            reverse("admin:zetom_deletedrequest_change", args=[trashed.pk]),
            reverse("admin:zetom_oferta_change", args=[self.oferta.pk]),
            reverse("admin:zetom_requestmain_activity_calendar"),
            reverse("user_profile_edit"),
        ):
            with self.subTest(url):
                titles = re.findall(r"<h1[^>]*>", self.get(url).content.decode())
                titles = [t for t in titles if "de-paper" not in t]
                own = [t for t in titles if "zs-own-title" in t]
                self.assertEqual(len(titles), 2 if own else 1, titles)

    def test_the_menu_counts_new_requests_the_person_can_see(self):
        RequestNull.objects.create(**BASE)
        RequestNull.objects.create(**{**BASE, "departments": ["DEPARTMENT_1"]})
        from crm.zetom.templatetags.shell import new_requests_count

        for user, count in ((self.root, "2"), (self.specialist, "1")):
            request = self.get(reverse("admin:index"), user).wsgi_request
            self.assertEqual(new_requests_count(request), count)
        RequestNull.objects.all().delete()
        self.assertEqual(new_requests_count(request), "")

    def test_the_menu_hides_what_the_role_may_not_open(self):
        def menu(user):
            html = self.get(reverse("admin:index"), user).content.decode()
            return re.search(r'(?s)<\w+ [^>]*id="nav-sidebar".*?</nav>', html)[0]

        roles = reverse("admin:users_role_changelist")
        self.assertIn(roles, menu(self.root))
        self.assertNotIn(roles, menu(self.specialist))
        self.assertNotIn("Administration", menu(self.specialist))

    def test_the_search_of_the_header_finds_a_request(self):
        html = self.get(reverse("admin:index")).content.decode()
        self.assertRegex(html, r'class="zs-search"[^>]*action="' + reverse("admin:zetom_requestmain_changelist"))
        other = RequestMain.objects.create(**{**BASE, "company_name": "Other", "email": "o@other.pl"})
        for query in ("Acme", "Kowalski", "jan@client"):
            with self.subTest(query):
                found = self.get(reverse("admin:zetom_requestmain_changelist") + "?q=" + query)
                self.assertIn(self.main, found.context["cl"].queryset)
        self.assertNotIn(other, self.get(
            reverse("admin:zetom_requestmain_changelist") + "?q=Acme").context["cl"].queryset)

    def test_groups_of_the_menu_fold(self):
        def unfolded(url):
            page = self.get(url).content.decode()
            return {name for name, attrs in re.findall(r'data-nav="(\w+)"([^>]*)>', page) if "open" in attrs}

        self.assertEqual(unfolded(reverse("admin:index")), {"sales", "clients"})
        # the group of the open page is never folded
        self.assertEqual(unfolded(reverse("admin:users_role_changelist")), {"sales", "clients", "administration"})
        self.assertEqual(
            unfolded(reverse("admin:auth_user_change", args=[self.specialist.pk])),
            {"sales", "clients", "administration"},
        )

    def test_the_menu_is_translated(self):
        html = self.get(reverse("admin:index"), language="pl").content.decode()
        for text in ("Pulpit", "Nowe zgłoszenia", "Sprzedaż", "Administracja"):
            self.assertIn(text, html)

    def test_a_popup_has_no_menu_and_no_header(self):
        html = self.get(reverse("admin:zetom_requestmain_add") + "?_popup=1").content.decode()
        self.assertNotIn('class="zs-top"', html)


class FontTests(SimpleTestCase):
    def test_every_file_of_the_font_is_there(self):
        from django.conf import settings

        css = settings.BASE_DIR / "static/css/fonts.css"
        urls = re.findall(r"url\(['\"]?([^'\")]+)", css.read_text())
        self.assertTrue(urls)
        for url in urls:
            self.assertTrue((css.parent / url).resolve().is_file(), url)
