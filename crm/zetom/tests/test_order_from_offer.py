# claude
"""A new order grows out of the offer that was named, and a closed offer no
longer waits for anybody's check."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from crm.notification.models import Notification
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import Oferta, RequestMain, Zlecenie
from crm.zetom.services import oferta_verification as verification
from crm.zetom.services.request_service import (
    approve_oferta_action,
    approve_zlecenie_action,
)
from crm.zetom.services.status_orchestration import mark_child_done

V = Oferta.Verification
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=_SIMPLE_STATIC)
class OrderFromOfferTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.boss = User.objects.create_superuser("boss", "boss@zetom.pl", "x")
        self.author = User.objects.create_superuser("author", "author@zetom.pl", "x")
        self.client.force_login(self.boss)
        self.main = RequestMain.objects.create(phone="+48501600300", email="jan@client.pl")
        # the client took the first one, the second is a draft of another service
        self.taken = approve_oferta_action(self.main.pk)
        Oferta.objects.filter(pk=self.taken.pk).update(status=Status.waiting)
        self.draft = approve_oferta_action(self.main.pk)
        self.url = reverse("admin:zetom_requestmain_zlecenie_action", args=[self.main.pk])

    def _statuses(self):
        return [Oferta.objects.get(pk=o.pk).status for o in (self.taken, self.draft)]

    def test_the_named_offer_is_closed_and_linked(self):
        self.client.post(self.url, {"from_oferta": self.taken.pk})
        self.assertEqual(Zlecenie.objects.get().from_oferta, self.taken)
        self.assertEqual(self._statuses(), [Status.done, Status.new])

    def test_two_open_offers_and_none_named_creates_nothing(self):
        self.client.post(self.url)
        self.assertFalse(Zlecenie.objects.exists())
        self.assertEqual(self._statuses(), [Status.waiting, Status.new])

    def test_the_only_open_offer_needs_no_naming(self):
        Oferta.objects.filter(pk=self.draft.pk).update(status=Status.done)
        self.client.post(self.url)
        self.assertEqual(Zlecenie.objects.get().from_oferta, self.taken)
        self.assertEqual(self._statuses(), [Status.done, Status.done])

    def test_an_order_without_an_offer(self):
        Oferta.objects.filter(pk=self.draft.pk).update(status=Status.done)
        self.client.post(self.url, {"from_oferta": "none"})
        self.assertIsNone(Zlecenie.objects.get().from_oferta)
        self.assertEqual(self._statuses(), [Status.waiting, Status.done])

    def test_an_offer_of_another_request_creates_nothing(self):
        other = approve_oferta_action(RequestMain.objects.create(phone="+48501600301").pk)
        for value in (other.pk, 999999, "x", "²"):
            with self.subTest(value=value):
                self.client.post(self.url, {"from_oferta": value})
                self.assertFalse(Zlecenie.objects.exists())
        self.assertEqual(self._statuses(), [Status.waiting, Status.new])

    def test_the_card_asks_which_offer(self):
        page = self.client.get(reverse("admin:zetom_requestmain_change", args=[self.main.pk]))
        for value in (self.taken.pk, self.draft.pk, "none"):
            self.assertContains(page, f'name="from_oferta" value="{value}"')

    def test_one_offer_is_not_asked_about(self):
        self.draft.delete()
        page = self.client.get(reverse("admin:zetom_requestmain_change", args=[self.main.pk]))
        # the button of the page brings the offer with it and says what it closes
        self.assertContains(page, f'name="from_oferta" value="{self.taken.pk}"')
        self.assertContains(page, 'data-ask="Create the order?"')

    # ---- a closed offer and its check ------------------------------------

    def _ask(self):
        verification.request_verification(self.draft, self.author, [self.boss])
        self.seen = verification.seen_version(self.draft)

    def _assert_nobody_checks(self):
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.status, self.draft.verification_status), (Status.done, V.NONE))
        self.assertEqual(verification.waiting_for(self.boss), [])
        self.assertFalse(Notification.objects.filter(target_object_id=self.draft.pk, is_read=False).exists())
        with self.assertRaises(ValidationError):
            verification.resolve_verification(self.draft, self.boss, V.APPROVED, seen=self.seen)
        # asked again on purpose, a closed offer can be checked and sent again
        verification.request_verification(self.draft, self.author, [self.boss])
        self.assertEqual(verification.waiting_for(self.boss), [self.draft])

    def test_closing_by_an_order_takes_the_question_back(self):
        self._ask()
        approve_zlecenie_action(self.main.pk, self.boss, self.draft.pk)
        self._assert_nobody_checks()

    def test_marking_as_done_takes_the_question_back(self):
        self._ask()
        self.client.post(reverse("admin:zetom_oferta_mark_done", args=[self.draft.pk]))
        self._assert_nobody_checks()

    def test_an_approval_stays_with_a_closed_offer(self):
        Oferta.objects.filter(pk=self.draft.pk).update(
            verification_status=V.APPROVED, verified_by=self.boss, verified_at=timezone.now(),
        )
        approve_zlecenie_action(self.main.pk, self.boss, self.draft.pk)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.verification_status, V.APPROVED)

    def test_a_page_read_before_the_decision_does_not_undo_it(self):
        self._ask()
        stale = Oferta.objects.get(pk=self.draft.pk)
        verification.resolve_verification(self.draft, self.boss, V.APPROVED, seen=self.seen)
        mark_child_done(stale, self.boss)
        self.draft.refresh_from_db()
        self.assertEqual((self.draft.status, self.draft.verification_status), (Status.done, V.APPROVED))

    # claude — the page read the request before somebody cancelled it
    def test_no_question_about_an_offer_of_a_request_cancelled_meanwhile(self):
        offer = Oferta.objects.select_related("from_main").get(pk=self.draft.pk)
        RequestMain.objects.filter(pk=self.main.pk).update(status=RequestStatus.cancelled)
        with self.assertRaises(ValidationError):
            verification.request_verification(offer, self.author, [self.boss])
        self.assertEqual(Oferta.objects.get(pk=self.draft.pk).verification_status, V.NONE)
