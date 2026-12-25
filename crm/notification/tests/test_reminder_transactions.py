# claude
# Reminders and transactions.
#   To-do line 51: a reminder e-mail goes out after the note is saved, outside
#   the transaction that locks it (a failed save must not leave a sent e-mail
#   behind, and SMTP must not hold the row lock).
#   To-do line 48: two scheduler runs at the same moment do not send the
#   "nobody picked this request up" reminder twice.
import threading
import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from crm.notification.models import Notification, NotificationPreference
from crm.notification.services import inapp_service, mail_service
from crm.notification.services import stale_request_reminders as stale
from crm.notification.services.followup_reminders import process_due_followups
from crm.zetom.models import RequestMain, StepNote

User = get_user_model()
DOC = {"phone": "+48501600300", "email": "jan@client.pl"}


# claude
class ReminderMailAfterSaveTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("opted", "opted@zetom.pl", "x")
        NotificationPreference.objects.create(user=self.user, email_reminders=True)
        self.main = RequestMain.objects.create(**DOC)
        self.main.assigned_to.add(self.user)
        self.depth = len(connection.atomic_blocks)  # the test's own transaction

    def _due_note(self, **extra):
        return StepNote.objects.create(
            author=self.user,
            target=self.main,
            kind=StepNote.Kind.REMINDER,
            text="Call",
            next_contact_at=timezone.now() - timezone.timedelta(minutes=5),
            **extra,
        )

    def _spy(self, real, note):
        seen = {}

        def spy(*args, **kwargs):
            seen["depth"] = len(connection.atomic_blocks)
            seen["stamped"] = (
                StepNote.objects.get(pk=note.pk).reminder_sent_at is not None
            )
            return real(*args, **kwargs)

        return spy, seen

    def test_staff_email_after_note_saved(self):
        note = self._due_note()
        spy, seen = self._spy(mail_service.send_to_staff, note)
        with patch.object(mail_service, "send_to_staff", side_effect=spy):
            process_due_followups()
        self.assertEqual(seen, {"depth": self.depth, "stamped": True})

    def test_client_email_after_note_saved(self):
        note = self._due_note(
            notify=StepNote.Notify.CLIENT, client_email="jan@client.pl"
        )
        spy, seen = self._spy(mail_service.send_to_client, note)
        with patch.object(mail_service, "send_to_client", side_effect=spy):
            process_due_followups()
        self.assertEqual(seen, {"depth": self.depth, "stamped": True})


# claude
@override_settings(
    STALE_REQUEST_REMINDER_DAYS=1, STALE_REQUEST_REMINDER_EPOCH="2000-01-01"
)
class StaleReminderTwoRunsTests(TransactionTestCase):
    def test_two_parallel_runs_remind_once(self):
        User.objects.create_superuser("admin", "a@a.pl", "x")
        main = RequestMain.objects.create(**DOC)
        RequestMain.objects.filter(pk=main.pk).update(
            created_at=timezone.now() - timezone.timedelta(days=3)
        )
        barrier = threading.Barrier(2)
        real_recipients = stale._resolve_recipients
        real_create = inapp_service.create_inapp
        errors = []

        def recipients_then_wait():
            users = real_recipients()
            barrier.wait(timeout=10)  # both runs pick candidates at the same time
            return users

        def slow_create(*args, **kwargs):
            time.sleep(0.5)  # keep the window between "pick" and "write" open
            return real_create(*args, **kwargs)

        def run():
            try:
                stale.process_stale_requests()
            except Exception as exc:  # noqa: BLE001 — reported below
                errors.append(repr(exc))
            finally:
                connection.close()

        with (
            patch.object(
                stale, "_resolve_recipients", side_effect=recipients_then_wait
            ),
            patch.object(inapp_service, "create_inapp", side_effect=slow_create),
        ):
            threads = [threading.Thread(target=run) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=60)

        self.assertEqual(errors, [])
        sent = Notification.objects.filter(
            template_name=stale.TEMPLATE_NAME, target_object_id=main.pk
        )
        self.assertEqual(sent.count(), 1)


# claude — the e-mail is rendered inside the transaction: a template error
# rolls the stamp back and the reminder is retried next tick.
class ReminderMailRenderErrorTests(TestCase):
    def test_render_error_keeps_reminder_unsent(self):
        user = User.objects.create_user("opted", "opted@zetom.pl", "x")
        NotificationPreference.objects.create(user=user, email_reminders=True)
        main = RequestMain.objects.create(**DOC)
        main.assigned_to.add(user)
        note = StepNote.objects.create(
            author=user,
            target=main,
            kind=StepNote.Kind.REMINDER,
            text="Call",
            next_contact_at=timezone.now() - timezone.timedelta(minutes=5),
        )
        with (
            patch(
                "crm.notification.services.followup_reminders.render_to_string",
                side_effect=RuntimeError("template"),
            ),
            self.assertRaises(RuntimeError),
        ):
            process_due_followups()
        note.refresh_from_db()
        self.assertIsNone(note.reminder_sent_at)
