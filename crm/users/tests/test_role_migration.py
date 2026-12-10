# claude — users/0017 must not take requests away from roles that already
# existed: before it every non-built-in role saw all requests.
from importlib import import_module

from django.apps import apps
from django.test import TestCase

from crm.users.models import Role

migration = import_module("crm.users.migrations.0017_role_level_scope")


class MarkExistingRolesTests(TestCase):
    def test_builtin_roles_by_code_and_old_roles_keep_seeing_everything(self):
        Role.objects.filter(code="specialist").update(is_system=False, level=10, request_scope="assigned")
        Role.objects.create(code="ksiegowa", name="Księgowa")

        migration.mark_existing_roles(apps, None)

        specialist = Role.objects.get(code="specialist")
        self.assertTrue(specialist.is_system)
        self.assertEqual(specialist.request_scope, Role.RequestScope.DEPARTMENTS)
        self.assertTrue(Role.objects.get(code="admin").is_system)
        old = Role.objects.get(code="ksiegowa")
        self.assertFalse(old.is_system)
        self.assertEqual(old.request_scope, Role.RequestScope.ALL)

    def test_builtin_list_matches_the_seeded_roles(self):
        self.assertEqual(
            set(migration.BUILTIN), set(Role.objects.filter(is_system=True).values_list("code", flat=True))
        )
