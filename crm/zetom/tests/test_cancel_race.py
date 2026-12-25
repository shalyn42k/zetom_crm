# claude
"""A request is cancelled on another connection while someone changes its
document: the change waits for the row of the request and then is refused, so
the status recount does not bring the request back."""
import threading
import time

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from crm.status_manager.services.status_service import cancel_request
from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import RequestMain, Wniosek

DATA = {
    "first_name": "Jan", "last_name": "Kowalski", "phone": "+48501600300",
    "email": "jan@client.pl", "company_name": "Acme",
}
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=_SIMPLE_STATIC)
class CancelledMeanwhileTests(TransactionTestCase):
    def _cancel_slowly(self, pk, locked):
        try:
            with transaction.atomic():
                cancel_request(RequestMain.objects.get(pk=pk), None, "meanwhile")
                locked.set()
                time.sleep(0.6)  # the change below starts now and has to wait
        finally:
            connection.close()

    def test_every_change_waits_and_is_refused(self):
        self.client.force_login(get_user_model().objects.create_superuser("boss", "boss@zetom.pl", "x"))
        cases = {
            "change": {**DATA, "notes": "changed", "_continue": "1"},
            "mark_done": {},
            "delete": {"reason": "x"},
            "send_to_client": {"to": "jan@client.pl", "subject": "s", "message": "m"},
            "changelist": {"action": "delete_selected", "post": "yes"},
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                main = RequestMain.objects.create(**DATA)
                doc = Wniosek.objects.create(from_main=main, **DATA)
                if name == "changelist":
                    url, data = reverse("admin:zetom_wniosek_changelist"), {**data, "_selected_action": [doc.pk]}
                else:
                    url = reverse(f"admin:zetom_wniosek_{name}", args=[doc.pk])
                locked = threading.Event()
                other = threading.Thread(target=self._cancel_slowly, args=(main.pk, locked))
                other.start()
                self.assertTrue(locked.wait(10))
                self.client.post(url, data)
                other.join(10)
                main.refresh_from_db()
                self.assertEqual(main.status, RequestStatus.cancelled)
                self.assertEqual(Wniosek.objects.get(pk=doc.pk).status, "new")
        self.assertEqual(mail.outbox, [])
