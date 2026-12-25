# claude — the search of the windows (services_lookup)
from pathlib import Path

from django.conf import settings
from django.urls import reverse

from crm.clients.models import Client, Company, CompanyPersonLink
from crm.users.models import Permission
from crm.zetom.models import RequestClientLink, RequestMain
from crm.zetom.tests.test_document_access import (
    DATA,
    FOREIGN,
    DocumentAccessBase,
    make_user,
)


# claude
class LookupTests(DocumentAccessBase):
    def setUp(self):
        super().setUp()
        self.anna.profile.extra_permissions.add(
            *Permission.objects.filter(
                code__in=[
                    "view_clients",
                    "edit_clients",
                    "edit_requests",
                    "view_requests",
                ]
            )
        )
        self.client.force_login(self.anna)
        self.lg = Company.objects.create(
            name="LG Polska", nip="5260250274", city="Katowice"
        )
        self.jan = Client.objects.create(
            first_name="Jan",
            last_name="Kowalski",
            phone="+48500600700",
            email="jk@lg.pl",
        )
        self.ola = Client.objects.create(
            first_name="Ola", last_name="Nowak", phone="+48511222333"
        )
        self.solo = Client.objects.create(
            first_name="Adam", last_name="Kowalczyk", phone="+48600700800"
        )
        for person in (self.jan, self.ola):
            CompanyPersonLink.objects.create(company=self.lg, person=person)

    def _ask(self, q, **more):
        response = self.client.get(reverse("clients:lookup"), {"q": q, **more})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def _people(self, answer):
        rows = [p for c in answer["companies"] for p in c["people"]] + answer["people"]
        return {p["id"] for p in rows}

    def test_a_company_comes_with_all_its_people_a_person_with_the_company(self):
        answer = self._ask("LG")
        self.assertEqual(self._people(answer), {self.jan.pk, self.ola.pk})
        self.assertEqual(answer["companies"][0]["nip"], "5260250274")
        answer = self._ask("kowal")
        self.assertEqual(self._people(answer), {self.jan.pk, self.solo.pk})
        self.assertEqual(answer["found"], {"companies": 1, "people": 2})

    def test_the_way_it_is_typed_does_not_matter(self):
        for q in (
            "Jan Kowalski",
            "kowalski jan",
            "+48 500 600",
            "(500) 600-700",
            "0048500600700",
            "500.600.700",
        ):
            with self.subTest(q=q):
                self.assertEqual(self._people(self._ask(q)), {self.jan.pk})
        for q in ("526-025", "PL 526 025 02 74", "526"):
            with self.subTest(q=q):
                self.assertEqual(self._ask(q)["companies"][0]["id"], self.lg.pk)

    def test_too_little_is_said_and_finds_nothing(self):
        for q in ("", "L", "52", "+4", "%"):
            with self.subTest(q=q):
                answer = self._ask(q)
                self.assertEqual(
                    (answer["short"], answer["companies"], answer["people"]),
                    (True, [], []),
                )
        self.assertEqual(self._people(self._ask("%%")), set())

    def test_rows_stop_at_the_limit(self):
        Company.objects.bulk_create(Company(name=f"Seria {n:02}") for n in range(70))
        self.assertEqual(len(self._ask("Seria")["companies"]), 12)
        self.assertEqual(self._ask("Seria", offset=12)["companies"], [])
        seen = []
        for offset, more in ((0, True), (20, True), (40, False), (60, False)):
            answer = self._ask("Seria", request=self.main.pk, offset=offset)
            self.assertEqual(
                (answer["more"], answer["capped"], answer["found"]["companies"]),
                (more, True, 70),
            )
            seen += [c["name"] for c in answer["companies"]]
        self.assertEqual(seen, [f"Seria {n:02}" for n in range(60)])

    def test_companies_run_out_in_the_middle_of_a_page(self):
        Company.objects.bulk_create(Company(name=f"Mix {n:02}") for n in range(15))
        Client.objects.bulk_create(
            Client(first_name="Mix", last_name=f"P{n:02}") for n in range(10)
        )
        first = self._ask("Mix", request=self.main.pk)
        second = self._ask("Mix", request=self.main.pk, offset=20)
        self.assertEqual(
            (len(first["companies"]), len(first["people"]), first["more"]),
            (15, 5, True),
        )
        self.assertEqual(
            (len(second["companies"]), len(second["people"]), second["more"]),
            (0, 5, False),
        )

    def test_requests_are_counted_as_this_user_sees_them(self):
        hidden = RequestMain.objects.create(departments=[FOREIGN], **DATA)
        for request in (self.main, hidden):
            RequestClientLink.objects.create(request=request, client=self.jan)
        person = self._ask("Jan Kowalski", request=self.main.pk)["companies"][0][
            "people"
        ][0]
        self.assertEqual((person["linked"], person["requests"]), (True, 1))
        self.assertNotIn(
            "requests", self._ask("Jan Kowalski")["companies"][0]["people"][0]
        )

    def test_the_link_window_needs_the_rights_of_its_search(self):
        card = reverse("admin:zetom_requestmain_change", args=[self.main.pk])
        self.assertContains(self.client.get(card), 'id="rm-link"')
        role = self.anna.profile.role
        for code in ("view_requests", "view_clients"):
            role.permissions.set(
                Permission.objects.filter(
                    code__in={"edit_requests", "view_requests", "view_clients"} - {code}
                )
            )
            self.anna.profile.extra_permissions.clear()
            page = self.client.get(card)
            self.assertNotContains(page, 'id="rm-link"', msg_prefix=code)
            link = reverse(
                "admin:zetom_requestmain_link_client_json",
                args=[self.main.pk, self.jan.pk],
            )
            self.assertEqual(self.client.post(link).status_code, 403, code)

    def test_a_request_this_user_does_not_work_with_is_not_found(self):
        hidden = RequestMain.objects.create(departments=[FOREIGN], **DATA)
        url = reverse("clients:lookup")
        for pk in (hidden.pk, 999999, "abc"):
            self.assertEqual(
                self.client.get(url, {"q": "LG", "request": pk}).status_code, 404
            )
        self.main.assigned_to.remove(self.anna)
        self.assertEqual(
            self.client.get(url, {"q": "LG", "request": self.main.pk}).status_code, 404
        )

    def test_seeing_clients_is_not_enough_to_ask_about_a_request(self):
        role = self.anna.profile.role
        role.permissions.remove(*role.permissions.filter(code="view_requests"))
        self.anna.profile.extra_permissions.set(
            Permission.objects.filter(code="view_clients")
        )
        url = reverse("clients:lookup")
        self.assertEqual(self.client.get(url, {"q": "LG"}).status_code, 200)
        self.assertEqual(
            self.client.get(url, {"q": "LG", "request": self.main.pk}).status_code, 404
        )

    def test_the_number_of_queries_does_not_grow_with_the_rows(self):
        def queries():
            from django.db import connection
            from django.test.utils import CaptureQueriesContext

            with CaptureQueriesContext(
                connection,
            ) as seen:
                self._ask("firma", request=self.main.pk)
            return len(seen)

        def add(count, start):
            for n in range(start, start + count):
                company = Company.objects.create(name=f"Firma {n}")
                person = Client.objects.create(first_name="A", last_name=f"B{n}")
                CompanyPersonLink.objects.create(company=company, person=person)

        add(1, 0)
        few = queries()
        add(15, 1)
        self.assertEqual(queries(), few)

    def test_a_new_person_goes_into_the_picked_company(self):
        url = reverse("admin:zetom_requestmain_create_client_json", args=[self.main.pk])
        for wrong in ("999999", "x"):
            self.assertEqual(
                self.client.post(url, {"company_id": wrong}).status_code, 404
            )
        self.assertEqual(self.main.client_links.count(), 0)
        answer = self.client.post(url, {"company_id": self.lg.pk}).json()
        self.assertTrue(answer["ok"], answer)
        self.assertTrue(
            CompanyPersonLink.objects.filter(
                company=self.lg, person=answer["pk"]
            ).exists()
        )
        self.assertFalse(
            Company.objects.filter(name="Acme").exists()
        )  # the company of the request is not created


# claude
class RequestPickNeedsViewRequestsTests(DocumentAccessBase):
    # a client added with "link a request": the request is one this user may read
    def test_without_view_requests_a_request_cannot_be_picked(self):
        from crm.clients.views import _resolve_request_pick

        clerk = make_user("clerk", departments=["DEPARTMENT_1"])
        found, error = _resolve_request_pick("osoba", "main", str(self.main.pk), clerk)
        self.assertEqual((found[0], error), (self.main, None))
        role = clerk.profile.role
        role.permissions.remove(*role.permissions.filter(code="view_requests"))
        clerk = type(clerk).objects.get(pk=clerk.pk)
        found, error = _resolve_request_pick("osoba", "main", str(self.main.pk), clerk)
        self.assertIsNone(found)
        self.assertTrue(error)


# claude
class AccessLogTests(DocumentAccessBase):
    # ?q= holds names and phone numbers of clients
    def test_the_access_log_has_no_query_string_and_no_referer(self):
        docker = (Path(settings.BASE_DIR) / "Dockerfile").read_text()
        [line] = [row for row in docker.splitlines() if "access-logformat" in row]
        for leak in ("%(q)s", "%(r)s", "%(f)s"):
            self.assertNotIn(leak, line)
