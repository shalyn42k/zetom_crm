# claude — to-do 17 "Kto co robi". Names below are made up.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from crm.status_manager.services.statuses import RequestStatus
from crm.users.models import Permission, Role, Task
from crm.users.services import workload
from crm.zetom.models import RequestMain

User = get_user_model()
LAB, CERT, OTHER = (
    "DEPARTMENT_0",
    "DEPARTMENT_1",
    "DEPARTMENT_2",
)  # seeded by the migrations


def _user(username, role_code, departments=(), heads=(), first=""):
    user = User.objects.create_user(
        username, f"{username}@example.com", "x", is_staff=True, first_name=first
    )
    profile = user.profile
    profile.role = Role.objects.get(code=role_code)
    profile.departments = list(departments)
    profile.head_of_departments = list(heads)
    profile.otp_exempt = True
    profile.save()
    return user


def _request(*people, departments=(LAB,), status=RequestStatus.active):
    req = RequestMain.objects.create(
        first_name="Test",
        last_name="Klient",
        email="klient@example.com",
        departments=list(departments),
        status=status,
    )
    req.assigned_to.set(people)
    return req


def _task(person, giver, due=None, status=Task.Status.OPEN):
    return Task.objects.create(
        title="Zadanie",
        assigned_to=person,
        created_by=giver,
        due_date=due,
        status=status,
    )


class WorkloadTests(TestCase):
    def setUp(self):
        self.admin = _user("adm", "admin")
        self.head = _user("head", "department_head", departments=[LAB], heads=[LAB])
        self.other_head = _user(
            "ohead", "department_head", departments=[OTHER], heads=[OTHER]
        )
        self.anna = _user("anna", "specialist", departments=[LAB], first="Anna")
        self.jan = _user("jan", "specialist", departments=[LAB], first="Jan")
        self.stranger = _user("stranger", "specialist", departments=[OTHER])
        self.auditor = _user("aud", "auditor")
        self.url = reverse("user_workload")

    def _people(self, viewer):
        return {p.user.username: p for p in workload.workload_for(viewer)}

    # ---- who may open the page ---------------------------------------------
    def test_specialist_and_auditor_are_refused(self):
        for user in (self.anna, self.auditor):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_anonymous_goes_to_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    # ---- whom each viewer sees ---------------------------------------------
    def test_head_sees_own_department_not_another_and_nobody_above(self):
        self.assertEqual(set(self._people(self.head)), {"head", "anna", "jan"})
        self.client.force_login(self.head)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Anna")
        self.assertNotContains(response, "stranger")
        self.assertEqual(self.client.get(self.url, {"dzial": OTHER}).status_code, 404)

    def test_admin_sees_everyone_and_can_open_any_department(self):
        self.assertTrue(
            {"head", "ohead", "anna", "jan", "stranger"}
            <= set(self._people(self.admin))
        )
        self.client.force_login(self.admin)
        response = self.client.get(self.url, {"dzial": OTHER})
        self.assertEqual(
            {r["person"].user for r in response.context["rows"]},
            {self.other_head, self.stranger},
        )
        self.assertContains(
            response, "?widok=dzialy"
        )  # the way back to the departments

    def test_head_of_two_departments_gets_two_cards_with_shared_person_in_both(self):
        self.head.profile.departments = [LAB, CERT]
        self.head.profile.head_of_departments = [LAB, CERT]
        self.head.profile.save()
        self.anna.profile.departments = [LAB, CERT]
        self.anna.profile.save()
        self.client.force_login(self.head)
        cards = self.client.get(self.url).context["cards"]
        self.assertEqual([c["department"].code for c in cards], [LAB, CERT])
        for card in cards:
            self.assertIn(self.anna, [r["person"].user for r in card["rows"]])

    def test_head_is_shown_even_when_not_a_member_of_the_department(self):
        self.head.profile.head_of_departments = [LAB, CERT]
        self.head.profile.save()
        department = workload.department_for(self.admin, CERT)
        self.assertEqual([p.user for p in department.heads], [self.head])
        self.assertNotIn(self.head, [p.user for p in department.people])

    def test_person_in_two_departments_is_listed_once_overall(self):
        self.anna.profile.departments = [LAB, OTHER]
        self.anna.profile.save()
        self.client.force_login(self.admin)
        rows = self.client.get(self.url).context["rows"]
        self.assertEqual([r["person"].user for r in rows].count(self.anna), 1)
        for code in (LAB, OTHER):
            department = workload.department_for(self.admin, code)
            self.assertIn(self.anna, [p.user for p in department.people])

    # ---- the numbers -------------------------------------------------------
    def test_shared_request_counts_once_in_the_department(self):
        _request(self.anna, self.jan)
        people = self._people(self.head)
        self.assertEqual(people["anna"].request_count, 1)
        self.assertEqual(people["jan"].request_count, 1)
        department = workload.department_for(self.head, LAB)
        self.assertEqual(department.request_count, 1)

    def test_only_open_requests_and_open_tasks_count(self):
        _request(self.anna)
        _request(self.anna, status=RequestStatus.closed)
        _request(self.anna, status=RequestStatus.cancelled)
        _task(self.anna, self.head)
        _task(self.anna, self.head, status=Task.Status.DONE)
        anna = self._people(self.head)["anna"]
        self.assertEqual((anna.request_count, anna.task_count), (1, 1))

    def test_request_of_another_department_is_not_counted_for_the_head(self):
        _request(self.anna, departments=[OTHER])
        self.assertEqual(self._people(self.head)["anna"].request_count, 0)
        self.assertEqual(self._people(self.admin)["anna"].request_count, 1)

    def test_busiest_first(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        _task(self.jan, self.head, due=yesterday)  # overdue: on top
        _request(self.anna)
        _request(self.anna)
        _request(self.head)
        order = [p.user.username for p in workload.workload_for(self.head)]
        self.assertEqual(order, ["jan", "anna", "head"])
        # one request is more than nothing
        idle = _user("idle", "specialist", departments=[LAB])
        self.assertEqual([p.user for p in workload.workload_for(self.head)][-1], idle)

    def test_every_number_equals_the_rows_of_its_list(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        _request(self.anna, self.jan)
        _request(self.anna)
        _request(self.anna, status=RequestStatus.closed)
        _request(self.anna, departments=[OTHER])  # the head can't see it
        _task(self.anna, self.head, due=yesterday)
        _task(self.anna, self.head)
        self.client.force_login(self.head)
        response = self.client.get(self.url)
        row = next(
            r
            for r in response.context["cards"][0]["rows"]
            if r["person"].user == self.anna
        )
        anna = row["person"]
        self.assertEqual(
            (anna.request_count, anna.task_count, anna.overdue_count), (2, 2, 1)
        )
        for link, number in (
            (row["links"]["requests"], anna.request_count),
            (row["links"]["tasks"], anna.task_count),
            (row["links"]["overdue"], anna.overdue_count),
        ):
            listed = self.client.get(link)
            self.assertEqual(listed.status_code, 200, link)
            self.assertEqual(listed.context["cl"].result_count, number, link)

    # ---- page details ------------------------------------------------------
    def test_search_by_name(self):
        self.client.force_login(self.admin)
        rows = self.client.get(self.url, {"q": "ann"}).context["rows"]
        self.assertEqual([r["person"].user for r in rows], [self.anna])
        response = self.client.get(self.url, {"q": "nobody-like-this"})
        self.assertContains(response, "nobody-like-this")  # the empty place says why

    def test_department_numbers_are_plain_text_names_are_links(self):
        _request(self.anna)
        self.client.force_login(self.admin)
        response = self.client.get(self.url, {"widok": "dzialy"})
        self.assertContains(response, f"?dzial={LAB}")
        self.assertNotContains(response, "przypisany=")

    def test_head_without_a_department_is_told_why_the_page_is_empty(self):
        lonely = _user("lonely", "department_head")
        self.client.force_login(lonely)
        response = self.client.get(self.url)
        self.assertEqual(response.context["cards"], [])
        self.assertContains(response, "kcr-empty")

    def test_query_count_does_not_grow_with_people(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        _request(self.anna)
        _task(self.anna, self.head)
        workload.workload_for(self.head)  # warm caches
        with CaptureQueriesContext(connection) as few:
            workload.workload_for(self.head)
        for i in range(5):
            person = _user(f"extra{i}", "specialist", departments=[LAB])
            _request(person)
            _task(person, self.head)
        with CaptureQueriesContext(connection) as many:
            workload.workload_for(self.head)
        self.assertEqual(len(few), len(many))

    # ---- review of PR 204 ---------------------------------------------------
    def test_no_request_numbers_without_the_right_to_view_requests(self):
        role = Role.objects.create(
            code="giver", name="Giver", level=50, request_scope=Role.RequestScope.ALL
        )
        role.permissions.set(Permission.objects.filter(code="assign_tasks"))
        giver = _user("giver", "specialist")
        giver.profile.role = role
        giver.profile.save()
        _request(self.anna)
        _task(self.anna, giver)
        anna = self._people(giver)["anna"]
        self.assertEqual((anna.request_count, anna.task_count), (0, 1))
        self.client.force_login(giver)
        response = self.client.get(self.url)
        self.assertFalse(response.context["reads_requests"])
        self.assertNotContains(response, "przypisany=")

    def test_person_whose_only_department_is_gone_is_without_a_department(self):
        self.anna.profile.departments = ["GONE"]
        self.anna.profile.save()
        self.assertEqual(self._people(self.admin)["anna"].departments, [])
        gone = workload.department_for(self.admin, workload.NO_DEPARTMENT)
        self.assertIn(self.anna, [p.user for p in gone.people])

    def test_request_link_keeps_the_open_filter(self):
        self.client.force_login(self.admin)
        row = next(
            r
            for r in self.client.get(self.url).context["rows"]
            if r["person"].user == self.anna
        )
        self.assertIn("stan=otwarte", row["links"]["requests"])

    def test_page_has_one_title(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url), "<h1", count=1)

    def test_menu_and_dashboard_tab_lead_to_the_page(self):
        _task(self.anna, self.head)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin:index"), {"chart": "people"})
        self.assertContains(response, f'href="{self.url}"')
        self.assertContains(response, "assigned_to__id__exact=%d" % self.anna.pk)
        self.client.force_login(self.anna)
        self.assertNotContains(self.client.get(reverse("admin:index")), self.url)

    def test_people_tab_adds_only_the_people_of_the_page(self):
        from crm.zetom.admin.dashboard_page import _people

        _task(self.anna, self.head)  # one of the head's people, tasks only
        _task(self.stranger, self.head)  # another department, given by the head
        names = [r["name"] for r in _people(self.head)["rows"]]
        self.assertIn("Anna", names)
        self.assertNotIn("stranger", names)

    def test_people_tab_shows_no_tasks_without_the_right_to_give_them(self):
        from crm.zetom.admin.dashboard_page import _people

        role = Role.objects.create(
            code="lead_only",
            name="Lead only",
            level=50,
            request_scope=Role.RequestScope.DEPARTMENTS,
        )
        role.permissions.set(
            Permission.objects.filter(code__in=["manage_owners", "view_requests"])
        )
        lead = _user("lead", "specialist", departments=[LAB], heads=[LAB])
        lead.profile.role = role
        lead.profile.save()
        _request(self.anna)
        _task(self.anna, self.head)
        data = _people(lead)
        self.assertFalse(data["tasks"])
        self.assertEqual([r["tasks"] for r in data["rows"]], [0] * len(data["rows"]))
        self.client.force_login(lead)
        response = self.client.get(reverse("admin:index"), {"chart": "people"})
        self.assertContains(response, "db-people")
        self.assertNotContains(response, "db-people--tasks")
        self.assertNotContains(response, "assigned_to__id__exact")

    # ---- the look: bars, numbering, the folded free people ------------------
    # claude
    def test_busiest_person_has_a_full_bar_and_number_one(self):
        _request(self.anna)
        _task(self.anna, self.head)
        _task(self.jan, self.head)
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        rows = {r["person"].user: r for r in response.context["rows"]}
        self.assertEqual(rows[self.anna]["width"], "100.00")
        self.assertEqual(rows[self.jan]["width"], "50.00")
        self.assertFalse(rows[self.stranger]["busy"])
        busy = [r["person"].user for r in response.context["rows"] if r["busy"]]
        self.assertEqual(busy[0], self.anna)
        # the bar does not grow back to full after a search
        found = self.client.get(self.url, {"q": "jan"}).context["rows"]
        self.assertEqual([r["width"] for r in found], ["50.00"])

    # claude
    def test_cards_of_a_head_of_two_departments_share_one_measure(self):
        self.head.profile.departments = [LAB, CERT]
        self.head.profile.head_of_departments = [LAB, CERT]
        self.head.profile.save()
        cert = _user("cert", "specialist", departments=[CERT])
        for _i in range(4):
            _task(self.anna, self.head)
        _task(cert, self.head)
        self.client.force_login(self.head)

        def widths(**params):
            cards = self.client.get(self.url, params).context["cards"]
            return {
                (c["department"].code, r["person"].user): r["width"]
                for c in cards
                for r in c["rows"]
                if r["busy"]
            }

        self.assertEqual(widths(), {(LAB, self.anna): "100.00", (CERT, cert): "25.00"})
        # the search does not change the measure
        self.assertEqual(widths(q="cert"), {(CERT, cert): "25.00"})

    # claude
    def test_free_people_are_folded_but_open_when_searched(self):
        _task(self.anna, self.head)
        self.client.force_login(self.admin)
        self.assertContains(
            self.client.get(self.url), '<details class="z-more kcr-free">'
        )
        # the numbering goes on in the fold: Anna is 1, the free ones from 2
        self.assertContains(
            self.client.get(self.url), '<span class="kcr-row__no">2.</span>'
        )
        response = self.client.get(self.url, {"q": "stranger"})
        self.assertContains(response, '<details class="z-more kcr-free" open>')
        self.assertContains(response, "stranger")

    # claude
    def test_departments_screen_leads_to_adding_and_editing_only_with_the_right(self):
        from crm.zetom.models import Department

        lab = Department.objects.get(code=LAB)
        add = reverse("admin:zetom_department_add")
        edit = reverse("admin:zetom_department_change", args=[lab.pk])
        self.client.force_login(self.admin)
        response = self.client.get(self.url, {"widok": "dzialy"})
        self.assertContains(response, f'href="{add}"')
        self.assertContains(response, f'href="{edit}"')
        role = Role.objects.create(
            code="giver", name="Giver", level=50, request_scope=Role.RequestScope.ALL
        )
        role.permissions.set(Permission.objects.filter(code="assign_tasks"))
        giver = _user("giver", "specialist")
        giver.profile.role = role
        giver.profile.save()
        self.client.force_login(giver)
        response = self.client.get(self.url, {"widok": "dzialy"})
        self.assertNotContains(response, add)
        self.assertNotContains(response, edit)
