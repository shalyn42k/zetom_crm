# claude — the numbers of the dashboard and the lists behind them
import random
from datetime import date, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from crm.notification.models import EmailNotification, EmailStatus
from crm.notification.services.followup_reminders import _create_for_note
from crm.status_manager.models import StatusHistory
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.users.models import Permission, Role, Task
from crm.zetom.models import (
    Oferta,
    RequestMain,
    RequestNull,
    StepNote,
    Wniosek,
    Zlecenie,
)
from crm.zetom.services import dashboard
from crm.zetom.services.oferta_verification import can_verify, offers_to_verify
from crm.zetom.services.per_req_perms import is_on_documents_team
from crm.zetom.services.request_periods import week_starts, with_received
from crm.zetom.services.request_service import approve_null_action
from crm.zetom.services.request_stage import Stage, with_stage
from crm.zetom.services.step_notes import move_reminder

from .test_document_access import DATA, make_user

HOME, AWAY = "DEPARTMENT_1", "DEPARTMENT_2"
V = Oferta.Verification


def custom_role(name, scope, *codes):
    role = Role.objects.create(code=name, name=name, level=10, request_scope=scope)
    role.permissions.set(Permission.objects.filter(code__in=codes))
    return role


def remind(target, author, when, **extra):
    return StepNote.objects.create(
        kind="reminder",
        next_contact_at=when,
        author=author,
        target=target,
        action="Zadzwoń",
        **{"notify": "self", **extra},
    )


# claude
class DashboardBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.now = timezone.now()
        cls.staff = {
            "admin": make_user("d_admin", "admin"),
            "head": make_user(
                "d_head", "department_head", departments=[HOME], head_of=[HOME]
            ),
            "specialist": make_user("d_spec", departments=[HOME]),
            "auditor": make_user("d_audit", "auditor"),
            "reception": make_user("d_desk"),
            "lead": make_user("d_lead", departments=[AWAY]),
            "nothing": make_user("d_none"),
        }
        profile = cls.staff["reception"].profile
        profile.role = custom_role("desk", "all", "view_requests", "edit_requests")
        profile.save()
        profile = cls.staff["lead"].profile
        profile.role = custom_role(
            "team_lead",
            "departments",
            "view_requests",
            "edit_requests",
            "manage_owners",
        )
        profile.save()
        profile = cls.staff["nothing"].profile
        profile.role = custom_role("no_rights", "all")
        profile.save()

    def login(self, name):
        user = User.objects.get(
            pk=self.staff[name].pk
        )  # rights are kept on the instance
        self.client.force_login(user)
        return user

    def request(
        self,
        departments=(HOME,),
        status=RequestStatus.active,
        people=(),
        days_ago=0,
        **extra,
    ):
        row = RequestMain.objects.create(
            **{**DATA, "departments": list(departments), **extra}
        )
        RequestMain.objects.filter(pk=row.pk).update(
            status=status, created_at=self.now - timedelta(days=days_ago)
        )
        row.assigned_to.set(people)
        row.refresh_from_db()
        return row

    # documents without the automatic closing of the previous one
    def document(self, model, parent, status=Status.new, **extra):
        row = model.objects.create(from_main=parent, **DATA)
        model.objects.filter(pk=row.pk).update(status=status, **extra)
        row.refresh_from_db()
        return row

    def restore_status(self, *requests):  # the signals of the documents recount it
        for row in requests:
            RequestMain.objects.filter(pk=row.pk).update(status=row.status)


# claude
class StageTests(DashboardBase):
    def stage(self, *documents, prepare=None):
        parent = self.request()
        for model, status, *check in documents:
            self.document(
                model,
                parent,
                status,
                **({"verification_status": check[0]} if check else {}),
            )
        if prepare:
            prepare(parent)
        return with_stage(RequestMain.objects.filter(pk=parent.pk)).get().stage

    def test_one_stage_by_the_documents(self):
        new, busy, sent, done = (
            Status.new,
            Status.in_progress,
            Status.waiting,
            Status.done,
        )
        for expected, documents in (
            (Stage.NO_OFFER, []),
            (Stage.PREPARING, [(Oferta, new, V.NONE)]),
            (Stage.PREPARING, [(Oferta, busy, V.REJECTED)]),
            (Stage.READY, [(Oferta, busy, V.APPROVED)]),
            (Stage.CHECKING, [(Oferta, new, V.PENDING)]),
            (Stage.CLIENT, [(Oferta, sent, V.APPROVED)]),
            (Stage.WORK, [(Oferta, done), (Zlecenie, new)]),
            (Stage.WORK, [(Zlecenie, done), (Wniosek, sent)]),
            (Stage.FINISHED, [(Oferta, done, V.APPROVED)]),
            # several: the first that waits for us
            (
                Stage.PREPARING,
                [(Oferta, new, V.APPROVED), (Oferta, new, V.NONE), (Zlecenie, new)],
            ),
            (Stage.CHECKING, [(Oferta, new, V.PENDING), (Zlecenie, new)]),
            (Stage.WORK, [(Oferta, sent), (Zlecenie, busy)]),
        ):
            with self.subTest(expected=expected, documents=documents):
                self.assertEqual(self.stage(*documents), expected)

    def test_the_ring_follows_the_way_of_a_request(self):
        self.assertEqual(
            [stage.value for stage, _n in dashboard.ring(self.login("admin"))],
            ["none", "preparing", "checking", "ready", "client", "work", "finished"],
        )

    def test_a_deleted_document_does_not_count(self):
        self.assertEqual(
            self.stage(
                (Oferta, Status.new), prepare=lambda p: p.oferta_set.first().delete()
            ),
            Stage.NO_OFFER,
        )


# claude — the number on a chart is the number of rows of the list it opens
class ChartsOpenTheSameListTests(DashboardBase):
    def setUp(self):
        dice = random.Random(7)
        staff = [self.staff[n] for n in ("head", "specialist", "lead", "admin")]
        rows = []
        for n in range(60):
            status = dice.choice(
                ["active", "active", "open", "open", "closed", "cancelled", "inactive"]
            )
            row = self.request(
                dice.choice([(HOME,), (AWAY,), (HOME, AWAY), ()]),
                status,
                dice.sample(staff, dice.choice([0, 0, 1, 2, 3])),
                dice.randrange(70),
            )
            if n % 3 == 0:
                lead = RequestNull.objects.create(**DATA)
                RequestNull.objects.filter(pk=lead.pk).update(
                    created_at=self.now - timedelta(days=dice.randrange(70))
                )
                lead.delete()
                RequestMain.objects.filter(pk=row.pk).update(from_null=lead)
            for _ in range(dice.choice([0, 1, 1, 2])):
                model = dice.choice([Oferta, Oferta, Zlecenie, Wniosek])
                extra = (
                    {"verification_status": dice.choice(V.values)}
                    if model is Oferta
                    else {}
                )
                document = self.document(
                    model, row, dice.choice(Status.values), **extra
                )
                if dice.random() < 0.4:
                    remind(
                        document,
                        dice.choice(staff),
                        self.now + timedelta(hours=dice.choice([-50, -1, 5])),
                    )
            if dice.random() < 0.4:
                for _ in range(2):  # two late reminders are one late request
                    remind(
                        row,
                        dice.choice(staff),
                        self.now - timedelta(hours=1),
                        notify="",
                    )
            if status == "closed":
                for days in (dice.randrange(30, 70), dice.randrange(30)):
                    entry = StatusHistory.objects.create(
                        request=row, old_status="open", new_status="closed"
                    )
                    StatusHistory.objects.filter(pk=entry.pk).update(
                        changed_at=self.now - timedelta(days=days)
                    )
            row.status = status
            rows.append(row)
        self.restore_status(*rows)

    def rows(self, **params):
        response = self.client.get(
            reverse("admin:zetom_requestmain_changelist"), params
        )
        self.assertEqual(
            response.status_code, 200, (params, response.headers.get("Location"))
        )
        return response.context["cl"].result_count

    def test_ring(self):
        for name in ("admin", "head", "specialist", "auditor", "reception", "lead"):
            user = self.login(name)
            own = {"przypisany": "me"} if dashboard.sees_only_own(user) else {}
            numbers = dashboard.ring(user)
            with self.subTest(name=name):
                self.assertGreater(sum(n for _s, n in numbers), 0)
                for stage, number in numbers:
                    self.assertEqual(self.rows(etap=stage.value, **own), number, stage)
                self.assertEqual(
                    self.rows(stan="otwarte", **own), sum(n for _s, n in numbers)
                )

    def test_weeks(self):
        for name in ("admin", "head", "lead"):
            weeks = dashboard.weeks(self.login(name))
            with self.subTest(name=name):
                self.assertEqual([w[0] for w in weeks], week_starts())
                self.assertGreater(sum(w[1] for w in weeks), 0)
                self.assertGreater(sum(w[2] for w in weeks), 0)
                for monday, received, closed in weeks:
                    self.assertEqual(self.rows(przyjete=monday.isoformat()), received)
                    self.assertEqual(self.rows(zamkniete=monday.isoformat()), closed)

    # claude — counted by hand: midnight, the change of the clocks, the new year
    def test_weeks_begin_on_monday_at_midnight_of_warsaw(self):
        def at(*moment):
            return timezone.make_aware(datetime(*moment))

        for today, came, monday in (
            (date(2025, 11, 12), at(2025, 10, 26, 23, 30), date(2025, 10, 20)),
            (date(2025, 11, 12), at(2025, 10, 27, 0, 30), date(2025, 10, 27)),
            (date(2026, 4, 15), at(2026, 3, 29, 23, 30), date(2026, 3, 23)),
            (date(2026, 4, 15), at(2026, 3, 30, 0, 30), date(2026, 3, 30)),
            (date(2026, 1, 14), at(2025, 12, 31, 23, 59), date(2025, 12, 29)),
            (date(2026, 1, 14), at(2026, 1, 1, 0, 1), date(2025, 12, 29)),
        ):
            RequestMain.objects.all().update(status="closed", created_at=came)
            StatusHistory.objects.all().delete()
            row = RequestMain.objects.first()
            for moment in (came - timedelta(days=14), came):  # closed twice
                entry = StatusHistory.objects.create(
                    request=row, old_status="open", new_status="closed"
                )
                StatusHistory.objects.filter(pk=entry.pk).update(changed_at=moment)
            RequestMain.objects.update(from_null=None)
            user, total = self.login("admin"), RequestMain.objects.count()
            with (
                self.subTest(came=came),
                patch.object(timezone, "localdate", return_value=today),
            ):
                weeks = dashboard.weeks(user)
                self.assertEqual(
                    [w for w in weeks if w[1] or w[2]], [(monday, total, 1)]
                )
                self.assertEqual(weeks[-1][0].weekday(), 0)
                self.assertLessEqual(weeks[-1][0], today)
                self.assertEqual(self.rows(przyjete=monday.isoformat()), total)
                self.assertEqual(self.rows(zamkniete=monday.isoformat()), 1)

    def test_people(self):
        for name in ("admin", "head", "lead"):
            rows = dashboard.people(self.login(name))
            with self.subTest(name=name):
                self.assertIsNone(rows[0]["id"])
                self.assertGreater(sum(r["late"] for r in rows), 0)
                for row in rows:
                    who = {"przypisany": row["id"] or "none"}
                    self.assertEqual(
                        self.rows(stan="otwarte", **who), row["number"], row
                    )
                    self.assertEqual(
                        self.rows(stan="po-terminie", **who), row["late"], row
                    )

    def test_the_team_charts_are_for_those_who_lead(self):
        for name in ("specialist", "auditor", "reception", "nothing"):
            user = self.login(name)
            self.assertEqual(
                (dashboard.weeks(user), dashboard.people(user)), ([], []), name
            )
        self.assertEqual(
            sum(n for _s, n in dashboard.ring(user)), 0
        )  # no right to view requests

    def test_an_unknown_value_shows_nothing(self):
        self.login("admin")
        for params in (
            {"etap": "x"},
            {"stan": "x"},
            {"przyjete": "x"},
            {"zamkniete": "9999-12-31"},
        ):
            self.assertEqual(self.rows(**params), 0, params)

    def test_the_number_of_queries_does_not_depend_on_the_rows(self):
        def queries(name):
            user = self.login(name)
            with CaptureQueriesContext(connection) as seen:
                for column in (
                    dashboard.waiting_for,
                    dashboard.late_for,
                    dashboard.undated_for,
                ):
                    column(user, limit=None)
                dashboard.due_on(user, timezone.localdate(), limit=None)
                dashboard.ring(user), dashboard.weeks(user), dashboard.people(user)
            return len(seen)

        names = ("admin", "head", "specialist", "reception", "auditor")
        before = {name: queries(name) for name in names}
        for n in range(15):
            row = self.request(people=[self.staff["specialist"]])
            offer = self.document(Oferta, row, verification_status=V.PENDING)
            back = self.document(
                Oferta,
                row,
                verification_status=V.REJECTED,
                verification_requested_by=self.staff["specialist"],
                verified_at=self.now,
            )
            RequestNull.objects.create(**{**DATA, "departments": [HOME]})
            for name in names:
                for target in (row, offer, back):
                    remind(target, self.staff[name], self.now - timedelta(hours=n + 1))
                Task.objects.create(
                    title="T",
                    assigned_to=self.staff[name],
                    due_date=timezone.localdate(),
                    request=row,
                )
        after = {name: queries(name) for name in names}
        for name in names:
            self.assertLessEqual(after[name], 45, name)
            # a column that was empty asks for its rows only once it has some
            self.assertLessEqual(after[name] - before[name], 12, name)
        for n in range(15):
            row = self.request(people=[self.staff["specialist"]])
            for name in names:
                remind(
                    self.document(Oferta, row, verification_status=V.PENDING),
                    self.staff[name],
                    self.now - timedelta(1),
                )
        self.assertEqual({name: queries(name) for name in names}, after)


# claude
class WhatWaitsTests(DashboardBase):
    def kinds(self, name, **more):
        return [
            (i.kind, i.subject.pk if i.subject else None)
            for i in dashboard.waiting_for(self.login(name), **more).items
        ]

    def test_an_offer_that_came_back_waits_for_the_one_who_asked(self):
        spec = self.staff["specialist"]
        mine, foreign = self.request(people=[spec]), self.request()
        asked = {"verification_requested_by": spec, "verified_at": self.now}
        back = self.document(Oferta, mine, verification_status=V.REJECTED, **asked)
        good = self.document(Oferta, mine, verification_status=V.APPROVED, **asked)
        self.document(
            Oferta, mine, Status.waiting, verification_status=V.APPROVED, **asked
        )  # sent
        self.document(
            Oferta, mine, Status.done, verification_status=V.APPROVED, **asked
        )
        self.document(
            Oferta, foreign, verification_status=V.REJECTED, **asked
        )  # no longer on the request
        self.assertEqual(
            self.kinds("specialist"), [("returned", back.pk), ("approved", good.pk)]
        )
        RequestMain.objects.filter(pk=mine.pk).update(status=RequestStatus.cancelled)
        self.assertEqual(self.kinds("specialist"), [])

    def test_offers_to_verify_are_the_ones_can_verify_allows(self):
        for departments in ((HOME,), (AWAY,), ()):
            for owner in (None, "specialist", "reception"):
                parent = self.request(departments, people=[self.staff["specialist"]])
                if owner:
                    parent.owners.add(self.staff[owner])
                for asked in (None, "specialist", "head"):
                    self.document(
                        Oferta,
                        parent,
                        verification_status=V.PENDING,
                        verification_requested_by=self.staff[asked] if asked else None,
                    )
        cancelled = self.request()
        self.document(Oferta, cancelled, verification_status=V.PENDING)
        RequestMain.objects.filter(pk=cancelled.pk).update(
            status=RequestStatus.cancelled
        )
        for name in self.staff:
            user = self.login(name)
            seen = (
                dashboard._readable(user).values_list("pk", flat=True)
                if name != "nothing"
                else []
            )
            allowed = {
                o.pk
                for o in Oferta.objects.all()
                if can_verify(user, o) and o.from_main_id in seen
            }
            with self.subTest(name=name):
                found = set(offers_to_verify(user).values_list("pk", flat=True))
                self.assertEqual(found if name != "nothing" else set(), allowed)

    def test_new_requests_and_those_without_people(self):
        here = RequestNull.objects.create(**{**DATA, "departments": [HOME]})
        RequestNull.objects.create(**{**DATA, "departments": [AWAY]})
        RequestNull.objects.create(**DATA)
        nobody = self.request()
        self.request((AWAY,))
        self.request(people=[self.staff["specialist"]])
        self.request(status=RequestStatus.closed)

        def got(name):
            return [
                (i.kind, i.count or i.request.pk)
                for i in dashboard.waiting_for(self.login(name)).items
            ]

        self.assertEqual(got("head"), [("new_lead", here.pk), ("nobody", nobody.pk)])
        self.assertEqual(
            [k for k, _pk in got("admin")], ["new_leads", "nobody", "nobody"]
        )
        self.assertEqual(got("admin")[0][1], 3)
        self.assertEqual([k for k, _pk in got("reception")], ["new_lead"] * 3)
        for name in ("specialist", "auditor", "nothing"):
            self.assertEqual(got(name), [], name)

    def test_portions_put_together_give_everything_once(self):
        for _ in range(4):
            RequestNull.objects.create(**DATA)
            self.request()
            self.document(
                Oferta,
                self.request(people=[self.staff["specialist"]]),
                verification_status=V.PENDING,
            )
        for name in ("admin", "reception", "head"):
            user = self.login(name)
            everything = dashboard.waiting_for(user, limit=None)
            self.assertEqual(everything.total, len(everything.items))
            parts = []
            for offset in range(0, everything.total + 3, 3):
                part = dashboard.waiting_for(user, offset, 3)
                self.assertEqual(part.total, everything.total)
                self.assertLessEqual(len(part.items), 3)
                parts += part.items
            self.assertEqual(parts, everything.items, name)


# claude
class LateAndTodayTests(DashboardBase):
    def setUp(self):
        noon = timezone.make_aware(datetime(2026, 12, 16, 12, 0))
        for path in ("django.utils.timezone.now",):
            patcher = patch(path, return_value=noon)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.noon, self.today = noon, noon.date()
        self.spec = self.staff["specialist"]
        self.row = self.request(people=[self.spec])

    def task(self, days, **extra):
        due = None if days is None else self.today + timedelta(days=days)
        return Task.objects.create(
            title="T", assigned_to=self.spec, due_date=due, **extra
        )

    def subjects(self, portion):
        self.assertEqual(portion.total, len(portion.items))
        return [i.subject for i in portion.items]

    def test_every_thing_is_in_one_column(self):
        hour = timedelta(hours=1)
        old_task, old_note = self.task(-31), remind(
            self.row, self.spec, self.noon - timedelta(days=40)
        )
        late_task, late_note = self.task(-1), remind(
            self.row, self.spec, self.noon - hour
        )
        edge = self.task(-30)
        now_task, now_note = self.task(0), remind(self.row, self.spec, self.noon + hour)
        self.task(1), remind(self.row, self.spec, self.noon + timedelta(days=1))
        free = self.task(None)
        user = self.login("specialist")
        self.assertEqual(
            self.subjects(dashboard.late_for(user, old=True)), [old_note, old_task]
        )
        self.assertEqual(
            self.subjects(dashboard.late_for(user)), [edge, late_task, late_note]
        )
        self.assertEqual(
            self.subjects(dashboard.due_on(user, self.today)), [now_task, now_note]
        )
        self.assertEqual(self.subjects(dashboard.undated_for(user)), [free])
        # another day shows everything of that day
        self.assertEqual(
            self.subjects(dashboard.due_on(user, self.today - timedelta(days=1))),
            [late_task],
        )
        month = dashboard.month_for(user, self.today.replace(day=1), self.today)
        self.assertEqual(
            [i.subject for i in month[self.today]], [now_task, late_note, now_note]
        )

    def test_closed_hidden_and_cancelled_do_not_count(self):
        past = self.noon - timedelta(hours=1)
        done = remind(self.row, self.spec, past)
        StepNote.objects.filter(pk=done.pk).update(done_at=self.noon)
        remind(self.row, self.staff["admin"], past)  # for somebody else
        remind(
            self.request((AWAY,)), self.spec, past
        )  # a request this person does not see
        cancelled = self.request(people=[self.spec], status=RequestStatus.cancelled)
        remind(cancelled, self.spec, past)
        self.task(-1, request=cancelled)
        self.assertEqual(dashboard.late_for(self.login("specialist")).total, 0)

    def test_a_task_does_not_show_a_request_its_owner_may_not_read(self):
        hidden = self.request((AWAY,))
        self.task(-1, request=hidden)
        [item] = dashboard.late_for(self.login("specialist")).items
        self.assertIsNone(item.request)

    def test_buttons_go_with_the_right_to_change_the_card(self):
        past = self.noon - timedelta(hours=1)
        own, other = self.document(Oferta, self.row), self.document(
            Zlecenie, self.request()
        )
        for name in ("specialist", "head", "auditor", "admin", "reception"):
            user = self.login(name)
            StepNote.objects.all().delete()
            for target in (self.row, own, other):
                remind(target, user, past, notify="client" if target is own else "self")
            items = dashboard.late_for(user).items
            with self.subTest(name=name):
                self.assertEqual(len(items), 3)
                for item in items:
                    target = item.subject.target
                    team = target == self.row or is_on_documents_team(
                        user, target.from_main
                    )
                    self.assertEqual(
                        item.can_change, name != "auditor" and team, target
                    )
                    self.assertEqual(item.mails_client, target == own)
                    done = self.client.post(
                        reverse("admin:zetom_reminder_done", args=[item.subject.pk]),
                        {"no_letter": "1"},
                    )
                    self.assertEqual(done.status_code != 403, item.can_change, target)


# claude
class ReminderActionTests(DashboardBase):
    def setUp(self):
        self.row = self.request(people=[self.staff["specialist"]])
        self.user = self.login("specialist")
        self.note = remind(
            self.row,
            self.user,
            self.now - timedelta(hours=1),
            reminder_sent_at=self.now,
        )

    def post(self, action, note=None, **data):
        url = reverse(f"admin:zetom_reminder_{action}", args=[(note or self.note).pk])
        return self.client.post(url, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def later(self, **delta):
        return timezone.localtime(self.now + timedelta(**delta)).strftime(
            "%Y-%m-%dT%H:%M"
        )

    def test_moved_reminder_reminds_again(self):
        self.assertTrue(self.post("move", when=self.later(days=2)).json()["ok"])
        self.note.refresh_from_db()
        self.assertIsNone(self.note.reminder_sent_at)
        self.assertEqual(
            timezone.localtime(self.note.next_contact_at).strftime("%Y-%m-%dT%H:%M"),
            self.later(days=2),
        )

    def test_wrong_time_or_a_closed_reminder_is_refused(self):
        for when in ("", "x", self.later(days=-1)):
            self.assertFalse(self.post("move", when=when).json()["ok"], when)
        self.assertTrue(self.post("done").json()["ok"])
        self.assertFalse(self.post("move", when=self.later(days=1)).json()["ok"])

    def test_a_letter_to_the_client_is_not_called_off_in_silence(self):
        letter = remind(
            self.row,
            self.user,
            self.now + timedelta(days=1),
            notify="client",
            client_email="jan@client.pl",
        )
        answer = self.post("done", letter).json()
        self.assertFalse(answer["ok"])
        letter.refresh_from_db()
        self.assertIsNone(letter.done_at)
        self.assertTrue(self.post("done", letter, no_letter="1").json()["ok"])
        letter.refresh_from_db()
        self.assertIsNotNone(letter.done_at)

    # an old tab: the letter went out while the row was still on the screen
    def test_a_letter_already_sent_is_not_reported_as_called_off(self):
        def letter(**extra):
            return remind(
                self.row,
                self.user,
                self.now - timedelta(minutes=5),
                notify="client",
                client_email="jan@client.pl",
                **extra,
            )

        sent = letter(reminder_sent_at=self.now, done_at=self.now)
        for data in ({"no_letter": "1"}, {}):
            answer = self.post("done", sent, **data).json()
            self.assertFalse(answer["ok"])
            self.assertIn("already sent", str(answer))
        EmailNotification.objects.create(
            payload={"step_note_id": sent.pk}, status=EmailStatus.FAILED
        )
        answer = self.post("done", sent, no_letter="1").json()
        self.assertFalse(answer["ok"])
        self.assertIn("could not be sent", str(answer))
        # called off in time, then stamped by the scheduler: nothing was mailed
        for note in (
            letter(done_at=self.now - timedelta(hours=1), reminder_sent_at=self.now),
            letter(done_at=self.now),
        ):
            self.assertTrue(self.post("done", note, no_letter="1").json()["ok"])

    def test_moving_a_letter_needs_the_right_to_write_to_clients(self):
        letter = remind(
            self.row,
            self.user,
            self.now + timedelta(days=1),
            notify="client",
            client_email="jan@client.pl",
        )
        self.assertTrue(self.post("move", letter, when=self.later(days=3)).json()["ok"])
        role = self.user.profile.role
        role.permissions.remove(*role.permissions.filter(code="send_client_messages"))
        self.login("specialist")
        self.assertEqual(
            self.post("move", letter, when=self.later(days=4)).status_code, 403
        )
        self.assertEqual(self.post("move", when=self.later(days=4)).status_code, 200)

    def test_only_reminders_the_person_sees(self):
        hidden = remind(self.request((AWAY,)), self.user, self.now)
        for action in ("done", "move"):
            self.assertEqual(self.post(action, hidden).status_code, 404)
        self.assertEqual(
            self.client.get(
                reverse("admin:zetom_reminder_done", args=[self.note.pk])
            ).status_code,
            405,
        )

    def test_the_way_back_stays_in_the_crm(self):
        url = reverse("admin:zetom_reminder_done", args=[self.note.pk])
        self.assertRedirects(
            self.client.post(url, {"next": "https://evil.example/"}),
            reverse("admin:index"),
            fetch_redirect_response=False,
        )

    def test_a_reminder_moved_while_the_scheduler_was_busy_is_not_sent(self):
        stale = remind(self.row, self.user, self.now - timedelta(minutes=1))
        move_reminder(stale, self.now + timedelta(days=1))
        self.assertEqual(_create_for_note(stale, timezone.now()), 0)
        stale.refresh_from_db()
        self.assertIsNone(stale.reminder_sent_at)


# claude
class ReceivedDateTests(DashboardBase):
    def test_a_request_keeps_the_day_the_client_wrote(self):
        lead = RequestNull.objects.create(**DATA)
        RequestNull.objects.filter(pk=lead.pk).update(
            created_at=self.now - timedelta(days=9)
        )
        first = approve_null_action(lead.pk)
        row = with_received(RequestMain.objects.all()).get()
        self.assertEqual(
            (row.from_null_id, row.received_at), (lead.pk, self.now - timedelta(days=9))
        )
        self.assertFalse(RequestNull.objects.exists())

        # back from the trash and approved again: a second request, the first is not touched
        RequestMain.objects.filter(pk=first.pk).update(
            departments=[HOME], message="edited"
        )
        RequestNull.deleted_objects.get().undelete()
        second = approve_null_action(lead.pk)
        first.refresh_from_db()
        self.assertEqual(
            (first.departments, first.message, first.from_null_id),
            ([HOME], "edited", None),
        )
        self.assertNotEqual(second.pk, first.pk)
        self.assertEqual(RequestMain.objects.get(pk=second.pk).from_null_id, lead.pk)
