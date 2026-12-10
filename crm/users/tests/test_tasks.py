# claude — item 13: a manager gives an employee a task; the employee sees it
# (dashboard, calendar, "Zadania") and marks it done.
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from crm.notification.models import Notification, NotificationKind
from crm.users.models import Role, Task

User = get_user_model()


def _user(username, role_code, departments=("DEPARTMENT_0",)):
    user = User.objects.create_user(username, f"{username}@zetom.pl", "x", is_staff=True,
                                    first_name=username.capitalize())
    profile = user.profile
    profile.role = Role.objects.get(code=role_code)
    profile.departments = list(departments)
    profile.head_of_departments = list(departments) if role_code == "department_head" else []
    profile.otp_exempt = True
    profile.save()
    return user


class TaskTests(TestCase):
    def setUp(self):
        self.admin = _user("adm", "admin")
        self.head = _user("head", "department_head")
        self.spec = _user("spec", "specialist")
        self.spec2 = _user("spec2", "specialist")
        self.add_url = reverse("admin:users_task_add")
        self.list_url = reverse("admin:users_task_changelist")

    def _give(self, giver, to, title="Zadzwonić do klienta", **extra):
        self.client.force_login(giver)
        data = {"title": title, "assigned_to": to.pk, "due_date": "", "request": "", "description": ""}
        data.update(extra)
        return self.client.post(self.add_url, data)

    def test_head_gives_a_task_and_the_employee_is_notified(self):
        due = timezone.localdate() + timedelta(days=2)
        response = self._give(self.head, self.spec, due_date=due.isoformat())
        self.assertEqual(response.status_code, 302)
        task = Task.objects.get()
        self.assertEqual((task.assigned_to, task.created_by, task.due_date), (self.spec, self.head, due))
        note = Notification.objects.get(recipient=self.spec)
        self.assertEqual(note.kind, NotificationKind.ASSIGNMENT)
        self.assertEqual(note.target_content_type, ContentType.objects.get_for_model(Task))

    def test_specialist_cannot_give_tasks(self):
        self.client.force_login(self.spec)
        self.assertEqual(self.client.get(self.add_url).status_code, 403)
        self._give(self.spec, self.spec2)
        self.assertFalse(Task.objects.exists())

    def test_cannot_give_a_task_up_the_ladder_or_to_yourself(self):
        self._give(self.head, self.admin)
        self._give(self.head, self.head)
        self.assertFalse(Task.objects.exists())

    def test_employee_sees_only_own_tasks_and_marks_done(self):
        mine = Task.objects.create(title="Moje", assigned_to=self.spec, created_by=self.head)
        Task.objects.create(title="Cudze", assigned_to=self.spec2, created_by=self.head)
        self.client.force_login(self.spec)
        listed = {t.title for t in self.client.get(self.list_url).context["cl"].result_list}
        self.assertEqual(listed, {"Moje"})
        # the employee can't edit the task itself, only mark it done
        self.assertFalse(self.client.get(reverse("admin:users_task_change", args=[mine.pk])).context["has_change_permission"])
        self.client.post(reverse("admin:users_task_done", args=[mine.pk]), {"done": "1"})
        mine.refresh_from_db()
        self.assertEqual(mine.status, Task.Status.DONE)
        self.assertIsNotNone(mine.done_at)

    def test_done_never_redirects_to_another_site(self):
        task = Task.objects.create(title="Moje", assigned_to=self.spec, created_by=self.head)
        self.client.force_login(self.spec)
        url = reverse("admin:users_task_done", args=[task.pk])
        for bad in ("//evil.com", "https://evil.com/", "/\\evil.com", "javascript:alert(1)"):
            response = self.client.post(url, {"done": "1", "next": bad})
            self.assertEqual(response["Location"], self.list_url, bad)
        response = self.client.post(url, {"done": "0", "next": "/admin/"})
        self.assertEqual(response["Location"], "/admin/")

    def test_someone_else_cannot_mark_a_task_done(self):
        task = Task.objects.create(title="Cudze", assigned_to=self.spec2, created_by=self.head)
        self.client.force_login(self.spec)
        response = self.client.post(reverse("admin:users_task_done", args=[task.pk]), {"done": "1"})
        self.assertEqual(response.status_code, 404)
        task.refresh_from_db()
        self.assertEqual(task.status, Task.Status.OPEN)

    def test_head_sees_the_tasks_of_people_below(self):
        Task.objects.create(title="Od admina", assigned_to=self.spec, created_by=self.admin)
        self.client.force_login(self.head)
        listed = {t.title for t in self.client.get(self.list_url).context["cl"].result_list}
        self.assertEqual(listed, {"Od admina"})

    def test_dashboard_and_calendar_show_open_tasks(self):
        today = timezone.localdate()
        Task.objects.create(title="Raport dzienny", assigned_to=self.spec, created_by=self.head, due_date=today)
        Task.objects.create(title="Zrobione już", assigned_to=self.spec, created_by=self.head,
                            due_date=today, status=Task.Status.DONE)
        self.client.force_login(self.spec)
        html = self.client.get(reverse("admin:index")).content.decode()
        self.assertIn("Raport dzienny", html)
        self.assertNotIn("Zrobione już", html)
        self.assertIn('class="crm-dashboard__cal-dot crm-dashboard__cal-dot--task"', html)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": today.isoformat()})
        self.assertEqual([t.title for t in response.context["tasks"]], ["Raport dzienny"])

    def test_done_from_the_list_button(self):
        task = Task.objects.create(title="Z listy", assigned_to=self.spec, created_by=self.head)
        self.client.force_login(self.spec)
        html = self.client.get(self.list_url).content.decode()
        self.assertIn(f'formaction="{reverse("admin:users_task_done", args=[task.pk])}"', html)
        self.assertIn('id="changelist-form"', html)

    def test_assignee_marks_done_from_the_task_page(self):
        task = Task.objects.create(title="Ze strony", assigned_to=self.spec, created_by=self.head)
        self.client.force_login(self.spec)
        html = self.client.get(reverse("admin:users_task_change", args=[task.pk])).content.decode()
        self.assertIn(f'action="{reverse("admin:users_task_done", args=[task.pk])}"', html)

    def test_bulk_delete_cannot_remove_a_task_given_to_you(self):
        from_admin = Task.objects.create(title="Od admina dla kierownika", assigned_to=self.head, created_by=self.admin)
        own = Task.objects.create(title="Moje zlecone", assigned_to=self.spec, created_by=self.head)
        self.client.force_login(self.head)
        self.client.post(self.list_url, {
            "action": "delete_selected", "_selected_action": [from_admin.pk, own.pk], "post": "yes",
        })
        self.assertTrue(Task.objects.filter(pk=from_admin.pk).exists())
        # the whole batch is refused when one task in it isn't yours to delete
        self.assertTrue(Task.objects.filter(pk=own.pk).exists())
