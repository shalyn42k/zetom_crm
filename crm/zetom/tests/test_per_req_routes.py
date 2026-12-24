# claude
# To-do line 79, second half: the request actions decided by per-request rules
# (crm/zetom/services/per_req_perms.py), not by a permission code. A plain
# specialist who sees the request but is not its owner is refused; an admin
# goes through. Each refusal is checked by its message and by nothing changing.
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from crm.users.models import Role
from crm.zetom.models import RequestMain

User = get_user_model()
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


# claude
def _user(username, role):
    user = User.objects.create_user(
        username, f"{username}@zetom.pl", "x", is_staff=True
    )
    user.profile.role = Role.objects.get(code=role)
    user.profile.save()
    return user


# claude
@override_settings(STORAGES=_SIMPLE_STATIC)
class PerRequestRouteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = _user("boss", "admin")
        cls.spec = _user("spec", "specialist")
        cls.mate = _user("mate", "specialist")
        cls.main = RequestMain.objects.create(phone="+48501600300", email="a@b.pl")
        cls.main.assigned_to.add(cls.spec, cls.mate)  # both see the request

    def _post(self, user, name, *extra, data=None):
        self.client.force_login(user)
        url = reverse(f"admin:zetom_requestmain_{name}", args=[self.main.pk, *extra])
        response = self.client.post(url, data or {})
        queued = getattr(get_messages(response.wsgi_request), "_queued_messages", [])
        return response, [str(m) for m in queued]

    def assertRefused(self, texts, words):
        self.assertTrue(
            any(words in t for t in texts), f"no '{words}' message in {texts}"
        )

    def test_set_owner(self):
        _r, texts = self._post(self.spec, "set_owner", self.mate.pk)
        self.assertRefused(texts, "permission")
        self.assertFalse(self.main.owners.exists())
        self._post(self.admin, "set_owner", self.mate.pk)
        self.assertTrue(self.main.owners.filter(pk=self.mate.pk).exists())

    def test_unset_owner(self):
        self.main.owners.add(self.mate)
        _r, texts = self._post(self.spec, "unset_owner", self.mate.pk)
        self.assertRefused(texts, "permission")
        self.assertTrue(self.main.owners.filter(pk=self.mate.pk).exists())
        self._post(self.admin, "unset_owner", self.mate.pk)
        self.assertFalse(self.main.owners.filter(pk=self.mate.pk).exists())

    def test_assign_user(self):
        other = _user("other", "specialist")
        _r, texts = self._post(self.spec, "assign_user", data={"user_id": other.pk})
        self.assertRefused(texts, "can't assign")
        self.assertFalse(self.main.assigned_to.filter(pk=other.pk).exists())
        self._post(self.admin, "assign_user", data={"user_id": other.pk})
        self.assertTrue(self.main.assigned_to.filter(pk=other.pk).exists())

    def test_unassign_user(self):
        _r, texts = self._post(self.spec, "unassign_user", self.mate.pk)
        self.assertRefused(texts, "can't")
        self.assertTrue(self.main.assigned_to.filter(pk=self.mate.pk).exists())
        self._post(self.admin, "unassign_user", self.mate.pk)
        self.assertFalse(self.main.assigned_to.filter(pk=self.mate.pk).exists())

    def test_resolve_review(self):
        _r, texts = self._post(self.spec, "resolve_review")
        self.assertRefused(texts, "permission")
        _r, texts = self._post(self.admin, "resolve_review")
        self.assertFalse(any("permission" in t for t in texts), texts)

    def test_owner_may_assign_a_specialist(self):
        self.main.owners.add(self.spec)
        other = _user("other", "specialist")
        self._post(self.spec, "assign_user", data={"user_id": other.pk})
        self.assertTrue(self.main.assigned_to.filter(pk=other.pk).exists())
