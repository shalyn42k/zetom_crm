"""The offer screen: the form with its items, the page of the person who
verifies, the offers waiting in the inbox."""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from crm.notification.models import Notification, NotificationKind
from crm.users.models import Role
from crm.zetom.models import (Oferta, OfertaItem, RequestAttachment,
                              RequestMain, StepNote, Zlecenie)
from crm.zetom.services.oferta_verification import CHANGED_TEMPLATE
from crm.zetom.templatetags.oferta_format import parse_amount

User = get_user_model()
V = Oferta.Verification
PERSON = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@acme.pl",
    "company_name": "Acme",
}


# claude
class ParseAmountTests(SimpleTestCase):
    def test_what_people_type(self):
        for typed, value in (
            ("340", "340"),
            ("340,50", "340.50"),
            ("340.5", "340.5"),
            ("1.250", "1250"),
            ("1.250,00", "1250.00"),
            ("1 250,50 zł", "1250.50"),
            ("1\u00a0250", "1250"),
            ("1.234.567", "1234567"),
            ("", ""),
            ("abc", "abc"),
            ("-5", "-5"),
            (None, None),
        ):
            with self.subTest(typed):
                self.assertEqual(parse_amount(typed), value)


# claude
class OfferScreen(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_superuser(
            "anna", "anna@zetom.pl", first_name="Anna", last_name="Nowak"
        )
        cls.checker = User.objects.create_superuser(
            "piotr", "piotr@zetom.pl", first_name="Piotr", last_name="Kos"
        )
        cls.reader = User.objects.create_user("ewa", "ewa@zetom.pl", is_staff=True)
        cls.reader.profile.role = Role.objects.get(code="auditor")
        cls.reader.profile.save()
        cls.req = RequestMain.objects.create(
            message="Please calibrate two gauges", **PERSON
        )
        cls.oferta = Oferta.objects.create(
            from_main=cls.req,
            offer_number="LTO/1/2026-12",
            departments=["DEPARTMENT_1"],
            **PERSON,
        )
        for n, name in enumerate(("Gauge", "Wrench"), start=1):
            OfertaItem.objects.create(
                oferta=cls.oferta,
                position=n,
                name=name,
                quantity=2,
                unit_price=Decimal("1250.50"),
            )
        cls.url = reverse("admin:zetom_oferta_change", args=[cls.oferta.pk])

    def html(self, user, url=None):
        self.client.force_login(user)
        return self.client.get(url or self.url).content.decode()

    def data(self, **extra):
        """What the browser sends for the untouched form."""
        self.oferta.refresh_from_db()
        o, data = self.oferta, {"_continue": "1"}
        for name in (
            "offer_number",
            "subject",
            "inquiry_channel",
            "vat_rate",
            "place_of_work",
            "completion_term",
            "confirmation_document",
            "payment_terms",
            "first_name",
            "last_name",
            "company_name",
            "email",
        ):
            data[name] = getattr(o, name) or ""
        data.update(
            {
                "offer_date": o.offer_date or "",
                "inquiry_date": "",
                "extra_costs": "",
                "notes": "",
                "company_nip": "",
                "phone": str(o.phone),
            }
        )
        items = list(o.items.all())
        data.update(
            {"items-TOTAL_FORMS": len(items), "items-INITIAL_FORMS": len(items)}
        )
        for n, item in enumerate(items):
            data.update(
                {
                    f"items-{n}-id": item.pk,
                    f"items-{n}-oferta": o.pk,
                    f"items-{n}-name": item.name,
                    f"items-{n}-details": item.details,
                    f"items-{n}-norm": item.norm,
                    f"items-{n}-quantity": item.quantity,
                    f"items-{n}-unit_price": "1.250,50",
                    f"items-{n}-position": item.position,
                }
            )
        return {**data, **extra}

    def save(self, user=None, **extra):
        self.client.force_login(user or self.author)
        return self.client.post(self.url, self.data(**extra))

    def ask(self, note=""):
        self.client.force_login(self.author)
        self.client.post(
            reverse("admin:zetom_oferta_request_verification", args=[self.oferta.pk]),
            {"reviewer_ids": [self.checker.pk], "note": note},
        )

    def answer(self, decision, note=""):
        self.oferta.refresh_from_db()
        self.client.force_login(self.checker)
        return self.client.post(
            reverse("admin:zetom_oferta_resolve_verification", args=[self.oferta.pk]),
            {
                "decision": decision,
                "note": note,
                "seen": self.oferta.verification_requested_at.isoformat(),
            },
        )

    def status(self):
        self.oferta.refresh_from_db()
        return self.oferta.verification_status


# claude
class OfferFormTests(OfferScreen):
    def test_every_field_of_the_form_is_on_the_page_once(self):
        html = self.html(self.author)
        names = [
            "offer_number",
            "offer_date",
            "subject",
            "inquiry_channel",
            "inquiry_date",
            "extra_costs",
            "vat_rate",
            "place_of_work",
            "completion_term",
            "confirmation_document",
            "payment_terms",
            "notes",
            "first_name",
            "last_name",
            "company_name",
            "company_nip",
            "email",
            "phone",
            "source_channel",
            "source_person",
            "source_note",
            "items-TOTAL_FORMS",
            "_concurrency_token",
            "_open_send",
        ]
        names += [
            f"items-{n}-{f}"
            for n in (0, 1, "__prefix__")
            for f in (
                "id",
                "oferta",
                "name",
                "details",
                "norm",
                "quantity",
                "unit_price",
                "position",
                "DELETE",
            )
        ]
        for name in names:
            with self.subTest(name):
                self.assertEqual(html.count(f'name="{name}"'), 1)

    def test_every_action_of_the_old_window_is_there(self):
        html = self.html(self.author)
        for action in (
            "print",
            "download_pdf",
            "create_document",
            "mark_done",
            "delete",
            "history",
            "upload_files",
            "request_verification",
        ):
            with self.subTest(action):
                self.assertIn(
                    f'"{reverse(f"admin:zetom_oferta_{action}", args=[self.oferta.pk])}"',
                    html,
                )
        self.assertIn('data-open="sn-log"', html)

    def test_order_and_application_share_the_screen(self):
        order = Zlecenie.objects.create(from_main=self.req, notes="Terms", **PERSON)
        html = self.html(
            self.author, reverse("admin:zetom_zlecenie_change", args=[order.pk])
        )
        for name in ("deadline", "price", "notes", "company_name", "source_channel"):
            with self.subTest(name):
                self.assertEqual(html.count(f'name="{name}"'), 1)
        self.assertIn("data-send>", html)
        self.assertNotIn("data-items", html)

    def test_an_untouched_form_changes_nothing(self):
        self.ask()
        self.assertEqual(self.save().status_code, 302)
        self.assertEqual(self.status(), V.PENDING)

    def test_amounts_are_shown_and_read_the_way_they_are_printed(self):
        self.assertIn('value="1.250,50"', self.html(self.author))
        self.save(extra_costs="1.050,5")
        self.oferta.refresh_from_db()
        self.assertEqual(self.oferta.extra_costs, Decimal("1050.50"))
        self.assertEqual(self.oferta.price, Decimal("6052.50"))

    def test_half_a_grosz_of_vat_is_rounded_up(self):
        self.oferta.items.all().delete()
        self.oferta.extra_costs = Decimal("5101.50")  # 23 % is 1173.345
        self.assertEqual(self.oferta.vat_amount, Decimal("1173.35"))
        self.assertEqual(self.oferta.gross_total, Decimal("6274.85"))

    def test_a_wrong_amount_comes_back_with_a_link_to_the_field(self):
        response = self.save(**{"items-1-unit_price": "abc"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="#id_items-1-unit_price"')
        self.assertContains(response, 'value="abc"')

    def test_a_refused_amount_comes_back_unchanged(self):
        # three decimals are refused; showing "1,25" would save another amount next time
        response = self.save(**{"items-1-unit_price": "1,250"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="1,250"')
        self.assertContains(self.save(vat_rate="x", extra_costs="1.050,5"), 'value="1.050,50"')

    def test_items_keep_the_order_they_were_put_in(self):
        self.save(**{"items-0-position": 2, "items-1-position": 1})
        self.assertEqual([i.name for i in self.oferta.items.all()], ["Wrench", "Gauge"])

    def test_an_item_sent_without_a_position_keeps_its_own(self):
        data = self.data()
        del data["items-1-position"]
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual([i.position for i in self.oferta.items.all()], [1, 2])

    def test_changed_client_data_need_a_source_and_the_answer_is_kept(self):
        response = self.save(email="new@acme.pl", source_person="Ewa")
        self.assertContains(response, 'data-changed="1"')
        self.assertContains(response, 'value="Ewa"')
        self.save(email="new@acme.pl", source_channel="call", source_person="Ewa")
        self.assertTrue(
            StepNote.objects.filter(contact_person="Ewa", channel="call").exists()
        )

    def test_files_of_the_request_are_listed_and_not_deletable_here(self):
        # a file from the website has no person who added it
        RequestAttachment.objects.create(
            request_main=self.req, file="request_attachments/drawing.pdf"
        )
        html = self.html(self.author)
        self.assertIn("drawing.pdf", html)
        self.assertNotIn("/files/", html.split("drawing.pdf")[1].split("</ul>")[0])


# claude
class SaveAndAskTests(OfferScreen):
    def test_one_press_saves_and_asks(self):
        self.save(
            completion_term="styczeń 2027 r.",
            _ask_verification="1",
            ask_reviewer_ids=[self.checker.pk],
            ask_note="In a hurry",
        )
        self.assertEqual(self.status(), V.PENDING)
        self.assertEqual(self.oferta.completion_term, "styczeń 2027 r.")
        sent = Notification.objects.get(
            kind=NotificationKind.REVIEW_REQUEST, recipient=self.checker
        )
        self.assertEqual(sent.payload["note"], "In a hurry")

    def test_a_refused_save_asks_nobody_and_keeps_the_choice(self):
        response = self.save(
            vat_rate="x",
            _ask_verification="1",
            ask_reviewer_ids=[self.checker.pk],
            ask_note="Hurry",
        )
        self.assertEqual(self.status(), V.NONE)
        self.assertFalse(
            Notification.objects.filter(kind=NotificationKind.REVIEW_REQUEST).exists()
        )
        self.assertContains(response, f'value="{self.checker.pk}" checked')
        self.assertContains(response, "Hurry")

    def test_without_the_flag_a_save_asks_nobody(self):
        self.save(completion_term="styczeń 2027 r.", ask_reviewer_ids=[self.checker.pk])
        self.assertEqual(self.status(), V.NONE)


# claude
class ReviewerTests(OfferScreen):
    def test_the_reviewer_reads_first_and_edits_on_purpose(self):
        self.ask(note="Check item 2")
        html = self.html(self.checker)
        for text in (
            "Please calibrate two gauges",
            "Check item 2",
            'href="?edit=1"',
            'id="doc-return"',
            "2.501,00",
        ):
            self.assertIn(text, html)
        self.assertNotIn('name="offer_number"', html)
        self.assertIn(
            'name="offer_number"', self.html(self.checker, self.url + "?edit=1")
        )

    def test_the_author_keeps_the_form_and_cannot_decide(self):
        self.ask()
        html = self.html(self.author)
        self.assertIn('name="offer_number"', html)
        self.assertIn("Piotr Kos", html)
        self.assertNotIn('id="doc-approve"', html)

    def test_who_may_only_see_reads(self):
        for url in (self.url, self.url + "?edit=1"):
            html = self.html(self.reader, url)
            self.assertIn("Gauge", html)
            for text in (
                'name="offer_number"',
                "data-save",
                "data-send>",
                '?edit=1"',
                'data-open="doc-ask"',
                "/files/upload/",
            ):
                with self.subTest(text):
                    self.assertNotIn(text, html)

    def test_returning_needs_a_remark(self):
        self.ask()
        self.answer("rejected")
        self.assertEqual(self.status(), V.PENDING)
        self.answer("rejected", "Item 2: the price")
        self.assertEqual(self.status(), V.REJECTED)
        self.assertIn("Item 2: the price", self.html(self.author))

    def test_the_author_learns_that_someone_else_changed_the_offer(self):
        self.ask()
        self.save(self.checker, completion_term="luty 2027 r.")
        self.assertEqual(self.status(), V.NONE)
        note = Notification.objects.get(
            recipient=self.author, template_name=CHANGED_TEMPLATE
        )
        self.assertEqual(note.payload["editor_name"], "Piotr Kos")

    def test_the_author_is_not_told_about_their_own_change(self):
        self.ask()
        self.save(completion_term="luty 2027 r.")
        self.assertFalse(
            Notification.objects.filter(
                recipient=self.author, template_name=CHANGED_TEMPLATE
            ).exists()
        )


# claude
class InboxTests(OfferScreen):
    INBOX = "/notifications/"

    def waiting(self, user):
        self.client.force_login(user)
        return self.client.get(self.INBOX).context["offers_to_verify"]

    def test_only_the_people_asked_see_it_until_it_is_answered(self):
        self.ask(note="Check item 2")
        self.assertEqual(self.waiting(self.checker), [self.oferta])
        self.assertContains(self.client.get(self.INBOX), "Check item 2")
        self.assertEqual(self.waiting(self.author), [])
        Notification.objects.update(is_read=True)  # reading the note does not answer it
        self.assertEqual(self.waiting(self.checker), [self.oferta])
        self.answer("approved")
        self.assertEqual(self.waiting(self.checker), [])

    def test_an_edit_takes_it_away(self):
        self.ask()
        self.save(completion_term="luty 2027 r.")
        self.assertEqual(self.waiting(self.checker), [])

    def test_a_person_asked_only_the_previous_time_does_not_see_it(self):
        third = User.objects.create_superuser("ola", "ola@zetom.pl")
        self.ask()
        self.save(completion_term="luty 2027 r.")
        self.client.post(
            reverse("admin:zetom_oferta_request_verification", args=[self.oferta.pk]),
            {"reviewer_ids": [third.pk]},
        )
        self.assertEqual(self.waiting(self.checker), [])
        self.assertEqual(self.waiting(third), [self.oferta])
