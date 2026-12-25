# claude
"""Profile picture: size limit and clean-up of the replaced file."""

import shutil
import tempfile
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from crm.users import forms as user_forms
from crm.users.models import UserProfile

User = get_user_model()

_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def _png(name="a.png", pad=0):
    buf = BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, format="PNG")
    # trailing bytes after the image end keep it a readable PNG
    data = buf.getvalue() + b"\0" * pad
    return SimpleUploadedFile(name, data, content_type="image/png")


class AvatarLimitsTest(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        override = override_settings(MEDIA_ROOT=self.media, STORAGES=_STORAGES)
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user("avatar_user", "u@u.pl", "x")
        self.profile, _created = UserProfile.objects.get_or_create(user=self.user)

    def _form(self, upload):
        return user_forms.UserProfileEditForm(
            {"first_name": "A", "last_name": "B", "email": "u@u.pl"},
            {"avatar": upload},
            instance=self.user,
        )

    def test_oversized_avatar_is_rejected_and_not_stored(self):
        form = self._form(_png(pad=user_forms.AVATAR_MAX_BYTES))
        self.assertFalse(form.is_valid())
        self.assertIn("avatar", form.errors)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.avatar)

    def test_avatar_within_limit_is_saved(self):
        form = self._form(_png())
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.avatar)

    def test_replaced_avatar_file_is_removed(self):
        first = self._form(_png("first.png"))
        self.assertTrue(first.is_valid(), first.errors)
        first.save()
        self.profile.refresh_from_db()
        old_name = self.profile.avatar.name
        storage = self.profile.avatar.storage
        self.assertTrue(storage.exists(old_name))

        second = self._form(_png("second.png"))
        self.assertTrue(second.is_valid(), second.errors)
        second.save()
        self.profile.refresh_from_db()
        self.assertNotEqual(self.profile.avatar.name, old_name)
        self.assertFalse(storage.exists(old_name))
        self.assertTrue(storage.exists(self.profile.avatar.name))

    def test_rejected_replacement_keeps_old_file(self):
        first = self._form(_png("first.png"))
        self.assertTrue(first.is_valid(), first.errors)
        first.save()
        self.profile.refresh_from_db()
        old_name = self.profile.avatar.name

        bad = self._form(_png("big.png", pad=user_forms.AVATAR_MAX_BYTES))
        self.assertFalse(bad.is_valid())
        self.assertTrue(self.profile.avatar.storage.exists(old_name))

    def test_user_admin_form_applies_the_same_limit(self):
        form = user_forms.CustomUserChangeForm(instance=self.user)
        form.cleaned_data = {"avatar": _png(pad=user_forms.AVATAR_MAX_BYTES)}
        with self.assertRaises(ValidationError):
            form.clean_avatar()
        form.cleaned_data = {"avatar": _png()}
        self.assertTrue(form.clean_avatar())

    def test_profile_admin_applies_the_same_limit(self):
        admin_user = User.objects.create_superuser("root", "r@u.pl", "x")
        self.client.force_login(admin_user)
        url = reverse("admin:users_userprofile_change", args=[self.profile.pk])
        response = self.client.post(
            url,
            {
                "user": self.user.pk,
                "avatar": _png(pad=user_forms.AVATAR_MAX_BYTES),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("avatar", response.context["adminform"].form.errors)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.avatar)
