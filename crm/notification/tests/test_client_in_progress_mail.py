# claude
"""The automatic letter "we are working on your request": one per request, sent
by the first save of its first document, in CLIENT_EMAIL_LANGUAGE."""

from datetime import timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone, translation

from crm.clients.models import Client
from crm.notification.models import EmailNotification, EmailStatus
from crm.notification.services.request_mail import DOCUMENT_TO_CLIENT_TEMPLATE
from crm.status_manager.services.status_service import handle_child_change
from crm.status_manager.services.statuses import Status
from crm.zetom.models import (
    Oferta,
    RequestClientLink,
    RequestMain,
    Wniosek,
    Zlecenie,
)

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
        self._to_work(document)
        return document

    def _to_work(self, document):
        with self.captureOnCommitCallbacks(execute=True):  # the letter leaves after the commit
            handle_child_change(document, Status.in_progress, reason=None, user=None)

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
            with self.captureOnCommitCallbacks(execute=True):
                handle_child_change(first, status, reason=None, user=None)
        self.assertEqual(len(mail.outbox), 1)
        self._start(Oferta, RequestMain.objects.create(**BASE))
        self.assertEqual(len(mail.outbox), 2)

    def test_a_letter_that_did_not_go_out_is_tried_with_the_next_document(self):
        self._start(Oferta)
        EmailNotification.objects.update(status=EmailStatus.FAILED)
        self._start(Zlecenie)
        self.assertEqual(len(mail.outbox), 2)

    def test_a_letter_cut_off_half_way_does_not_block_for_ever(self):
        self._start(Oferta)
        EmailNotification.objects.update(status=EmailStatus.PENDING)
        self._start(Zlecenie)
        self.assertEqual(len(mail.outbox), 1)
        EmailNotification.objects.update(created_at=timezone.now() - timedelta(minutes=11))
        self._start(Wniosek)
        self.assertEqual(len(mail.outbox), 2)

    def test_a_document_mailed_before_letters_named_their_request(self):
        first = Oferta.objects.create(**BASE, from_main=self.main)
        EmailNotification.objects.create(
            recipient_email=BASE["email"], status=EmailStatus.SENT, template_name=DOCUMENT_TO_CLIENT_TEMPLATE,
            payload={"document_id": first.pk, "document_kind": "Oferta"},
        )
        self._start(Zlecenie)
        self.assertEqual(mail.outbox, [])

    # claude — an address typed by hand (an accountant, a colleague) is not the client
    def test_only_a_document_mailed_to_the_client_counts(self):
        person = Client.objects.create(first_name="Ewa", last_name="Bąk", email="ewa@client.pl")
        for address, letters in (
            ("biuro@example.org", 1),
            ("JAN@client.pl", 0),  # the request
            ("nowy@client.pl", 0),  # corrected on the document that was mailed
            ("ewa@client.pl", 0),  # a linked client
        ):
            with self.subTest(address=address):
                mail.outbox.clear()
                main = RequestMain.objects.create(**BASE)
                RequestClientLink.objects.create(request=main, client=person)
                first = Oferta.objects.create(**{**BASE, "email": "nowy@client.pl"}, from_main=main)
                EmailNotification.objects.create(
                    recipient_email=address,
                    status=EmailStatus.SENT,
                    template_name=DOCUMENT_TO_CLIENT_TEMPLATE,
                    payload={"document_id": first.pk, "document_kind": "Oferta", "request_id": main.pk},
                )
                self._start(Zlecenie, main)
                self.assertEqual(len(mail.outbox), letters)

    def test_the_letter_itself_counts_at_any_address(self):
        self._start(Oferta)
        EmailNotification.objects.update(recipient_email="old@client.pl")
        self._start(Zlecenie)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_blocked_address_closes_the_reservation(self):
        with override_settings(EMAIL_ALLOWED_RECIPIENTS=""):
            self._start(Oferta)
        self.assertEqual(EmailNotification.objects.get().status, EmailStatus.FAILED)

    def test_a_document_without_a_request(self):
        document = Oferta.objects.create(**BASE)
        self._to_work(document)
        self.assertIn("pracujemy nad Twoim zgłoszeniem", mail.outbox[0].body)
