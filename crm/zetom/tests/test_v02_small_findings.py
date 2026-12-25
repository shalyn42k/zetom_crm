# claude — small hardening fixes of version 0.2.
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.notification.models import Notification, NotificationKind
from crm.notification.services import mail_service
from crm.notification.services.notification_service import \
    send_notification_to_staff
from crm.status_manager.services.statuses import RequestStatus
from crm.users.models import Role
from crm.zetom.models import Oferta, RequestMain, RequestNull

User = get_user_model()


def _user(username, role):
    user = User.objects.create_user(username, f"{username}@zetom.pl", "x", is_staff=True)
    user.profile.role = Role.objects.get(code=role)
    user.profile.save()
    return user


class SafeBackLinkTests(TestCase):
    def setUp(self):
        self.user = _user("spec", "specialist")
        self.client.force_login(self.user)

    def _back(self, back):
        note = Notification.objects.create(recipient=self.user, kind=NotificationKind.ASSIGNMENT)
        return self.client.post(reverse("notification:mark_read", args=[note.pk]) + "?back=" + back).url

    def test_only_this_site(self):
        for back in ("//evil.example/x", "/\\evil.example", "https://evil.example"):
            self.assertNotIn("evil.example", self._back(back))
        self.assertEqual(self._back("/notifications/"), "/notifications/")


@override_settings(SITE_INTAKE_TOKEN="secret-token")
class IntakeTokenTests(TestCase):
    def test_token_with_other_letters_is_refused(self):
        response = self.client.post(
            reverse("zetom:site_request"), "{}", content_type="application/json",
            HTTP_AUTHORIZATION="Bearer zażółć",
        )
        self.assertEqual(response.status_code, 401)


class PopupOwnersTests(TestCase):
    def setUp(self):
        self.spec = _user("spec", "specialist")
        self.colleague = _user("spec2", "specialist")
        self.admin = _user("adm", "admin")
        self.client.force_login(self.spec)

    def test_only_people_offered_on_the_page_become_owners(self):
        response = self.client.post(reverse("admin:zetom_requestmain_add"), {
            "first_name": "Jan", "last_name": "Nowak", "phone": "+48501600300", "email": "jan@example.com",
            "source": "phone", "message": "x",
            "popup_owners": [str(self.colleague.pk), str(self.admin.pk), "abc"],
        })
        self.assertEqual(response.status_code, 302)
        req = RequestMain.objects.get()
        self.assertEqual(list(req.owners.all()), [self.colleague])
        self.assertEqual(list(req.assigned_to.all()), [self.colleague])


class StaffMailTests(TestCase):
    def test_company_name_stays_on_one_short_line(self):
        _user("adm", "admin")
        request = RequestNull.objects.create(
            first_name="Jan", last_name="Nowak", email="jan@example.com",
            company_name="Firma\nKliknij evil.example " + "x" * 20,
        )
        send_notification_to_staff(request)
        subject = mail.outbox[0].subject
        self.assertIn("Firma Kliknij", subject)
        self.assertLess(len(subject), 160)
        self.assertNotIn("\nKliknij", mail.outbox[0].body)

    def test_subject_is_not_logged(self):
        with self.assertLogs("crm.notification.services.mail_service", "WARNING") as logs:
            mail_service.send_to_staff(subject="Jan Nowak (Firma)", body="x", recipients=[])
        self.assertNotIn("Nowak", "".join(logs.output))


class TestRunFlagTests(TestCase):
    def test_only_the_test_command_switches_checks_off(self):
        from config.test_run import is_test_run

        for argv, expected in (
            (["manage.py", "test", "--noinput"], True),
            (["manage.py", "runserver", "test"], False),
            (["gunicorn", "config.wsgi", "test"], False),
            (["manage.py"], False),
        ):
            with patch("sys.argv", argv):
                self.assertEqual(is_test_run(), expected, argv)


class RemoveDuplicateTests(TestCase):
    """Cancelling a request as a duplicate needs change_request_status."""

    def setUp(self):
        self.lead = RequestNull.objects.create(**self._data())
        self.other = RequestNull.objects.create(**self._data())
        self.main = RequestMain.objects.create(**self._data())
        self.popup = reverse("admin:zetom_requestmain_dup_request_action")
        self.window = reverse("admin:zetom_requestnull_validate", args=[self.lead.pk])

    @staticmethod
    def _data():
        return {
            "first_name": "Jan", "last_name": "Nowak", "email": "jan@example.com", "phone": "+48501600300",
            "departments": ["DEPARTMENT_1"],
        }

    def _login(self, role):
        user = _user(role, role)
        user.profile.departments = user.profile.head_of_departments = ["DEPARTMENT_1"]
        user.profile.save()
        self.client.force_login(user)
        self.user = user

    def _state(self):
        self.main.refresh_from_db()
        return self.main.status == RequestStatus.cancelled, RequestNull.objects.filter(pk=self.other.pk).exists()

    def test_specialist_removes_leads_but_not_requests(self):
        self._login("specialist")
        targets = [f"main:{self.main.pk}", f"null:{self.other.pk}"]
        one = self.client.post(self.popup, {"action": f"delete_existing:main:{self.main.pk}"})
        self.assertEqual(one.status_code, 400)
        self.client.post(self.window, {"__action": f"delete_existing:main:{self.main.pk}"})
        self.assertEqual(self._state(), (False, True))
        data = self.client.post(self.popup, {"action": "delete_all_dupes", "targets": targets}).json()
        self.assertEqual(data["done"], [targets[1]])
        self.assertEqual(self._state(), (False, False))

    def test_specialist_in_the_window(self):
        self._login("specialist")
        html = self.client.get(self.window).content.decode()
        self.assertNotIn(f"delete_existing:main:{self.main.pk}", html)
        self.assertIn(f"delete_existing:null:{self.other.pk}", html)
        self.client.post(self.window, {"__action": "delete_all_dupes"})
        self.assertEqual(self._state(), (False, False))

    def test_cancelling_closes_the_open_review_request(self):
        self._login("department_head")
        cancel = reverse("admin:zetom_requestmain_cancel", args=[self.main.pk])
        for url, data in (
            (cancel, {"reason": "x"}),
            (self.popup, {"action": f"delete_existing:main:{self.main.pk}"}),
            (self.window, {"__action": f"delete_existing:main:{self.main.pk}"}),
        ):
            with self.subTest(url):
                RequestMain.objects.filter(pk=self.main.pk).update(status=RequestStatus.active)
                note = Notification.objects.create(
                    recipient=self.user, kind=NotificationKind.REVIEW_REQUEST, target=self.main)
                self.client.post(url, data)
                note.refresh_from_db()
                self.assertEqual((self._state()[0], note.is_read), (True, True))

    def test_head_cancels_a_duplicate_request(self):
        for url, data in (
            (self.popup, {"action": f"delete_existing:main:{self.main.pk}"}),
            (self.window, {"__action": f"delete_existing:main:{self.main.pk}"}),
        ):
            RequestMain.objects.filter(pk=self.main.pk).update(status=RequestStatus.active)
            if url == self.popup:
                self._login("department_head")
            self.client.post(url, data)
            self.assertTrue(self._state()[0], url)

    def test_popup_says_which_ones_can_be_removed(self):
        self._login("specialist")
        items = self.client.get(
            reverse("admin:zetom_requestmain_check_duplicates"), {"phone": "+48501600300", "email": "jan@example.com"},
        ).json()["items"]
        self.assertEqual({i["type"]: i["can_remove"] for i in items if i["type"] != "client"},
                         {"main": False, "null": True})


class OfferWordingTests(TestCase):
    """The sheet is about calibration: another service needs a second look."""

    def _offer(self, departments, own=()):
        request = RequestMain.objects.create(phone="+48501600300", email="j@example.com", departments=departments)
        return Oferta.objects.create(
            from_main=request, phone="+48501600300", email="j@example.com", departments=list(own),
            verification_status=Oferta.Verification.APPROVED,
        )

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("root", "r@zetom.pl", "x"))

    def _send(self, offer, **extra):
        self.client.post(
            reverse("admin:zetom_oferta_send_to_client", args=[offer.pk]),
            {"to": "j@example.com", "subject": "Oferta", "message": "x", **extra},
        )
        return len(mail.outbox)

    def test_other_department_needs_a_tick(self):
        with patch("crm.zetom.admin.document_window.document_pdf", return_value=b"%PDF"):
            offer = self._offer(["DEPARTMENT_0"])
            page = self.client.get(reverse("admin:zetom_oferta_change", args=[offer.pk]))
            self.assertContains(page, 'name="text_checked"')
            self.assertEqual(self._send(offer), 0)
            self.assertEqual(self._send(offer, text_checked="1"), 1)

    def test_calibration_goes_as_before(self):
        with patch("crm.zetom.admin.document_window.document_pdf", return_value=b"%PDF"):
            offer = self._offer(["DEPARTMENT_1", "DEPARTMENT_2"])
            page = self.client.get(reverse("admin:zetom_oferta_change", args=[offer.pk]))
            self.assertNotContains(page, 'name="text_checked"')
            self.assertEqual(self._send(offer), 1)
