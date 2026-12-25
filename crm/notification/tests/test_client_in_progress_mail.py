# claude
"""The automatic letter "we are working on your request": one per request, sent
by the first save of its first document, in the client's language."""

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import translation

from crm.notification.models import EmailNotification, EmailStatus
from crm.status_manager.services.status_service import handle_child_change
from crm.status_manager.services.statuses import Status
from crm.zetom.models import Oferta, RequestMain, Wniosek, Zlecenie

BASE = {"phone": "+48501600300", "email": "jan@client.pl", "first_name": "Jan"}


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CLIENT_EMAIL_LANGUAGE="pl",
)
class ClientInProgressMailTests(TestCase):
    def setUp(self):
        self.main = RequestMain.objects.create(**BASE, company_name="Acme")

    def _start(self, model, main=None):
        document = model.objects.create(**BASE, from_main=main or self.main)
        handle_child_change(document, Status.in_progress, reason=None, user=None)
        return document

    def test_every_kind_of_document_says_the_same_in_polish(self):
        for model in (Oferta, Zlecenie, Wniosek):
            with (
                self.subTest(model=model.__name__),
                translation.override("en"),
            ):  # the employee's language
                mail.outbox.clear()
                main = RequestMain.objects.create(**BASE)
                self._start(model, main)
                message = mail.outbox[0]
                self.assertEqual(
                    message.subject,
                    f"REQ-{main.created_at.year}-{main.pk:04d}: zgłoszenie w realizacji",
                )
                self.assertIn("pracujemy nad Twoim zgłoszeniem", message.body)
                self.assertNotIn("zaakceptowan", message.body)
                self.assertNotIn("None", message.body)

    def test_one_letter_for_a_request(self):
        first = self._start(Oferta)
        self._start(Zlecenie)
        for status in (
            Status.waiting,
            Status.done,
            Status.in_progress,
        ):  # taken back to work
            handle_child_change(first, status, reason=None, user=None)
        self.assertEqual(len(mail.outbox), 1)
        self._start(Oferta, RequestMain.objects.create(**BASE))
        self.assertEqual(len(mail.outbox), 2)

    def test_a_letter_that_did_not_go_out_is_tried_with_the_next_document(self):
        self._start(Oferta)
        EmailNotification.objects.update(status=EmailStatus.FAILED)
        self._start(Zlecenie)
        self.assertEqual(len(mail.outbox), 2)

    def test_a_document_without_a_request(self):
        document = Oferta.objects.create(**BASE)
        handle_child_change(document, Status.in_progress, reason=None, user=None)
        self.assertIn("pracujemy nad Twoim zgłoszeniem", mail.outbox[0].body)
