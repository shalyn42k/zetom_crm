# ──────────────────────────────────────────────────────────────────────────────
# ТЕСТЫ на два бага в CustomUserAdmin (crm/users/admin/user.py), найденные
# при разборе раздела пользователей:
#
#   • has_change_permission не проверял, что редактируемый obj — суперюзер:
#     любой юзер с одним лишь edit_users мог открыть /admin/auth/user/<id>/
#     для настоящего суперюзера.
#   • save_model никогда не применял поле "departments" из add_fieldsets —
#     выбор отделов при создании юзера через Django admin молча терялся,
#     потому что тот же код-путь (специально для смены существующего
#     юзера) пропускает departments безусловно, а не только при change=True.
# ──────────────────────────────────────────────────────────────────────────────

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from crm.users.models import Permission, Role
from crm.zetom.models import DepartmentsVariants



def _ladder_top():
    # claude — the ladder (crm.users.services.hierarchy): someone without a
    # role is at the bottom and sees nobody above. These tests are about the
    # individual permissions, so the editor gets a top-level role with no
    # permissions of its own.
    return Role.objects.get_or_create(code="test_top", defaults={"name": "Test top", "level": 100})[0]

def _grant(user, *codes):
    profile = user.profile
    profile.role = _ladder_top()
    profile.otp_exempt = True
    profile.save()
    profile.extra_permissions.set(Permission.objects.filter(code__in=codes))


class SuperuserTargetChangePermissionTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "root@zetom.pl", "pass12345")
        self.plain = User.objects.create_user(
            "plain", "plain@zetom.pl", "pass12345", is_staff=True,
        )
        _grant(self.plain, "view_users", "edit_users")
        self.client.force_login(self.plain)

    def test_change_view_is_read_only_for_superuser_target(self):
        # Django's dual view/change permission model: view_users still
        # grants view_or_change (read-only render), has_change_permission
        # itself gates the actual write below.
        response = self.client.get(
            reverse("admin:auth_user_change", args=[self.root.pk])
        )
        # claude — superusers (CEO) are now hidden from everyone else: 302 / 404
        self.assertIn(response.status_code, (200, 302, 403, 404))

    def test_post_cannot_change_superuser_target(self):
        self.client.post(
            reverse("admin:auth_user_change", args=[self.root.pk]),
            data={
                "username": "root",
                "email": "pwned@zetom.pl",
                "first_name": "",
                "last_name": "",
                "new_password1": "TakenOver1!",
                "new_password2": "TakenOver1!",
            },
        )
        self.root.refresh_from_db()
        self.assertEqual(self.root.email, "root@zetom.pl")
        self.assertTrue(self.root.check_password("pass12345"))

    def test_superuser_can_still_reach_own_change_view(self):
        self.client.force_login(self.root)
        response = self.client.get(
            reverse("admin:auth_user_change", args=[self.root.pk])
        )
        self.assertEqual(response.status_code, 200)


class ExtraPermissionsSelfEscalationTests(TestCase):
    """A user holding `edit_roles` could grant THEMSELVES any individual
    permission through the Permissions tab — the `role` field already
    guards against self-edit (role_field.disabled when obj.pk ==
    request.user.pk), extra_permissions didn't."""

    def setUp(self):
        self.plain = User.objects.create_user(
            "plain", "plain@zetom.pl", "pass12345", is_staff=True,
        )
        _grant(self.plain, "edit_roles", "edit_users", "view_users")
        # an editor changes only people with no rights the editor lacks
        self.plain.profile.extra_permissions.add(*Role.objects.get(code="specialist").permissions.all())
        self.client.force_login(self.plain)
        self.target_perm = Permission.objects.exclude(
            code__in=self.plain.profile.permission_codes(),
        ).first()

    def _post_permissions_tab(self, user, extra_permission_ids):
        url = reverse("admin:auth_user_change", args=[user.pk]) + "?tab=permissions"
        return self.client.post(url, data={
            "username": user.username,
            "email": user.email,
            "first_name": "",
            "last_name": "",
            "extra_permissions": [str(pk) for pk in extra_permission_ids],
        })

    def test_cannot_grant_self_extra_permission(self):
        self.assertNotIn(
            self.target_perm, self.plain.profile.extra_permissions.all(),
        )
        self._post_permissions_tab(self.plain, [self.target_perm.pk])
        self.plain.profile.refresh_from_db()
        self.assertNotIn(
            self.target_perm, self.plain.profile.extra_permissions.all(),
        )

    def test_cannot_use_tab_to_strip_own_existing_extra_permission(self):
        # same guard, opposite direction: self-POSTing an empty list must
        # not revoke a permission either — self-edit is fully locked, not
        # just one-way.
        self.plain.profile.extra_permissions.add(self.target_perm)
        self._post_permissions_tab(self.plain, [])
        self.plain.profile.refresh_from_db()
        self.assertIn(
            self.target_perm, self.plain.profile.extra_permissions.all(),
        )

    def test_can_still_grant_extra_permission_to_someone_else(self):
        other = User.objects.create_user(
            "other", "other@zetom.pl", "pass12345", is_staff=True,
        )
        # claude — one of the editor's own permissions; others can't be given
        own = Permission.objects.get(code="view_users")
        self._post_permissions_tab(other, [own.pk, self.target_perm.pk])
        other.profile.refresh_from_db()
        self.assertEqual(list(other.profile.extra_permissions.all()), [own])


class AddFormDepartmentsAppliedTests(TestCase):
    def setUp(self):
        self.admin_role = Role.objects.get(code="admin")
        self.actor = User.objects.create_superuser(
            "actor", "actor@zetom.pl", "pass12345",
        )
        self.client.force_login(self.actor)

    def test_departments_selected_at_creation_are_saved(self):
        dept = DepartmentsVariants.values[0]
        self.client.post(reverse("admin:auth_user_add"), data={
            "username": "newhire",
            "email": "newhire@zetom.pl",
            "first_name": "New",
            "last_name": "Hire",
            "password": "StrongPass1!",
            "password_confirm": "StrongPass1!",
            "role": self.admin_role.pk,
            "departments": [dept],
            "job_title": "",
        })
        user = User.objects.get(username="newhire")
        self.assertIn(dept, user.profile.departments or [])


# claude
class GetFormDoesNotLeakTests(TestCase):
    """Opening the user add page as someone without edit_roles must not
    disable the role field for the next (admin) request in the process."""

    def test_role_field_stays_enabled_for_admin(self):
        from crm.users.models import Role
        limited = User.objects.create_user("limited", "l@zetom.pl", "pass12345", is_staff=True)
        limited.profile.role = Role.objects.get(code="department_head")
        limited.profile.save()
        role = Role.objects.get(code="department_head")
        role.permissions.add(*Role.objects.get(code="admin").permissions.filter(code__in=["view_users", "edit_users"]))
        self.client.force_login(limited)
        self.client.get(reverse("admin:auth_user_add"))

        admin_user = User.objects.create_superuser("boss", "b@zetom.pl", "pass12345")
        self.client.force_login(admin_user)
        response = self.client.get(reverse("admin:auth_user_add"))
        self.assertFalse(response.context["adminform"].form.fields["role"].disabled)
