# claude
"""Documents of a cancelled request are read-only for everybody; a restored
request gets them back (docs/architecture.md, section 7)."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from crm.notification.models import EmailNotification
from crm.status_manager.services.status_service import cancel_request
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import (Oferta, RequestAttachment, RequestMain, StepNote,
                              Zlecenie)
from crm.zetom.services import oferta_verification as verification
from crm.zetom.services.request_service import (approve_oferta_action,
                                                approve_wniosek_action,
                                                approve_zlecenie_action)

from .test_document_access import DATA, OWN, make_user

User = get_user_model()
V = Oferta.Verification


class CancelledRequestBase(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "boss@zetom.pl", "x")
        self.admin = make_user("admin1", role="admin")
        self.anna = make_user("anna")
        self.main = RequestMain.objects.create(departments=[OWN], **DATA)
        self.main.assigned_to.add(self.anna)
        self.oferta = approve_oferta_action(self.main.pk)
        self.order = approve_zlecenie_action(self.main.pk)
        self.wniosek = approve_wniosek_action(self.main.pk)
        self.documents = (self.oferta, self.order, self.wniosek)

    def _url(self, name, doc, *args):
        return reverse(
            f"admin:zetom_{type(doc).__name__.lower()}_{name}", args=[doc.pk, *args]
        )

    def _cancel(self):
        cancel_request(self.main, self.boss, "client resigned")

    def _restore(self):
        self.client.force_login(self.boss)
        self.client.post(
            reverse("admin:zetom_cancelledrequest_restore", args=[self.main.pk])
        )
        self.main.refresh_from_db()
        self.assertEqual(self.main.status, RequestStatus.active)


class DocumentsAreReadOnlyTests(CancelledRequestBase):
    def _attach(self, doc):
        attachment = RequestAttachment.objects.create(
            **{type(doc).__name__.lower(): doc},
            file=SimpleUploadedFile("umowa.pdf", b"%PDF-1.4", "application/pdf"),
        )
        self.addCleanup(attachment.file.delete, save=False)
        return attachment

    def test_nobody_changes_them(self):
        files = {doc: self._attach(doc) for doc in self.documents}
        self._cancel()
        for user in (self.boss, self.admin, self.anna):
            self.client.force_login(user)
            for doc in self.documents:
                posts = [
                    ("change", (), {**DATA, "notes": "changed", "_continue": "1"}),
                    (
                        "upload_files",
                        (),
                        {
                            "files": SimpleUploadedFile(
                                "a.pdf", b"%PDF-1.4", "application/pdf"
                            )
                        },
                    ),
                    ("create_document", (), {}),
                    ("delete_file", (files[doc].pk,), {}),
                    (
                        "send_to_client",
                        (),
                        {"to": "jan@client.pl", "subject": "s", "message": "m"},
                    ),
                    (
                        "step_note_create",
                        (),
                        {
                            "kind": "contact",
                            "action": "x",
                            "contacted_at": "2026-12-01T10:00",
                        },
                    ),
                    ("delete", (), {"reason": "x"}),
                ]
                if not isinstance(doc, Zlecenie):
                    posts.append(("mark_done", (), {}))
                if isinstance(doc, Oferta):
                    posts.append(
                        ("request_verification", (), {"reviewer_ids": [self.admin.pk]})
                    )
                before = type(doc).objects.filter(pk=doc.pk).values().get()
                for name, args, data in posts:
                    with self.subTest(
                        user=user.username, doc=type(doc).__name__, name=name
                    ):
                        self.assertEqual(
                            self.client.post(
                                self._url(name, doc, *args), data
                            ).status_code,
                            403,
                        )
                self.assertEqual(
                    type(doc).objects.filter(pk=doc.pk).values().get(), before
                )
        self.assertEqual(RequestAttachment.objects.count(), 3)
        self.assertFalse(StepNote.objects.exists())
        # a letter is written down before it leaves (after the commit)
        self.assertFalse(EmailNotification.objects.exists())

    def test_bulk_delete_from_the_list_removes_nothing(self):
        self._cancel()
        self.client.force_login(self.boss)
        self.client.post(
            reverse("admin:zetom_oferta_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [self.oferta.pk],
                "post": "yes",
            },
        )
        self.assertTrue(Oferta.objects.filter(pk=self.oferta.pk).exists())

    def test_they_open_print_and_download(self):
        attachment = self._attach(self.oferta)
        self._cancel()
        self.client.force_login(self.anna)
        for doc in self.documents:
            page = self.client.get(self._url("change", doc))
            self.assertContains(
                page, "The request is cancelled, so its documents are read-only."
            )
            self.assertNotContains(page, 'name="_continue"')
            self.assertEqual(self.client.get(self._url("print", doc)).status_code, 200)
        with patch(
            "crm.zetom.admin.document_window.document_pdf", return_value=b"%PDF-1.4"
        ):
            self.assertEqual(
                self.client.get(self._url("download_pdf", self.oferta)).status_code, 200
            )
        self.assertEqual(
            self.client.get(
                reverse("zetom:attachment", args=[attachment.pk])
            ).status_code,
            200,
        )

    def test_the_way_back_leads_to_the_archive(self):
        self._cancel()
        self.client.force_login(self.anna)
        page = self.client.get(self._url("change", self.oferta))
        url = reverse("admin:zetom_cancelledrequest_change", args=[self.main.pk])
        self.assertContains(page, f'class="zs-back" href="{url}"')
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_restored_request_gives_the_documents_back(self):
        self._cancel()
        self._restore()
        self.client.force_login(self.anna)
        page = self.client.get(self._url("change", self.oferta))
        self.assertNotContains(page, "read-only")
        self.assertEqual(
            self.client.post(self._url("mark_done", self.wniosek)).status_code, 302
        )
        self.wniosek.refresh_from_db()
        self.assertEqual(self.wniosek.status, Status.done)

    def test_no_new_document_on_a_cancelled_request(self):
        self._cancel()
        for create in (
            approve_oferta_action,
            approve_zlecenie_action,
            approve_wniosek_action,
        ):
            with self.assertRaises(Http404):
                create(self.main.pk)
        self.main.refresh_from_db()
        self.assertEqual(self.main.status, RequestStatus.cancelled)

    def test_a_new_client_is_not_linked_to_them(self):
        from crm.clients.views import _live_qs

        lone = Oferta.objects.create(**DATA)
        self.assertIn(self.oferta, _live_qs(Oferta, self.boss))
        self._cancel()
        found = _live_qs(Oferta, self.boss)
        self.assertNotIn(self.oferta, found)
        self.assertIn(lone, found)

    def test_a_request_cancelled_during_the_send_stays_cancelled(self):
        """The page was opened before the cancelling: the row read again under
        the lock decides."""
        from crm.zetom.admin.children import WniosekAdmin

        self.client.force_login(self.boss)
        real = WniosekAdmin._get_doc

        def cancelled_meanwhile(admin, request, object_id, **kwargs):
            found = real(admin, request, object_id, **kwargs)
            cancel_request(
                RequestMain.objects.get(pk=self.main.pk), self.boss, "meanwhile"
            )
            return found

        with patch.object(WniosekAdmin, "_get_doc", cancelled_meanwhile):
            self.client.post(
                self._url("send_to_client", self.wniosek),
                {
                    "to": "jan@client.pl",
                    "subject": "s",
                    "message": "m",
                },
            )
        # a letter is written down before it leaves (after the commit)
        self.assertFalse(EmailNotification.objects.exists())
        self.main.refresh_from_db()
        self.assertEqual(self.main.status, RequestStatus.cancelled)


class VerificationTests(CancelledRequestBase):
    def setUp(self):
        super().setUp()
        verification.request_verification(self.oferta, self.anna, [self.admin])
        self.seen = verification.seen_version(self.oferta)

    def test_waits_until_the_request_is_back(self):
        self._cancel()
        self.assertEqual(verification.waiting_for(self.admin), [])
        with self.assertRaisesMessage(ValidationError, "The request is cancelled"):
            verification.resolve_verification(
                self.oferta, self.admin, V.APPROVED, seen=self.seen
            )
        self.client.force_login(self.admin)
        self.client.post(
            self._url("resolve_verification", self.oferta),
            {"decision": V.APPROVED, "seen": self.seen},
        )
        self.oferta.refresh_from_db()
        self.assertEqual(self.oferta.verification_status, V.PENDING)

        self._restore()
        self.assertEqual(verification.waiting_for(self.admin), [self.oferta])
        verification.resolve_verification(
            self.oferta, self.admin, V.APPROVED, seen=self.seen
        )
        self.oferta.refresh_from_db()
        self.assertEqual(self.oferta.verification_status, V.APPROVED)

    def test_a_stranger_is_still_refused(self):
        self._cancel()
        with self.assertRaises((PermissionDenied, ValidationError)):
            verification.resolve_verification(
                self.oferta, make_user("obcy"), V.APPROVED, seen=self.seen
            )


class ClosingAReminderTests(CancelledRequestBase):
    def test_a_reminder_can_be_ticked_on_a_read_only_document(self):
        note = StepNote(
            author=self.anna,
            kind=StepNote.Kind.REMINDER,
            action="Call back",
            next_contact_at=timezone.now(),
        )
        note.target = self.oferta
        note.save()
        self._cancel()
        done = self._url("step_note_done", self.oferta, note.pk)
        self.client.force_login(make_user("obcy", departments=[OWN]))
        self.assertEqual(self.client.post(done).status_code, 403)
        self.client.force_login(self.anna)
        self.assertContains(
            self.client.get(self._url("change", self.oferta)), f'action="{done}"'
        )
        self.assertEqual(self.client.post(done).status_code, 302)
        note.refresh_from_db()
        self.assertIsNotNone(note.done_at)
