from django import forms
from django.contrib import admin, messages
from django.utils.html import format_html, format_html_join
from django.utils.text import slugify
from django.utils.translation import gettext, gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin

from crm.users.models import Permission, Role
from crm.users.services.hierarchy import user_level
from crm.users.utils import user_has_perm


class _PermissionChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return gettext(obj.name)


class RoleForm(forms.ModelForm):
    """claude — item 9: a role made in the admin — name, level on the ladder,
    which requests it sees and the permissions as checkboxes. Nobody can
    create a role above their own level or with permissions they don't have
    themselves (``editor`` is set by AdminRole.get_form)."""

    editor = None

    permissions = _PermissionChoice(
        queryset=Permission.objects.order_by("name"),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label=_("Permissions"),
    )

    class Meta:
        model = Role
        fields = ("name", "level", "request_scope", "permissions")

    def clean_level(self):
        level = self.cleaned_data["level"]
        editor = self.editor
        if editor is not None and not editor.is_superuser and level >= user_level(editor):
            raise forms.ValidationError(
                _("The role must be below your own level (%(level)s).") % {"level": user_level(editor)}
            )
        return level

    # Broader scope = sees more requests.
    _SCOPE_WIDTH = {Role.RequestScope.ASSIGNED: 0, Role.RequestScope.DEPARTMENTS: 1, Role.RequestScope.ALL: 2}

    def clean_request_scope(self):
        scope = self.cleaned_data["request_scope"]
        editor = self.editor
        if editor is not None and not editor.is_superuser:
            profile = getattr(editor, "profile", None)
            own_role = getattr(profile, "role", None) if profile else None
            own = own_role.request_scope if own_role else Role.RequestScope.ASSIGNED
            if self._SCOPE_WIDTH[scope] > self._SCOPE_WIDTH[own]:
                raise forms.ValidationError(
                    _("The role can't see more requests than you do (%(scope)s).")
                    % {"scope": Role.RequestScope(own).label}
                )
        return scope

    def clean_permissions(self):
        perms = self.cleaned_data["permissions"]
        editor = self.editor
        if editor is not None and not editor.is_superuser:
            own = set(editor.profile.permission_codes())
            extra = sorted(gettext(p.name) for p in perms if p.code not in own)
            if extra:
                raise forms.ValidationError(
                    _("You can't give permissions you don't have yourself: %(names)s") % {"names": ", ".join(extra)}
                )
        return perms

    def save(self, commit=True):
        role = super().save(commit=False)
        if not role.code:
            base = "custom_" + (slugify(role.name).replace("-", "_") or "role")
            code, n = base[:45], 2
            while Role.objects.filter(code=code).exists():
                code, n = f"{base[:42]}_{n}", n + 1
            role.code = code
        role.is_system = False
        if commit:
            role.save()
            self.save_m2m()
        return role


@admin.register(Role)
class AdminRole(UnfoldModelAdmin):
    # claude — Fix-round: the list used to show only code/name, so the one
    # question this page actually exists to answer — "what can this role
    # do" — needed a click into a change form that's disabled anyway
    # (has_change_permission is False; rows aren't even links, see
    # get_list_display_links below). permissions_display renders each
    # role's Permission set right in the row.
    #
    # claude — "name" (plain field in list_display) swapped for
    # name_display: Django admin renders a raw list_display field value
    # as-is, with no translation step, so Role.name (English text stored
    # in the DB, same drift issue the RBAC-sync fix just addressed)
    # rendered in English regardless of the active UI language. Same root
    # cause fixed for permissions_display below.
    #
    # claude — dropped "code" from the list per request: the raw internal
    # identifier ("admin", "department_head", ...) isn't meaningful to the
    # people who actually read this page, name_display already carries the
    # human-readable name.
    list_display = ("name_display", "level", "scope_display", "permissions_display")
    ordering = ("-level", "name")

    def has_view_permission(self, request, obj=None):
        return user_has_perm(request.user, "view_roles")

    # claude — item 9: roles made in the admin can be created / edited /
    # deleted with ``manage_roles``; the built-in ones stay read-only (they
    # are rewritten from crm.users.signals on every migrate). A role only
    # below the editor's own level; a role still given to someone can't go.
    form = RoleForm

    def _can_manage(self, request, obj=None):
        if not user_has_perm(request.user, "manage_roles"):
            return False
        if obj is None:
            return True
        if obj.is_system:
            return False
        return request.user.is_superuser or obj.level < user_level(request.user)

    def has_change_permission(self, request, obj=None):
        return self._can_manage(request, obj)

    def has_add_permission(self, request):
        return self._can_manage(request)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.userprofile_set.exists():
            return False
        return self._can_manage(request, obj)

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        form.editor = request.user
        return form

    def get_list_display_links(self, request, list_display):
        if user_has_perm(request.user, "manage_roles"):
            return ("name_display",)
        return None

    def change_view(self, request, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, object_id)
        if obj is not None and obj.is_system and request.method == "GET":
            messages.info(request, _("Built-in role: it can't be changed here. Create your own role instead."))
        return super().change_view(request, object_id, form_url, extra_context)

    def get_queryset(self, request):
        # claude — avoids one .permissions query per row (N+1) for
        # permissions_display below.
        return super().get_queryset(request).prefetch_related("permissions")

    @admin.display(description=_("Visible requests"))
    def scope_display(self, obj):
        if obj.is_system:
            return {
                "specialist": _("Requests of own departments and assigned to them"),
                "department_head": _("Requests of headed departments and assigned to them"),
            }.get(obj.code, _("All requests"))
        return obj.get_request_scope_display()

    @admin.display(description=_("Name"), ordering="name")
    def name_display(self, obj):
        return gettext(obj.name)

    # claude — Fix-round: first attempt styled the chips with an explicit
    # light-mode background + a `dark:!bg-...` Tailwind class for dark
    # mode. Dropped that — Tailwind's CSS here is a precompiled bundle
    # built by scanning template/source files for literal class strings;
    # a class only assembled at runtime inside format_html (never written
    # out anywhere the scanner reads) has no matching rule in that bundle
    # and silently does nothing (this bit twice already this session, see
    # the company_card.css fix-round commits — not guessing again).
    # `color: inherit` + a translucent neutral background sidesteps the
    # whole light/dark-token question: no CSS variable lookup, no
    # Tailwind class, reads fine on both surfaces without a dark-mode
    # branch to get wrong.
    @admin.display(description=_("Permissions"))
    def permissions_display(self, obj):
        # claude — p.name is plain DB text (English); format_html is Python
        # code, not a template, so it never ran through {% trans %} and
        # these chips rendered in English regardless of active locale.
        names = sorted(gettext(p.name) for p in obj.permissions.all())
        if not names:
            return "—"
        return format_html(
            '<div style="display:flex;flex-wrap:wrap;gap:4px 6px;max-width:520px">{}</div>',
            format_html_join(
                "",
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;'
                'font-size:0.75rem;line-height:1.6;background:rgba(127,127,127,.18);'
                'color:inherit">{}</span>',
                ((name,) for name in names),
            ),
        )
