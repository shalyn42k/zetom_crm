# ──────────────────────────────────────────────────────────────────────────────
# ТЕСТЫ ФОРМ
#
# Что тут тестируется:
#   • Валидные данные проходят form.is_valid()
#   • Невалидные данные дают нужные ключи в form.errors
#   • Опциональные поля действительно не обязательны
#   • form.save() создаёт объект с правильными значениями
#
# Зачем тестировать формы отдельно от вьюшек:
#   Форма — отдельный слой логики (валидация, виджеты, кастомные поля).
#   Тест формы быстрее и точнее показывает, ЧТО именно сломалось.
#
# Важные изменения в формах:
#   • AddRequestFormNull: company_nip убран, first_name/last_name обязательны
#   • AddRequestFormMain: добавлен source (обязательное поле)
#   • AddOferta/Zlecenie/Wniosek: требуют source
# ──────────────────────────────────────────────────────────────────────────────

from decimal import Decimal

from django import forms as django_forms
from django.test import TestCase
from django.utils import translation

from crm.zetom.forms import (
    AddOferta, AddRequestFormMain, AddRequestFormNull, AddWniosek, AddZlecenie,
)
from crm.zetom.models import RequestMain, RequestNull, RequestSource

# ─────────────────────────── AddRequestFormNull ───────────────────────────────

class AddRequestFormNullTests(TestCase):
    """Форма публичной заявки (лендинг/сайт).

    Обязательные поля: first_name, last_name, phone, email.
    company_nip — убран в __init__ (не нужен на первичном обращении).
    """

    # Минимальный набор для успешной валидации
    VALID = {
        "first_name": "Jan",
        "last_name": "Kowalski",
        "phone": "+48501600300",
        "email": "contact@zetom.pl",
    }

    def test_valid_minimal_data_passes(self):
        form = AddRequestFormNull(data=self.VALID)
        # form.errors выведет понятное сообщение если тест упадёт
        self.assertTrue(form.is_valid(), form.errors)

    def test_optional_message_is_accepted(self):
        form = AddRequestFormNull(data={**self.VALID, "message": "Interesting note"})
        self.assertTrue(form.is_valid(), form.errors)

    def test_optional_company_name_is_accepted(self):
        form = AddRequestFormNull(data={**self.VALID, "company_name": "Zetom"})
        self.assertTrue(form.is_valid(), form.errors)

    def test_missing_first_name_fails(self):
        # AddRequestFormNull.__init__ устанавливает first_name.required = True
        data = {k: v for k, v in self.VALID.items() if k != "first_name"}
        form = AddRequestFormNull(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("first_name", form.errors)

    def test_missing_last_name_fails(self):
        data = {k: v for k, v in self.VALID.items() if k != "last_name"}
        form = AddRequestFormNull(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("last_name", form.errors)

    def test_phone_or_email_is_enough_but_one_is_required(self):
        for missing in ("email", "phone"):
            data = {k: v for k, v in self.VALID.items() if k != missing}
            self.assertTrue(AddRequestFormNull(data=data).is_valid(), missing)
        form = AddRequestFormNull(data={**self.VALID, "phone": "", "email": ""})
        self.assertFalse(form.is_valid())
        self.assertIn("phone", form.errors)

    def test_invalid_email_fails(self):
        form = AddRequestFormNull(data={**self.VALID, "email": "not-an-email"})
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_invalid_phone_fails(self):
        form = AddRequestFormNull(data={**self.VALID, "phone": "abc"})
        self.assertFalse(form.is_valid())
        self.assertIn("phone", form.errors)

    def test_company_nip_field_is_removed(self):
        # __init__ делает self.fields.pop("company_nip") — поля нет в форме.
        # Передавать company_nip в POST бессмысленно — оно игнорируется.
        form = AddRequestFormNull()
        self.assertNotIn("company_nip", form.fields)

    def test_form_control_class_on_all_widgets(self):
        # TemplateForm.__init__ добавляет class="form-control" ко всем виджетам.
        # Без этого Bootstrap стили не применятся.
        form = AddRequestFormNull()
        for name, field in form.fields.items():
            if name == "client":
                continue  # ClientField имеет собственный класс
            self.assertIn(
                "form-control",
                field.widget.attrs.get("class", ""),
                msg=f"field '{name}' missing form-control class",
            )


# ─────────────────────────── AddRequestFormMain ───────────────────────────────

class AddRequestFormMainTests(TestCase):
    """Форма полной заявки (создаётся в Django admin).

    Обязательные: source и телефон или почта (хотя бы одно).
    Опциональные: first_name, last_name, address, message, company_name.
    """

    VALID = {
        "first_name": "Jan",
        "last_name": "Kowalski",
        "phone": "+48501600300",
        "email": "contact@zetom.pl",
        "company_nip": "7322215365",
        "source": RequestSource.PHONE,
    }

    def test_valid_data_passes(self):
        form = AddRequestFormMain(data=self.VALID)
        self.assertTrue(form.is_valid(), form.errors)

    def test_optional_address_and_message_accepted(self):
        data = {**self.VALID, "address": "ulica Hallera 76/49", "message": "note"}
        form = AddRequestFormMain(data=data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_first_last_name_are_optional(self):
        data = {k: v for k, v in self.VALID.items() if k not in ("first_name", "last_name")}
        form = AddRequestFormMain(data=data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_invalid_nip_fails(self):
        form = AddRequestFormMain(data={**self.VALID, "company_nip": "not-a-nip"})
        self.assertFalse(form.is_valid())
        self.assertIn("company_nip", form.errors)

    def test_missing_source_fails(self):
        # source — blank=False на модели → обязательное поле в форме.
        data = {k: v for k, v in self.VALID.items() if k != "source"}
        form = AddRequestFormMain(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("source", form.errors)

    def test_invalid_email_fails(self):
        form = AddRequestFormMain(data={**self.VALID, "email": "bad"})
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_survives_missing_first_last_name_fields(self):
        # claude — reproduces what Django admin does for a view-only user
        # (e.g. the "auditor" role): ModelAdmin.get_form() builds the form
        # via modelform_factory with a `fields` list that drops editable
        # fields, so first_name/last_name aren't in self.fields at all.
        # __init__ used to do self.fields["first_name"]... unconditionally
        # and 500'd with a KeyError — the read-only role couldn't open a
        # single RequestMain.
        RestrictedForm = django_forms.modelform_factory(
            RequestMain, form=AddRequestFormMain,
            fields=["phone", "email", "company_nip", "address", "message", "source"],
        )
        form = RestrictedForm()  # must not raise
        self.assertNotIn("first_name", form.fields)
        self.assertNotIn("last_name", form.fields)

    def test_labels_are_translated_in_polish(self):
        # claude — phone/email/message/address were redeclared as plain form
        # fields with no label=, shadowing the model's already-translated
        # verbose_name, so they rendered in English under the PL interface.
        form = AddRequestFormMain()
        with translation.override("pl"):
            self.assertEqual(str(form.fields["phone"].label), "Telefon")
            self.assertEqual(str(form.fields["email"].label), "E-mail")
            self.assertEqual(str(form.fields["message"].label), "Wiadomość")
            self.assertEqual(str(form.fields["address"].label), "Adres")


class AddRequestFormNullFieldGuardTests(TestCase):
    def test_survives_missing_first_last_name_fields(self):
        # claude — same guard as AddRequestFormMain above; this path is
        # currently dead code (RequestNullAdmin redirects to the Validation
        # Window before Django's generic change form renders), but it would
        # crash the same way if that redirect is ever removed.
        RestrictedForm = django_forms.modelform_factory(
            RequestNull, form=AddRequestFormNull,
            fields=["phone", "email", "message"],
        )
        form = RestrictedForm()  # must not raise
        self.assertNotIn("first_name", form.fields)
        self.assertNotIn("last_name", form.fields)


# ─────────────────────────── AddOferta / AddZlecenie / AddWniosek ─────────────

class AddChildFormsTests(TestCase):
    """Формы дочерних документов. Все требуют source (blank=False на модели)."""

    def setUp(self):
        self.main = RequestMain.objects.create(
            phone="+48501600300", email="contact@zetom.pl"
        )

    def _base(self):
        return {
            "phone": "+48501600300",
            "email": "contact@zetom.pl",
            "company_nip": "7322215365",
            "source": RequestSource.MANUAL,
            "from_main": self.main.pk,
        }

    def test_add_oferta_valid(self):
        form = AddOferta(data={**self._base(), "price": "12.50"})
        self.assertTrue(form.is_valid(), form.errors)
        obj = form.save()
        self.assertEqual(obj.price, Decimal("12.50"))
        self.assertEqual(obj.from_main, self.main)

    def test_add_oferta_price_is_optional(self):
        # price: DecimalField(required=False) в форме
        form = AddOferta(data=self._base())
        self.assertTrue(form.is_valid(), form.errors)

    def test_add_zlecenie_valid(self):
        form = AddZlecenie(data=self._base())
        self.assertTrue(form.is_valid(), form.errors)

    def test_add_wniosek_valid(self):
        form = AddWniosek(data=self._base())
        self.assertTrue(form.is_valid(), form.errors)

    def test_missing_source_fails_for_all_child_forms(self):
        # subTest: запускает все три проверки независимо — если одна упала,
        # остальные всё равно выполняются, и мы видим все ошибки сразу.
        data = {k: v for k, v in self._base().items() if k != "source"}
        for FormClass in (AddOferta, AddZlecenie, AddWniosek):
            with self.subTest(form=FormClass.__name__):
                form = FormClass(data=data)
                self.assertFalse(form.is_valid())
                self.assertIn("source", form.errors)

    def test_child_forms_need_a_phone_or_an_email(self):
        for FormClass in (AddOferta, AddZlecenie, AddWniosek):
            with self.subTest(form=FormClass.__name__):
                self.assertTrue(FormClass(data={**self._base(), "email": ""}).is_valid())
                form = FormClass(data={**self._base(), "email": "", "phone": ""})
                self.assertFalse(form.is_valid())
                self.assertIn("phone", form.errors)
