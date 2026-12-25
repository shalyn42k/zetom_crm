# claude — a free letter to the client: signed, kept in the contact log once,
# and the very same letter does not go twice.
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from crm.notification.models import EmailNotification, EmailStatus
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import Oferta, RequestMain, StepNote
from crm.zetom.services.request_service import approve_zlecenie_action

from .test_document_access import DocumentAccessBase

LETTER = {"subject": "Termin", "body": "Dzień dobry,\n\nczy pasuje wtorek?"}


# claude
@override_settings(EMAIL_ALLOWED_RECIPIENTS="*")
class LetterToClientTests(DocumentAccessBase):
    def setUp(self):
        super().setUp()
        self.ewa = User.objects.create_superuser(
            "ewa", "ewa@zetom.pl", "pass12345", first_name="Ewa", last_name="Lis"
        )
        self.ewa.profile.otp_exempt = True
        self.ewa.profile.job_title = "Metrolog"
        self.ewa.profile.save()
        self.client.force_login(self.ewa)
        self.url = reverse("admin:zetom_requestmain_mail_freeform", args=[self.main.pk])
        self.card = reverse("admin:zetom_requestmain_change", args=[self.main.pk])
        mail.outbox.clear()

    def test_letter_is_signed_and_kept_once(self):
        self.client.post(self.url, LETTER)
        [letter] = mail.outbox
        self.assertEqual((letter.to, letter.subject), ([self.main.email], "Termin"))
        self.assertTrue(
            letter.body.startswith(LETTER["body"] + "\n\n--\nEwa Lis\nMetrolog")
        )
        note = StepNote.objects.get()
        self.assertEqual(
            (note.kind, note.channel, note.target), ("contact", "email", self.main)
        )
        self.assertEqual(
            (note.text, note.contact_person, note.author),
            (LETTER["body"], self.main.email, self.ewa),
        )
        self.assertIn("Termin", note.action)
        record = EmailNotification.objects.get()
        self.assertEqual(record.status, EmailStatus.SENT)
        self.assertNotIn(
            "wtorek", str(record.payload)
        )  # the text lives in the contact log only

    def test_the_window_shows_the_signature(self):
        page = self.client.get(self.card)
        self.assertContains(page, "Ewa Lis<br>Metrolog")

    def test_the_same_letter_goes_once_another_one_goes(self):
        self.client.post(self.url, LETTER)
        answer = self.client.post(
            self.url, LETTER, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        ).json()
        self.assertEqual(
            (answer["ok"], answer["error"]), (False, "This letter was just sent.")
        )
        self.client.post(self.url, {**LETTER, "body": "Inny list"})
        self.assertEqual((len(mail.outbox), StepNote.objects.count()), (2, 2))
        EmailNotification.objects.update(
            created_at=timezone.now() - timedelta(minutes=3)
        )
        self.client.post(self.url, LETTER)
        self.assertEqual(len(mail.outbox), 3)

    # the request is locked by its number: the list of what a specialist may see
    # has DISTINCT, which Postgres does not lock
    def test_a_specialist_of_the_request_can_send_it(self):
        self.client.force_login(self.anna)
        answer = self.client.post(
            self.url, LETTER, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        ).json()
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(
            (len(mail.outbox), StepNote.objects.get().author), (1, self.anna)
        )
        answer = self.client.post(
            self.url, LETTER, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        ).json()
        self.assertEqual((answer["ok"], len(mail.outbox)), (False, 1))

    def test_a_letter_that_went_is_never_reported_as_failed(self):
        with mock.patch(
            "crm.zetom.admin.requestmain_mail.StepNote.objects.create",
            side_effect=OSError("db"),
        ):
            with self.assertLogs("crm.zetom.admin.requestmain_mail", "ERROR"):
                answer = self.client.post(
                    self.url, LETTER, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
                ).json()
        self.assertEqual((answer["ok"], len(mail.outbox)), (True, 1))
        self.assertContains(self.client.get(self.card), "it is not in the contact log")

    def test_a_letter_cut_off_half_way_is_not_called_sent(self):
        self.client.post(self.url, LETTER)
        EmailNotification.objects.update(status=EmailStatus.PENDING)
        answer = self.client.post(
            self.url, LETTER, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        ).json()
        self.assertIn("Check the email log", answer["error"])
        self.assertEqual(len(mail.outbox), 1)

    def test_a_letter_that_failed_leaves_no_entry_and_may_be_sent_again(self):
        with mock.patch(
            "django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("smtp")
        ):
            answer = self.client.post(
                self.url, LETTER, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
            ).json()
        self.assertFalse(answer["ok"])
        self.assertFalse(StepNote.objects.exists())
        self.client.post(self.url, LETTER)
        self.assertEqual((len(mail.outbox), StepNote.objects.count()), (1, 1))

    def test_nothing_goes_without_an_address_or_for_a_cancelled_request(self):
        RequestMain.objects.filter(pk=self.main.pk).update(email="")
        self.client.post(self.url, LETTER)
        RequestMain.objects.filter(pk=self.main.pk).update(
            email="jan@client.pl", status=RequestStatus.cancelled
        )
        self.assertEqual(self.client.post(self.url, LETTER).status_code, 403)
        self.assertEqual(
            (mail.outbox, StepNote.objects.count(), EmailNotification.objects.count()),
            ([], 0, 0),
        )

    # a letter carries no document: it leads to the page of the document
    def test_the_letter_leads_to_documents_that_can_be_sent(self):
        done = approve_zlecenie_action(self.main.pk)
        type(done).objects.filter(pk=done.pk).update(status=Status.done)
        self.client.force_login(self.anna)
        page = self.client.get(self.card)
        self.assertContains(page, self._url("change") + "#send")
        self.assertNotContains(page, self._url("change", doc=done) + "#send")
        offer = Oferta.objects.create(
            from_main=self.main,
            first_name="Jan",
            phone="+48501600300",
            email="jan@client.pl",
        )
        self.assertNotContains(
            self.client.get(self.card), self._url("change", doc=offer) + "#send"
        )  # not verified
        Oferta.objects.filter(pk=offer.pk).update(
            verification_status=Oferta.Verification.APPROVED
        )
        self.assertContains(
            self.client.get(self.card), self._url("change", doc=offer) + "#send"
        )
        page = self.client.get(self._url("change"))
        self.assertContains(page, 'id="doc-send"')
        self.assertContains(page, "data-send-sheet")
        self.assertContains(page, self._url("download_pdf") + "?inline")
        with mock.patch("crm.zetom.admin.document_window.document_pdf", return_value=b"%PDF-1.4"):
            shown = self.client.get(self._url("download_pdf") + "?inline")
            kept = self.client.get(self._url("download_pdf"))
        self.assertTrue(shown["Content-Disposition"].startswith("inline"))
        self.assertTrue(kept["Content-Disposition"].startswith("attachment"))
        self.anna.profile.departments = ["DEPARTMENT_1"]
        self.anna.profile.save()
        self.main.assigned_to.remove(self.anna)
        page = self.client.get(self.card)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "#send")
