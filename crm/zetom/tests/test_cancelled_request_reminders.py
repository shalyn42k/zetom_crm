# claude
"""A reminder planned for the client is not mailed while the request is
cancelled (docs/architecture.md, section 5)."""

from django.core import mail
from django.template.loader import render_to_string
from django.utils import timezone

from crm.notification.models import Notification, NotificationKind
from crm.notification.services.followup_reminders import process_due_followups
from crm.status_manager.models import StatusHistory
from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import StepNote
from crm.zetom.services.step_notes import mark_reminder_done

from .test_cancelled_request_documents import CancelledRequestBase
from .test_document_access import make_user


class ReminderTests(CancelledRequestBase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        Notification.objects.all().delete()

    def _note(self, hours=1):
        note = StepNote(
            author=self.anna,
            kind=StepNote.Kind.REMINDER,
            action="Call back",
            text="Zapraszamy",
            next_contact_at=self.now + timezone.timedelta(hours=hours),
            notify=StepNote.Notify.CLIENT,
            client_email="jan@client.pl",
        )
        note.target = self.oferta
        note.save()
        return note

    def _tick(self, hours):
        process_due_followups(now=self.now + timezone.timedelta(hours=hours))

    def _restored_at(self, hours):
        self._restore()
        StatusHistory.objects.filter(old_status=RequestStatus.cancelled).update(
            changed_at=self.now + timezone.timedelta(hours=hours),
        )

    def test_client_gets_nothing_while_the_request_is_cancelled(self):
        note = self._note()
        self._cancel()
        self._tick(2)
        note.refresh_from_db()
        self.assertEqual(mail.outbox, [])
        self.assertIsNone(note.reminder_sent_at)
        self.assertIsNone(note.done_at)

    def test_missed_one_goes_to_its_author_after_the_return(self):
        note = self._note()
        self._cancel()
        self._tick(2)
        self._restored_at(3)
        self._tick(4)
        self.assertEqual(mail.outbox, [])
        told = Notification.objects.get(kind=NotificationKind.REMINDER)
        self.assertEqual(told.recipient, self.anna)
        self.assertIs(told.payload["client_not_told"], True)
        self.assertIn(
            "was not sent to the client",
            render_to_string(told.template_name, told.payload),
        )
        note.refresh_from_db()
        self.assertEqual(note.notify, StepNote.Notify.SELF)
        self.assertIsNone(note.done_at)
        self._tick(5)
        self.assertEqual(
            Notification.objects.filter(kind=NotificationKind.REMINDER).count(), 1
        )

    def test_one_still_ahead_goes_to_the_client(self):
        self._note(hours=5)
        self._cancel()
        self._restored_at(3)
        self._tick(6)
        self.assertEqual([m.to for m in mail.outbox], [["jan@client.pl"]])

    def test_ticked_off_one_is_not_mailed_after_the_return(self):
        note = self._note(hours=5)
        mark_reminder_done(note, self.anna)
        self._cancel()
        self._restored_at(3)
        self._tick(6)
        self.assertEqual(mail.outbox, [])
        self.assertFalse(Notification.objects.filter(kind=NotificationKind.REMINDER).exists())

    def test_missed_one_of_a_former_employee_goes_to_the_people_of_the_request(self):
        piotr = make_user("piotr")
        self.main.assigned_to.set([piotr])
        self._note()
        self._cancel()
        self.anna.is_active = False
        self.anna.save()
        self._restored_at(3)
        self._tick(4)
        self.assertEqual(Notification.objects.get(kind=NotificationKind.REMINDER).recipient, piotr)
