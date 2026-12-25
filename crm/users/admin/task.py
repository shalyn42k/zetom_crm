# claude — item 13: "Zadania". A manager (assign_tasks) gives a task to
# someone on their step of the ladder or below; the employee sees their own
# tasks here, on the dashboard and in the activity calendar, and marks them
# done. Rules live in crm.users.services.tasks.
from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from unfold.admin import ModelAdmin as UnfoldModelAdmin

from crm.users.models import Task
from crm.users.services import tasks as task_service
from crm.zetom.models import RequestMain
from crm.zetom.services.visibility import visible_requests_for


class TaskForm(forms.ModelForm):
    giver = None

    class Meta:
        model = Task
        fields = ("title", "assigned_to", "due_date", "request", "description")
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        giver = self.giver
        # read-only view (the assignee): no editable fields in the form
        if giver is not None and "assigned_to" in self.fields:
            self.fields["assigned_to"].queryset = task_service.assignee_choices(giver)
            self.fields["assigned_to"].label_from_instance = lambda u: u.get_full_name() or u.username
            self.fields["request"].queryset = visible_requests_for(giver, RequestMain.objects.all()).order_by("-pk")
            self.fields["request"].required = False

    def clean_assigned_to(self):
        person = self.cleaned_data["assigned_to"]
        try:
            task_service.check_can_give(self.giver, person)
        except (PermissionDenied, ValidationError) as exc:
            raise forms.ValidationError(getattr(exc, "messages", [str(exc)])) from exc
        return person


@admin.register(Task)
class TaskAdmin(UnfoldModelAdmin):
    form = TaskForm
    list_display = ("title", "assignee_display", "due_display", "request", "status_display", "giver_display")
    list_filter = ("status",)
    search_fields = ("title", "description")
    readonly_fields = ("created_by", "status", "created_at", "done_at")

    # ---- access ------------------------------------------------------------
    def get_queryset(self, request):
        return task_service.tasks_for(request.user)

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_add_permission(self, request):
        return task_service.can_give_tasks(request.user)

    def has_change_permission(self, request, obj=None):
        if obj is None:
            return task_service.can_give_tasks(request.user)
        return task_service.can_edit(request.user, obj)

    def has_delete_permission(self, request, obj=None):
        return self.has_change_permission(request, obj)

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        form.giver = request.user
        return form

    def save_model(self, request, obj, form, change):
        is_new = obj.pk is None
        reassigned = change and "assigned_to" in form.changed_data
        if is_new:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        if is_new or reassigned:
            task_service.notify_assignee(obj, request.user)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, object_id)
        extra_context = {**(extra_context or {}),
                         "can_mark_done": obj is not None and task_service.can_mark_done(request.user, obj)}
        return super().change_view(request, object_id, form_url, extra_context)

    # ---- done / reopen -----------------------------------------------------
    def get_urls(self):
        return [
            path("<int:pk>/done/", self.admin_site.admin_view(self.done_view), name="users_task_done"),
        ] + super().get_urls()

    def done_view(self, request, pk):
        if request.method != "POST":
            return redirect("admin:users_task_changelist")
        task = get_object_or_404(self.get_queryset(request), pk=pk)
        done = request.POST.get("done", "1") == "1"
        try:
            task_service.set_done(task, request.user, done=done)
        except PermissionDenied:
            return HttpResponseForbidden(_("You don't have permission for this action."))
        # claude — the dashboard says it in its own bar, with "Undo"
        if "quiet" not in request.POST:
            messages.success(request, _("Task marked as done.") if done else _("Task reopened."))
        next_url = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            next_url = reverse("admin:users_task_changelist")
        return redirect(next_url)

    # ---- columns -----------------------------------------------------------
    @admin.display(description=_("For whom"), ordering="assigned_to__first_name")
    def assignee_display(self, obj):
        return obj.assigned_to.get_full_name() or obj.assigned_to.username

    @admin.display(description=_("Given by"))
    def giver_display(self, obj):
        return (obj.created_by.get_full_name() or obj.created_by.username) if obj.created_by else "—"

    @admin.display(description=_("Due date"), ordering="due_date")
    def due_display(self, obj):
        if not obj.due_date:
            return "—"
        text = obj.due_date.strftime("%d.%m.%Y")
        if obj.is_overdue:
            return format_html('<strong style="color:#dc2626">{}</strong>', text)
        return text

    @admin.display(description=_("Status"), ordering="status")
    def status_display(self, obj):
        return obj.get_status_display()

    def get_list_display(self, request):
        # claude — the "Done" button needs the viewer; bound per request
        # rather than stored on this (shared) ModelAdmin instance.
        def done_button(obj):
            if not task_service.can_mark_done(request.user, obj):
                return ""
            done = obj.status == Task.Status.OPEN
            # the list sits inside Django's changelist <form> (which carries
            # the CSRF token), so the button re-targets that form instead of
            # nesting a second one
            return format_html(
                '<button type="submit" formaction="{}" formmethod="post" name="done" value="{}" '
                'class="border border-base-200 dark:border-base-700 rounded-default px-2 py-1 text-xs">{}</button>',
                reverse("admin:users_task_done", args=[obj.pk]),
                "1" if done else "0",
                _("Done") if done else _("Reopen"),
            )

        done_button.short_description = ""
        return (*self.list_display, done_button)
