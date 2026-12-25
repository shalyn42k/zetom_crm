# claude
"""Parts of the dashboard and the day page that the browser asks for later:
another month, a search for a request, a reminder or a task added to a day."""

from datetime import datetime

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import (
    HttpResponseBadRequest,
    HttpResponseForbidden,
    HttpResponseNotAllowed,
    JsonResponse,
)
from django.shortcuts import render
from django.urls import path
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from crm.clients.services import readable_requests_for
from crm.users.models import Task
from crm.users.services import tasks as task_service
from crm.users.utils import user_has_perm
from crm.zetom.models import StepNote
from crm.zetom.services.step_notes import create_step_note
from crm.zetom.window_answer import window_answer

from .card_requests import card_requests_for
from .dashboard_page import month, month_of
from .reminder_actions import back

FOUND = 12
_NO_RIGHT = _("You don't have permission for this action.")


# claude
class DayAddForm(forms.Form):
    kind = forms.ChoiceField(choices=[("reminder", ""), ("task", "")])
    title = forms.CharField(max_length=200)
    day = forms.DateField(input_formats=["%Y-%m-%d"])
    time = forms.TimeField(input_formats=["%H:%M"], required=False)
    request = forms.IntegerField(required=False, min_value=1)
    person = forms.IntegerField(required=False, min_value=1)


def _requests(user):
    return readable_requests_for(user, card_requests_for(user))


# claude
class DayActionsMixin:
    def get_urls(self):
        view = self.admin_site.admin_view
        return [
            path(
                "dashboard-month/",
                view(self.dashboard_month),
                name="zetom_dashboard_month",
            ),
            path("day-requests/", view(self.day_requests), name="zetom_day_requests"),
            path("day-add/", view(self.day_add), name="zetom_day_add"),
        ] + super().get_urls()

    def dashboard_month(self, request):
        if not user_has_perm(request.user, "view_requests"):
            raise PermissionDenied
        first = month_of(request.GET.get("month"))
        raw = request.GET.get("day")
        try:
            selected = datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
        except ValueError:
            first = None
        if first is None:
            return HttpResponseBadRequest(_("Invalid date."))
        return render(
            request,
            "admin/zetom/dashboard/_month.html",
            {"month": month(request, first, selected)},
        )

    # claude — requests to hang a reminder or a task on, the newest first
    def day_requests(self, request):
        words = request.GET.get("q", "").strip()[:100]
        found = _requests(request.user)
        if words:
            number = words.rsplit("-", 1)[-1]
            match = Q()
            for word in words.split():  # "Jan Kowalski" and "Kowalski Acme"
                match &= (
                    Q(company_name__icontains=word)
                    | Q(first_name__icontains=word)
                    | Q(last_name__icontains=word)
                )
            if number.isdecimal() and len(number) < 10:
                match |= Q(pk=int(number))
            found = found.filter(match)
        return JsonResponse(
            {
                "requests": [
                    {
                        "id": r.pk,
                        "name": str(r),
                        "code": f"REQ-{r.created_at.year}-{r.pk:04d}",
                    }
                    for r in found.order_by("-pk")[:FOUND]
                ]
            }
        )

    @window_answer
    def day_add(self, request):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        form = DayAddForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Fill in what has to be done and the day."))
            return back(request)
        data, target = form.cleaned_data, None
        if data["request"]:
            target = _requests(request.user).filter(pk=data["request"]).first()
            if target is None:
                return HttpResponseForbidden(_NO_RIGHT)
        add = self._add_task if data["kind"] == "task" else self._add_reminder
        try:
            add(request, data, target)
        except PermissionDenied:
            return HttpResponseForbidden(_NO_RIGHT)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return back(request)

    def _add_reminder(self, request, data, target):
        if not user_has_perm(request.user, "edit_requests"):
            raise PermissionDenied
        if target is None:
            raise ValidationError(_("Choose a request from the list"))
        if data["time"] is None:
            raise ValidationError(_("Pick a date and a time."))
        when = timezone.make_aware(datetime.combine(data["day"], data["time"]))
        if when <= timezone.now():
            raise ValidationError(_("Pick a time that has not passed yet."))
        create_step_note(
            author=request.user,
            kind=StepNote.Kind.REMINDER,
            action=data["title"],
            target=target,
            next_contact_at=when,
            notify=StepNote.Notify.SELF,
        )
        messages.success(request, _("The reminder was saved."))

    def _add_task(self, request, data, target):
        user = request.user
        if not task_service.can_give_tasks(user):
            raise PermissionDenied
        person = task_service.assignee_choices(user).filter(pk=data["person"]).first()
        if person is None:
            raise ValidationError(_("Choose a person from the list"))
        if data["day"] < timezone.localdate():
            raise ValidationError(_("Choose today or a later day"))
        task_service.check_can_give(user, person)
        task = Task.objects.create(
            title=data["title"],
            assigned_to=person,
            created_by=user,
            due_date=data["day"],
            request=target,
        )
        task_service.notify_assignee(task, user)
        messages.success(
            request,
            _("Task given to: %(person)s")
            % {"person": person.get_full_name() or person.username},
        )
