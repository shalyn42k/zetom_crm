# claude
"""The mail server is slow: no row stays locked and no transaction stays open
while a letter goes out."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from crm.notification.models import EmailNotification, EmailStatus
from crm.notification.services.request_mail import CLIENT_IN_PROGRESS_TEMPLATE
from crm.status_manager.services.status_service import (
    cancel_request,
    handle_child_change,
)
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import RequestAttachment, RequestMain, StepNote, Wniosek

DATA = {
    "first_name": "Jan", "last_name": "Kowalski", "phone": "+48501600300",
    "email": "jan@client.pl", "company_name": "Acme",
}
LETTER = {"to": "jan@client.pl", "subject": "s", "message": "m"}
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=_SIMPLE_STATIC)
class MailOutsideTheLockTests(TransactionTestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("boss", "boss@zetom.pl", "x"))
        self.main = RequestMain.objects.create(**DATA)
        self.doc = Wniosek.objects.create(from_main=self.main, **DATA)
        self.sent = []
        self.meanwhile = lambda: None

        def send(message, fail_silently=False):
            self.sent.append((message.subject, connection.in_atomic_block))
            self.meanwhile()
            return 1

        patcher = mock.patch.object(EmailMultiAlternatives, "send", send)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _post(self, name, data, doc=None):
        return self.client.post(reverse(f"admin:zetom_wniosek_{name}", args=[(doc or self.doc).pk]), data)

    def _save(self, doc=None):
        return self._post("change", {**DATA, "notes": "changed", "_continue": "1"}, doc)

    def test_the_document_goes_out_after_the_commit(self):
        self._post("send_to_client", LETTER)
        self.assertEqual(self.sent, [("s", False)])
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, Status.waiting)
        self.assertEqual(RequestAttachment.objects.filter(wniosek=self.doc).count(), 1)
        self.assertEqual(StepNote.objects.count(), 1)

    def test_the_first_save_mails_after_the_commit(self):
        self._save()
        self.assertEqual([inside for _subject, inside in self.sent], [False])

    def test_a_save_that_fails_mails_nobody(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            handle_child_change(self.doc, Status.in_progress, reason=None, user=None)
            raise RuntimeError
        self.assertEqual(self.sent, [])
        self.assertFalse(EmailNotification.objects.exists())

    def test_a_second_click_during_the_sending_sends_nothing(self):
        def click_again():
            self.meanwhile = lambda: None
            self._post("send_to_client", LETTER)

        self.meanwhile = click_again
        self._post("send_to_client", LETTER)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(StepNote.objects.count(), 1)

    def test_a_second_document_during_the_letter_does_not_write_again(self):
        other = Wniosek.objects.create(from_main=self.main, **DATA)

        def save_other():
            self.meanwhile = lambda: None
            self._save(other)

        self.meanwhile = save_other
        self._save()
        self.assertEqual(len(self.sent), 1)

    def test_a_request_cancelled_during_the_sending_stays_cancelled(self):
        self.meanwhile = lambda: cancel_request(RequestMain.objects.get(pk=self.main.pk), None, "x")
        self._post("send_to_client", LETTER)
        self.main.refresh_from_db()
        self.doc.refresh_from_db()
        self.assertEqual((self.main.status, self.doc.status), (RequestStatus.cancelled, Status.new))
        # the letter is gone: its copy and the entry in the work log stay
        self.assertEqual(RequestAttachment.objects.filter(wniosek=self.doc).count(), 1)
        self.assertEqual(StepNote.objects.count(), 1)

    def test_a_document_deleted_during_the_sending(self):
        self.meanwhile = lambda: Wniosek.objects.get(pk=self.doc.pk).delete()
        self.assertEqual(self._post("send_to_client", LETTER).status_code, 302)
        self.assertEqual(EmailNotification.objects.get().status, EmailStatus.SENT)

    def test_a_refused_letter_changes_nothing_and_can_be_repeated(self):
        def refuse():
            raise OSError("no")

        self.meanwhile = refuse
        self._post("send_to_client", LETTER)
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, Status.new)
        self.assertEqual(EmailNotification.objects.get().status, EmailStatus.FAILED)
        self.meanwhile = lambda: None
        self._post("send_to_client", LETTER)
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.status, Status.waiting)

    def test_a_document_sent_unsaved_makes_the_in_progress_letter_needless(self):
        self._post("send_to_client", LETTER)
        self._save(Wniosek.objects.create(from_main=self.main, **DATA))
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(EmailNotification.objects.filter(template_name=CLIENT_IN_PROGRESS_TEMPLATE).exists())
