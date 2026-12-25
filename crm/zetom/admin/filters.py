# claude — list filters shared by the request lists.
from datetime import date

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

from crm.users.services.hierarchy import pickable_users_for
from crm.zetom.models import department_choices
from crm.zetom.services.request_periods import (
    in_week,
    late_condition,
    week_starts,
    with_closed,
    with_received,
)
from crm.zetom.services.request_stage import OPEN_REQUEST, Stage, with_stage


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


# claude
class DepartmentFilter(admin.SimpleListFilter):
    """Only the departments of the requests the viewer sees; with one there is
    nothing to choose."""

    title = _("Department")
    parameter_name = "dzial"

    def lookups(self, request, model_admin):
        visible = model_admin.get_queryset(request).order_by()
        used = {code for codes in visible.values_list("departments", flat=True) for code in codes or []}
        found = [(code, label) for code, label in department_choices() if code in used]
        return found if len(found) > 1 else []

    def queryset(self, request, queryset):
        return queryset.filter(departments__contains=[self.value()]) if self.value() else queryset


# claude — the filters below open the list behind a chart of the dashboard:
# the number on the chart is the number of rows. An unknown value shows nothing.
class StageFilter(admin.SimpleListFilter):
    title = _("Stage")
    parameter_name = "etap"

    def lookups(self, request, model_admin):
        return Stage.choices

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        return with_stage(queryset.filter(status__in=OPEN_REQUEST)).filter(stage=self.value())


# claude
class OpenFilter(admin.SimpleListFilter):
    title = _("Open or late")
    parameter_name = "stan"
    OPEN, LATE = "otwarte", "po-terminie"

    def lookups(self, request, model_admin):
        return [(self.OPEN, _("Open")), (self.LATE, _("Open and late"))]

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        queryset = queryset.filter(status__in=OPEN_REQUEST)
        if self.value() == self.OPEN:
            return queryset
        return queryset.filter(late_condition()) if self.value() == self.LATE else queryset.none()


# claude
class _WeekFilter(admin.SimpleListFilter):
    def lookups(self, request, model_admin):
        return [(day.isoformat(), _("week from %(day)s") % {"day": f"{day:%d.%m.%Y}"}) for day in reversed(week_starts())]

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        try:
            monday = date.fromisoformat(self.value())
            return self.of_week(queryset, monday)
        except (ValueError, OverflowError):
            return queryset.none()


# claude
class ReceivedWeekFilter(_WeekFilter):
    title = _("Received")
    parameter_name = "przyjete"

    def of_week(self, queryset, monday):
        return in_week(with_received(queryset), "received_at", monday)


# claude
class ClosedWeekFilter(_WeekFilter):
    title = _("Closed")
    parameter_name = "zamkniete"

    def of_week(self, queryset, monday):
        return in_week(with_closed(queryset), "closed_at", monday)
