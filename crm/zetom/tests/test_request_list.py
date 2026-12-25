# claude
"""The list of requests: groups, whose they are, order, search, filters and
the trash. The rule of the next step itself is in test_request_way.py."""

from datetime import UTC, datetime, timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from crm.notification.models import Notification, NotificationKind
from crm.status_manager.models import StatusHistory
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.users.models import Role
from crm.zetom.models import Oferta, RequestMain, StepNote, Wniosek, Zlecenie
from crm.zetom.services import dashboard, request_list
from crm.zetom.services.per_req_perms import is_on_documents_team
from crm.zetom.services.request_list import CLOSED, OURS, URGENT, WAITING

from .test_document_access import FOREIGN, OWN, make_user

User = get_user_model()
V = Oferta.Verification
URL = reverse("admin:zetom_requestmain_changelist")
JSON = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
DOC = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@client.pl",
}


class RequestListTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "b@zetom.pl", "x")
        self.worker = make_user("worker", departments=[OWN])
        self.client.force_login(self.boss)

    def make(self, name, main=None, **fields):
        fields = {"departments": [OWN], **DOC, **fields}
        request = RequestMain.objects.create(company_name=name, **fields)
        if main:
            request.owners.add(main)
        return request

    def remind(self, target, **ahead):
        return StepNote.objects.create(
            author=self.boss,
            target=target,
            kind=StepNote.Kind.REMINDER,
            text="Call",
            next_contact_at=timezone.now() + timedelta(**ahead),
        )

    def page(self, user=None, **params):
        if user:
            self.client.force_login(user)
        response = self.client.get(URL, params)
        self.assertEqual(response.status_code, 200, response.headers.get("Location"))
        return response

    def rows(self, user=None, **params):
        """[(group, [names])] as they stand on the page."""
        bodies = self.page(user, **params).context["list"]["bodies"]
        return [(b.get("name"), [r["title"] for r in b["rows"]]) for b in bodies]

    def names(self, user=None, **params):
        return [name for _g, names in self.rows(user, **params) for name in names]

    # ---- groups ------------------------------------------------------------------

    def test_groups_and_their_order(self):
        late = self.make("Late", self.boss)
        self.remind(late, days=-2)
        later = self.make("Later", self.boss)
        order = Zlecenie.objects.create(from_main=later, **DOC)
        self.remind(order, days=-5)  # the reminder of a document counts too
        self.make("Nobody")
        self.make("New", self.boss)
        returned = self.make("Returned", self.boss)
        Oferta.objects.create(from_main=returned, verification_status=V.REJECTED, **DOC)
        sent = self.make("Sent", self.boss)
        Oferta.objects.create(from_main=sent, status=Status.waiting, **DOC)
        planned = self.make("Planned", self.boss)
        self.remind(planned, days=9)
        self.make("Done", self.boss, status=RequestStatus.closed)
        self.assertEqual(
            self.rows(czyje="wszystkie"),
            [
                (URGENT, ["Later", "Late", "Nobody"]),
                (OURS, ["Returned", "New", "Planned"]),
                (WAITING, ["Sent"]),
                (CLOSED, []),  # only counted until somebody asks
            ],
        )
        shown = self.rows(czyje="wszystkie", koniec="1")
        self.assertEqual(shown[-1], (CLOSED, ["Done"]))
        self.assertEqual(self.names(czyje="wszystkie", grupa=WAITING), ["Sent"])
        self.assertEqual(self.names(czyje="wszystkie", grupa=CLOSED), ["Done"])

    def test_urgent_is_the_one_nobody_works_on(self):
        self.make("Nobody")
        self.make("Main only", self.worker)
        for name, status in (("Team", Status.new), ("Team, sent", Status.waiting)):
            request = self.make(name)
            request.assigned_to.add(self.worker)
            Oferta.objects.create(from_main=request, status=status, **DOC)
        rows = self.rows(czyje="wszystkie")
        self.assertEqual(rows[0], (URGENT, ["Nobody"]))
        # the boss still has to choose the main person, the worker only waits
        self.assertEqual(len(rows[1][1]), 3)
        self.assertContains(self.page(), "no main person, 1 in the team")
        rows = dict(self.rows(self.worker, czyje="wszystkie"))
        self.assertEqual(rows[WAITING], ["Team, sent"])

    def test_the_dashboard_says_the_same_about_nobody(self):
        self.make("Nobody")
        self.make("Closed", status=RequestStatus.closed)
        self.make("Main only", self.worker)
        self.make("Team").assigned_to.add(self.worker)
        for user in (self.boss, make_user("head", "department_head", head_of=[OWN])):
            items = dashboard.waiting_for(user).items
            asked = [i.request.company_name for i in items if i.kind == "nobody"]
            self.assertEqual(asked, ["Nobody"])
            self.assertEqual(dict(self.rows(user, czyje="wszystkie"))[URGENT], asked)

    def test_a_check_is_urgent_only_for_the_one_who_was_asked(self):
        request = self.make("Checked", self.worker)
        offer = Oferta.objects.create(
            from_main=request,
            verification_status=V.PENDING,
            verification_requested_by=self.worker,
            verification_requested_at=timezone.now(),
            **DOC,
        )
        Notification.objects.create(
            recipient=self.boss, kind=NotificationKind.REVIEW_REQUEST, target=offer
        )
        page = self.page(czyje="moje")
        self.assertContains(page, "worker asks you to check it")
        self.assertEqual(page.context["list"]["bodies"][0]["name"], URGENT)
        page = self.page(self.worker)
        self.assertContains(page, "Checked by: boss")
        self.assertEqual(page.context["list"]["bodies"][0]["name"], WAITING)

    def test_the_next_step_is_the_one_of_the_card(self):
        states = (
            {},
            {"verification_status": V.APPROVED},
            {"verification_status": V.REJECTED},
            {"status": Status.waiting},
        )
        for number, state in enumerate(states):
            request = self.make(f"R{number}", self.boss)
            Oferta.objects.create(from_main=request, **state, **DOC)
        busy = self.make("Busy", self.boss)
        Zlecenie.objects.create(from_main=busy, status=Status.waiting, **DOC)
        Oferta.objects.create(from_main=busy, **DOC)
        for body in self.page(czyje="moje").context["list"]["bodies"]:
            for row in body["rows"]:
                card = self.client.get(row["url"]).context["following"]
                self.assertEqual(row["state"], card["state"]["label"], row["title"])
                self.assertEqual(row["square"], card["state"]["kind"], row["title"])

    def test_done_documents_and_an_open_request(self):
        request = self.make("Half", self.boss)
        order = Zlecenie.objects.create(from_main=request, status=Status.done, **DOC)
        Wniosek.objects.create(
            from_main=request, from_zlecenie=order, status=Status.done, **DOC
        )
        self.assertContains(self.page(), "The offer is missing.")

    # ---- whose ---------------------------------------------------------------------

    def test_mine(self):
        self.make("I lead", self.worker)
        self.make("I work").assigned_to.add(self.worker)
        self.make("Of my department")
        mine = {"I lead", "I work"}
        self.assertEqual(set(self.names(self.worker)), mine)
        self.assertEqual(set(self.names(czyje="moje")), mine)
        self.assertEqual(len(self.names(czyje="wszystkie")), 3)
        # who says who leads a request has those that nobody leads
        self.assertEqual(set(self.names(self.boss)), {"I work", "Of my department"})

    def test_nothing_of_mine_opens_all(self):
        self.make("Theirs", self.boss)
        page = self.page(self.worker)
        self.assertEqual(page.context["list"]["scope"], "wszystkie")
        self.assertEqual(self.names(self.worker, czyje="moje"), [])
        self.assertContains(self.page(czyje="moje"), "You do not work on any request")

    def test_an_address_with_a_filter_means_all(self):
        self.make("Mine", self.worker)
        self.make("Theirs", self.boss)
        self.assertEqual(len(self.names(self.worker, stan="otwarte")), 2)
        self.assertEqual(self.names(self.worker, q="Theirs"), ["Theirs"])

    def test_numbers_do_not_tell_about_hidden_requests(self):
        self.make("Mine", self.worker)
        hidden = self.make("Hidden", self.boss, departments=[FOREIGN])
        self.remind(hidden, days=-1)
        page = self.page(self.worker)
        self.assertEqual([s["number"] for s in page.context["list"]["scopes"]], [1, 1])
        self.assertEqual(page.context["list"]["elsewhere"], 0)
        self.assertNotIn(FOREIGN, page.content.decode())
        self.assertEqual(self.names(self.worker, q="Hidden"), [])

    def test_urgent_for_others(self):
        self.remind(self.make("Theirs", self.worker), days=-1)
        page = self.page()
        self.assertEqual(page.context["list"]["elsewhere"], 0)  # all are on the page
        self.make("Mine", self.boss)
        page = self.page(czyje="moje")
        self.assertEqual(page.context["list"]["elsewhere"], 1)
        address = page.context["list"]["elsewhere_url"]
        self.assertContains(self.client.get(URL + address), "Theirs")

    def test_closed_ones_wait_for_a_press_in_every_order(self):
        self.make("Open", self.boss)
        self.make("Done", self.boss, status=RequestStatus.closed)
        page = {"czyje": "wszystkie", "kolej": "nowe"}
        self.assertEqual(self.rows(**page), [(None, ["Open"]), (CLOSED, [])])
        self.assertContains(self.page(**page), "koniec=1")
        self.assertEqual(
            self.rows(**page, koniec="1"), [(None, ["Done", "Open"]), (CLOSED, [])]
        )

    def test_the_team_of_documents_is_the_same_rule(self):
        requests = [self.make("A"), self.make("B", departments=[FOREIGN])]
        requests[0].assigned_to.add(self.worker)
        users = [self.boss, self.worker, make_user("aud", "auditor")]
        users.append(make_user("head", "department_head", head_of=[FOREIGN]))
        Role.objects.create(code="own", name="own", level=10, request_scope="all")
        users.append(make_user("own", "own"))
        for user in users:
            for request in requests:
                team = list(request.assigned_to.values_list("pk", flat=True))
                with self.subTest(user=user.username, request=request.company_name):
                    self.assertEqual(
                        request_list._on_team(user, request, team),
                        is_on_documents_team(user, request),
                    )

    # ---- order, pages, money ----------------------------------------------------------

    def test_orders(self):
        for days, name in ((3, "Old"), (1, "New"), (2, "Middle")):
            request = self.make(name, self.boss)
            RequestMain.objects.filter(pk=request.pk).update(
                created_at=timezone.now() - timedelta(days=days),
                updated_at=timezone.now() - timedelta(days=10 - days),
            )
        self.assertEqual(self.rows(kolej="nowe"), [(None, ["New", "Middle", "Old"])])
        self.assertContains(self.page(kolej="nowe", q="zzz"), "No request matches")
        self.assertEqual(self.names(kolej="stare"), ["Old", "Middle", "New"])
        self.assertEqual(self.names(kolej="zmiana"), ["Old", "Middle", "New"])

    def test_pages(self):
        RequestMain.objects.bulk_create(
            RequestMain(company_name=f"R{n:02}", departments=[OWN], **DOC)
            for n in range(60)
        )
        first, second = self.page(p=1), self.page(p=2)
        self.assertContains(first, "Shown: 1–50 of 60")
        self.assertContains(second, "Shown: 51–60 of 60")
        titles = [
            row["title"]
            for page in (first, second)
            for body in page.context["list"]["bodies"]
            for row in body["rows"]
        ]
        self.assertEqual(len(set(titles)), 60)
        self.assertContains(self.page(p=99), "Shown: 51–60 of 60")

    def test_net_value_is_the_sum_of_all_offers(self):
        request = self.make("Rich", self.boss)
        self.assertContains(self.page(), "no offer")
        for price in (1000, 250):
            Oferta.objects.create(from_main=request, price=price, **DOC)
        self.assertContains(self.page(), "1.250,00 zł")

    def test_the_number_of_queries_does_not_grow(self):
        def add(number):
            now = timezone.now()
            for index in range(number):
                request = self.make("R", self.boss if index % 2 else None)
                request.assigned_to.add(self.worker)
                offer = Oferta.objects.create(
                    from_main=request,
                    verification_status=V.PENDING,
                    verification_requested_at=now,
                    **DOC,
                )
                Zlecenie.objects.create(from_main=request, **DOC)
                self.remind(offer, days=-1).notify_users.add(self.worker)
                Notification.objects.create(
                    recipient=self.boss,
                    kind=NotificationKind.REVIEW_REQUEST,
                    target=offer,
                )
                self.make("Closed", self.boss, status=RequestStatus.closed)

        def count(user):
            self.client.force_login(user)
            with CaptureQueriesContext(
                connection,
            ) as queries:
                self.client.get(URL, {"czyje": "wszystkie", "koniec": "1"})
            return len(queries)

        add(2)
        for user in (self.boss, self.worker):
            count(user)
        before = [count(user) for user in (self.boss, self.worker)]
        add(6)
        self.assertEqual([count(u) for u in (self.boss, self.worker)], before)

    # ---- search and filters --------------------------------------------------------------

    def test_search(self):
        found = self.make("Wanted", company_nip="1234563218")
        self.make("Other", phone="+48999888777", email="x@other.pl")
        offer = Oferta.objects.create(from_main=found, offer_number="LTO/088", **DOC)
        order = Zlecenie.objects.create(from_main=found, **DOC)
        year = found.created_at.year
        for text in (
            "wanted",
            "501 600 300",
            "+48 501-600-300",
            "123-456-32-18",
            f"REQ-{year}-{found.pk:04d}",
            f"req-{year}-{found.pk}",
            "lto/088",
            f"OFR-{year}-{offer.pk:04d}",
            f"ZLC-{year}-{order.pk:04d}",
        ):
            with self.subTest(text):
                self.assertEqual(self.names(q=text), ["Wanted"])
        for text in (
            f"REQ-{year - 1}-{found.pk:04d}",
            "WNI-2026-0001",
            "²²²",
            "9" * 30,
        ):
            with self.subTest(text):
                self.assertEqual(self.names(q=text), [])
        offer.delete()
        self.assertEqual(self.names(q="LTO/088"), [])

    def test_a_closed_request_is_found(self):
        self.make("Done", status=RequestStatus.closed)
        self.assertEqual(self.rows(q="Done"), [(CLOSED, ["Done"])])

    def test_departments_are_only_those_of_visible_requests(self):
        def names(user=None):
            fields = self.page(user).context["list"]["fields"]
            return [f["name"] for f in fields]

        self.make("Own")
        self.assertNotIn("dzial", names())  # one: nothing to choose
        self.make("Foreign", departments=[FOREIGN])
        self.assertIn("dzial", names())
        self.assertEqual(self.names(dzial=FOREIGN), ["Foreign"])
        self.assertNotIn("dzial", names(self.worker))

    def test_a_filter_without_a_field_is_named_and_can_be_taken_away(self):
        self.make("Fine", self.boss)
        late = self.make("Late", self.boss)
        self.remind(late, days=-1)
        page = self.page(stan="po-terminie", czyje="moje")
        (chip,) = page.context["list"]["chips"]
        self.assertEqual(chip["name"], "Open and late")
        self.assertContains(page, 'name="stan" value="po-terminie"')
        rest = self.client.get(URL + chip["url"]).context["list"]
        self.assertEqual((rest["found"], rest["scope"]), (2, "moje"))

    def test_wrong_values_change_nothing(self):
        self.make("One")
        page = self.page(czyje="x", grupa="x", kolej="x", p="x")
        self.assertEqual(page.context["list"]["found"], 1)

    # ---- rights ------------------------------------------------------------------------------

    def test_buttons_follow_the_rights(self):
        self.make("One")
        page = self.page()
        self.assertContains(page, "data-select")
        self.assertContains(page, reverse("admin:zetom_requestmain_add"))
        page = self.page(make_user("aud", "auditor"))
        self.assertNotContains(page, "data-select")
        self.assertNotContains(page, 'id="rl-trash"')
        self.assertNotContains(page, reverse("admin:zetom_requestmain_add"))

    def test_the_year_of_a_number(self):
        request = self.make("New Year")
        # 00:30 on the 1st of January in Warsaw, the number still says 2025
        moment = datetime(2025, 12, 31, 23, 30, tzinfo=UTC)
        RequestMain.objects.filter(pk=request.pk).update(created_at=moment)
        code = f"-{request.pk:04d}"
        self.assertEqual(self.names(q="REQ-2025" + code), ["New Year"])
        self.assertEqual(self.names(q="2025" + code), ["New Year"])
        self.assertEqual(self.names(q="REQ-2026" + code), [])
        for year in ("0000", "0001", "1999", "9999"):
            with self.subTest(year=year):
                self.assertEqual(self.names(q=f"{year}{code}"), [])

    def test_several_go_to_the_trash_with_one_reason(self):
        first, second, third = (self.make(name) for name in "ABC")
        data = {
            "action": "delete_selected",
            "post": "yes",
            "_selected_action": [first.pk, second.pk],
        }
        answer = self.client.post(URL, {**data, "reason": " "}, **JSON).json()
        self.assertEqual(
            (answer["ok"], answer["error"]), (False, "Reason is required.")
        )
        self.assertEqual(RequestMain.objects.count(), 3)
        answer = self.client.post(URL, {**data, "reason": "Spam"}, **JSON).json()
        self.assertTrue(answer["ok"])
        self.assertContains(self.page(), "Moved to trash, requests: 2.")
        gone = self.client.post(URL, {**data, "reason": "Spam"}, **JSON).json()
        self.assertFalse(gone["ok"])
        self.assertEqual(list(RequestMain.objects.all()), [third])
        history = StatusHistory.objects.filter(new_status=RequestStatus.deleted)
        self.assertEqual({row.reason for row in history}, {"Spam"})

    def test_there_is_no_way_to_the_trash_without_a_reason(self):
        request = self.make("One")
        data = {"post": "yes", "index": "0", "_selected_action": [request.pk]}
        for actions in (
            ["delete_selected", "x"],
            ["x", "delete_selected"],
            ["delete_selected"],
        ):
            for index in ("0", "1"):
                with self.subTest(actions=actions, index=index):
                    self.client.post(URL, {**data, "action": actions, "index": index})
                    self.assertTrue(RequestMain.objects.filter(pk=request.pk).exists())
        self.client.post(URL, {"action": "delete_selected", **data, "post": ""})
        self.assertTrue(RequestMain.objects.filter(pk=request.pk).exists())

    def test_the_trash_needs_the_right(self):
        request = self.make("One")
        self.client.force_login(self.worker)
        self.client.post(
            URL,
            {
                "action": "delete_selected",
                "post": "yes",
                "reason": "x",
                "_selected_action": [request.pk],
            },
        )
        self.assertTrue(RequestMain.objects.filter(pk=request.pk).exists())
