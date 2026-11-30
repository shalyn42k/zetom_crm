# claude — item 11: "Informacje" filtered by the assigned employee.
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from crm.users.models import Role
from crm.zetom.models import RequestMain

User = get_user_model()


class AssigneeFilterTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "b@zetom.pl", "x", first_name="Anna", last_name="Nowak")
        self.piotr = User.objects.create_user("piotr", "p@zetom.pl", "x", is_staff=True, first_name="Piotr", last_name="Kos")
        self.hidden_guy = User.objects.create_user("ewa", "e@zetom.pl", "x", is_staff=True, first_name="Ewa", last_name="Lis")
        kw = {"phone": "+48501600300", "email": "k@acme.pl"}
        self.mine = RequestMain.objects.create(company_name="Moja", departments=["DEPARTMENT_0"], **kw)
        self.mine.assigned_to.add(self.boss)
        self.piotrs = RequestMain.objects.create(company_name="Piotra", departments=["DEPARTMENT_0"], **kw)
        self.piotrs.assigned_to.add(self.piotr)
        self.nobodys = RequestMain.objects.create(company_name="Niczyja", departments=["DEPARTMENT_0"], **kw)
        self.other_dept = RequestMain.objects.create(company_name="Inny dział", departments=["DEPARTMENT_1"], **kw)
        self.other_dept.assigned_to.add(self.hidden_guy)
        self.url = reverse("admin:zetom_requestmain_changelist")

    def _ids(self, value=None):
        params = {"przypisany": value} if value else {}
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return set(response.context["cl"].queryset.values_list("pk", flat=True))

    def test_filter_by_employee_me_and_unassigned(self):
        self.client.force_login(self.boss)
        self.assertEqual(self._ids(str(self.piotr.pk)), {self.piotrs.pk})
        self.assertEqual(self._ids("me"), {self.mine.pk})
        self.assertEqual(self._ids("none"), {self.nobodys.pk})
        self.assertEqual(self._ids("abc"), set())
        self.assertIn(self.nobodys.pk, self._ids())

    def test_lists_only_people_on_requests_the_viewer_sees(self):
        viewer = User.objects.create_user("spec", "s@zetom.pl", "x", is_staff=True)
        viewer.profile.role = Role.objects.get(code="specialist")
        viewer.profile.departments = ["DEPARTMENT_0"]
        viewer.profile.otp_exempt = True
        viewer.profile.save()
        self.client.force_login(viewer)
        response = self.client.get(self.url)
        spec = next(f for f in response.context["cl"].filter_specs if getattr(f, "parameter_name", None) == "przypisany")
        names = [label for _, label in spec.lookup_choices]
        self.assertIn("Piotr Kos", names)
        self.assertNotIn("Ewa Lis", names)
        self.assertEqual(self._ids(str(self.hidden_guy.pk)), set())
