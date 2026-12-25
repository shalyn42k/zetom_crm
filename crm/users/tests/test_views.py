# ──────────────────────────────────────────────────────────────────────────────
# ТЕСТЫ ВЬЮШЕК users
#
# Views:
#   UserProfileEditView GET/POST /users/me/
#
# claude — экраны /users/ (список, создание, правка, деактивация, просмотр)
# удалены как неиспользуемые (to-do 56): пользователей ведут в админке.
# ──────────────────────────────────────────────────────────────────────────────

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.users.models import Role

User = get_user_model()


@override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)
class UserViewsTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.role = Role.objects.create(code="test_admin", name="Тест Админ")

        cls.actor = User.objects.create_superuser(
            username="actor", email="actor@test.com", password="x"
        )
        cls.target_user = User.objects.create_user(
            username="target", email="target@test.com", password="x"
        )

    def setUp(self):
        self.client.force_login(self.actor)

    # ── UserProfileEditView ────────────────────────────────────────────────────

    def test_profile_edit_get_returns_200(self):
        response = self.client.get(reverse("user_profile_edit"))
        self.assertEqual(response.status_code, 200)

    def test_profile_edit_post_updates_name(self):
        post_data = {
            "first_name": "НовоеИмя",
            "last_name": "НоваяФамилия",
            "email": "actor@test.com",
        }
        response = self.client.post(reverse("user_profile_edit"), data=post_data)
        self.assertRedirects(response, reverse("user_profile_edit"))
        self.actor.refresh_from_db()
        self.assertEqual(self.actor.first_name, "НовоеИмя")

    def test_profile_edit_post_invalid_rerenders(self):
        User.objects.create_user(username="other_actor", email="taken2@test.com", password="x")
        response = self.client.post(reverse("user_profile_edit"), data={
            "first_name": "X",
            "last_name": "Y",
            "email": "taken2@test.com",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["form"].is_valid())


# claude — LOGIN_REDIRECT_URL/LOGIN_URL weren't set at all, so Django's
# built-in default (/accounts/profile/, which this project doesn't have)
# 404'd for anyone landing on the login page without a `?next=` (e.g. a
# bookmarked or typed-in login URL).
class LoginRedirectDefaultsTests(TestCase):
    def test_logging_in_without_next_lands_on_admin_not_a_404(self):
        from django.conf import settings

        user = User.objects.create_user(
            username="plain_login", password="pass12345", is_staff=True,
        )
        user.profile.otp_exempt = True
        user.profile.save()

        response = self.client.post(
            "/" + settings.ADMIN_URL + "login/",
            {"username": "plain_login", "password": "pass12345"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/" + settings.ADMIN_URL)
