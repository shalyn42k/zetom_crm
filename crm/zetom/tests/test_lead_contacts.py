# claude
"""A lead needs a phone number or an email address, one of the two is enough,
and may name the department picked on the site. Everything that used to rely
on both contacts being there is checked with one of them missing."""

import json

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.clients.models import Client
from crm.notification.services.notification_service import (
    send_notification_approve_null,
)
from crm.users.models import Role
from crm.zetom.models import Oferta, RequestMain, RequestNull, RequestSource
from crm.zetom.services.client_snapshot import fill_empty_from_client

User = get_user_model()
TOKEN = "test-intake-token"
PHONE, EMAIL = "+48501600300", "jan@firma.pl"
LEAD = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": PHONE,
    "email": EMAIL,
    "message": "Prośba o wycenę.",
}
NO_EMAIL = "No client email"


def _user(name, role=None, email="", **profile):
    user = User.objects.create_user(name, email=email, password="x", is_staff=True)
    if role:
        user.profile.role = Role.objects.get(code=role)
        for field, value in profile.items():
            setattr(user.profile, field, value)
        user.profile.save()
    return User.objects.get(pk=user.pk)


@override_settings(SITE_INTAKE_TOKEN=TOKEN, EMAIL_ALLOWED_RECIPIENTS="*")
class SiteIntakeContactsTests(TestCase):
    def post(self, **changes):
        return self.client.post(
            reverse("zetom:site_request"),
            data=json.dumps({**LEAD, **changes}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {TOKEN}",
        )

    def lead(self, **changes):
        response = self.post(**changes)
        self.assertEqual(response.status_code, 201, response.content)
        return RequestNull.objects.get(pk=response.json()["id"])

    def test_one_contact_is_enough(self):
        self.assertEqual(self.lead(email="").phone.as_e164, PHONE)
        self.assertEqual(self.lead(phone="").email, EMAIL)

    def test_no_contact_is_refused_with_a_reason(self):
        response = self.post(phone="", email=" ")
        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "phone number or an email", response.json()["errors"]["phone"][0]["message"]
        )
        self.assertFalse(RequestNull.objects.exists())

    def test_a_wrong_contact_is_still_refused(self):
        self.assertEqual(set(self.post(phone="abc").json()["errors"]), {"phone"})
        self.assertEqual(
            set(self.post(phone="", email="abc").json()["errors"]), {"email"}
        )

    def test_two_people_without_email_are_two_leads(self):
        first = self.lead(email="")
        second = self.lead(email="", phone="+48501600301")
        self.assertNotEqual(first.pk, second.pk)
        again = self.post(email="")
        self.assertEqual((again.status_code, again.json()["id"]), (200, first.pk))

    def test_people_sharing_a_phone_are_two_leads(self):
        shared = {"email": "", "message": ""}
        first = self.lead(**shared)
        others = [
            self.lead(**shared, **who)
            for who in (
                {"first_name": "Adam"},
                {"last_name": "Nowak"},
                {"company_name": "Firma"},
            )
        ]
        self.assertEqual(len({first.pk, *(lead.pk for lead in others)}), 4)
        self.assertEqual(
            self.post(**shared).json(), {"id": first.pk, "duplicate": True}
        )

    def test_people_sharing_an_email_are_two_leads(self):
        first = self.lead(message="")
        others = [
            self.lead(message="", first_name="Adam"),
            self.lead(message="", last_name="Nowak"),
        ]
        self.assertEqual(len({first.pk, *(lead.pk for lead in others)}), 3)
        # the same person again, even with another phone number
        again = self.post(message="", phone="+48501600301")
        self.assertEqual(again.json(), {"id": first.pk, "duplicate": True})

    def test_a_field_that_is_not_text_is_refused(self):
        for field in ("first_name", "email", "message"):
            for value in (["Jan"], {"a": 1}, [], True, "Jan\ud800"):
                with self.subTest(field=field, value=value):
                    response = self.post(**{field: value})
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(set(response.json()["errors"]), {field})
        self.assertFalse(RequestNull.objects.exists())

    def test_empty_and_numeric_values_are_read_as_text(self):
        lead = self.lead(company_name=None, phone=501600300)
        self.assertEqual((lead.company_name, lead.phone.as_e164), ("", PHONE))

    def test_one_line_fields_stay_on_one_line(self):
        lead = self.lead(company_name="Firma\nX-Header:  y", message="a\nb")
        self.assertEqual(
            (lead.company_name, lead.message), ("Firma X-Header: y", "a\nb")
        )

    def test_known_department_is_kept(self):
        self.assertEqual(
            self.lead(department="DEPARTMENT_1").departments, ["DEPARTMENT_1"]
        )

    def test_unknown_department_does_not_refuse_the_lead(self):
        for number, value in enumerate(
            ("Laboratorium", ["DEPARTMENT_1"], 7, {"a": 1}, "x" * 500, "a\x00")
        ):
            with (
                self.subTest(value=value),
                self.assertLogs("crm.zetom.views", "WARNING") as logs,
            ):
                self.assertEqual(
                    self.lead(department=value, message=f"m{number}").departments, []
                )
            self.assertIn("unknown department", logs.output[0])
            self.assertNotIn("Laboratorium", logs.output[0])

    def test_no_department_is_not_worth_a_log_line(self):
        with self.assertNoLogs("crm.zetom.views", "WARNING"):
            self.lead(department="")
            self.lead(message="other")

    def test_new_lead_mail_goes_to_the_head_of_the_department(self):
        _user("admin", "admin", "admin@zetom.pl")
        _user(
            "head",
            "department_head",
            "head@zetom.pl",
            head_of_departments=["DEPARTMENT_1"],
        )
        self.lead(department="DEPARTMENT_1")
        self.assertEqual([m.to for m in mail.outbox], [["head@zetom.pl"]])

    def test_head_without_an_address_leaves_the_mail_to_administrators(self):
        _user("admin", "admin", "admin@zetom.pl")
        _user("head", "department_head", "", head_of_departments=["DEPARTMENT_1"])
        self.lead(department="DEPARTMENT_1")
        self.assertEqual([m.to for m in mail.outbox], [["admin@zetom.pl"]])


class LeadWithoutAContactTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("root", "root@zetom.pl", "x")
        self.client.force_login(self.admin)

    def _null(self, **changes):
        return RequestNull.objects.create(
            source=RequestSource.SITE, **{**LEAD, **changes}
        )

    def _window(self, lead):
        return self.client.get(
            reverse("admin:zetom_requestnull_validate", args=[lead.pk])
        )

    def test_window_marks_the_chosen_department(self):
        response = self._window(self._null(departments=["DEPARTMENT_1"]))
        self.assertEqual(response.context["selected_depts"], {"DEPARTMENT_1"})

    def test_window_asks_only_for_what_is_missing(self):
        def hints(lead):
            return {
                row["key"]: row["hint"][0]
                for row in self._window(lead).context["snapshot"]
            }

        lead = self._null(email="")
        self.assertEqual((hints(lead)["phone"], hints(lead)["email"]), ("ok", "warn"))
        self.assertNotIn(
            "Required fields missing",
            str(self._window(lead).context["banner"]["title"]),
        )
        self.assertNotIn(
            "email domain", str(self._window(lead).context["banner"]["title"])
        )
        lead = self._null(phone="")
        self.assertEqual((hints(lead)["phone"], hints(lead)["email"]), ("info", "ok"))
        lead = self._null(phone="", email="")
        self.assertEqual((hints(lead)["phone"], hints(lead)["email"]), ("err", "err"))
        self.assertIn(
            "Required fields missing",
            str(self._window(lead).context["banner"]["title"]),
        )

    def test_approve_with_one_contact(self):
        for missing in ("email", "phone"):
            with self.subTest(missing=missing):
                lead = self._null(**{missing: ""})
                response = self.client.post(
                    reverse("admin:zetom_requestnull_validate", args=[lead.pk]),
                    {
                        "departments": ["DEPARTMENT_1"],
                        "owners": [self.admin.pk],
                        "create_new": "on",
                        "new_phone": lead.phone,
                        "new_email": lead.email,
                    },
                )
                self.assertEqual(response.status_code, 302)
                main = RequestMain.objects.get(from_null_id=lead.pk)
                self.assertFalse(getattr(main, missing))
                self.assertEqual(main.clients.count(), 1)

    def test_validated_mail_keeps_the_company_on_the_subject_line(self):
        main = RequestMain.objects.create(**LEAD, company_name="Firma\nKliknij tutaj")
        with self.settings(EMAIL_ALLOWED_RECIPIENTS="*"):
            send_notification_approve_null(main)
        self.assertIn("(Firma Kliknij tutaj)", mail.outbox[0].subject)
        self.assertNotIn("\nKliknij", mail.outbox[0].body)

    def test_people_of_the_department_can_take_the_lead(self):
        lead = self._null(departments=["DEPARTMENT_1"])
        self.client.force_login(
            _user("spec", "specialist", departments=["DEPARTMENT_1"])
        )
        self.assertEqual(self._window(lead).status_code, 200)
        self.client.force_login(
            _user("other", "specialist", departments=["DEPARTMENT_2"])
        )
        self.assertEqual(self._window(lead).status_code, 404)

    def test_merging_duplicates_does_not_erase_a_contact(self):
        for op, source, target in (("update_existing", 0, 1), ("update_current", 1, 0)):
            with self.subTest(op=op):
                pair = [self._null(first_name="Adam"), self._null(first_name="Adam")]
                pair[source].email = ""
                pair[source].first_name = "Jan"
                pair[source].save()
                self.client.post(
                    reverse("admin:zetom_requestnull_validate", args=[pair[0].pk]),
                    {"__action": f"{op}:null:{pair[1].pk}"},
                )
                pair[target].refresh_from_db()
                self.assertEqual(
                    (pair[target].first_name, pair[target].email), ("Jan", EMAIL)
                )


class RequestWithoutEmailTests(TestCase):
    def setUp(self):
        self.client.force_login(
            User.objects.create_superuser("root", "root@zetom.pl", "x")
        )
        self.request = RequestMain.objects.create(
            **{**LEAD, "email": ""}, departments=["DEPARTMENT_1"]
        )
        self.oferta = Oferta.objects.create(
            from_main=self.request, first_name="Jan", last_name="Kowalski", phone=PHONE
        )

    def _card(self, obj):
        return reverse(
            f"admin:zetom_{type(obj).__name__.lower()}_change", args=[obj.pk]
        )

    def test_card_and_document_say_there_is_no_email(self):
        for obj in (self.request, self.oferta):
            with self.subTest(obj=type(obj).__name__):
                self.assertContains(self.client.get(self._card(obj)), NO_EMAIL)
        self.request.email = EMAIL
        self.request.save()
        for obj in (self.request, self.oferta):
            with self.subTest(obj=type(obj).__name__, email=True):
                self.assertNotContains(self.client.get(self._card(obj)), NO_EMAIL)

    def test_card_can_be_saved_without_email_but_not_without_both(self):
        data = {
            "first_name": "Adam",
            "last_name": "Kowalski",
            "phone": PHONE,
            "email": "",
            "source": "site",
            "departments": "DEPARTMENT_1",
        }
        self.client.post(self._card(self.request), data)
        self.request.refresh_from_db()
        self.assertEqual((self.request.first_name, self.request.email), ("Adam", ""))
        response = self.client.post(self._card(self.request), {**data, "phone": ""})
        self.assertEqual(response.status_code, 200)
        self.request.refresh_from_db()
        self.assertEqual(self.request.phone.as_e164, PHONE)

    def test_letter_window_asks_for_the_email_before_anyone_types(self):
        send_url = reverse(
            "admin:zetom_requestmain_mail_freeform", args=[self.request.pk]
        )
        self.assertNotContains(self.client.get(self._card(self.request)), send_url)
        self.request.email = EMAIL
        self.request.save()
        self.assertContains(self.client.get(self._card(self.request)), send_url)

    def test_letter_from_the_card_says_what_is_missing(self):
        response = self.client.post(
            reverse("admin:zetom_requestmain_mail_freeform", args=[self.request.pk]),
            {"subject": "s", "body": "b"},
            follow=True,
        )
        self.assertIn(
            "no email address", " ".join(str(m) for m in response.context["messages"])
        )
        self.assertEqual(mail.outbox, [])

    def test_linking_a_client_fills_the_missing_email(self):
        person = Client.objects.create(
            first_name="Jan",
            last_name="Kowalski",
            email="jan@dom.pl",
            phone="+48501600309",
        )
        fill_empty_from_client(self.request, person)
        self.request.refresh_from_db()
        self.assertEqual(
            (self.request.email, self.request.phone.as_e164), ("jan@dom.pl", PHONE)
        )
