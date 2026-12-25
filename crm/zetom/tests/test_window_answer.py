# claude — an action opened from a window answers into it: a refusal comes back
# as {ok, error, url} and is not shown a second time on the next page.
from unittest import mock

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.urls import reverse

from crm.clients.models import Client
from crm.notification.services import mail_service
from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import RequestMain, StepNote, Zlecenie

from .test_document_access import DocumentAccessBase, make_user

WINDOW = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


# claude
class WindowAnswerTests(DocumentAccessBase):
    def setUp(self):
        super().setUp()
        self.root = User.objects.create_superuser(
            "root-odp", "root@odp.pl", "pass12345"
        )
        self.root.profile.otp_exempt = True
        self.root.profile.save()
        self.client.force_login(self.root)

    def _main(self, name):
        return reverse(f"admin:zetom_requestmain_{name}", args=[self.main.pk])

    def _refusals(self):
        """(address, what is sent) of every window; each one must be refused."""
        person = Client.objects.create(first_name="Anna", last_name="Testowa")
        return (
            (self._main("mail_freeform"), {"subject": "", "body": "Długi list"}),
            (self._main("mail_document"), {"kind": "zlecenie", "document_id": "0"}),
            (self._main("resolve_review"), {"decision": "approved", "note": "Uwaga"}),
            (self._main("request_review"), {"note": "Uwaga"}),
            (self._main("cancel"), {"reason": " "}),
            (self._main("delete"), {"reason": " "}),
            (self._main("step_note_create"), {"kind": "reminder", "text": "Oddzwonić"}),
            (self._url("step_note_create"), {"kind": "reminder", "text": "Oddzwonić"}),
            (
                self._url("send_to_client"),
                {"to": "zly", "subject": "Temat", "message": "List"},
            ),
            (self._url("delete"), {"reason": " "}),
            (
                reverse("admin:clients_client_step_note_create", args=[person.pk]),
                {"kind": "reminder", "text": "x"},
            ),
        )

    def test_a_refusal_stays_in_the_window(self):
        for url, data in self._refusals():
            with self.subTest(url):
                response = self.client.post(url, data, **WINDOW)
                answer = response.json()
                self.assertEqual((response.status_code, answer["ok"]), (200, False))
                self.assertTrue(answer["error"].strip())
                page = self.client.get(self._main("change"))
                self.assertEqual([str(m) for m in page.context["messages"]], [])
        self.assertFalse(StepNote.objects.exists())

    def test_without_the_window_everything_is_as_before(self):
        for url, data in self._refusals():
            with self.subTest(url):
                response = self.client.post(url, data)
                self.assertNotEqual(
                    response.headers["Content-Type"], "application/json"
                )
                self.assertIn(response.status_code, (200, 302))
                self.assertTrue(list(get_messages(response.wsgi_request)))

    def test_success_says_where_to_go_and_the_next_page_tells(self):
        when = "2027-01-05T10:00"
        response = self.client.post(
            self._main("step_note_create"),
            {"kind": "reminder", "text": "Oddzwonić", "next_contact_at": when},
            **WINDOW,
        )
        self.assertEqual(response.json(), {"ok": True, "url": self._main("change")})
        self.assertEqual(StepNote.objects.count(), 1)
        self.assertContains(self.client.get(self._main("change")), "Step note added.")

    def test_a_message_of_an_earlier_page_is_neither_lost_nor_blamed(self):
        self.client.post(
            self._main("mail_freeform"), {"subject": "", "body": ""}
        )  # its page was never opened
        answer = self.client.post(
            self._main("step_note_create"),
            {"kind": "reminder", "text": "x", "next_contact_at": "2027-01-05T10:00"},
            **WINDOW,
        ).json()
        self.assertTrue(answer["ok"])
        page = self.client.get(self._main("change"))
        self.assertContains(page, "Subject and body are required.")
        self.assertContains(page, "Step note added.")

    def test_a_letter_the_mail_server_refused(self):
        with mock.patch.object(mail_service, "was_sent", return_value=False):
            answer = self.client.post(
                self._main("mail_freeform"),
                {"subject": "Temat", "body": "List"},
                **WINDOW,
            ).json()
        self.assertFalse(answer["ok"])
        self.assertIn("could not be sent", answer["error"])

    def test_a_second_letter_right_after_the_first_does_not_close_the_window(self):
        with mock.patch(
            "crm.zetom.admin.document_window.DocumentWindowMixin._sent_recently",
            return_value=True,
        ):
            answer = self.client.post(
                self._url("send_to_client"),
                {"to": "a@b.pl", "subject": "T", "message": "L"},
                **WINDOW,
            ).json()
        self.assertFalse(answer["ok"])
        self.assertIn("just sent", answer["error"])

    def test_no_permission_is_still_403_with_the_reason(self):
        self.client.force_login(make_user("obcy"))
        response = self.client.post(
            self._main("mail_freeform"), {"subject": "T", "body": "L"}, **WINDOW
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"], "Request not found.")

    def test_deleting_and_cancelling_still_work(self):
        answer = self.client.post(
            self._url("delete"), {"reason": "pomyłka"}, **WINDOW
        ).json()
        self.assertEqual(
            answer, {"ok": True, "url": reverse("admin:zetom_zlecenie_changelist")}
        )
        self.assertFalse(Zlecenie.objects.filter(pk=self.order.pk).exists())
        answer = self.client.post(
            self._main("cancel"), {"reason": "rezygnacja"}, **WINDOW
        ).json()
        self.assertTrue(answer["ok"])
        self.assertEqual(
            RequestMain.objects.get(pk=self.main.pk).status, RequestStatus.cancelled
        )

    def test_every_window_with_a_server_action_asks_for_the_answer(self):
        html = (
            self.client.get(self._main("change")).content.decode()
            + self.client.get(self._url("change")).content.decode()
        )
        for part in html.split('<dialog class="z-dialog')[1:]:
            form = part.split("</dialog>", 1)[0].split("<form ", 1)
            # "rm-data" is the form of the page: refused, the page opens it again
            if 'id="rm-data"' in part.split(">", 1)[0]:
                continue
            if len(form) == 2 and 'action="#"' not in form[1].split(">", 1)[0]:
                with self.subTest(part[:60]):
                    self.assertIn("data-json", form[1].split(">", 1)[0])
