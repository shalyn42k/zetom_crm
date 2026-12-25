"""Addresses people already have in mails, notifications and bookmarks. They
are written out here on purpose: a new look must not break them. A page may
move only when the old address redirects to the new one."""

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse

from crm.clients.models import Client, Company
from crm.notification.models import Notification
from crm.zetom.models import (Oferta, RequestMain, RequestNull, Wniosek,
                              Zlecenie)

User = get_user_model()
PERSON = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@acme.pl",
}

# under the admin prefix, which differs between installations (ADMIN_URL)
ADMIN = (
    "",
    "zetom/requestnull/",
    "zetom/requestnull/{lead}/validate/",
    "zetom/requestnull/{lead}/change/",
    "zetom/requestmain/",
    "zetom/requestmain/{request}/change/",
    "zetom/requestmain/add/",
    "zetom/requestmain/activity-calendar/",
    "zetom/oferta/",
    "zetom/oferta/{offer}/change/",
    "zetom/oferta/{offer}/",
    "zetom/oferta/{offer}/history/",
    "zetom/oferta/{offer}/print/",
    "zetom/oferta/{offer}/delete/",
    "zetom/zlecenie/",
    "zetom/zlecenie/{order}/change/",
    "zetom/zlecenie/{order}/print/",
    "zetom/wniosek/",
    "zetom/wniosek/{application}/change/",
    "zetom/wniosek/{application}/print/",
    "zetom/deletedrequest/",
    "zetom/cancelledrequest/",
    "zetom/department/",
    "clients/client/",
    "clients/client/{client}/change/",
    "clients/company/{company}/change/",
    "auth/user/",
    "auth/user/{user}/change/",
    "users/role/",
    "users/task/",
    "notification/notification/",
    "notification/emailnotification/",
)
SITE = ("/users/me/", "/notifications/")


# claude
class OldAddressTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser("anna", "anna@zetom.pl")
        req = RequestMain.objects.create(**PERSON)
        cls.oferta = Oferta.objects.create(from_main=req, **PERSON)
        cls.ids = {
            "lead": RequestNull.objects.create(**PERSON).pk,
            "request": req.pk,
            "offer": cls.oferta.pk,
            "order": Zlecenie.objects.create(from_main=req, **PERSON).pk,
            "application": Wniosek.objects.create(from_main=req, **PERSON).pk,
            "client": Client.objects.create(**PERSON).pk,
            "company": Company.objects.create(name="Acme").pk,
            "user": cls.user.pk,
        }

    def setUp(self):
        self.client.force_login(self.user)

    def test_every_old_address_opens(self):
        prefix = reverse("admin:index")
        for path in (*(prefix + p.format(**self.ids) for p in ADMIN), *SITE):
            with self.subTest(path):
                response = self.client.get(path, follow=True)
                self.assertEqual(response.status_code, 200)
                # the admin sends unknown objects to the start page
                self.assertNotEqual(response.redirect_chain[-1:], [(prefix, 302)])

    def test_a_notification_leads_to_its_document(self):
        note = Notification.objects.create(
            recipient=self.user,
            kind="system",
            template_name="notification/inapp/staff/offer_changed.txt",
            payload={"document_label": "Offer 1", "editor_name": "Ewa"},
            target_content_type=ContentType.objects.get_for_model(Oferta),
            target_object_id=self.oferta.pk,
        )
        self.assertContains(
            self.client.get("/notifications/"), f"/notifications/{note.pk}/read/"
        )
        response = self.client.post(f"/notifications/{note.pk}/read/")
        self.assertRedirects(
            response, reverse("admin:zetom_oferta_change", args=[self.oferta.pk])
        )
