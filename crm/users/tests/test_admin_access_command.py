# claude — manage.py admin_access: the way back in without a superuser.
from io import StringIO
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import CommandError, call_command
from django.test import Client, TestCase
from django_otp.plugins.otp_totp.models import TOTPDevice

from crm.users.models import Role, TrustedDevice
from crm.users.tests.passwords import random_password

User = get_user_model()
NEW = random_password()


class AdminAccessTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "r@zetom.pl", "pass12345")
        self.admin = self._person("adm", "admin")
        self.spec = self._person("spec", "specialist")

    def _person(self, username, role):
        user = User.objects.create_user(username, f"{username}@zetom.pl", "pass12345", is_staff=True)
        user.profile.role = Role.objects.get(code=role)
        user.profile.save()
        return user

    def _run(self, *args, answers=(NEW, NEW)):
        out = StringIO()
        with patch("crm.users.management.commands.admin_access.getpass", side_effect=list(answers)):
            call_command("admin_access", *args, stdout=out)
        return out.getvalue()

    def test_restore_gives_a_new_password_and_a_clean_2fa(self):
        TOTPDevice.objects.create(user=self.admin, confirmed=True)
        TrustedDevice.objects.create(user=self.admin, token_hash="x", expires_at="2030-01-01T00:00Z")
        client = Client()
        client.force_login(self.admin)
        self.admin.is_active = False
        self.admin.save()
        self.admin.profile.otp_exempt = True
        self.admin.profile.save()
        out = self._run("restore", "adm")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertTrue(self.admin.check_password(NEW))
        self.assertFalse(TOTPDevice.objects.filter(user=self.admin).exists())
        self.assertFalse(TrustedDevice.objects.filter(user=self.admin).exists())
        self.assertNotIn("_auth_user_id", client.session)
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.admin.pk)).exists())
        self.assertFalse(self.admin.profile.otp_exempt)
        self.assertIn("switched off", out)
        self.assertNotIn(NEW, out)
        self.assertEqual(mail.outbox[0].to, ["adm@zetom.pl"])
        self.assertNotIn(NEW, mail.outbox[0].body)

    def test_whoever_no_administrator_can_help(self):
        watcher = self._person("watcher", "all_seeing")
        for user in (watcher, self.root):
            self._run("restore", user.username)
            user.refresh_from_db()
            self.assertTrue(user.check_password(NEW))
        self.assertEqual(User.objects.get(pk=watcher.pk).profile.role.code, "all_seeing")
        self._run("restore", "root", "--make-admin")
        self.assertEqual(User.objects.get(pk=self.root.pk).profile.role.code, "admin")

    def test_ordinary_person_only_with_the_flag(self):
        with self.assertRaises(CommandError):
            self._run("restore", "spec")
        self._run("restore", "spec", "--make-admin")
        self.assertEqual(User.objects.get(pk=self.spec.pk).profile.role.code, "admin")

    def test_bad_password_changes_nothing(self):
        for answers in ((NEW, "other"), ("123", "123")):
            with self.assertRaises(CommandError):
                self._run("restore", "adm", answers=answers)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("pass12345"))

    def test_unknown_login(self):
        with self.assertRaises(CommandError):
            self._run("restore", "nobody")

    def test_retire_waits_for_an_administrator_with_2fa(self):
        with self.assertRaises(CommandError):
            self._run("retire", "root")
        TOTPDevice.objects.create(user=self.admin, confirmed=True)
        out = self._run("retire", "root")
        self.root.refresh_from_db()
        self.assertEqual((self.root.is_active, self.root.is_superuser), (False, False))
        self.assertIn("Only one administrator", out)

    def test_retire_is_for_superusers(self):
        with self.assertRaises(CommandError):
            self._run("retire", "adm")
