# claude
"""A request takes department codes only from the department list."""

from django.contrib import admin
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from crm.zetom.models import Department, RequestMain

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

BASE_REQ = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@zetom.pl",
}


@override_settings(STORAGES=_SIMPLE_STATIC)
class DepartmentCodesTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "boss@zetom.pl", "x")
        self.client.force_login(self.boss)
        self.dept = Department.objects.create(name="Lab")
        self.req = RequestMain.objects.create(**BASE_REQ)

    def _form(self, departments):
        request = RequestFactory().post("/")
        request.user = self.boss
        model_admin = admin.site._registry[RequestMain]
        form_class = model_admin.get_form(request, self.req)
        data = {**BASE_REQ, "departments": departments}
        return form_class(data, instance=self.req)

    def test_form_accepts_a_known_code(self):
        form = self._form(self.dept.code)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["departments"], [self.dept.code])

    def test_form_rejects_unknown_codes(self):
        for value in ("NOPE", f"{self.dept.code},a/b"):
            with self.subTest(value):
                form = self._form(value)
                self.assertFalse(form.is_valid())
                self.assertIn("departments", form.errors)

    def test_add_window_keeps_only_known_codes(self):
        self.client.post(
            reverse("admin:zetom_requestmain_add"),
            {
                **BASE_REQ,
                "source": "manual",
                "popup_departments": [self.dept.code, "NOPE", "a/b"],
            },
        )
        new = RequestMain.objects.exclude(pk=self.req.pk).get()
        self.assertEqual(new.departments, [self.dept.code])

    def test_page_opens_and_a_stored_bad_code_can_be_removed(self):
        RequestMain.objects.filter(pk=self.req.pk).update(
            departments=[self.dept.code, "a/b"]
        )
        page = self.client.get(
            reverse("admin:zetom_requestmain_change", args=[self.req.pk])
        )
        self.assertEqual(page.status_code, 200)
        self.client.post(
            reverse(
                "admin:zetom_requestmain_remove_department", args=[self.req.pk, "a/b"]
            )
        )
        self.req.refresh_from_db()
        self.assertEqual(self.req.departments, [self.dept.code])
