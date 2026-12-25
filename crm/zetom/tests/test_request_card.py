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

from crm.clients.models import Client, Company, CompanyPersonLink
from crm.notification.models import Notification, NotificationKind
from crm.status_manager.services.statuses import Status
from crm.users.models import Permission, Role
from crm.zetom.models import (
    Oferta,
    RequestAttachment,
    RequestClientLink,
    RequestMain,
    StepNote,
    Wniosek,
    Zlecenie,
    department_choices,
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

    def test_an_application_follows_the_order_of_its_button(self):
        sent = Zlecenie.objects.create(from_main=self.req, status=Status.waiting, **DOC)
        Zlecenie.objects.create(from_main=self.req, **DOC)  # newer, not sent yet
        button = self._button()
        self.assertIn(str(self._url("wniosek_action")), button["post"])
        self.client.post(button["post"], button.get("fields", {}))
        self.assertEqual(Wniosek.objects.get().from_zlecenie_id, sent.pk)

    def test_the_window_of_documents_names_the_order_too(self):
        first = Zlecenie.objects.create(from_main=self.req, **DOC)
        Zlecenie.objects.create(from_main=self.req, **DOC)
        rows = self._page().context["new_documents"]
        address = f"{self._url('wniosek_action')}?from_zlecenie={first.pk}"
        self.assertIn(address, [row["action"] for row in rows])
        self.client.post(address, {"from_oferta": ""})
        self.assertEqual(Wniosek.objects.get().from_zlecenie_id, first.pk)

    def test_an_order_of_another_request_is_refused(self):
        Zlecenie.objects.create(from_main=self.req, status=Status.waiting, **DOC)
        other = RequestMain.objects.create(**DOC, departments=[OWN])
        alien = Zlecenie.objects.create(from_main=other, **DOC)
        for value in (alien.pk, "abc"):
            answer = self.client.post(
                self._url("wniosek_action"), {"from_zlecenie": value}, **JSON
            ).json()
            self.assertFalse(answer["ok"])
        self.assertFalse(Wniosek.objects.exists())

    def test_a_request_without_an_offer_says_why_it_is_open(self):
        order = Zlecenie.objects.create(from_main=self.req, status=Status.done, **DOC)
        Wniosek.objects.create(
            from_main=self.req, from_zlecenie=order, status=Status.done, **DOC
        )
        page = self._page()
        following = page.context["following"]
        self.assertNotContains(page, "Everything here is done")
        self.assertIn("The offer is missing", following["text"])
        self.assertEqual(following["button"]["post"], self._url("oferta_action"))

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

    def test_departments_of_the_people_are_on_the_card(self):
        self.req.assigned_to.add(make_user("worker", departments=[OWN]))
        about = [r["about"] for r in self._page().context["team"] if not r["main"]]
        name = dict(department_choices())[OWN]
        self.assertEqual(about, [f"Specialist, {name}"])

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

    def test_the_words_of_a_question_are_for_those_it_concerns(self):
        asker = make_user("asker", departments=[OWN])
        first = make_user("first", "auditor")
        second = make_user("second", "auditor")
        stranger = make_user("stranger", departments=[OWN])
        for person in (first, second):
            Notification.objects.create(
                recipient=person,
                actor=asker,
                kind=NotificationKind.REVIEW_REQUEST,
                target=self.req,
                payload={"note": "Poufne pytanie"},
            )
        for user, reads in (
            (asker, True),
            (first, True),
            (second, True),
            (self.boss, True),
            (stranger, False),
        ):
            with self.subTest(user.username):
                page = self._page(user)
                check = self.assertContains if reads else self.assertNotContains
                check(page, "Poufne pytanie")
                self.assertContains(page, "Question from")

    def test_the_whole_contact_log_is_counted(self):
        note = {"author": self.boss, "target": self.req, "contacted_at": timezone.now()}
        for number in range(103):
            StepNote.objects.create(text=f"Rozmowa {number}", **note)
        self.assertEqual(self._page().context["feed_count"], 104)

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

    def test_files_of_a_deleted_document_leave_the_card(self):
        offer = Oferta.objects.create(from_main=self.req, **DOC)
        file = RequestAttachment.objects.create(
            oferta=offer, file=ContentFile(b"x", name="plan.txt")
        )
        self.addCleanup(file.file.delete, save=False)
        self.assertEqual(self._page().context["files_count"], 1)
        offer.delete()
        self.assertEqual(self._page().context["files_count"], 0)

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

    def test_the_words_of_the_client_from_the_website_stay(self):
        for source, kept in (("site", True), ("phone", False)):
            RequestMain.objects.filter(pk=self.req.pk).update(
                source=source, message="As it came"
            )
            page = self._page()
            field = 'name="message"'
            (self.assertNotContains if kept else self.assertContains)(page, field)
            self.client.post(self._url(), self._data(message="Changed"))
            self.req.refresh_from_db()
            self.assertEqual(self.req.message, "As it came" if kept else "Changed")

    def test_hints_from_the_client_base_need_its_right(self):
        role = Role.objects.create(code="ed", name="ed", level=10, request_scope="all")
        role.permissions.set(
            Permission.objects.filter(code__in=["view_requests", "edit_requests"])
        )
        editor = make_user("editor", "ed")
        for allowed in (False, True):
            if allowed:
                role.permissions.add(Permission.objects.get(code="view_clients"))
            page = self._page(editor)
            self.assertContains(page, 'name="company_nip"')
            check = self.assertContains if allowed else self.assertNotContains
            check(page, "client_hints.js")
            check(page, f'data-url="{reverse("clients:lookup")}"')
            editor = User.objects.get(pk=editor.pk)

    def test_only_a_real_number_is_a_link(self):
        self.assertContains(self._page(), 'href="tel:+48-501-600-300"')
        RequestMain.objects.filter(pk=self.req.pk).update(phone="javascript:alert(1)")
        page = self._page()
        self.assertNotContains(page, 'href="javascript:')
        self.assertNotContains(page, 'href="None"')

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

    def test_a_linked_client_shows_the_contact_from_the_base(self):
        person = Client.objects.create(
            first_name="Anna",
            last_name="Lis",
            email="anna@acme.pl",
            phone="+48501600301",
        )
        company = Company.objects.create(name="Acme SA", nip="1234563218")
        CompanyPersonLink.objects.create(company=company, person=person)
        RequestClientLink.objects.create(request=self.req, client=person)
        page = self._page()
        for text in ("anna@acme.pl", "+48 501 600 301", "Acme SA, NIP 1234563218"):
            self.assertContains(page, text)
        # without the right to see clients: only who it is
        role = Role.objects.create(name="r", code="r", level=10, request_scope="all")
        role.permissions.set(Permission.objects.filter(code="view_requests"))
        viewer = make_user("viewer", "r")
        page = self._page(viewer)
        self.assertContains(page, "Anna Lis")
        for text in ("anna@acme.pl", "+48 501 600 301", "1234563218"):
            self.assertNotContains(page, text)

    def test_the_contact_of_the_client_is_on_the_card(self):
        page = self._page()
        for text in ("<dd>Jan Kowalski</dd>", 'href="mailto:jan@client.pl"', "Acme"):
            self.assertContains(page, text)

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

        def add(number):
            asked_at = timezone.now()
            for _number in range(number):
                Zlecenie.objects.create(from_main=self.req, **DOC)
                Wniosek.objects.create(from_main=self.req, **DOC)
                offer = Oferta.objects.create(
                    from_main=self.req,
                    verification_status=V.PENDING,
                    verification_requested_at=asked_at,
                    **DOC,
                )
                Notification.objects.create(
                    recipient=self.boss,
                    kind=NotificationKind.REVIEW_REQUEST,
                    target=offer,
                )

        add(2)
        self._page()
        before = count()
        add(6)
        self.assertLessEqual(count(), before + 2)

    def test_the_page_of_a_new_request_has_its_own_form(self):
        page = self.client.get(reverse("admin:zetom_requestmain_add"))
        self.assertContains(page, 'id="submit-row"')
        self.assertContains(page, 'id="requestmain_form"')
