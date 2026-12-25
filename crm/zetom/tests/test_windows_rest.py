# claude — the contact log, the questions on the user card and the questions
# before deleting: ordinary windows (static/js/dialog.js), no browser questions.
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from crm.users.models import Role, Task
from crm.zetom.models import Department, StepNote, Zlecenie

from .test_document_access import DocumentAccessBase


# claude
class RestOfWindowsTests(DocumentAccessBase):
    def setUp(self):
        super().setUp()
        self.root = User.objects.create_superuser(
            "root-okna", "root@okna.pl", "pass12345"
        )
        self.root.profile.otp_exempt = True
        self.root.profile.save()
        self.client.force_login(self.root)

    def _html(self, name, *args):
        return self.client.get(reverse(f"admin:{name}", args=args)).content.decode()

    def test_new_entry_is_a_window_of_its_own(self):
        for name, pk in (
            ("zetom_requestmain_change", self.main.pk),
            ("zetom_zlecenie_change", self.order.pk),
        ):
            html = self._html(name, pk)
            with self.subTest(name):
                # a document has its log in a window, the card has it on the page
                log = 'data-open="sn-log"' if "zlecenie" in name else 'id="history"'
                self.assertIn(log, html)
                self.assertIn('data-open="sn-new"', html)
                window = html.split('id="sn-new"', 1)[1].split("</dialog>", 1)[0]
                self.assertIn('data-when="kind:reminder" hidden disabled', window)
                self.assertIn('data-when="notify:client" hidden disabled', window)
                self.assertIn('data-when="notify:self|users|roles"', window)
                self.assertNotIn("x-show", window)

    # what a browser sends: only the fields of the part that is on
    def test_reminder_from_the_window(self):
        url = reverse("admin:zetom_requestmain_step_note_create", args=[self.main.pk])
        when = timezone.localtime().strftime("%Y-%m-%dT%H:%M")
        self.client.post(
            url,
            {
                "kind": "reminder",
                "next_contact_at": when,
                "notify": "users",
                "notify_users": [self.anna.pk],
                "action": "Oddzwonić",
                "text": "",
            },
        )
        note = StepNote.objects.get()
        self.assertEqual(
            (note.kind, note.notify, note.action), ("reminder", "users", "Oddzwonić")
        )
        self.assertEqual(list(note.notify_users.all()), [self.anna])

    def test_deleting_a_document_asks_for_the_reason_on_the_spot(self):
        html = self._html("zetom_zlecenie_change", self.order.pk)
        url = reverse("admin:zetom_zlecenie_delete", args=[self.order.pk])
        self.assertIn(f'href="{url}" data-open="doc-delete"', html)
        self.assertIn(
            f'<form method="post" action="{url}"', html.split('id="doc-delete"', 1)[1]
        )
        self.client.post(url, {"reason": "pomyłka"})
        self.assertFalse(Zlecenie.objects.filter(pk=self.order.pk).exists())

    def test_role_task_and_department_ask_in_a_window(self):
        rows = (
            ("users_role", Role.objects.create(code="probna", name="Próbna", level=10)),
            (
                "users_task",
                Task.objects.create(
                    title="Próbne", assigned_to=self.anna, created_by=self.root
                ),
            ),
            ("zetom_department", Department.objects.create(name="Próbny")),
        )
        for name, row in rows:
            with self.subTest(name):
                url = reverse(f"admin:{name}_delete", args=[row.pk])
                html = self._html(f"{name}_change", row.pk)
                self.assertIn(f'action="{url}" data-delete-form data-ask=', html)
                self.assertEqual(
                    self.client.post(url, {"post": "yes"}).status_code, 302
                )
                self.assertFalse(type(row).objects.filter(pk=row.pk).exists())

    # what goes to the trash asks in a window; for the rest the page of Django
    # says what else goes and what may not be deleted
    def test_only_lists_with_a_trash_ask_in_a_window(self):
        # the list of requests has a window of its own (test_request_list.py)
        asks = {"zetom_requestnull": True}
        for name in (
            *asks,
            "zetom_requestmain",
            "zetom_zlecenie",
            "users_task",
            "users_role",
            "zetom_department",
            "auth_user",
        ):
            with self.subTest(name):
                self.assertEqual(
                    "data-delete-ask=" in self._html(f"{name}_changelist"),
                    asks.get(name, False),
                )

    def test_user_card_asks_in_a_window(self):
        Department.objects.get_or_create(code="PROBA", defaults={"name": "Próba"})
        self.anna.profile.departments = ["PROBA"]
        self.anna.profile.save()
        html = self._html("auth_user_change", self.anna.pk)
        self.assertIn('data-ask="Deactivate this user?"', html)
        self.assertNotIn("return confirm(", html)
        html = self.client.get(
            reverse("admin:auth_user_change", args=[self.anna.pk]) + "?tab=departments"
        ).content.decode()
        self.assertEqual(
            html.count("hx-confirm="), html.count("data-ask-note=") - 1
        )  # and the one of the button above

    def test_only_the_validation_window_still_asks_through_the_browser(self):
        left = {
            p.name
            for p in Path(settings.BASE_DIR, "crm").rglob("templates/**/*.html")
            if "confirm('" in p.read_text()
        }
        self.assertEqual(left, {"validate.html"})
