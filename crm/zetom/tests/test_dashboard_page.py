# claude — the dashboard and the day page: what each person is offered and what
# the buttons do. The numbers themselves are in test_dashboard_data.py
from datetime import timedelta

from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from crm.users.models import Task
from crm.zetom.models import Oferta, StepNote
from crm.zetom.services.step_notes import mark_reminder_done

from .test_dashboard_data import AWAY, HOME, DashboardBase, V, remind

DESK = reverse("admin:index")
DAY = reverse("admin:zetom_requestmain_activity_calendar")


# claude
class PageBase(DashboardBase):
    def setUp(self):
        self.spec = self.staff["specialist"]
        self.row = self.request(people=[self.spec], company_name="Acme")

    def task(self, title="Raport", days=0, **extra):
        due = None if days is None else timezone.localdate() + timedelta(days=days)
        return Task.objects.create(
            **{
                "title": title,
                "assigned_to": self.spec,
                "created_by": self.staff["head"],
                "due_date": due,
                **extra,
            }
        )

    def columns(self):
        page = self.client.get(DESK).context["page"]
        return {c["key"]: c for c in page["columns"]}, page


# claude
class DeskTests(PageBase):
    def test_every_role_opens_both_pages(self):
        for name in self.staff:
            self.login(name)
            with self.subTest(name=name):
                self.assertEqual(self.client.get(DESK).status_code, 200)
                self.assertEqual(
                    self.client.get(DAY).status_code, 403 if name == "nothing" else 200
                )

    def test_what_each_role_is_offered(self):
        add = reverse("admin:zetom_requestmain_add")
        tabs = {
            "admin": ["weeks", "stages", "people"],
            "head": ["weeks", "stages", "people"],
            "specialist": ["stages"],
            "auditor": ["stages"],
        }
        for name, expected in tabs.items():
            self.login(name)
            response = self.client.get(DESK)
            page = response.context["page"]
            with self.subTest(name=name):
                self.assertEqual([t["key"] for t in page["charts"]["tabs"]], expected)
                offered = f'class="z-btn z-btn--main" href="{add}"' in (
                    response.content.decode()
                )
                self.assertEqual(offered, name != "auditor")
        self.login("nothing")
        page = self.client.get(DESK).context["page"]
        self.assertFalse({"charts", "month"} & set(page))

    def test_the_chosen_chart_is_remembered_only_for_those_who_have_it(self):
        def current():
            tabs = self.client.get(DESK).context["page"]["charts"]["tabs"]
            return [t["key"] for t in tabs if t["on"]]

        for name, choice, expected in (
            ("head", "people", "people"),
            ("head", "x", "weeks"),
            ("specialist", "people", "stages"),
        ):
            self.login(name)
            self.client.cookies["zt_chart"] = choice
            self.assertEqual(current(), [expected], (name, choice))

    def test_columns_say_how_much_is_left_out(self):
        for n in range(9):
            self.task(f"Late {n}", days=-2)
        self.task("Forgotten", days=-40)
        self.task("Some day", days=None)
        self.login("specialist")
        columns, page = self.columns()
        self.assertEqual((columns["late"]["shown"], columns["late"]["total"]), (6, 9))
        self.assertIn("1", columns["late"]["more"]["text"])
        self.assertIn("1", columns["today"]["more"]["text"])
        self.assertTrue(columns["waiting"]["narrow"])
        self.assertEqual(page["total"], 11)
        self.assertNotContains(self.client.get(DESK), "Forgotten")
        day = self.client.get(DAY)
        self.assertContains(day, "Late 8")
        self.assertContains(day, "Some day")
        self.assertNotContains(day, "Forgotten")
        self.assertContains(self.client.get(DAY, {"old": "1"}), "Forgotten")

    def test_the_day_shows_the_waiting_in_portions(self):
        for _n in range(45):
            row = self.request(people=[self.spec])
            self.document(
                Oferta,
                row,
                verification_status=V.REJECTED,
                verification_requested_by=self.spec,
            )
        self.login("specialist")

        def group(**params):
            groups = self.client.get(DAY, params).context["page"]["groups"]
            return next(g for g in groups if g["key"] == "waiting")

        first = group()
        self.assertEqual((first["total"], first["shown"] < 45), (45, True))
        more = group(waiting=first["shown"] * 2)
        self.assertGreater(more["shown"], first["shown"])
        everything = group(waiting="999")
        self.assertEqual((everything["shown"], everything["more"]), (45, None))
        self.assertEqual(group(waiting="x")["shown"], first["shown"])

    def test_a_button_returns_to_the_page_as_it_was(self):
        self.task("Forgotten", days=-40)
        self.login("specialist")

        def returns_to(**params):
            page = self.client.get(DAY, params).context["page"]
            return page["here"]

        self.assertEqual(returns_to(), DAY)
        self.assertEqual(returns_to(old="1", waiting="40"), f"{DAY}?waiting=40&old=1")
        self.assertEqual(returns_to(date="2026-02-03"), f"{DAY}?date=2026-02-03")
        page = self.client.get(DAY, {"old": "1"})
        self.assertContains(page, f'value="{DAY}?old=1&amp;done=')

    def test_only_those_who_may_send_are_told_to_send(self):
        self.document(
            Oferta,
            self.row,
            verification_status=V.APPROVED,
            verification_requested_by=self.spec,
        )
        user = self.login("specialist")
        self.assertContains(self.client.get(DESK), "Send the offer")
        user.profile.role.permissions.remove(
            *user.profile.role.permissions.filter(code="send_documents")
        )
        user.profile.extra_permissions.clear()
        self.assertNotContains(self.client.get(DESK), "Send the offer")

    def test_more_rows_do_not_mean_more_queries(self):
        def fill(number):
            for n in range(number):
                row = self.request(people=[self.spec], company_name=f"Firma {n}")
                offer = self.document(
                    Oferta,
                    row,
                    verification_status=V.REJECTED,
                    verification_requested_by=self.spec,
                )
                self.task(f"T{n}", days=-1, request=row)
                for target in (row, offer):
                    for days in (-1, 0, 1):
                        when = self.now + timedelta(days=days, minutes=1)
                        remind(target, self.spec, when)

        def count(name, url):
            self.login(name)
            self.client.get(url)
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(queries)

        who = [
            (name, url)
            for name in ("admin", "head", "specialist")
            for url in (DESK, DAY)
        ]
        fill(7)
        before = {key: count(*key) for key in who}
        fill(20)
        for key in who:
            self.assertLessEqual(count(*key), before[key], key)


# claude
class ButtonTests(PageBase):
    def test_a_task_done_here_can_be_taken_back(self):
        task = self.task()
        self.login("specialist")
        done = reverse("admin:users_task_done", args=[task.pk])
        self.assertContains(self.client.get(DESK), f'action="{done}"')
        response = self.client.post(
            done, {"quiet": "1", "next": f"{DESK}?done={task.pk}"}, follow=True
        )
        self.assertContains(response, "Task done:")
        self.assertEqual(list(response.context["messages"]), [])
        back = self.client.post(
            done, {"quiet": "1", "done": "0", "next": DESK}, follow=True
        )
        self.assertNotContains(back, "Task done:")
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.OPEN)

    def test_undo_is_only_for_ones_own_task(self):
        task = self.task(status=Task.Status.DONE, done_at=timezone.now())
        self.login("head")
        for value in (task.pk, "x", "9" * 30):
            page = self.client.get(DESK, {"done": value})
            self.assertNotContains(page, "Task done:")

    def test_a_letter_asks_first_and_moving_needs_the_right(self):
        later = self.now + timedelta(minutes=1)
        note = remind(
            self.row, self.spec, later, notify="client", client_email="jan@client.pl"
        )
        self.login("specialist")
        day = timezone.localtime(later).date().isoformat()
        page = self.client.get(DAY, {"date": day})
        self.assertContains(page, 'data-open="db-letter"', count=1)
        self.assertContains(page, "will e-mail the client")
        url = reverse("admin:zetom_reminder_done", args=[note.pk])
        self.client.post(url, {"next": DAY})  # no script: refused, not called off
        note.refresh_from_db()
        self.assertIsNone(note.done_at)
        self.assertEqual(mail.outbox, [])

    def test_a_title_typed_by_a_person_is_only_text(self):
        self.task('<img src=x onerror=1>"')
        remind(self.row, self.spec, self.now + timedelta(minutes=1), text='"><b>x')
        self.login("specialist")
        for url in (DESK, DAY):
            self.assertNotContains(self.client.get(url), "<img src=x")


# claude
class MonthTests(PageBase):
    url = reverse("admin:zetom_dashboard_month")

    def test_another_month_comes_as_a_part_of_the_page(self):
        self.login("specialist")
        page = self.client.get(self.url, {"month": "2026-02", "day": "2026-02-03"})
        self.assertContains(page, "February 2026")
        self.assertContains(page, 'aria-current="date"', count=1)
        self.assertNotContains(page, "<html")

    def test_wrong_values_and_missing_rights(self):
        self.login("specialist")
        for params in (
            {},
            {"month": "2026-13"},
            {"month": "0001-01"},
            {"month": "9999-12"},
            {"month": "2026-02", "day": "x"},
        ):
            self.assertEqual(self.client.get(self.url, params).status_code, 400, params)
        self.login("nothing")
        page = self.client.get(self.url, {"month": "2026-02"})
        self.assertEqual(page.status_code, 403)


# claude
class AddToDayTests(PageBase):
    url = reverse("admin:zetom_day_add")

    def add(self, **data):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        data = {"title": "Zadzwonić", "day": tomorrow, "time": "09:00", **data}
        return self.client.post(self.url, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def test_a_reminder_lands_on_its_day(self):
        self.login("specialist")
        self.assertTrue(self.add(kind="reminder", request=self.row.pk).json()["ok"])
        note = StepNote.objects.get(kind="reminder")
        self.assertEqual((note.target, note.notify), (self.row, "self"))
        self.assertEqual(f"{timezone.localtime(note.next_contact_at):%H:%M}", "09:00")
        day = timezone.localtime(note.next_contact_at).date()
        page = self.client.get(DAY, {"date": day.isoformat()})
        self.assertContains(page, "Zadzwonić")
        mark_reminder_done(note, self.spec)
        page = self.client.get(DAY, {"date": day.isoformat()})
        self.assertEqual(page.context["page"]["groups"], [])

    def test_a_task_goes_to_the_person(self):
        self.login("head")
        self.assertTrue(self.add(kind="task", person=self.spec.pk).json()["ok"])
        task = Task.objects.get()
        self.assertEqual((task.assigned_to, task.request), (self.spec, None))

    def test_what_is_missing_is_refused(self):
        yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.login("head")
        for data in (
            {"kind": "reminder"},
            {"kind": "reminder", "request": self.row.pk, "time": ""},
            {"kind": "reminder", "request": self.row.pk, "day": yesterday},
            {"kind": "reminder", "request": self.row.pk, "title": " "},
            {"kind": "task"},
            {"kind": "task", "person": self.staff["admin"].pk},
            {"kind": "task", "person": self.spec.pk, "day": yesterday},
            {"kind": "x"},
        ):
            answer = self.add(**data)
            self.assertFalse(answer.json()["ok"], data)
        self.assertFalse(StepNote.objects.exists() or Task.objects.exists())

    def test_rights(self):
        foreign = self.request((AWAY,), people=[self.staff["lead"]])
        self.login("specialist")
        for data in (
            {"kind": "reminder", "request": foreign.pk},
            {"kind": "task", "person": self.spec.pk},
        ):
            self.assertEqual(self.add(**data).status_code, 403, data)
        self.login("auditor")
        answer = self.add(kind="reminder", request=self.row.pk)
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertFalse(StepNote.objects.exists() or Task.objects.exists())

    def test_the_list_of_requests_has_only_those_one_works_with(self):
        self.request((AWAY,), people=[self.staff["lead"]], company_name="Acme 2")
        self.request((HOME,), people=[self.spec], company_name="Other")
        url = reverse("admin:zetom_day_requests")

        def found(q):
            return [r["id"] for r in self.client.get(url, {"q": q}).json()["requests"]]

        self.login("specialist")
        self.assertEqual(found("acme"), [self.row.pk])
        for words in ("Jan Kowalski", "kowalski acme", "Jan  Acme"):
            self.assertIn(self.row.pk, found(words), words)
        self.assertEqual(found("Jan Nowak"), [])
        code = f"REQ-{self.row.created_at.year}-{self.row.pk:04d}"
        self.assertIn(self.row.pk, found(code))
        self.assertEqual(len(found("")), 2)
        self.login("nothing")
        self.assertEqual(found(""), [])
