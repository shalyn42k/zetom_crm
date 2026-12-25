# claude — who may act on whom: strictly below on the ladder, never beyond
# one's own permissions; people on the same step are read-only.
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django_otp.plugins.otp_totp.models import TOTPDevice

from crm.users.models import Permission, Role
from crm.users.services import hierarchy
from crm.zetom.models import Department

User = get_user_model()


def _user(username, role_code=None, *, role=None, extra=(), departments=(), superuser=False):
    if superuser:
        user = User.objects.create_superuser(username, f"{username}@zetom.pl", "pass12345")
    else:
        user = User.objects.create_user(username, f"{username}@zetom.pl", "pass12345", is_staff=True)
    profile = user.profile
    profile.role = role or (Role.objects.get(code=role_code) if role_code else None)
    profile.departments = list(departments)
    profile.save()
    profile.extra_permissions.set(Permission.objects.filter(code__in=extra))
    return user


def _role(code, level, scope="all", perms=()):
    role = Role.objects.create(code=code, name=code, level=level, request_scope=scope)
    role.permissions.set(Permission.objects.filter(code__in=perms))
    return role


def _fresh(user):
    return User.objects.select_related("profile__role").get(pk=user.pk)


class PeopleBase(TestCase):
    def setUp(self):
        self.root = _user("root", superuser=True)
        self.admin = _user("adm", "admin")
        self.admin2 = _user("adm2", "admin")
        self.head = _user("head", "department_head")
        self.spec = _user("spec", "specialist")
        self.client.force_login(self.admin)

    def url(self, user, tab="profile"):
        return reverse("admin:auth_user_change", args=[user.pk]) + f"?tab={tab}"

    def post(self, user, tab="profile", **data):
        user = _fresh(user)
        payload = {
            "username": user.username, "email": user.email, "first_name": "", "last_name": "",
            "is_active": "on", "role": user.profile.role_id or "",
        }
        payload.update(data)
        return self.client.post(self.url(user, tab), payload)


class SameStepIsReadOnlyTests(PeopleBase):
    def test_admin_cannot_change_another_admin(self):
        for tab in ("profile", "permissions", "security"):
            response = self.post(
                self.admin2, tab, email="new@zetom.pl", otp_exempt="on",
                new_password1="Tr0ub4dor-x9", new_password2="Tr0ub4dor-x9",
            )
            self.assertEqual(response.status_code, 403)
        fresh = _fresh(self.admin2)
        self.assertEqual(fresh.email, "adm2@zetom.pl")
        self.assertTrue(fresh.check_password("pass12345"))
        self.assertFalse(fresh.profile.otp_exempt)

    def test_separate_password_page_is_closed_too(self):
        url = reverse("admin:auth_user_password_change", args=[self.admin2.pk])
        data = {"password1": "Tr0ub4dor-x9", "password2": "Tr0ub4dor-x9", "usable_password": "true"}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertTrue(_fresh(self.admin2).check_password("pass12345"))

    def test_same_step_page_opens_with_values_and_nothing_to_edit(self):
        response = self.client.get(self.url(self.admin2))
        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        self.assertEqual(form["username"].value(), "adm2")
        self.assertEqual(form["role"].value(), self.admin2.profile.role_id)
        self.assertTrue(all(field.disabled for field in form.fields.values()))
        self.assertFalse(response.context["can_edit_roles"])
        self.assertContains(response, 'value="adm2@zetom.pl"')

    def test_auditor_sees_the_card_read_only(self):
        self.client.force_login(_user("aud", "auditor"))
        response = self.client.get(self.url(self.spec))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="spec@zetom.pl"')
        self.assertTrue(all(f.disabled for f in response.context["adminform"].form.fields.values()))

    def test_admin_changes_people_below(self):
        response = self.post(
            self.head, "security", first_name="Anna",
            new_password1="Tr0ub4dor-x9", new_password2="Tr0ub4dor-x9",
        )
        self.assertEqual(response.status_code, 302)
        fresh = _fresh(self.head)
        self.assertEqual(fresh.first_name, "Anna")
        self.assertTrue(fresh.check_password("Tr0ub4dor-x9"))
        self.assertEqual(fresh.profile.role.code, "department_head")

    def test_superuser_changes_an_admin(self):
        self.client.force_login(self.root)
        self.assertEqual(self.post(self.admin2, first_name="Ola").status_code, 302)
        fresh = _fresh(self.admin2)
        self.assertEqual((fresh.first_name, fresh.profile.role.code), ("Ola", "admin"))

    def test_deactivation_only_below(self):
        def toggle(user):
            return self.client.post(reverse("admin:auth_user_toggle_active", args=[user.pk]))

        self.assertEqual(toggle(self.admin2).status_code, 403)
        toggle(self.spec)
        self.assertTrue(_fresh(self.admin2).is_active)
        self.assertFalse(_fresh(self.spec).is_active)

    def test_bulk_deactivation_skips_the_same_step(self):
        self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "deactivate_users", "_selected_action": [self.admin.pk, self.admin2.pk, self.spec.pk],
        })
        self.assertTrue(_fresh(self.admin).is_active)
        self.assertTrue(_fresh(self.admin2).is_active)
        self.assertFalse(_fresh(self.spec).is_active)

    def test_only_superuser_cannot_switch_himself_off(self):
        self.client.force_login(self.root)
        self.client.post(reverse("admin:auth_user_toggle_active", args=[self.root.pk]))
        self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "deactivate_users", "_selected_action": [self.root.pk],
        })
        self.assertTrue(_fresh(self.root).is_active)

    def test_2fa_reset_only_below(self):
        for user in (self.admin, self.admin2, self.spec):
            TOTPDevice.objects.create(user=user, name="default", confirmed=True)
        self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "reset_2fa", "_selected_action": [self.admin.pk, self.admin2.pk, self.spec.pk],
        })
        left = set(TOTPDevice.objects.values_list("user__username", flat=True))
        self.assertEqual(left, {"adm", "adm2"})
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.spec.pk), user=self.admin).exists())

    def test_superuser_resets_2fa_of_an_admin(self):
        TOTPDevice.objects.create(user=self.admin, name="default", confirmed=True)
        self.client.force_login(self.root)
        self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "reset_2fa", "_selected_action": [self.admin.pk],
        })
        self.assertFalse(TOTPDevice.objects.exists())


class OwnCardTests(PeopleBase):
    def test_admin_saves_own_name_and_keeps_the_role(self):
        self.assertEqual(self.post(self.admin, first_name="Ewa").status_code, 302)
        fresh = _fresh(self.admin)
        self.assertEqual((fresh.first_name, fresh.profile.role.code), ("Ewa", "admin"))

    def test_nobody_lifts_own_2fa_requirement(self):
        for tab in ("security", "permissions"):
            self.post(self.admin, tab, otp_exempt="on")
            self.assertFalse(_fresh(self.admin).profile.otp_exempt)

    def test_superuser_and_below_keep_the_switch(self):
        self.post(self.spec, "security", otp_exempt="on")
        self.assertTrue(_fresh(self.spec).profile.otp_exempt)


class GrantOnlyOwnRightsTests(PeopleBase):
    def setUp(self):
        super().setUp()
        self.hr_role = _role(
            "hr", 60, scope="departments", perms=("view_users", "edit_users", "edit_roles", "view_requests"),
        )
        self.hr = _user("hr", role=self.hr_role)
        self.simple = _user("simple", role=_role("simple", 20, scope="assigned", perms=("view_requests",)))
        self.client.force_login(self.hr)

    def _ids(self, *codes):
        return [str(pk) for pk in Permission.objects.filter(code__in=codes).values_list("pk", flat=True)]

    def _extra(self, user):
        return set(_fresh(user).profile.extra_permissions.values_list("code", flat=True))

    def test_adds_only_own(self):
        self.post(self.simple, "permissions", extra_permissions=self._ids("edit_users", "grant_head") + ["x", "999999"])
        self.assertEqual(self._extra(self.simple), {"edit_users"})

    def test_takes_back_own(self):
        self.simple.profile.extra_permissions.set(Permission.objects.filter(code="edit_users"))
        self.post(self.simple, "permissions", extra_permissions=[])
        self.assertEqual(self._extra(self.simple), set())

    def test_person_with_foreign_permissions_is_read_only(self):
        self.simple.profile.extra_permissions.set(Permission.objects.filter(code__in=["edit_users", "manage_roles"]))
        self.assertEqual(self.post(self.simple, "permissions", extra_permissions=[]).status_code, 403)
        self.assertEqual(self._extra(self.simple), {"edit_users", "manage_roles"})

    def test_extra_covered_by_the_role_survives_a_save(self):
        self.simple.profile.extra_permissions.set(Permission.objects.filter(code="view_requests"))
        self.assertEqual(self.post(self.simple, "permissions", extra_permissions=[]).status_code, 302)
        self.assertEqual(self._extra(self.simple), {"view_requests"})

    def test_foreign_checkboxes_are_locked(self):
        response = self.client.get(self.url(self.simple, "permissions"))
        locked = {
            item["perm"].code: item["locked"]
            for group in response.context["permission_groups"] for item in group["items"]
        }
        self.assertFalse(locked["edit_users"])
        self.assertTrue(locked["grant_head"])

    def test_admin_still_grants_everything_below(self):
        self.client.force_login(self.admin)
        self.post(self.spec, "permissions", extra_permissions=self._ids("grant_head", "view_logs"))
        self.assertEqual(self._extra(self.spec), {"grant_head", "view_logs"})

    def test_role_needs_level_permissions_and_scope(self):
        fits = _role("fits", 20, scope="departments", perms=("view_requests",))
        more_rights = _role("more_rights", 20, scope="departments", perms=("view_requests", "view_logs"))
        wider = _role("wider", 20, scope="all", perms=("view_requests",))
        same_level = _role("same_level", 60, scope="departments")
        self.assertTrue(hierarchy.can_grant_role(self.hr, fits))
        for role in (more_rights, wider, same_level, Role.objects.get(code="admin")):
            self.assertFalse(hierarchy.can_grant_role(self.hr, role), role.code)

    def test_role_outside_own_rights_is_not_given_from_any_tab(self):
        more_rights = _role("more_rights", 20, perms=("view_logs",))
        plain = _user("plain", role=_role("plain", 5, scope="assigned"))
        for tab in ("profile", "permissions"):
            self.post(plain, tab, role=more_rights.pk)
            self.assertEqual(_fresh(plain).profile.role.code, "plain")

    def test_card_is_editable_only_with_every_right_the_person_has(self):
        self.hr.profile.role = _role("hr2", 60, scope="departments", perms=("view_users", "edit_users"))
        self.hr.profile.save()
        self.assertEqual(self.post(self.simple, first_name="Jan", role="").status_code, 403)
        self.hr.profile.role = self.hr_role
        self.hr.profile.save()
        self.assertEqual(self.post(self.simple, first_name="Jan").status_code, 302)
        fresh = _fresh(self.simple)
        self.assertEqual((fresh.first_name, fresh.profile.role.code), ("Jan", "simple"))

    def test_person_without_a_role_can_get_one(self):
        fits = _role("fits", 20, scope="departments", perms=("view_requests",))
        nobody = _user("nobody")
        self.post(nobody, role=fits.pk)
        self.assertEqual(_fresh(nobody).profile.role.code, "fits")

    def test_admin_gives_every_built_in_role_below(self):
        self.client.force_login(self.admin)
        for code in ("department_head", "auditor", "specialist"):
            self.post(self.spec, role=Role.objects.get(code=code).pk)
            self.assertEqual(_fresh(self.spec).profile.role.code, code)


class DepartmentRightsTests(PeopleBase):
    def setUp(self):
        super().setUp()
        self.dept = Department.objects.get(code="DEPARTMENT_1")
        self.hr = _user("hr", role=_role("hr", 60, perms=("view_users", "edit_users", "grant_head")))

    def _add(self, user):
        return self.client.post(
            reverse("admin:auth_user_add_department", args=[user.pk]), {"code": self.dept.code}
        ).status_code

    def _page(self, *users):
        return self.client.post(
            reverse("admin:zetom_department_change", args=[self.dept.pk]),
            {"name": self.dept.name, "users": [u.pk for u in users]},
        )

    def _codes(self, user):
        return _fresh(user).profile.departments

    def test_not_to_oneself_nor_the_same_step(self):
        peer = _user("peer", role=self.hr.profile.role)
        self.client.force_login(self.hr)
        self.assertEqual(self._add(self.hr), 403)
        self.assertEqual(self._add(peer), 403)
        self.assertEqual(self._add(self.spec), 200)
        self.assertEqual((self._codes(self.hr), self._codes(peer)), ([], []))
        self.assertEqual(self._codes(self.spec), [self.dept.code])

    def test_head_status_not_to_oneself(self):
        for user in (self.hr, self.head):
            user.profile.departments = [self.dept.code]
            user.profile.save()
        self.client.force_login(self.hr)

        def grant(user):
            return self.client.post(
                reverse("admin:auth_user_grant_head_department", args=[user.pk, self.dept.code])
            ).status_code

        self.assertEqual(grant(self.hr), 403)
        self.assertEqual(grant(self.head), 200)
        self.assertEqual(_fresh(self.hr).profile.head_of_departments, [])
        self.assertEqual(_fresh(self.head).profile.head_of_departments, [self.dept.code])

    def test_admin_and_superuser_set_their_own_department(self):
        self.assertEqual(self._add(self.admin), 200)
        self.assertEqual(self._add(self.admin2), 403)
        self.client.force_login(self.root)
        self.assertEqual(self._add(self.root), 200)

    def test_department_page_follows_the_same_rule(self):
        peer = _user("peer", role=self.hr.profile.role, departments=[self.dept.code])
        self.client.force_login(self.hr)
        self.assertEqual(self._page(self.hr, self.spec).status_code, 302)
        self.assertEqual(self._codes(self.hr), [])
        self.assertEqual(self._codes(peer), [self.dept.code])
        self.assertEqual(self._codes(self.spec), [self.dept.code])
        self._page()
        self.assertEqual(self._codes(self.spec), [])

    def test_department_page_shows_the_others_locked(self):
        self.client.force_login(self.hr)
        html = self.client.get(reverse("admin:zetom_department_change", args=[self.dept.pk])).content.decode()
        own = html.split(f'name="users" value="{self.hr.pk}"')[1].split(">")[0]
        below = html.split(f'name="users" value="{self.spec.pk}"')[1].split(">")[0]
        self.assertIn("disabled", own)
        self.assertNotIn("disabled", below)

    def test_new_department_does_not_take_the_editor(self):
        self.client.force_login(self.hr)
        self.client.post(reverse("admin:zetom_department_add"), {
            "name": "Nowy", "users": [self.hr.pk, self.spec.pk],
        })
        code = Department.objects.get(name="Nowy").code
        self.assertEqual(self._codes(self.hr), [])
        self.assertEqual(self._codes(self.spec), [code])

    def test_team_list_hides_people_above(self):
        for user in (self.admin, self.spec):
            user.profile.departments = [self.dept.code]
            user.profile.save()
        self.client.force_login(self.head)
        response = self.client.get(self.url(self.spec, "departments"))
        names = {m["full_name"] for d in response.context["my_departments"] for m in d["members"]}
        self.assertEqual(names, {"spec"})


class RawProfilePageTests(TestCase):
    def test_profile_has_no_admin_page_of_its_own(self):
        with self.assertRaises(NoReverseMatch):
            reverse("admin:users_userprofile_changelist")


class BuiltInRolesTests(TestCase):
    """The five built-in roles: what they are is fixed here on purpose."""

    def test_levels_scopes_and_permissions(self):
        roles = {
            r.code: (r.level, r.request_scope, set(r.permissions.values_list("code", flat=True)))
            for r in Role.objects.filter(is_system=True)
        }
        everything = set(Permission.objects.values_list("code", flat=True))
        specialist = {
            "view_requests", "edit_requests", "send_documents", "assign_requests", "request_review", "view_inbox",
            "view_clients", "edit_clients", "send_client_messages", "send_staff_messages",
        }
        self.assertEqual(roles, {
            "admin": (100, "all", everything),
            "all_seeing": (100, "all", set()),
            "auditor": (50, "all", {
                "view_users", "view_roles", "view_requests", "view_logs", "view_inbox", "view_notification_log",
                "view_email_log", "view_clients",
            }),
            "department_head": (50, "departments", (specialist - {"request_review"}) | {
                "view_users", "assign_tasks", "delete_requests", "view_logs", "change_request_status",
                "resolve_review", "manage_owners", "message_roles",
            }),
            "specialist": (10, "departments", specialist),
        })


class OwnPasswordTests(TestCase):
    def test_specialist_finds_the_page_and_needs_the_old_password(self):
        user = User.objects.create_user("own", "own@zetom.pl", "Old-pass-02", is_staff=True)
        user.profile.role = Role.objects.get(code="specialist")
        user.profile.save()
        self.client.force_login(user)
        url = reverse("admin:password_change")
        self.assertContains(self.client.get(reverse("admin:index")), f'href="{url}"')
        data = {"new_password1": "Brand-new-02", "new_password2": "Brand-new-02"}
        self.client.post(url, {"old_password": "wrong", **data})
        user.refresh_from_db()
        self.assertTrue(user.check_password("Old-pass-02"))
        self.client.post(url, {"old_password": "Old-pass-02", **data})
        user.refresh_from_db()
        self.assertTrue(user.check_password("Brand-new-02"))


class MoreRightsThanMineTests(PeopleBase):
    """Below by level, but holding something the editor lacks: read-only."""

    def setUp(self):
        super().setUp()
        self.manager_role = _role("hr", 50, scope="departments", perms=["view_users", "edit_users"])
        self.manager = _user("manager", role=self.manager_role)
        self.client.force_login(self.manager)

    def _password_changes(self, target):
        self.post(target, "security", new_password1="Tr0ub4dor-x9", new_password2="Tr0ub4dor-x9")
        return _fresh(target).check_password("Tr0ub4dor-x9")

    def test_account_with_an_extra_permission(self):
        plain = _user("plain", role=_role("helper", 10, scope="assigned", perms=["view_users"]))
        self.assertTrue(self._password_changes(plain))
        richer = _user("richer", role=plain.profile.role, extra=["manage_roles"])
        self.assertFalse(self._password_changes(richer))
        TOTPDevice.objects.create(user=richer, confirmed=True)
        self.client.post(reverse("admin:auth_user_changelist"), {"action": "reset_2fa", "_selected_action": [richer.pk]})
        self.assertTrue(TOTPDevice.objects.filter(user=richer).exists())

    def test_account_with_a_foreign_department(self):
        self.manager.profile.departments = ["DEPARTMENT_1"]
        self.manager.profile.save()
        role = _role("deptman", 10, scope="departments", perms=["view_users"])
        self.assertTrue(self._password_changes(_user("own", role=role, departments=["DEPARTMENT_1"])))
        self.assertFalse(self._password_changes(_user("foreign", role=role, departments=["DEPARTMENT_2"])))
        assigned = _role("assigned", 10, scope="assigned", perms=["view_users"])
        self.assertFalse(self._password_changes(_user("dormant", role=assigned, departments=["DEPARTMENT_2"])))

    def test_departments_to_give_are_the_ones_whose_requests_are_seen(self):
        head = _user("head2", "department_head", departments=["DEPARTMENT_1", "DEPARTMENT_2"])
        head.profile.head_of_departments = ["DEPARTMENT_1"]
        self.assertTrue(hierarchy.can_give_department(head, "DEPARTMENT_1"))
        self.assertFalse(hierarchy.can_give_department(head, "DEPARTMENT_2"))
        narrow = _user("narrow", role=_role("narrow", 50, scope="assigned"), departments=["DEPARTMENT_1"])
        self.assertFalse(hierarchy.can_give_department(narrow, "DEPARTMENT_1"))
        self.assertFalse(hierarchy.can_give_department(_user("norole", departments=["DEPARTMENT_1"]), "DEPARTMENT_1"))
        self.assertTrue(hierarchy.can_give_department(self.admin, "DEPARTMENT_2"))

    def test_account_that_sees_more_requests(self):
        watcher = _user("watcher", role=_role("watch", 10, scope="all", perms=["view_users"]))
        self.assertFalse(self._password_changes(watcher))


class CreatingPeopleTests(PeopleBase):
    """A new account gets only what its creator could give."""

    def setUp(self):
        super().setUp()
        self.manager = _user(
            "manager", role=_role("hr", 50, scope="departments", perms=["view_users", "edit_users", "edit_roles"]),
            departments=["DEPARTMENT_1"],
        )
        self.helper = _role("helper", 10, scope="departments", perms=["view_users"])
        self.client.force_login(self.manager)

    def _add(self, query="", departments=()):
        self.client.post(reverse("admin:auth_user_add") + query, {
            "username": "newbie", "email": "newbie@zetom.pl", "password": "Tr0ub4dor-x9",
            "password_confirm": "Tr0ub4dor-x9", "role": self.helper.pk, "departments": list(departments),
        })
        return User.objects.filter(username="newbie").first()

    def test_role_picked_in_the_form(self):
        self.assertEqual(self._add().profile.role, self.helper)

    def test_other_tab_does_not_leave_the_default_role(self):
        user = self._add("?tab=permissions")
        self.assertEqual(user.profile.role, self.helper)

    def test_default_role_is_not_given_without_the_right_to_give_roles(self):
        role = self.manager.profile.role
        role.permissions.remove(Permission.objects.get(code="edit_roles"))
        user = self._add()
        self.assertTrue(user is None or user.profile.role is None)

    def test_only_own_departments(self):
        user = self._add(departments=["DEPARTMENT_1", "DEPARTMENT_2"])
        self.assertTrue(user is None or user.profile.departments == ["DEPARTMENT_1"])

    def test_adding_a_department_on_the_card(self):
        user = self._add()
        url = reverse("admin:auth_user_add_department", args=[user.pk])
        self.assertEqual(self.client.post(url, {"code": "DEPARTMENT_2"}).status_code, 403)
        self.assertEqual(self.client.post(url, {"code": "DEPARTMENT_1"}).status_code, 200)
        self.assertEqual(_fresh(user).profile.departments, ["DEPARTMENT_1"])
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(url, {"code": "DEPARTMENT_2"}).status_code, 200)
