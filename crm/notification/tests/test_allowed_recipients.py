# claude — EMAIL_ALLOWED_RECIPIENTS: a test installation must not write to strangers.
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from crm.notification.models import EmailNotification, EmailStatus
from crm.notification.services import mail_service
from crm.status_manager.services.statuses import Status
from crm.zetom.models import RequestMain, Zlecenie

User = get_user_model()


class RuleTests(SimpleTestCase):
    def _allowed(self, setting, email):
        with override_settings(EMAIL_ALLOWED_RECIPIENTS=setting):
            return mail_service.is_allowed_recipient(email)

    def test_nothing_set_blocks_everyone(self):
        for setting in ("", "  ", ","):
            self.assertFalse(self._allowed(setting, "jan@zetom.eu"), setting)

    def test_addresses_and_domains(self):
        setting = " Jan@Example.com , ZETOM.eu ,"
        for email in ("jan@example.com", "JAN@example.com", "ola@zetom.eu", "Ola@Zetom.EU"):
            self.assertTrue(self._allowed(setting, email), email)
        for email in (
            "ola@example.com", "x@sub.zetom.eu", "x@zetom.eu.example.org", "x@my-zetom.eu", "zetom.eu", "", "@zetom.eu",
            "a@example.org,b@zetom.eu", "a@example.org b@zetom.eu", "Jan <b@zetom.eu>", "a@b@zetom.eu", "b@zetom.eu\n",
        ):
            self.assertFalse(self._allowed(setting, email), email)

    def test_star_lets_everyone_through(self):
        self.assertTrue(self._allowed("*", "anyone@example.org"))


@override_settings(EMAIL_ALLOWED_RECIPIENTS="zetom.eu")
class SendTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("root", "root@example.org", "x"))
        self.main = RequestMain.objects.create(phone="+48501600300", email="stranger@example.org")

    def test_only_the_allowed_part_of_a_mailing_leaves(self):
        with self.assertLogs("crm.notification.services.mail_service", "WARNING") as logs:
            records = mail_service.send_to_staff(
                subject="s", body="b", recipients=["stranger@example.org", "ola@zetom.eu"],
            )
        self.assertEqual([m.to for m in mail.outbox], [["ola@zetom.eu"]])
        self.assertEqual({r.recipient_email: r.status for r in records},
                         {"stranger@example.org": EmailStatus.FAILED, "ola@zetom.eu": EmailStatus.SENT})
        blocked = EmailNotification.objects.get(recipient_email="stranger@example.org")
        self.assertIn("EMAIL_ALLOWED_RECIPIENTS", blocked.status_reason)
        self.assertNotIn("stranger", "".join(logs.output))

    def test_no_connection_for_a_blocked_address(self):
        with patch("crm.notification.services.mail_service.get_connection") as connection:
            mail_service.send_to_client(to="stranger@example.org", subject="s", body="b")
        connection.assert_not_called()

    def test_letter_from_the_request_card_says_it_was_not_sent(self):
        r = self.client.post(
            reverse("admin:zetom_requestmain_mail_freeform", args=[self.main.pk]), {"subject": "s", "body": "b"},
            follow=True,
        )
        self.assertEqual([m.level_tag for m in r.context["messages"]], ["error"])
        self.assertEqual(mail.outbox, [])

    def _send_document(self):
        order = Zlecenie.objects.create(from_main=self.main, phone="+48501600300", email="stranger@example.org")
        Zlecenie.objects.filter(pk=order.pk).update(status=Status.in_progress)
        self.client.post(
            reverse("admin:zetom_requestmain_mail_document", args=[self.main.pk]),
            {"kind": "zlecenie", "document_id": order.pk},
        )
        order.refresh_from_db()
        return order.status

    def test_unsent_document_keeps_its_status(self):
        self.assertEqual(self._send_document(), Status.in_progress)

    # claude — "waiting" means waiting for the client: a letter to staff is not it
    @override_settings(EMAIL_ALLOWED_RECIPIENTS="*")
    def test_letter_to_staff_does_not_make_the_document_wait(self):
        self.assertEqual(self._send_document(), Status.in_progress)
        self.assertEqual(len(mail.outbox), 1)

    def test_check_smtp_refuses_first(self):
        out = StringIO()
        with patch("socket.gethostbyname") as dns:
            call_command("check_smtp", recipient="stranger@example.org", stdout=out)
        dns.assert_not_called()
        self.assertIn("EMAIL_ALLOWED_RECIPIENTS", out.getvalue())
        self.assertNotIn("passed", out.getvalue())
