# ──────────────────────────────────────────────────────────────────────────────
# ТЕСТЫ УВЕДОМЛЕНИЯ О НОВОМ ЛИДЕ
#
# Что тут тестируется:
#   • send_notification_to_staff — письмо сотрудникам о новом лиде (приём с сайта)
#   (анонимная форма /zetom/email/ удалена)
#
# @patch — подменяет функцию на MagicMock на время одного теста.
#   Почему нужен: send_notification_to_staff реально отправляет email через SMTP.
#   В тестах нет SMTP-сервера → заменяем на заглушку.
#
# @override_settings — временно меняет настройки Django для одного теста/класса.
#   STATICFILES_STORAGE: ManifestStaticFilesStorage требует собранных статических
#   файлов (collectstatic). В тестах их нет → переключаем на простое хранилище.
# ──────────────────────────────────────────────────────────────────────────────


from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings

from crm.notification.services.notification_service import (
    send_notification_to_staff,
)
from crm.zetom.models import RequestNull

# Валидные данные для AddRequestFormNull:
# first_name и last_name обязательны (установлено в форме через __init__).
VALID_POST = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "contact@zetom.pl",
}


@override_settings(
    # В Django 5.x статика настраивается через STORAGES["staticfiles"].
    # whitenoise.CompressedManifestStaticFilesStorage требует collectstatic
    # (создаёт staticfiles.json). В тестах его нет — заменяем на простое хранилище.
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class NotificationServiceIntegrationTests(TestCase):
    """Тестируем сам сервис уведомлений — что email реально отправляется.

    @override_settings(EMAIL_BACKEND=...locmem...):
        locmem backend не делает настоящей SMTP-отправки — письма
        складываются в список mail.outbox. Это стандартный способ
        тестировать email в Django.

    Получателей резолвит services/recipients.default_recipients_emails:
    он ищет активных юзеров с role.code == "department_head", иначе fallback
    на role.code == "admin". Поэтому в setUpTestData мы заводим одного
    admin'а с валидным email — иначе письмо никому не уйдёт.
    """

    @classmethod
    def setUpTestData(cls):
        # UserProfile создаётся автоматически через post_save сигнал
        # (crm/users/signals_profile.py). Здесь только подменяем role на admin.
        from crm.users.models import Role

        User = get_user_model()
        cls.admin_user = User.objects.create_user(
            username="staff_admin",
            email="staff_admin@zetom.test",
            password="x",
        )
        admin_role, _ = Role.objects.get_or_create(
            code="admin", defaults={"name": "Administrator"}
        )
        cls.admin_user.profile.role = admin_role
        cls.admin_user.profile.save(update_fields=["role"])

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_send_notification_creates_email_in_outbox(self):
        obj = RequestNull.objects.create(
            phone="+48501600300",
            email="contact@zetom.pl",
            company_name="Zetom Sp. z o.o.",
        )
        send_notification_to_staff(obj)

        # mail.outbox — список отправленных писем (только с locmem backend)
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        # Тема письма должна содержать ID и название компании
        self.assertIn(str(obj.id), msg.subject)
        self.assertIn(obj.company_name, msg.subject)
        # И уйти на адрес admin'а из setUpTestData (а не на захардкоженный).
        self.assertEqual(msg.to, [self.admin_user.email])
