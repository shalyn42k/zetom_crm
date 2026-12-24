# claude
# Avatar upload through the profile page (/users/me/), end to end.
#
# The only place the CRM opens images itself is the avatar ImageField: Django
# validates the upload with Pillow (Image.open + verify). These tests guard
# Pillow upgrades: a real PNG and JPEG are accepted and stored, the stored
# file opens again, and bytes that are not an image (or a cut-off PNG) are
# refused with a form error instead of being saved.

import shutil
import tempfile
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from crm.users.models import UserProfile

User = get_user_model()

_MEDIA_ROOT = tempfile.mkdtemp(prefix="zetom-avatar-test-")


# claude
def _image_bytes(fmt, size=(8, 8), color=(200, 30, 30)):
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


# claude
@override_settings(
    MEDIA_ROOT=_MEDIA_ROOT,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    },
)
class AvatarUploadTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user(
            username="ava",
            password="x",
            first_name="Anna",
            last_name="Nowak",
            email="ava@example.com",
        )
        # The 2FA middleware would redirect every page to the OTP gate.
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.otp_exempt = True
        profile.save(update_fields=["otp_exempt"])
        self.client.force_login(self.user)
        self.url = reverse("user_profile_edit")

    def _post(self, upload):
        return self.client.post(
            self.url,
            {
                "first_name": "Anna",
                "last_name": "Nowak",
                "email": "ava@example.com",
                "avatar": upload,
            },
        )

    def _profile(self):
        return UserProfile.objects.get(user=self.user)

    def _assert_saved(self, response, fmt):
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        avatar = self._profile().avatar
        self.assertTrue(avatar.name.startswith("avatars/"))
        with avatar.open("rb") as f, Image.open(f) as img:
            self.assertEqual(img.format, fmt)
            self.assertEqual(img.size, (8, 8))
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar_url.endswith(avatar.name))

    def test_png_is_accepted_and_stored(self):
        upload = SimpleUploadedFile(
            "me.png", _image_bytes("PNG"), content_type="image/png"
        )
        self._assert_saved(self._post(upload), "PNG")

    def test_jpeg_is_accepted_and_stored(self):
        upload = SimpleUploadedFile(
            "me.jpg", _image_bytes("JPEG"), content_type="image/jpeg"
        )
        self._assert_saved(self._post(upload), "JPEG")

    def test_non_image_is_refused(self):
        upload = SimpleUploadedFile(
            "me.png", b"not an image at all", content_type="image/png"
        )
        response = self._post(upload)
        self.assertEqual(response.status_code, 200)
        self.assertIn("avatar", response.context["form"].errors)
        self.assertFalse(self._profile().avatar)

    def test_truncated_png_is_refused(self):
        data = _image_bytes("PNG", size=(64, 64))
        upload = SimpleUploadedFile(
            "me.png", data[: len(data) // 2], content_type="image/png"
        )
        response = self._post(upload)
        self.assertEqual(response.status_code, 200)
        self.assertIn("avatar", response.context["form"].errors)
        self.assertFalse(self._profile().avatar)
