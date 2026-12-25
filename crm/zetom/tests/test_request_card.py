# claude
"""The card of a request: what it shows, to whom, and where its buttons go. The
rule of the next step is in test_request_way.py, the windows in test_windows.py."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.files.base import ContentFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from crm.clients.models import Client
from crm.notification.models import Notification, NotificationKind
from crm.status_manager.services.statuses import Status
from crm.zetom.models import (
    Oferta,
    RequestAttachment,
    RequestClientLink,
    RequestMain,
    StepNote,
    Wniosek,
    Zlecenie,
)

from .test_document_access import OWN, make_user

User = get_user_model()
V = Oferta.Verification
DOC = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@client.pl",
    "company_name": "Acme",
}
JSON = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


class RequestCardTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "b@zetom.pl", "x")
        self.req = RequestMain.objects.create(**DOC, departments=[OWN])
        self.req.owners.add(self.boss)
        self.client.force_login(self.boss)

    def _url(self, name="change", *args):
        return reverse(f"admin:zetom_requestmain_{name}", args=[self.req.pk, *args])

    def _page(self, user=None):
        if user:
            self.client.force_login(user)
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)
        return response

    def _button(self, user=None):
        return self._page(user).context["following"]["button"]

    # ---- the main button -------------------------------------------------------

    def test_the_first_step_is_the_offer(self):
        self.assertEqual(self._button()["post"], self._url("oferta_action"))

    def test_a_ready_offer_opens_with_its_window_of_sending(self):
        offer = Oferta.objects.create(
            from_main=self.req, verification_status=V.APPROVED, **DOC
        )
        url = reverse("admin:zetom_oferta_change", args=[offer.pk])
        self.assertEqual(self._button()["url"], f"{url}#send")

    def test_an_order_says_which_offer_it_closes(self):
        offer = Oferta.objects.create(
            from_main=self.req, status=Status.waiting, offer_number="LTO/1", **DOC
        )
        button = self._button()
        self.assertEqual(button["fields"], {"from_oferta": offer.pk})
        self.assertIn("LTO/1", button["note"])
        self.client.post(button["post"], button["fields"])
        self.assertEqual(Zlecenie.objects.get().from_oferta_id, offer.pk)
        offer.refresh_from_db()
        self.assertEqual(offer.status, Status.done)

    def test_a_new_application_asks_only_when_it_closes_an_order(self):
        order = Zlecenie.objects.create(
            from_main=self.req, status=Status.waiting, **DOC
        )
        self.assertIn("ask", self._button())
        Zlecenie.objects.filter(pk=order.pk).update(status=Status.done)
        self.assertNotIn("ask", self._button())

    def test_a_sent_application_is_marked_as_done_from_the_card(self):
        paper = Wniosek.objects.create(from_main=self.req, status=Status.waiting, **DOC)
        self.client.post(self._button()["post"])
        paper.refresh_from_db()
        self.assertEqual(paper.status, Status.done)

    def test_a_check_is_the_button_of_the_asked_person_only(self):
        worker = make_user("worker", departments=[OWN])
        head = make_user("head", "department_head", head_of=[OWN])
        offer = Oferta.objects.create(
            from_main=self.req,
            verification_status=V.PENDING,
            verification_requested_by=worker,
            verification_requested_at=timezone.now() - timedelta(minutes=1),
            **DOC,
        )
        Notification.objects.create(
            recipient=head,
            actor=worker,
            kind=NotificationKind.REVIEW_REQUEST,
            target=offer,
            payload={"note": "Pilne"},
        )
        page = self._page(self.boss)
        self.assertIsNone(page.context["following"]["button"])
        self.assertContains(page, "Check it yourself")
        self.assertIn(
            reverse("admin:zetom_oferta_change", args=[offer.pk]),
            self._button(head)["url"],
        )
        self.assertNotContains(self._page(worker), "Check it yourself")

    def test_the_other_chains_keep_their_own_buttons(self):
        first = Oferta.objects.create(from_main=self.req, offer_number="A/1", **DOC)
        Oferta.objects.create(
            from_main=self.req,
            offer_number="A/2",
            verification_status=V.APPROVED,
            **DOC,
        )
        page = self._page()
        self.assertIn("A/2", page.context["following"]["button"]["label"])
        rows = [row for row in page.context["chains"] if row.get("button")]
        self.assertEqual(
            [row["button"]["url"] for row in rows],
            [reverse("admin:zetom_oferta_change", args=[first.pk])],
        )

    # ---- people ------------------------------------------------------------------

    def test_nobody_leads_and_the_window_names_the_main_person(self):
        self.req.owners.clear()
        worker = make_user("worker", departments=[OWN])
        self.assertEqual(self._button()["open"], "rm-main")
        self.assertNotEqual((self._button(worker) or {}).get("open"), "rm-main")
        self.client.force_login(self.boss)
        data = {"user_id": worker.pk, "owner": "1"}
        answer = self.client.post(self._url("assign_user"), data, **JSON).json()
        self.assertTrue(answer["ok"], answer)
        self.assertIn(worker, self.req.owners.all())
        self.assertIn(worker, self.req.assigned_to.all())

    def test_a_person_of_the_team_becomes_the_main_one_in_the_same_window(self):
        worker = make_user("worker", departments=[OWN])
        self.req.assigned_to.add(worker)
        self.client.post(self._url("assign_user"), {"user_id": worker.pk, "owner": "1"})
        self.assertIn(worker, self.req.owners.all())

    def test_the_main_person_is_not_chosen_without_the_right(self):
        worker = make_user("worker", departments=[OWN])
        lead = make_user("lead", departments=[OWN])
        self.req.owners.set([lead])
        self.client.force_login(lead)
        self.client.post(self._url("assign_user"), {"user_id": worker.pk, "owner": "1"})
        self.assertNotIn(worker, self.req.owners.all())
        self.assertNotIn(worker, self.req.assigned_to.all())

    def test_a_main_person_outside_the_team_is_on_the_card(self):
        self.assertFalse(self.req.assigned_to.exists())
        team = self._page().context["team"]
        self.assertEqual(
            [(row["user"], row["main"]) for row in team], [(self.boss, True)]
        )

    # ---- the common history --------------------------------------------------------

    def test_history_joins_contacts_statuses_and_questions(self):
        worker = make_user("worker", departments=[OWN])
        offer = Oferta.objects.create(from_main=self.req, offer_number="A/1", **DOC)
        StepNote.objects.create(
            author=worker,
            target=offer,
            text="Rozmowa",
            contacted_at=timezone.now() - timedelta(days=1),
        )
        for person in (worker, self.boss):
            Notification.objects.create(
                recipient=person,
                actor=self.boss,
                kind=NotificationKind.REVIEW_REQUEST,
                target=self.req,
                payload={"note": "Czy robimy?"},
            )
        page = self._page()
        feed = page.context["feed"] + page.context["feed_rest"]
        self.assertEqual(
            [row["when"] for row in feed],
            sorted((row["when"] for row in feed), reverse=True),
        )
        asked = [row for row in feed if row.get("text") == "Czy robimy?"]
        self.assertEqual(len(asked), 1, "one question to two people is one row")
        self.assertIn("worker", asked[0]["about"])
        call = next(row for row in feed if row["title"] == "Rozmowa")
        self.assertEqual(call["place"], "Offer A/1")

    def test_history_ends_with_the_changes_of_the_data(self):
        self.req.last_name = "Nowak"
        self.req.save()
        changes = self._page().context["changes"]
        self.assertIn(("Kowalski", "Nowak"), [(c["old"], c["new"]) for c in changes])

    def test_a_letter_that_goes_by_itself_is_not_closed_by_accident(self):
        StepNote.objects.create(
            author=self.boss,
            target=self.req,
            kind=StepNote.Kind.REMINDER,
            text="List",
            notify="client",
            client_email="jan@client.pl",
            next_contact_at=timezone.now() + timedelta(days=1),
        )
        self.assertContains(self._page(), "sends an e-mail to the client by itself")

    # ---- files -----------------------------------------------------------------------

    def test_files_of_the_documents_are_on_the_card_and_deleted_from_it(self):
        offer = Oferta.objects.create(from_main=self.req, offer_number="A/1", **DOC)
        file = RequestAttachment.objects.create(
            oferta=offer,
            file=ContentFile(b"x", name="plan.txt"),
            uploaded_by=self.boss,
        )
        row = self._page().context["files"][0]
        self.assertEqual((row["file"], row["place"]), (file, "Offer A/1"))
        response = self.client.post(row["delete"], {"back": "request"})
        self.assertRedirects(
            response, self._url() + "#files", fetch_redirect_response=False
        )
        self.assertFalse(RequestAttachment.objects.exists())

    def test_files_are_not_deleted_from_the_card_without_the_right(self):
        file = RequestAttachment.objects.create(
            request_main=self.req,
            file=ContentFile(b"x", name="plan.txt"),
        )
        self.addCleanup(file.file.delete, save=False)
        row = self._page(make_user("aud", "auditor")).context["files"][0]
        self.assertEqual(row["delete"], "")

    # ---- the client --------------------------------------------------------------------

    def _data(self, **changed):
        fields = {
            **DOC,
            "company_nip": "",
            "address": "",
            "message": "",
            "_continue": "1",
        }
        return {**fields, **changed}

    def test_the_data_window_saves_only_this_request(self):
        response = self.client.post(self._url(), self._data(last_name="Nowak"))
        self.assertEqual(response.status_code, 302)
        source = self.req.source
        self.req.refresh_from_db()
        self.assertEqual((self.req.last_name, self.req.source), ("Nowak", source))

    def test_refused_data_opens_the_window_again_and_changes_nothing(self):
        response = self.client.post(
            self._url(), self._data(last_name="Nowak", email="zly")
        )
        self.assertContains(response, "data-open-now")
        self.assertContains(response, 'value="Nowak"')
        self.assertContains(response, "<dd>Jan Kowalski</dd>")

    def test_similar_clients_are_offered_until_one_is_linked(self):
        person = Client.objects.create(
            first_name="Jan", last_name="Kowalski", email="jan@client.pl"
        )
        url = self._url("link_client_json", person.pk)
        self.assertContains(self._page(), f'action="{url}"')
        response = self.client.post(url)
        self.assertTrue(response.json()["ok"])
        self.assertTrue(list(get_messages(response.wsgi_request)))
        page = self._page()
        self.assertNotContains(page, f'action="{url}"')
        self.assertContains(page, self._url("unlink_client_json", person.pk))
        self.assertContains(page, "js-edit-client")

    def test_link_answer_carries_the_contact(self):
        person = Client.objects.create(
            first_name="Ewa", last_name="Bąk", email="ewa@acme.pl"
        )
        data = self.client.post(self._url("link_client_json", person.pk)).json()
        self.assertEqual(data["email"], "ewa@acme.pl")
        self.assertIn("phone", data)

    # ---- the rest ------------------------------------------------------------------------

    def test_a_viewer_sees_everything_and_changes_nothing(self):
        Oferta.objects.create(from_main=self.req, offer_number="A/1", **DOC)
        person = Client.objects.create(first_name="Ewa", last_name="Bąk")
        RequestClientLink.objects.create(request=self.req, client=person)
        page = self._page(make_user("aud", "auditor"))
        self.assertContains(page, "A/1")
        self.assertIsNone(page.context["following"]["button"])
        body = page.content.decode().split('<div id="content-main" class="rq">')[1]
        self.assertNotIn('method="post"', body.split('id="sn-')[0])

    def test_the_number_of_queries_does_not_grow_with_documents(self):
        def count():
            with CaptureQueriesContext(connection) as found:
                self._page()
            return len(found)

        for _number in range(2):
            Zlecenie.objects.create(from_main=self.req, **DOC)
        self._page()
        before = count()
        for _number in range(6):
            Zlecenie.objects.create(from_main=self.req, **DOC)
        self.assertLessEqual(count(), before + 2)

    def test_the_page_of_a_new_request_has_its_own_form(self):
        page = self.client.get(reverse("admin:zetom_requestmain_add"))
        self.assertContains(page, 'id="submit-row"')
        self.assertContains(page, 'id="requestmain_form"')
