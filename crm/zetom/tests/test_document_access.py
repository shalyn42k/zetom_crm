# claude
"""An offer, order or application (docs/architecture.md, section 7):
whoever can see the request can read it; only the people on the request, the
head of its department and the roles that see everything can change it. The
list of people copied when the document was created decides nothing."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from crm.clients.models import Client
from crm.notification.models import EmailNotification, Notification, NotificationKind
from crm.notification.services.followup_reminders import process_due_followups
from crm.status_manager.models import ChildDocumentDeletion
from crm.status_manager.services.statuses import Status
from crm.users.models import Permission, Role
from crm.zetom.admin.document_window import document_context
from crm.zetom.models import (
    Oferta, RequestAttachment, RequestMain, StepNote, Wniosek, Zlecenie,
)
from crm.zetom.services.request_service import approve_zlecenie_action
from crm.zetom.services.visibility import visible_requests_for

User = get_user_model()

DATA = {
    "first_name": "Jan", "last_name": "Kowalski", "phone": "+48501600300",
    "email": "jan@client.pl", "company_name": "Acme",
}
OWN, FOREIGN = "DEPARTMENT_1", "DEPARTMENT_2"


def make_user(username, role="specialist", departments=(), head_of=()):
    user = User.objects.create_user(username=username, password="x", is_staff=True, email=f"{username}@zetom.pl")
    user.profile.role = Role.objects.get(code=role)
    user.profile.departments = list(departments)
    user.profile.head_of_departments = list(head_of)
    user.profile.save()
    return user


class DocumentAccessBase(TestCase):
    def setUp(self):
        self.anna = make_user("anna")  # no department: sees only what is assigned
        self.main = RequestMain.objects.create(departments=[OWN], **DATA)
        self.main.assigned_to.add(self.anna)
        # created the usual way: the people are copied from the request
        self.order = approve_zlecenie_action(self.main.pk)

    def _url(self, name, *args, doc=None):
        doc = doc or self.order
        return reverse(f"admin:zetom_{type(doc).__name__.lower()}_{name}", args=[doc.pk, *args])

    def _opens(self, user, doc=None):
        self.client.force_login(user)
        doc = doc or self.order
        opened = self.client.get(self._url("change", doc=doc)).status_code == 200
        printed = self.client.get(self._url("print", doc=doc)).status_code == 200
        listed = visible_requests_for(user, type(doc).objects.all()).filter(pk=doc.pk).exists()
        self.assertEqual({opened, printed, listed}, {opened})
        return opened


class WhoSeesTheDocumentTests(DocumentAccessBase):
    def test_removed_from_the_request_loses_its_documents(self):
        self.assertTrue(self._opens(self.anna))
        self.main.assigned_to.remove(self.anna)
        self.assertFalse(self._opens(self.anna))

    def test_removed_person_cannot_act_on_the_document(self):
        attachment = RequestAttachment.objects.create(
            zlecenie=self.order, file=SimpleUploadedFile("umowa.pdf", b"%PDF-1.4", "application/pdf"),
        )
        self.addCleanup(attachment.file.delete, save=False)
        self.anna.profile.extra_permissions.add(Permission.objects.get(code="delete_requests"))
        file_url = reverse("zetom:attachment", args=[attachment.pk])
        self.client.force_login(self.anna)
        self.assertEqual(self.client.get(file_url).status_code, 200)

        self.main.assigned_to.remove(self.anna)
        self.assertEqual(self.client.get(file_url).status_code, 404)
        self.assertEqual(self.client.get(self._url("download_pdf")).status_code, 404)
        for name, data in (
            ("change", {**DATA, "notes": "hacked", "_continue": "1"}),
            ("upload_files", {"files": SimpleUploadedFile("a.pdf", b"%PDF-1.4", "application/pdf")}),
            ("create_document", {}),
            ("send_to_client", {"to": "x@client.pl", "subject": "s", "message": "m"}),
            ("step_note_create", {"kind": "note", "action": "a", "text": "t"}),
            ("delete", {"reason": "r"}),
        ):
            with self.subTest(name=name):
                self.client.post(self._url(name), data)
                self.order.refresh_from_db()
                self.assertIsNone(self.order.deleted)
                self.assertNotEqual(self.order.notes, "hacked")
        self.assertEqual(self.order.status, Status.new)
        self.assertEqual(RequestAttachment.objects.filter(zlecenie=self.order).count(), 1)
        self.assertFalse(StepNote.objects.exists())
        self.assertFalse(ChildDocumentDeletion.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_removed_person_cannot_mark_done(self):
        application = Wniosek.objects.create(from_main=self.main, **DATA)
        application.assigned_to.add(self.anna)
        self.main.assigned_to.remove(self.anna)
        self.client.force_login(self.anna)
        self.assertEqual(self.client.post(self._url("mark_done", doc=application)).status_code, 403)
        application.refresh_from_db()
        self.assertEqual(application.status, Status.new)

    def test_assigned_later_sees_documents_made_before(self):
        piotr = make_user("piotr")
        self.assertFalse(self._opens(piotr))
        self.main.assigned_to.add(piotr)
        self.assertTrue(self._opens(piotr))

    def test_assigned_again_gets_the_documents_back(self):
        self.main.assigned_to.remove(self.anna)
        self.main.assigned_to.add(self.anna)
        self.assertTrue(self._opens(self.anna))

    def test_department_colleague_sees_the_document(self):
        self.assertTrue(self._opens(make_user("colleague", departments=[OWN])))

    def test_removed_but_still_in_the_department_keeps_the_view(self):
        self.anna.profile.departments = [OWN]
        self.anna.profile.save()
        self.main.assigned_to.remove(self.anna)
        self.assertTrue(self._opens(self.anna))
        self.assertEqual(self.client.post(self._url("create_document")).status_code, 403)

    def test_other_department_sees_nothing(self):
        self.assertFalse(self._opens(make_user("stranger", departments=[FOREIGN])))
        self.assertFalse(self._opens(make_user("other_head", role="department_head", head_of=[FOREIGN])))

    def test_person_written_only_on_the_document_sees_nothing(self):
        old = make_user("old", departments=[FOREIGN])
        self.order.assigned_to.add(old)
        self.order.departments = [FOREIGN]
        self.order.save()
        self.assertFalse(self._opens(old))

    def test_role_limited_to_assigned_requests(self):
        role = Role.objects.create(code="own_only", name="Own only", level=10, request_scope=Role.RequestScope.ASSIGNED)
        role.permissions.set(Permission.objects.filter(code__in=["view_requests", "edit_requests"]))
        colleague = make_user("colleague", role="own_only", departments=[OWN])
        self.assertFalse(self._opens(colleague))
        self.main.assigned_to.add(colleague)
        self.assertTrue(self._opens(colleague))

    def test_roles_that_see_everything(self):
        self.assertTrue(self._opens(make_user("boss", role="admin")))
        self.assertTrue(self._opens(make_user("audit", role="auditor")))
        nobody = make_user("nobody")
        nobody.profile.role = None
        nobody.profile.save()
        self.assertFalse(visible_requests_for(nobody, Zlecenie.objects.all()).exists())

    def test_document_without_a_request_keeps_its_own_people(self):
        loose = Oferta.objects.create(departments=[OWN], **DATA)
        self.assertFalse(self._opens(self.anna, loose))
        loose.assigned_to.add(self.anna)
        self.assertTrue(self._opens(self.anna, loose))
        self.assertTrue(self._opens(make_user("colleague", departments=[OWN]), loose))

    def test_each_document_is_listed_once(self):
        anna = self.anna
        anna.profile.departments = [OWN]
        anna.profile.save()
        self.main.assigned_to.add(make_user("b"), make_user("c"))
        self.assertEqual(visible_requests_for(anna, Zlecenie.objects.all()).count(), 1)


class WhoChangesTheDocumentTests(DocumentAccessBase):
    """Each action twice: refused to a department colleague with every right
    of the role, done for a person on the request with the same role."""

    def setUp(self):
        super().setUp()
        role = Role.objects.create(code="office", name="Office", level=10, request_scope=Role.RequestScope.DEPARTMENTS)
        role.permissions.set(Permission.objects.filter(
            code__in=["view_requests", "edit_requests", "delete_requests", "send_documents"],
        ))
        self.colleague = make_user("colleague", role="office", departments=[OWN])
        self.worker = make_user("worker", role="office", departments=[OWN])
        self.main.assigned_to.add(self.worker)
        self.checker = make_user("checker", role="admin")
        self.application = Wniosek.objects.create(from_main=self.main, **DATA)
        self.offer = Oferta.objects.create(from_main=self.main, **DATA)
        patcher = patch("crm.zetom.admin.document_window.document_pdf", return_value=b"%PDF-1.4")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: [a.file.delete(save=False) for a in RequestAttachment.objects.all()])

    def _post_as(self, user, url, data=None):
        self.client.force_login(user)
        return self.client.post(url, data or {})

    def _check(self, url, data, changed):
        """`changed()` tells whether the action took place."""
        make = data if callable(data) else (lambda: data)
        self.assertEqual(self._post_as(self.colleague, url, make()).status_code, 403)
        self.assertFalse(changed())
        self._post_as(self.worker, url, make())
        self.assertTrue(changed())

    def test_save(self):
        data = {**DATA, "company_nip": "", "deadline": "", "price": "10", "notes": "changed", "_continue": "1"}
        self._check(self._url("change"), data, lambda: Zlecenie.objects.filter(notes="changed").exists())

    def test_files(self):
        self._check(
            self._url("upload_files"),
            lambda: {"files": SimpleUploadedFile("a.pdf", b"%PDF-1.4", "application/pdf")},
            RequestAttachment.objects.exists,
        )
        attachment = RequestAttachment.objects.get()
        self._check(
            self._url("delete_file", attachment.pk), {}, lambda: not RequestAttachment.objects.exists(),
        )

    def test_create_document(self):
        self._check(self._url("create_document"), {}, RequestAttachment.objects.exists)

    def test_send_to_client(self):
        data = {"to": "jan@client.pl", "subject": "Order", "message": "Hello"}
        self._check(self._url("send_to_client"), data, lambda: bool(mail.outbox))

    def test_send_to_staff_from_the_request_card(self):
        Zlecenie.objects.filter(pk=self.order.pk).update(status=Status.in_progress)
        self._check(
            reverse("admin:zetom_requestmain_mail_document", args=[self.main.pk]),
            {"kind": "zlecenie", "document_id": self.order.pk},
            lambda: EmailNotification.objects.exists(),
        )

    def test_mark_done(self):
        self._check(
            self._url("mark_done", doc=self.application), {},
            lambda: Wniosek.objects.filter(status=Status.done).exists(),
        )

    def test_request_verification(self):
        self._check(
            self._url("request_verification", doc=self.offer), {"reviewer_ids": [self.checker.pk]},
            lambda: Oferta.objects.filter(verification_status=Oferta.Verification.PENDING).exists(),
        )

    def test_note(self):
        data = {"kind": "contact", "channel": "call", "action": "Called", "text": "t",
                "contacted_at": "2026-12-01T10:00", "contact_person": "Jan"}
        self._check(self._url("step_note_create"), data, StepNote.objects.exists)

    def test_delete(self):
        self._check(self._url("delete"), {"reason": "Duplicate"}, lambda: not Zlecenie.objects.exists())

    def test_bulk_delete(self):
        data = {"action": "delete_selected", "_selected_action": [self.order.pk], "post": "yes"}
        self._check(reverse("admin:zetom_zlecenie_changelist"), data, lambda: not Zlecenie.objects.exists())

    def test_deleting_the_request_takes_its_documents_both_ways(self):
        # the request follows its own rights; its documents go to the trash with it
        single = reverse("admin:zetom_requestmain_delete", args=[self.main.pk])
        self._post_as(self.colleague, single, {"reason": "Duplicate"})
        self.assertFalse(RequestMain.objects.exists())
        self.assertFalse(Zlecenie.objects.exists())

        main = RequestMain.objects.create(departments=[OWN], **DATA)
        approve_zlecenie_action(main.pk)
        self._post_as(self.colleague, reverse("admin:zetom_requestmain_changelist"), {
            "action": "delete_selected", "_selected_action": [main.pk], "post": "yes", "reason": "Duplicate",
        })
        self.assertFalse(RequestMain.objects.exists())
        self.assertFalse(Zlecenie.objects.exists())

    def test_reminder_of_a_document_can_be_closed_from_the_request(self):
        note = StepNote.objects.create(
            author=self.worker, target=self.order, kind=StepNote.Kind.REMINDER, text="call",
            next_contact_at=timezone.now(),
        )
        self._post_as(self.colleague, reverse("admin:zetom_requestmain_step_note_done", args=[self.main.pk, note.pk]))
        note.refresh_from_db()
        self.assertIsNotNone(note.done_at)

    def test_head_of_the_department_changes_and_deletes(self):
        self._post_as(make_user("other_head", role="department_head", head_of=[FOREIGN]), self._url("delete"), {"reason": "r"})
        self.assertTrue(Zlecenie.objects.exists())
        head = make_user("head", role="department_head", head_of=[OWN])
        self._post_as(head, self._url("create_document"))
        self.assertTrue(RequestAttachment.objects.exists())
        self._post_as(head, self._url("delete"), {"reason": "Duplicate"})
        self.assertFalse(Zlecenie.objects.exists())

    def test_person_on_the_request_still_needs_the_right_of_the_role(self):
        # a specialist has no `delete_requests`
        self.assertEqual(self._post_as(self.anna, self._url("delete"), {"reason": "r"}).status_code, 403)
        self.assertTrue(Zlecenie.objects.exists())

    def test_role_for_all_requests_changes_without_being_assigned(self):
        role = Role.objects.create(code="desk", name="Desk", level=10, request_scope=Role.RequestScope.ALL)
        role.permissions.set(Permission.objects.filter(code__in=["view_requests", "edit_requests"]))
        self._post_as(make_user("desk", role="desk"), self._url("create_document"))
        self.assertTrue(RequestAttachment.objects.exists())

    def test_document_without_a_request_follows_its_own_people(self):
        loose = Zlecenie.objects.create(departments=[OWN], **DATA)
        url = self._url("create_document", doc=loose)
        self.assertEqual(self._post_as(self.colleague, url).status_code, 403)
        loose.assigned_to.add(self.colleague)
        self._post_as(self.colleague, url)
        self.assertTrue(RequestAttachment.objects.exists())

    def test_pages_offer_only_what_the_person_can_do(self):
        StepNote.objects.create(
            author=self.worker, target=self.order, kind=StepNote.Kind.REMINDER, text="call", next_contact_at=timezone.now(),
        )
        urls = [self._url(n) for n in ("send_to_client", "upload_files", "create_document", "delete", "step_note_create")]
        Zlecenie.objects.filter(pk=self.order.pk).update(status=Status.in_progress)  # only such a one goes to staff
        staff_option = f'value="{self.order.pk}" data-kind="zlecenie"'
        card = reverse("admin:zetom_requestmain_change", args=[self.main.pk])
        for user, shown in ((self.colleague, False), (self.worker, True)):
            self.client.force_login(user)
            html = self.client.get(self._url("change")).content.decode()
            for url in urls:
                self.assertEqual(url in html, shown, (user.username, url))
            self.assertEqual('id="sn-new"' in html, shown)
            self.assertIn("call", html)
            self.assertIn(self._url("download_pdf"), html)
            self.assertEqual(staff_option in self.client.get(card).content.decode(), shown)


# claude
class WhoAddsTheDocumentTests(DocumentAccessBase):
    """A new order closes an offer and a new application closes the orders, so
    adding them takes the same people as changing the documents."""

    def _add(self, user, action):
        self.client.force_login(user)
        response = self.client.post(reverse(f"admin:zetom_requestmain_{action}", args=[self.main.pk]), follow=True)
        return " ".join(str(m) for m in response.context["messages"]) if response.context else ""

    def _count(self):
        return Zlecenie.objects.count(), Wniosek.objects.count()

    def _role(self, code, scope):
        role = Role.objects.create(code=code, name=code, level=10, request_scope=scope)
        role.permissions.set(Permission.objects.filter(code__in=["view_requests", "edit_requests"]))
        return code

    def test_each_role(self):
        self.main.owners.add(make_user("owner", departments=[OWN]))
        everything = self._role("everything", Role.RequestScope.ALL)
        own_department = self._role("own_department", Role.RequestScope.DEPARTMENTS)
        for user, allowed in (
            (User.objects.create_superuser("root", "root@zetom.pl", "x"), True),
            (make_user("boss", role="admin"), True),
            (make_user("head", role="department_head", head_of=[OWN]), True),
            (make_user("wide", role=everything), True),
            (self.anna, True),  # works on the request
            (make_user("colleague", departments=[OWN]), False),
            (make_user("narrow", role=own_department, departments=[OWN]), False),
            (User.objects.get(username="owner"), False),  # a mark on the request, not a place in the team
            (make_user("audit", role="auditor"), False),
            (make_user("other_head", role="department_head", head_of=[FOREIGN]), False),
        ):
            for action, step in (("zlecenie_action", (1, 0)), ("wniosek_action", (0, 1))):
                with self.subTest(user=user.username, action=action):
                    orders, applications = self._count()
                    self._add(user, action)
                    self.assertEqual(
                        self._count(), (orders + step[0], applications + step[1]) if allowed else (orders, applications),
                    )

    def test_an_outsider_closes_nothing_and_reads_who_can_help(self):
        offer = Oferta.objects.create(from_main=self.main, status=Status.waiting, **DATA)
        colleague = make_user("colleague", departments=[OWN])
        for action in ("zlecenie_action", "wniosek_action"):
            self.assertIn("head of its department", self._add(colleague, action))
        offer.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual((offer.status, self.order.status), (Status.waiting, Status.new))

    def test_the_card_offers_only_what_the_server_lets_through(self):
        card = reverse("admin:zetom_requestmain_change", args=[self.main.pk])
        urls = [reverse(f"admin:zetom_requestmain_{a}", args=[self.main.pk]) for a in ("zlecenie_action", "wniosek_action")]
        for user, shown in ((make_user("colleague", departments=[OWN]), False), (self.anna, True)):
            self.client.force_login(user)
            html = self.client.get(card).content.decode()
            for url in urls:
                self.assertEqual(f'data-action="{url}"' in html, shown, (user.username, url))
            self.assertEqual("head of its department" in html, not shown)


class HeadReviewsTheOfferTests(DocumentAccessBase):
    def test_head_of_the_department_opens_and_approves_the_offer(self):
        offer = Oferta.objects.create(
            from_main=self.main, verification_status=Oferta.Verification.PENDING,
            verification_requested_by=self.anna, verification_requested_at=timezone.now(), **DATA,
        )
        head = make_user("head", role="department_head", head_of=[OWN])
        self.assertTrue(self._opens(head, offer))
        self.client.post(self._url("resolve_verification", doc=offer), {
            "decision": "approved", "seen": offer.verification_requested_at.isoformat(),
        })
        offer.refresh_from_db()
        self.assertEqual(offer.verification_status, Oferta.Verification.APPROVED)


class PdfNeedsOnlyTheViewTests(DocumentAccessBase):
    def test_auditor_downloads_but_cannot_change(self):
        self.client.force_login(make_user("audit", role="auditor"))
        self.assertContains(self.client.get(self._url("change")), self._url("download_pdf"))
        with patch("crm.zetom.admin.document_window.document_pdf", return_value=b"%PDF-1.4"):
            response = self.client.get(self._url("download_pdf"))
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertFalse(RequestAttachment.objects.exists())
        self.assertEqual(self.client.post(self._url("create_document")).status_code, 403)


class PeopleShownAndRemindedTests(DocumentAccessBase):
    def setUp(self):
        super().setUp()
        self.piotr = make_user("piotr")
        self.main.assigned_to.set([self.piotr])
        self.boss = make_user("boss", role="admin")

    def test_reminder_goes_to_the_people_on_the_request_now(self):
        StepNote.objects.create(
            author=self.boss, target=self.order, kind=StepNote.Kind.REMINDER, text="call",
            next_contact_at=timezone.now() - timezone.timedelta(minutes=1),
        )
        process_due_followups()
        reminded = Notification.objects.filter(kind=NotificationKind.REMINDER).values_list("recipient__username", flat=True)
        self.assertEqual(list(reminded), ["piotr"])

    def test_calendar_agrees_with_the_reminder(self):
        when = timezone.localtime() + timezone.timedelta(minutes=1)
        StepNote.objects.create(
            author=self.boss, target=self.order, kind=StepNote.Kind.REMINDER, text="call", next_contact_at=when,
        )
        url = reverse("admin:zetom_requestmain_activity_calendar")
        self.client.force_login(self.piotr)
        response = self.client.get(url, {"date": when.date().isoformat()})
        self.assertEqual([item["note"].text for item in response.context["reminders"]], ["call"])

    def test_lists_name_the_people_on_the_request(self):
        client = Client.objects.create(first_name="Jan", last_name="Kowalski", phone="+48501600300", email="jan@client.pl")
        self.order.clients.through.objects.create(request=self.order, client=client)
        self.client.force_login(self.boss)
        html = self.client.get(reverse("admin:zetom_zlecenie_changelist")).content.decode()
        self.assertIn(">piotr<", html.replace("\n", "").replace(" ", ""))
        self.assertNotIn(">anna<", html.replace("\n", "").replace(" ", ""))
        for model in ("requestnull", "requestmain"):
            self.assertEqual(self.client.get(reverse(f"admin:zetom_{model}_changelist")).status_code, 200)

    def test_list_does_not_query_per_row(self):
        self.client.force_login(self.boss)
        url = reverse("admin:zetom_zlecenie_changelist")
        self.client.get(url)

        def queries():
            from django.db import connection
            from django.test.utils import CaptureQueriesContext
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(url)
            return len(ctx)

        few = queries()
        for _ in range(4):
            main = RequestMain.objects.create(departments=[OWN], **DATA)
            main.assigned_to.add(self.piotr)
            approve_zlecenie_action(main.pk)
        self.assertLessEqual(queries(), few)


# claude
class SignerOnTheSheetTests(DocumentAccessBase):
    def test_sheet_is_signed_by_the_person_on_the_request_now(self):
        piotr, viewer = make_user("piotr"), make_user("viewer", role="admin")
        self.assertEqual(document_context(self.order, viewer)["signer_name"], "anna")
        self.main.assigned_to.set([piotr])
        self.assertEqual(document_context(self.order, viewer)["signer_name"], "piotr")


# claude
class SendRightAfterSavingTests(DocumentAccessBase):
    def test_automatic_status_mail_does_not_block_sending_the_document(self):
        self.client.force_login(self.anna)
        response = self.client.post(self._url("change"), {
            "source": "main", "email": "jan@client.pl", "phone": "+48501600300", "company_name": "Acme",
            "first_name": "Jan", "last_name": "Kowalski", "notes": "x", "price": "1", "_continue": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "in_progress")  # the automatic mail went out
        mail.outbox.clear()
        for _attempt in range(2):  # the second click must not mail the client again
            self.client.post(self._url("send_to_client"), {"to": "x@client.pl", "subject": "s", "message": "m"})
        self.assertEqual([m.to for m in mail.outbox], [["x@client.pl"]])
