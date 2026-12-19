from datetime import datetime, timedelta, timezone as datetime_timezone
from zoneinfo import ZoneInfo

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override

from crm.notification.services.followup_reminders import (
    resolve_followup_recipients,
)
from crm.status_manager.models import ChildDocumentDeletion, StatusHistory
from crm.users.models import Role
from crm.zetom.models import Oferta, RequestMain, StepNote, department_choices


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class ActivityCalendarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username="calendar_user", is_staff=True)
        cls.user.profile.role = Role.objects.get(code="specialist")
        cls.user.profile.departments = ["DEPARTMENT_0"]
        cls.user.profile.otp_exempt = True
        cls.user.profile.save()
        cls.other = User.objects.create_user(username="calendar_other", is_staff=True)
        cls.visible = RequestMain.objects.create(
            company_name="Visible request", phone="+48501600300", email="test@example.com",
            departments=["DEPARTMENT_0"],
        )
        cls.hidden = RequestMain.objects.create(
            company_name="Hidden request", phone="+48501600300", email="test@example.com",
            departments=["DEPARTMENT_1"],
        )
        cls.doc = Oferta.objects.create(
            from_main=cls.visible, company_name="Visible offer", phone="+48501600300",
            email="test@example.com", departments=["DEPARTMENT_0"],
        )

    def setUp(self):
        self.client.force_login(self.user)
        self.when = timezone.make_aware(datetime(2026, 10, 8, 12, 0), ZoneInfo("Europe/Warsaw"))

    def note(self, target, author, text, when=None):
        note = StepNote.objects.create(
            target=target, author=author, kind=StepNote.Kind.CONTACT,
            contacted_at=self.when, text=text,
        )
        StepNote.objects.filter(pk=note.pk).update(created_at=when or self.when)
        return note

    def reminder(self, target, author, text, **kwargs):
        return StepNote.objects.create(
            target=target, author=author, kind=StepNote.Kind.REMINDER,
            next_contact_at=self.when, text=text, **kwargs,
        )

    def test_calendar_combines_events_deduplicates_and_filters_by_user_and_visibility(self):
        self.note(self.visible, self.user, "My first note")
        self.note(self.doc, self.user, "My document note")
        self.note(self.hidden, self.user, "Hidden note")
        self.note(self.visible, self.other, "Other employee note")
        history = self.visible.history.first()
        self.visible.history.filter(pk=history.pk).update(
            history_user=self.user, history_date=self.when,
        )
        status = StatusHistory.objects.create(
            request=self.visible, old_status="active", new_status="open",
            changed_by=self.user, reason="Handled",
        )
        StatusHistory.objects.filter(pk=status.pk).update(changed_at=self.when)
        log = LogEntry.objects.log_actions(
            user_id=self.user.pk,
            queryset=Oferta.objects.filter(pk=self.doc.pk),
            action_flag=ADDITION,
            change_message="Added.",
            single_object=True,
        )
        LogEntry.objects.filter(pk=log.pk).update(action_time=self.when)
        main_log = LogEntry.objects.log_actions(
            user_id=self.user.pk, queryset=RequestMain.objects.filter(pk=self.visible.pk),
            action_flag=ADDITION, change_message="Added.", single_object=True,
        )
        LogEntry.objects.filter(pk=main_log.pk).update(action_time=self.when)

        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["day_count"], 1)
        self.assertEqual(response.context["month_count"], 1)
        self.assertEqual(response.context["event_count"], 6)
        self.assertContains(response, "My first note")
        self.assertContains(response, "My document note")
        self.assertContains(response, "Handled")
        self.assertNotContains(response, "Hidden note")
        self.assertNotContains(response, "Other employee note")
        self.assertContains(response, reverse("admin:zetom_requestmain_change", args=[self.visible.pk]))

    def test_distinct_counts_across_days_and_local_midnight(self):
        self.note(self.visible, self.user, "Day one")
        after_midnight = datetime(2026, 10, 8, 22, 30, tzinfo=datetime_timezone.utc)
        self.note(self.visible, self.user, "Day two", after_midnight)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-09"})
        self.assertEqual(response.context["month_count"], 1)
        self.assertEqual(response.context["day_count"], 1)
        self.assertContains(response, "Day two")
        self.assertNotContains(response, "Day one")
        counts = {day["date"].isoformat(): day["count"] for week in response.context["weeks"] for day in week}
        self.assertEqual(counts["2026-10-08"], 1)
        self.assertEqual(counts["2026-10-09"], 1)

    def test_inaccessible_document_is_excluded_and_deletion_is_recorded(self):
        hidden_doc = Oferta.objects.create(
            from_main=self.visible, company_name="Hidden offer", phone="+48501600300",
            email="test@example.com", departments=["DEPARTMENT_1"],
        )
        self.note(hidden_doc, self.user, "Hidden document note")
        deletion = ChildDocumentDeletion.objects.create(
            from_main=self.visible, deleted_by=self.user, document_type="oferta",
            document_repr="Old offer", reason="Duplicate",
        )
        ChildDocumentDeletion.objects.filter(pk=deletion.pk).update(deleted_at=self.when)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertEqual(response.context["day_count"], 1)
        self.assertEqual(response.context["event_count"], 1)
        self.assertContains(response, "Old offer")
        self.assertNotContains(response, "Hidden document note")

    def test_request_history_includes_field_changes(self):
        self.visible.history.update(history_date=self.when - timedelta(days=1))
        self.visible.company_name = "Changed company"
        self.visible.save()
        history = self.visible.history.first()
        self.visible.history.filter(pk=history.pk).update(history_user=self.user, history_date=self.when)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertContains(response, "Visible request")
        self.assertContains(response, "Changed company")

    def test_navigation_and_empty_date(self):
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-01-15"})
        self.assertEqual(response.context["previous"].isoformat(), "2025-12-01")
        self.assertEqual(response.context["next"].isoformat(), "2026-02-01")
        self.assertEqual(response.context["day_count"], 0)
        self.assertContains(response, "No recorded activity on this day.")

    def test_select_month_directly(self):
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"month": "2024-02"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["month"].isoformat(), "2024-02-01")
        self.assertEqual(response.context["selected"].isoformat(), "2024-02-01")
        self.assertEqual(response.context["previous"].isoformat(), "2024-01-01")
        self.assertEqual(response.context["next"].isoformat(), "2024-03-01")
        self.assertContains(response, 'value="02" class="activity-calendar__month-option is-selected"')
        self.assertContains(response, 'name="year" value="2024"')
        self.assertContains(response, 'data-period-picker')
        self.assertContains(response, '<noscript><button type="submit"')
        self.assertContains(response, 'href="?date=2024-02-29"')

    def test_select_month_and_year_separately(self):
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"month": "12", "year": "2021"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected"].isoformat(), "2021-12-01")
        self.assertContains(response, 'value="12" class="activity-calendar__month-option is-selected"')
        self.assertContains(response, 'name="year" value="2021"')
        for data in (
            {"month": "02", "year": ""},
            {"month": "02", "year": "202"},
            {"month": "02", "year": "9999"},
            {"month": "13", "year": "2021"},
            {"year": "2021"},
        ):
            with self.subTest(data=data):
                self.assertEqual(self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), data).status_code, 400)

    def test_month_button_overrides_hidden_current_month(self):
        response = self.client.get(
            reverse("admin:zetom_requestmain_activity_calendar"), {"year": "2024", "month": ["02", "12"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected"].isoformat(), "2024-12-01")

    def test_reject_invalid_months(self):
        for value in ("", "2024-00", "2024-13", "2024-2", "202402", "0001-01", "9999-12", "2024-02-01"):
            with self.subTest(value=value):
                self.assertEqual(self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"month": value}).status_code, 400)

    def test_access_and_bad_dates(self):
        for value in ("not-a-date", "2026-02-30", "0001-01-01", "9999-12-01", "20261008"):
            self.assertEqual(self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": value}).status_code, 400)
        self.user.profile.role = None
        self.user.profile.save()
        self.assertEqual(self.client.get(reverse("admin:zetom_requestmain_activity_calendar")).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("admin:zetom_requestmain_activity_calendar")).status_code, 302)

    def test_cancelled_request_uses_archive_link(self):
        self.visible.status = "cancelled"
        self.visible.save()
        self.note(self.visible, self.user, "Cancelled note")
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertContains(response, reverse("admin:zetom_cancelledrequest_change", args=[self.visible.pk]))

    def test_dashboard_links_to_calendar(self):
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, reverse("admin:zetom_requestmain_activity_calendar"))

    def test_calendar_url_and_legacy_redirect_preserve_query(self):
        url = reverse("admin:zetom_requestmain_activity_calendar")
        self.assertIn("/zetom/requestmain/activity-calendar/", url)
        response = self.client.get(reverse("activity_calendar"), {"date": "2026-10-08"})
        self.assertRedirects(response, url + "?date=2026-10-08", fetch_redirect_response=False)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_history_translates_departments_and_choice_values(self):
        self.visible.history.update(history_date=self.when - timedelta(days=1))
        self.visible.departments = ["DEPARTMENT_1"]
        self.visible.source = "phone"
        self.visible.save()
        record = self.visible.history.first()
        self.visible.history.filter(pk=record.pk).update(history_user=self.user, history_date=self.when)
        self.user.profile.departments = ["DEPARTMENT_0", "DEPARTMENT_1"]
        self.user.profile.save()
        self.client.cookies["django_language"] = "pl"
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        with override("pl"):
            department = dict(department_choices())["DEPARTMENT_1"]
        self.assertContains(response, department)
        self.assertNotContains(response, "DEPARTMENT_1")

    def test_polish_counts_use_correct_plural_forms(self):
        self.client.cookies["django_language"] = "pl"
        for index in range(5):
            obj = RequestMain.objects.create(
                company_name=f"Plural {index}", phone="+48501600300",
                email="test@example.com", departments=["DEPARTMENT_0"],
            )
            for count in (1, 2, 5):
                if index < count:
                    when = self.when + timedelta(days=count)
                    self.note(obj, self.user, "Test", when)
                    reminder = self.reminder(obj, self.user, "Test", notify=StepNote.Notify.SELF)
                    StepNote.objects.filter(pk=reminder.pk).update(next_contact_at=when)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        for noun in ("zgłoszenie", "zgłoszenia", "zgłoszeń", "przypomnienie", "przypomnienia", "przypomnień"):
            self.assertContains(response, f">{noun}</span>")

    def test_reminder_queries_do_not_scale_with_number_of_reminders(self):
        url = reverse("admin:zetom_requestmain_activity_calendar")
        self.visible.owners.add(self.user)
        self.reminder(self.doc, self.other, "Baseline")
        with CaptureQueriesContext(connection) as baseline:
            response = self.client.get(url, {"date": "2026-10-08"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.context["reminders"]), 1)
        for index in range(20):
            self.reminder(self.doc, self.other, f"Extra {index}")
        with CaptureQueriesContext(connection) as more:
            response = self.client.get(url, {"date": "2026-10-08"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.context["reminders"]), 21)
        self.assertLessEqual(len(more), len(baseline) + 1)

    def test_calendar_recipients_match_notification_cascade(self):
        reminder = self.reminder(self.doc, self.other, "Cascade")
        url = reverse("admin:zetom_requestmain_activity_calendar")

        def verify():
            recipients = resolve_followup_recipients(reminder, self.doc)
            response = self.client.get(url, {"date": "2026-10-08"})
            self.assertEqual(
                bool(response.context["reminders"]),
                any(person.pk == self.user.pk for person in recipients),
            )

        verify()
        self.visible.assigned_to.add(self.user)
        verify()
        self.doc.assigned_to.add(self.other)
        verify()
        self.visible.owners.add(self.user)
        verify()
        self.user.is_active = False
        self.user.save()
        from crm.users.services.calendar_reminders import (
            reminders_for_calendar,
        )
        from crm.zetom.models import Wniosek, Zlecenie
        from crm.zetom.services.visibility import visible_requests_for
        models = (RequestMain, Oferta, Zlecenie, Wniosek)
        filtered = reminders_for_calendar(
            self.user, self.when.date(), self.when.date(),
            visible_requests_for(self.user, RequestMain.objects.all()), models,
            ContentType.objects.get_for_models(*models),
        )
        self.assertFalse(filtered.exists())

    def test_inactive_assignees_do_not_block_author_fallback(self):
        reminder = self.reminder(self.doc, self.user, "Author fallback")
        self.other.is_active = False
        self.other.save()
        self.visible.owners.add(self.other)
        self.doc.assigned_to.add(self.other)
        self.visible.assigned_to.add(self.other)
        expected = resolve_followup_recipients(reminder, self.doc)
        response = self.client.get(
            reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"}
        )
        self.assertIn(self.user, expected)
        self.assertEqual([item["note"].pk for item in response.context["reminders"]], [reminder.pk])

    def test_superuser_receives_admin_role_reminders_except_own(self):
        root = get_user_model().objects.create_superuser("calendar_root", "root@example.com", "x")
        root.profile.otp_exempt = True
        root.profile.save()
        self.client.force_login(root)
        note = self.reminder(self.visible, self.other, "Admin role", notify=StepNote.Notify.ROLES, notify_roles=["admin"])
        self.reminder(self.visible, root, "Own role reminder", notify=StepNote.Notify.ROLES, notify_roles=["admin"])
        response = self.client.get(
            reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"}
        )
        self.assertEqual([item["note"].pk for item in response.context["reminders"]], [note.pk])

    def test_polish_translation(self):
        self.note(self.visible, self.user, "First event", self.when)
        self.note(self.visible, self.user, "Second event", self.when)
        self.client.cookies["django_language"] = "pl"
        with override("pl"):
            response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertContains(response, "Mój kalendarz aktywności")
        self.assertContains(response, "Zaplanowane przypomnienia")
        self.assertContains(response, "2 zdarzenia")

    def test_activity_is_collapsed_with_count_latest_time_and_link(self):
        self.note(self.visible, self.user, "First event", self.when)
        self.note(self.visible, self.user, "Latest event", self.when + timedelta(minutes=30))
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertContains(response, '<details class="activity-calendar__request">')
        self.assertContains(response, "2 events")
        self.assertContains(response, "12:30")
        self.assertContains(response, "First event")
        self.assertContains(response, "Latest event")
        self.assertContains(response, reverse("admin:zetom_requestmain_change", args=[self.visible.pk]))

    def test_planned_reminders_are_separate_from_activity_and_use_local_due_date(self):
        due = datetime(2026, 10, 8, 22, 30, tzinfo=datetime_timezone.utc)
        reminder = self.reminder(self.visible, self.user, "Upcoming call", notify=StepNote.Notify.SELF)
        StepNote.objects.filter(pk=reminder.pk).update(
            created_at=self.when - timedelta(days=1), next_contact_at=due,
        )
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-09"})
        self.assertEqual(response.context["day_count"], 0)
        self.assertEqual(response.context["event_count"], 1)
        self.assertEqual(len(response.context["reminders"]), 1)
        self.assertContains(response, "Upcoming call")
        self.assertContains(response, "00:30")
        self.assertContains(response, "No recorded activity on this day.")
        day = next(day for week in response.context["weeks"] for day in week if day["date"].isoformat() == "2026-10-09")
        self.assertEqual(day["count"], 0)
        self.assertEqual(day["reminder_count"], 1)
        created_day = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-07"})
        self.assertEqual(created_day.context["day_count"], 1)
        self.assertEqual(len(created_day.context["reminders"]), 0)

    def test_planned_reminders_follow_recipient_and_visibility_rules(self):
        explicit = self.reminder(self.doc, self.other, "Assigned to me", notify=StepNote.Notify.USERS)
        explicit.notify_users.add(self.user)
        other = self.reminder(self.visible, self.user, "Assigned to someone else", notify=StepNote.Notify.USERS)
        other.notify_users.add(self.other)
        self.reminder(self.visible, self.other, "For my role", notify=StepNote.Notify.ROLES, notify_roles=["specialist"])
        self.reminder(self.hidden, self.user, "Hidden request reminder", notify=StepNote.Notify.SELF)
        hidden_doc = Oferta.objects.create(
            from_main=self.visible, company_name="Hidden offer", phone="+48501600300",
            email="test@example.com", departments=["DEPARTMENT_1"],
        )
        self.reminder(hidden_doc, self.user, "Hidden document reminder", notify=StepNote.Notify.SELF)
        self.reminder(self.visible, self.user, "Completed reminder", notify=StepNote.Notify.SELF, done_at=self.when)
        self.reminder(self.visible, self.user, "Client message", notify=StepNote.Notify.CLIENT, client_email="client@example.com")
        self.reminder(self.visible, self.other, "Other client message", notify=StepNote.Notify.CLIENT, client_email="client@example.com")

        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        texts = {item["note"].text for item in response.context["reminders"]}
        self.assertEqual(texts, {"Assigned to me", "For my role", "Client message"})
        self.assertContains(response, "Scheduled client email")
        self.assertNotContains(response, "Hidden request reminder")
        self.assertNotContains(response, "Hidden document reminder")

    def test_default_recipients_use_owner_then_assignees_then_author(self):
        self.reminder(self.doc, self.other, "Default reminder")
        self.visible.owners.add(self.user)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertEqual([item["note"].text for item in response.context["reminders"]], ["Default reminder"])
        self.visible.owners.clear()
        self.doc.assigned_to.add(self.other)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertEqual(response.context["reminders"], [])
        self.doc.assigned_to.clear()
        self.visible.assigned_to.add(self.user)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertEqual([item["note"].text for item in response.context["reminders"]], ["Default reminder"])

    def test_done_reminder_disappears_from_plan_but_creation_remains(self):
        reminder = self.reminder(self.visible, self.user, "Done later", notify=StepNote.Notify.SELF)
        StepNote.objects.filter(pk=reminder.pk).update(created_at=self.when, done_at=self.when)
        response = self.client.get(reverse("admin:zetom_requestmain_activity_calendar"), {"date": "2026-10-08"})
        self.assertEqual(response.context["reminders"], [])
        self.assertContains(response, "Done later")

    # claude — item 15: a weekday on the dashboard opens that day in the calendar
    def test_dashboard_weekdays_link_to_that_day_in_the_calendar(self):
        today = timezone.localdate()
        monday = today - timedelta(days=today.weekday())
        html = self.client.get(reverse("admin:index")).content.decode()
        calendar_url = reverse("admin:zetom_requestmain_activity_calendar")
        for offset in range(7):
            day = monday + timedelta(days=offset)
            self.assertIn(f'{calendar_url}?date={day.isoformat()}', html)

    # claude — item 14: this month on the dashboard, same counts as the calendar page
    def test_dashboard_shows_this_month_with_activity_and_reminders(self):
        today = timezone.localdate()
        when = timezone.make_aware(datetime(today.year, today.month, today.day, 12, 0))
        self.note(self.visible, self.user, "Called", when=when)
        html = self.client.get(reverse("admin:index")).content.decode()
        url = reverse("admin:zetom_requestmain_activity_calendar")
        start = html.rindex(f'href="{url}?date={today.isoformat()}"\n')
        cell = html[start:html.index("</a>", start)]
        self.assertIn("crm-dashboard__cal-day--today", cell)
        self.assertIn('class="crm-dashboard__cal-dot"', cell)
