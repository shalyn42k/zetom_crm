from django.contrib import admin
from django.contrib.auth import get_user_model
from django.utils.html import format_html_join
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin

from crm.users.models import UserProfile
from crm.users.services.hierarchy import can_give_department, can_set_departments, visible_users_for
from crm.users.utils import user_has_perm
from crm.zetom.forms import DepartmentForm
from crm.zetom.models import Department

# Every UserProfile list that may hold a department code. main_ and head_of_
# must stay subsets of departments (UserProfile.clean), so un-assigning a
# person has to strip the code from all three.
_PROFILE_DEPT_FIELDS = ("departments", "main_departments", "head_of_departments")

@admin.register(Department)
class DepartmentAdmin(UnfoldModelAdmin):
    form = DepartmentForm
    list_display = ("name", "members_count")
    fields = ("name", "users")

    class Media:
        css = {"all": ("zetom/css/department_members.css",)}

    @admin.display(description=_("People"))
    def members_count(self, obj):
        return UserProfile.objects.filter(departments__contains=[obj.code]).count()

    # claude — someone who may only view (e.g. a department head with
    # view_users) got the form-only "users" field as "-". Show the names.
    def get_fields(self, request, obj=None):
        if obj is not None and not self.has_change_permission(request, obj):
            return ("name", "members_display")
        return super().get_fields(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and not self.has_change_permission(request, obj):
            return ("name", "members_display")
        return super().get_readonly_fields(request, obj)

    # claude — members_display gets only the object, not the request, so the
    # people this viewer may see (the ladder) are picked here, where the
    # request is known, and kept on the object for this one page.
    def get_object(self, request, object_id, from_field=None):
        obj = super().get_object(request, object_id, from_field)
        if obj is not None:
            users = get_user_model().objects.filter(profile__departments__contains=[obj.code])
            obj.visible_members = list(
                visible_users_for(request.user, users).order_by("first_name", "last_name", "username")
            )
        return obj

    @admin.display(description=_("Users"))
    def members_display(self, obj):
        members = getattr(obj, "visible_members", [])
        if not members:
            return "—"
        return format_html_join("", "<div>{}</div>", ((u.get_full_name() or u.username,) for u in members))

    # claude — the ladder: only people on your step or below are offered.
    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        form.editor = request.user
        return form

    # claude — same RBAC gates as the Users admin (the sidebar link is shown
    # on view_users); without them only superusers got past Django's model
    # perms, which nobody is granted. Delete is superuser-only: requests and
    # profiles keep the code, so a deleted department would show as a raw
    # DEPARTMENT_<id>.
    def has_module_permission(self, request):
        return user_has_perm(request.user, "view_users")

    def has_view_permission(self, request, obj=None):
        return user_has_perm(request.user, "view_users")

    def has_add_permission(self, request):
        return user_has_perm(request.user, "edit_users")

    def has_change_permission(self, request, obj=None):
        return user_has_perm(request.user, "edit_users")

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def save_model(self, request, obj, form, change):
        # Saves the department first: a new one only gets its code here.
        super().save_model(request, obj, form, change)
        # claude — only people the editor may act on; whatever was sent about
        # the others (their boxes are locked on the page) is ignored.
        shown = form.fields["users"].queryset
        allowed = {user.pk for user in shown if can_set_departments(request.user, user)}
        users = [user for user in form.cleaned_data["users"] if user.pk in allowed]

        # Assign: add the code to everyone ticked who doesn't have it yet.
        skipped = False
        may_add = can_give_department(request.user, obj.code)
        for user in users:
            profile = user.profile
            if obj.code in profile.departments:
                continue
            if not may_add:
                skipped = True
            else:
                profile.departments.append(obj.code)
                profile.save(update_fields=["departments"])

        if skipped:
            self.message_user(
                request, _("You can add people only to departments whose requests you see; nobody new was added."), level="warning",
            )

        # Un-assign: drop the code from everyone who has it but was unticked.
        for profile in UserProfile.objects.filter(departments__contains=[obj.code], user__in=allowed):
            if profile.user in users:
                continue
            for field in _PROFILE_DEPT_FIELDS:
                codes = getattr(profile, field)
                if obj.code in codes:
                    codes.remove(obj.code)
            profile.save(update_fields=list(_PROFILE_DEPT_FIELDS))
