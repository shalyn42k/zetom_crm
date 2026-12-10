# claude — item 9 (roles made in the admin) and item 12 (the ladder: a person
# sees themselves, their own level and below; superusers only each other).
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from crm.users.models import Permission, Role
from crm.users.services.hierarchy import can_pick_user, can_see_user, pickable_users_for, visible_users_for
from crm.zetom.models import RequestMain
from crm.zetom.services.visibility import visible_requests_for

User = get_user_model()


def _user(username, role_code=None, *, role=None, departments=(), superuser=False):
    if superuser:
        user = User.objects.create_superuser(username, f"{username}@zetom.pl", "x")
    else:
        user = User.objects.create_user(username, f"{username}@zetom.pl", "x", is_staff=True)
    profile = user.profile
    profile.role = role or (Role.objects.get(code=role_code) if role_code else None)
    profile.departments = list(departments)
    profile.otp_exempt = True
    profile.save()
    return user


class LadderTests(TestCase):
    def setUp(self):
        self.ceo = _user("ceo", superuser=True)
        self.admin = _user("adm", "admin")
        self.head = _user("head", "department_head")
        self.spec = _user("spec", "specialist")
        self.spec2 = _user("spec2", "specialist")

    def _seen(self, viewer):
        return set(visible_users_for(viewer, User.objects.all()).values_list("username", flat=True))

    def test_each_step_sees_itself_its_level_and_below(self):
        self.assertEqual(self._seen(self.ceo), {"ceo", "adm", "head", "spec", "spec2"})
        self.assertEqual(self._seen(self.admin), {"adm", "head", "spec", "spec2"})
        self.assertEqual(self._seen(self.head), {"head", "spec", "spec2"})
        self.assertEqual(self._seen(self.spec), {"spec", "spec2"})
        self.assertFalse(can_see_user(self.spec, self.head))
        self.assertTrue(can_see_user(self.head, self.spec))
        self.assertFalse(can_see_user(self.admin, self.ceo))

    def test_ceo_hidden_in_user_management_but_can_be_picked_for_requests(self):
        from crm.zetom.services.reminder_targets import colleague_choices

        picked = set(pickable_users_for(self.spec, User.objects.all()).values_list("username", flat=True))
        self.assertEqual(picked, {"ceo", "spec", "spec2"})
        self.assertTrue(can_pick_user(self.spec, self.ceo))
        self.assertFalse(can_pick_user(self.spec, self.head))
        self.assertNotIn("ceo", self._seen(self.admin))
        self.assertIn(self.ceo, colleague_choices(self.admin, None))

    def test_users_list_and_pages_follow_the_ladder(self):
        self.admin.profile.extra_permissions.set(Permission.objects.filter(code__in=["view_users", "edit_users"]))
        self.client.force_login(self.head)
        self.head.profile.extra_permissions.set(Permission.objects.filter(code__in=["view_users"]))
        response = self.client.get(reverse("admin:auth_user_changelist"))
        names = {u.username for u in response.context["cl"].result_list}
        self.assertEqual(names, {"head", "spec", "spec2"})
        # a page of someone higher up is not there
        response = self.client.get(reverse("admin:auth_user_change", args=[self.admin.pk]))
        self.assertNotEqual(response.status_code, 200)

    def test_cannot_give_a_role_above_own_level(self):
        self.head.profile.extra_permissions.set(
            Permission.objects.filter(code__in=["view_users", "edit_users", "edit_roles"])
        )
        self.client.force_login(self.head)
        response = self.client.get(reverse("admin:auth_user_change", args=[self.spec.pk]))
        offered = set(response.context["adminform"].form.fields["role"].queryset.values_list("code", flat=True))
        self.assertIn("specialist", offered)
        # strictly below: no role at the head's own level, nothing above
        self.assertNotIn("department_head", offered)
        self.assertNotIn("admin", offered)


class CustomRoleTests(TestCase):
    def setUp(self):
        self.admin = _user("adm", "admin")
        self.client.force_login(self.admin)
        self.add_url = reverse("admin:users_role_add")

    def _create(self, **data):
        payload = {"name": "Praktykant", "level": "5", "request_scope": "assigned"}
        payload.update(data)
        return self.client.post(self.add_url, payload)

    def test_admin_creates_a_role_with_checkboxes(self):
        perms = Permission.objects.filter(code__in=["view_requests", "view_clients"])
        response = self._create(permissions=[p.pk for p in perms])
        self.assertEqual(response.status_code, 302)
        role = Role.objects.get(name="Praktykant")
        self.assertFalse(role.is_system)
        self.assertTrue(role.code.startswith("custom_"))
        self.assertEqual(set(role.permissions.values_list("code", flat=True)), {"view_requests", "view_clients"})

    def test_built_in_roles_stay_read_only(self):
        role = Role.objects.get(code="specialist")
        response = self.client.post(reverse("admin:users_role_change", args=[role.pk]),
                                    {"name": "Hacked", "level": "100", "request_scope": "all"})
        role.refresh_from_db()
        self.assertNotEqual(role.name, "Hacked")
        self.assertEqual(role.level, 10)
        self.assertIn(response.status_code, (200, 302, 403))

    def test_cannot_create_above_own_level_or_give_missing_permissions(self):
        head = _user("head", "department_head")
        head.profile.extra_permissions.set(Permission.objects.filter(code="manage_roles"))
        self.client.force_login(head)
        self._create(name="Szef", level="60")
        self.assertFalse(Role.objects.filter(name="Szef").exists())
        self._create(name="Zbyt mocna", permissions=[Permission.objects.get(code="grant_head").pk])
        self.assertFalse(Role.objects.filter(name="Zbyt mocna").exists())
        self._create(name="Równy", level="50")
        self.assertFalse(Role.objects.filter(name="Równy").exists())
        self._create(name="OK", level="40", permissions=[Permission.objects.get(code="view_requests").pk])
        self.assertTrue(Role.objects.filter(name="OK").exists())

    def test_role_cannot_see_more_requests_than_its_creator(self):
        head = _user("head", "department_head")
        head.profile.extra_permissions.set(Permission.objects.filter(code="manage_roles"))
        self.client.force_login(head)
        self._create(name="Wszystko", request_scope="all")
        self.assertFalse(Role.objects.filter(name="Wszystko").exists())
        self._create(name="Dział", request_scope="departments")
        self.assertTrue(Role.objects.filter(name="Dział").exists())

    def test_without_manage_roles_nothing_can_be_created(self):
        head = _user("head", "department_head")
        head.profile.extra_permissions.set(Permission.objects.filter(code="view_roles"))
        self.client.force_login(head)
        self.assertEqual(self.client.get(self.add_url).status_code, 403)

    def test_role_in_use_cannot_be_deleted(self):
        role = Role.objects.create(code="custom_x", name="X", level=5)
        _user("intern", role=role)
        response = self.client.post(reverse("admin:users_role_delete", args=[role.pk]), {"post": "yes"})
        self.assertTrue(Role.objects.filter(pk=role.pk).exists())
        self.assertEqual(response.status_code, 403)


class CustomRoleRequestScopeTests(TestCase):
    """A role made in the admin no longer falls into 'sees everything'."""

    def setUp(self):
        kw = {"phone": "+48501600300", "email": "k@acme.pl"}
        self.mine = RequestMain.objects.create(company_name="Moja", departments=["DEPARTMENT_1"], **kw)
        self.dept = RequestMain.objects.create(company_name="Dział", departments=["DEPARTMENT_0"], **kw)
        self.other = RequestMain.objects.create(company_name="Inna", departments=["DEPARTMENT_1"], **kw)

    def _visible(self, scope):
        role = Role.objects.create(code=f"custom_{scope}", name=scope, level=5, request_scope=scope)
        user = _user(f"u_{scope}", role=role, departments=["DEPARTMENT_0"])
        self.mine.assigned_to.add(user)
        return set(visible_requests_for(user, RequestMain.objects.all()).values_list("company_name", flat=True))

    def test_scopes(self):
        self.assertEqual(self._visible("assigned"), {"Moja"})
        self.assertEqual(self._visible("departments"), {"Moja", "Dział"})
        self.assertEqual(self._visible("all"), {"Moja", "Dział", "Inna"})


class BulkDeleteTests(TestCase):
    """claude — the list's "delete selected" must not get around the per-role rules."""

    def test_bulk_delete_cannot_remove_built_in_or_used_roles(self):
        admin = _user("adm", "admin")
        used = Role.objects.create(code="custom_used", name="Used", level=5)
        _user("intern", role=used)
        free = Role.objects.create(code="custom_free", name="Free", level=5)
        specialist = Role.objects.get(code="specialist")
        self.client.force_login(admin)
        self.client.post(reverse("admin:users_role_changelist"), {
            "action": "delete_selected", "_selected_action": [used.pk, free.pk, specialist.pk], "post": "yes",
        })
        self.assertTrue(Role.objects.filter(pk=used.pk).exists())
        self.assertTrue(Role.objects.filter(pk=specialist.pk).exists())
        # Django refuses the whole batch when any role in it can't be deleted
        self.assertTrue(Role.objects.filter(pk=free.pk).exists())


class NoSecondAdminTests(TestCase):
    """claude — a non-superuser administrator can't appoint another
    administrator by making a custom role at their own level."""

    def test_admin_cannot_create_or_give_a_role_at_own_level(self):
        admin = _user("adm", "admin")
        spec = _user("spec", "specialist")
        self.client.force_login(admin)
        self.client.post(reverse("admin:users_role_add"),
                         {"name": "Drugi admin", "level": "100", "request_scope": "all",
                          "permissions": list(Permission.objects.values_list("pk", flat=True))})
        self.assertFalse(Role.objects.filter(name="Drugi admin").exists())
        # a level-100 role made by a superuser still can't be given out by the admin
        top = Role.objects.create(code="custom_top", name="Top", level=100)
        form = self.client.get(reverse("admin:auth_user_change", args=[spec.pk])).context["adminform"].form
        self.assertNotIn(top, form.fields["role"].queryset)
