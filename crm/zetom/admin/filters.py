# claude — list filters shared by the request lists.
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

from crm.users.services.hierarchy import pickable_users_for


class AssigneeFilter(admin.SimpleListFilter):
    """Pick an employee and see the requests they work on (item 11).

    Only people assigned to requests the viewer can already see are listed,
    so the filter reveals nobody new. "Me" and "Unassigned" come first."""

    title = _("Assigned to")
    parameter_name = "przypisany"
    ME, NOBODY = "me", "none"

    def lookups(self, request, model_admin):
        visible = model_admin.get_queryset(request)
        people = (
            pickable_users_for(request.user, get_user_model().objects.all())
            .filter(pk__in=visible.filter(assigned_to__isnull=False).values("assigned_to"))
            .exclude(pk=request.user.pk)
            .order_by("first_name", "last_name", "username")
        )
        return [
            (self.ME, _("Me")),
            (self.NOBODY, _("Unassigned")),
            *((str(u.pk), u.get_full_name() or u.username) for u in people),
        ]

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset
        if value == self.ME:
            return queryset.filter(assigned_to=request.user).distinct()
        if value == self.NOBODY:
            return queryset.filter(assigned_to__isnull=True)
        if value.isdecimal():
            return queryset.filter(assigned_to__pk=int(value)).distinct()
        return queryset.none()
