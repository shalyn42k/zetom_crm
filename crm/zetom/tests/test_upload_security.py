# claude — upload limits (services/uploads.py), the removed anonymous form
# and the sandboxed attachment download (views.py).
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from crm.zetom.models import RequestAttachment, RequestMain, RequestNull
from crm.zetom.services.uploads import upload_errors

_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
LEAD = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@example.pl",
    "message": "hi",
}


# claude — the upload limit used by the request card and the document window.
class UploadErrorsTests(SimpleTestCase):
    @override_settings(MAX_UPLOAD_MB=1)
    def test_file_over_the_limit_is_named(self):
        big = SimpleUploadedFile("big.pdf", b"x" * (1024 * 1024 + 1))
        ok = SimpleUploadedFile("ok.pdf", b"x")
        errors = upload_errors([big, ok])
        self.assertEqual(len(errors), 1)
        self.assertIn("big.pdf", errors[0])
        self.assertNotIn("ok.pdf", errors[0])

    def test_too_many_files_when_a_cap_is_given(self):
        files = [SimpleUploadedFile(f"f{i}.txt", b"x") for i in range(3)]
        self.assertEqual(len(upload_errors(files, max_files=2)), 1)
        self.assertEqual(upload_errors(files), [])


# claude — the anonymous request form was removed: leads come from the
# website intake only.
class AnonymousFormRemovedTests(TestCase):
    def test_old_form_address_is_gone(self):
        self.assertEqual(self.client.get("/zetom/email/").status_code, 404)
        self.assertEqual(self.client.post("/zetom/email/", LEAD).status_code, 404)
        self.assertFalse(RequestNull.objects.exists())


@override_settings(STORAGES=_SIMPLE_STATIC)
class AttachmentDownloadSandboxTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        user = get_user_model().objects.create_superuser("admin", "a@a.pl", "x")
        self.client.force_login(user)
        self.main = RequestMain.objects.create(phone="+48501600300", email="a@b.pl")

    def _download(self, name, body):
        with self.settings(MEDIA_ROOT=self.media):
            att = RequestAttachment.objects.create(
                request_main=self.main,
                file=SimpleUploadedFile(name, body),
            )
            r = self.client.get(reverse("zetom:attachment", args=[att.pk]))
            b"".join(r.streaming_content)
        return r

    def test_html_upload_is_sandboxed(self):
        r = self._download("evil.html", b"<script>alert(1)</script>")
        self.assertEqual(r["Content-Security-Policy"], "sandbox")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")

    def test_pdf_opens_in_the_browser_viewer(self):
        r = self._download("scan.pdf", b"%PDF-1.4")
        self.assertNotIn("Content-Security-Policy", r)
