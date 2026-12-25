# ──────────────────────────────────────────────────────────────────────────────
# ТЕСТЫ request_service
#
# approve_null_action  — превращает RequestNull в RequestMain (одобрение)
# approve_*_action     — создаёт дочерний документ к RequestMain
#
# Что важно проверить:
#   • Данные копируются из родителя в дочерний объект
#   • RequestNull скрывается после approve (мягкое удаление)
#   • Http404 бросается при несуществующем pk
#   • Назначенные пользователи (assigned_to) копируются в дочерний документ
# ──────────────────────────────────────────────────────────────────────────────

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import Http404
from django.test import TestCase

from crm.status_manager.services.statuses import Status
from crm.zetom.models import (
    Oferta, RequestMain, RequestNull, Wniosek, Zlecenie,
)
from crm.zetom.services.request_service import (
    approve_null_action, approve_oferta_action, approve_wniosek_action,
    approve_zlecenie_action,
)

User = get_user_model()

BASE_DATA = {
    "phone": "+48501600300",
    "email": "contact@zetom.pl",
}


# ─────────────────────────── approve_null_action ──────────────────────────────

class ApproveNullActionTests(TestCase):
    """Одобрение первичной заявки: RequestNull → RequestMain.

    Внутри используется update_or_create по from_null, поэтому повторный
    вызов с тем же null обновит существующий RequestMain, а не создаст второй.
    """

    def test_creates_requestmain_with_copied_fields(self):
        null = RequestNull.objects.create(
            **BASE_DATA,
            company_name="Zetom Sp. z o.o.",
            message="Interesuje nas kalibracja",
        )
        main = approve_null_action(null.pk)

        self.assertIsInstance(main, RequestMain)
        self.assertEqual(main.email, null.email)
        self.assertEqual(main.company_name, null.company_name)
        self.assertEqual(main.message, "Interesuje nas kalibracja")

    def test_soft_deletes_null_after_approval(self):
        # После одобрения RequestNull скрывается через safedelete
        # (мягкое удаление — из стандартного менеджера не виден).
        null = RequestNull.objects.create(**BASE_DATA)
        approve_null_action(null.pk)
        self.assertFalse(RequestNull.objects.filter(pk=null.pk).exists())

    def test_null_still_in_db_after_soft_delete(self):
        # all_with_deleted() — менеджер safedelete — видит мягко-удалённые.
        null = RequestNull.objects.create(**BASE_DATA)
        approve_null_action(null.pk)
        self.assertTrue(
            RequestNull.objects.all_with_deleted().filter(pk=null.pk).exists()
        )

    def test_two_different_nulls_create_two_mains(self):
        # У каждого null свой from_null ключ → два разных RequestMain.
        null1 = RequestNull.objects.create(**BASE_DATA, company_name="Alpha")
        null2 = RequestNull.objects.create(**BASE_DATA, company_name="Beta")
        approve_null_action(null1.pk)
        approve_null_action(null2.pk)
        self.assertEqual(RequestMain.objects.count(), 2)

    def test_raises_404_for_nonexistent_null_pk(self):
        # get_object_or_404 бросает Http404, если запись не найдена.
        with self.assertRaises(Http404):
            approve_null_action(999999)


# ─────────────────────────── approve_*_action ─────────────────────────────────

class ApproveChildActionTests(TestCase):
    """Создание дочерних документов (Oferta, Zlecenie, Wniosek) из RequestMain."""

    def setUp(self):
        self.main = RequestMain.objects.create(**BASE_DATA, company_name="Zetom")

    def test_approve_oferta_creates_linked_oferta(self):
        oferta = approve_oferta_action(self.main.pk)
        self.assertIsInstance(oferta, Oferta)
        self.assertEqual(oferta.from_main, self.main)

    def test_approve_oferta_sets_price_zero(self):
        # Начальная цена 0 — менеджер потом уточняет через форму.
        oferta = approve_oferta_action(self.main.pk)
        self.assertEqual(oferta.price, 0)

    def test_approve_oferta_default_status_is_new(self):
        oferta = approve_oferta_action(self.main.pk)
        self.assertEqual(oferta.status, Status.new)

    def test_approve_zlecenie_creates_linked_zlecenie(self):
        zlec = approve_zlecenie_action(self.main.pk)
        self.assertIsInstance(zlec, Zlecenie)
        self.assertEqual(zlec.from_main, self.main)
        self.assertEqual(zlec.price, 0)

    def test_approve_wniosek_creates_linked_wniosek(self):
        wn = approve_wniosek_action(self.main.pk)
        self.assertIsInstance(wn, Wniosek)
        self.assertEqual(wn.from_main, self.main)

    def test_child_inherits_assigned_users_from_main(self):
        # _approve_child копирует assigned_to из main через child.assigned_to.set(...)
        user = User.objects.create_user(username="worker", password="x")
        self.main.assigned_to.add(user)
        oferta = approve_oferta_action(self.main.pk)
        self.assertIn(user, oferta.assigned_to.all())

    def test_child_does_not_inherit_unrelated_users(self):
        # Пользователи, которых нет в main.assigned_to, не попадают в дочерний.
        user_on_main = User.objects.create_user(username="worker1", password="x")
        user_other = User.objects.create_user(username="worker2", password="x")
        self.main.assigned_to.add(user_on_main)
        oferta = approve_oferta_action(self.main.pk)
        self.assertNotIn(user_other, oferta.assigned_to.all())

    def test_raises_404_for_missing_main(self):
        for fn in (approve_oferta_action, approve_zlecenie_action, approve_wniosek_action):
            with self.subTest(fn=fn.__name__):
                # subTest: даже если один падает, остальные продолжают выполняться
                with self.assertRaises(Http404):
                    fn(999999)

    def test_approve_zlecenie_closes_waiting_oferta(self):
        # Клиент подтвердил оферту (waiting) → менеджер открывает zlecenie →
        # оферта должна автоматически перейти в done.
        oferta = approve_oferta_action(self.main.pk)
        oferta.status = Status.waiting
        oferta.save()

        approve_zlecenie_action(self.main.pk)

        oferta.refresh_from_db()
        self.assertEqual(oferta.status, Status.done)

    def test_approve_zlecenie_closes_oferta_in_other_statuses_too(self):
        # new/in_progress ofertas get force-closed too, not just waiting.
        oferta = approve_oferta_action(self.main.pk)
        self.assertEqual(oferta.status, Status.new)

        approve_zlecenie_action(self.main.pk)

        oferta.refresh_from_db()
        self.assertEqual(oferta.status, Status.done)

    # claude
    def test_approve_zlecenie_leaves_the_other_offers_alone(self):
        other = approve_oferta_action(self.main.pk)
        own = approve_oferta_action(self.main.pk)
        order = approve_zlecenie_action(self.main.pk, oferta_id=own.pk)
        other.refresh_from_db()
        own.refresh_from_db()
        self.assertEqual(order.from_oferta, own)
        self.assertEqual((other.status, own.status), (Status.new, Status.done))

    def test_approve_wniosek_closes_open_zlecenie(self):
        zlec = approve_zlecenie_action(self.main.pk)
        zlec.status = Status.waiting
        zlec.save()

        approve_wniosek_action(self.main.pk)

        zlec.refresh_from_db()
        self.assertEqual(zlec.status, Status.done)

    # claude — but a request can still have more than one Zlecenie/Wniosek —
    # close_oferta_on_zlecenie/close_zlecenie_on_wniosek only no-op on an
    # already-done sibling, they don't block creating further documents.
    def test_approve_zlecenie_allows_multiple_per_request(self):
        approve_oferta_action(self.main.pk)
        approve_zlecenie_action(self.main.pk)
        approve_zlecenie_action(self.main.pk)
        self.assertEqual(Zlecenie.objects.filter(from_main=self.main).count(), 2)

    def test_approve_wniosek_allows_multiple_per_request(self):
        approve_zlecenie_action(self.main.pk)
        approve_wniosek_action(self.main.pk)
        approve_wniosek_action(self.main.pk)
        self.assertEqual(Wniosek.objects.filter(from_main=self.main).count(), 2)

    # claude — from_oferta/from_zlecenie existed on the model but were never
    # set anywhere, so an order never recorded which offer it grew out of.
    def test_approve_zlecenie_records_from_oferta(self):
        oferta = approve_oferta_action(self.main.pk)
        zlec = approve_zlecenie_action(self.main.pk)
        self.assertEqual(zlec.from_oferta, oferta)

    def test_approve_zlecenie_with_no_oferta_leaves_from_oferta_null(self):
        zlec = approve_zlecenie_action(self.main.pk)
        self.assertIsNone(zlec.from_oferta)

    # claude — it used to take the newest one
    def test_approve_zlecenie_does_not_guess_between_open_offers(self):
        approve_oferta_action(self.main.pk)
        approve_oferta_action(self.main.pk)
        with self.assertRaises(ValidationError):
            approve_zlecenie_action(self.main.pk)
        self.assertFalse(Zlecenie.objects.exists())

    def test_approve_wniosek_records_from_zlecenie(self):
        zlec = approve_zlecenie_action(self.main.pk)
        wn = approve_wniosek_action(self.main.pk)
        self.assertEqual(wn.from_zlecenie, zlec)

    def test_approve_wniosek_with_no_zlecenie_leaves_from_zlecenie_null(self):
        wn = approve_wniosek_action(self.main.pk)
        self.assertIsNone(wn.from_zlecenie)
