# claude
"""A reminder closed or moved from the dashboard and the day page, outside the
card of its request. The rights are the ones of that card."""

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponseForbidden, HttpResponseNotAllowed
from django.shortcuts import redirect
from django.urls import path
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _

from crm.clients.services import readable_requests_for
from crm.notification.models import EmailNotification, EmailStatus
from crm.users.utils import user_has_perm
from crm.zetom.models import RequestMain, StepNote
from crm.zetom.services.per_req_perms import is_on_documents_team
from crm.zetom.services.request_periods import DOCUMENTS
from crm.zetom.services.step_notes import mark_reminder_done, move_reminder
from crm.zetom.window_answer import REFUSED, window_answer

from .card_requests import card_requests_for

_NO_RIGHT = _("You don't have permission for this action.")


# claude
class MoveReminderForm(forms.Form):
    when = forms.DateTimeField(input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"])


# claude — the note, if this user may change the card it is on; 404 when the
# user does not see it at all
def _reminder(user, pk):
    note = StepNote.objects.filter(pk=pk, kind=StepNote.Kind.REMINDER).first()
    target = note.target if note else None
    if not isinstance(target, (RequestMain, *DOCUMENTS)):
        raise Http404
    parent = target if isinstance(target, RequestMain) else target.from_main
    if (
        parent is None
        or not readable_requests_for(user, card_requests_for(user))
        .filter(pk=parent.pk)
        .exists()
    ):
        raise Http404
    allowed = user_has_perm(user, "edit_requests") and (
        isinstance(target, RequestMain) or is_on_documents_team(user, parent)
    )
    return note if allowed else None


# claude — the scheduler closes a letter at the moment it mails it. One ticked
# off before its time is stamped too, but later than it was closed.
def _letter_is_sent(note):
    sent = note.reminder_sent_at
    return (
        note.notify == StepNote.Notify.CLIENT
        and sent is not None
        and (note.done_at is None or note.done_at >= sent)
    )


# claude — stamped by the scheduler, then refused by the mail server
def _letter_failed(note):
    last = (
        EmailNotification.objects.filter(payload__step_note_id=note.pk)
        .order_by("-pk")
        .first()
    )
    return last is not None and last.status == EmailStatus.FAILED


def back(request):
    url = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(url)
    return redirect("admin:index")


# claude
class ReminderActionsMixin:
    def get_urls(self):
        view = self.admin_site.admin_view
        return [
            path(
                "reminder/<int:note_pk>/done/",
                view(self.reminder_done),
                name="zetom_reminder_done",
            ),
            path(
                "reminder/<int:note_pk>/move/",
                view(self.reminder_move),
                name="zetom_reminder_move",
            ),
        ] + super().get_urls()

    @window_answer
    def reminder_done(self, request, note_pk):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        note = _reminder(request.user, note_pk)
        if note is None:
            return HttpResponseForbidden(_NO_RIGHT)
        with transaction.atomic():  # the scheduler may be mailing it right now
            note = StepNote.objects.select_for_update().get(pk=note.pk)
            sent = _letter_is_sent(note)
            letter = note.notify == StepNote.Notify.CLIENT and note.done_at is None
            # a letter to the client is not called off in silence
            silent = letter and not sent and request.POST.get("no_letter") != "1"
            if not silent:
                mark_reminder_done(note, request.user)
        if silent:
            messages.warning(
                request,
                _(
                    "This reminder sends an e-mail to the client. Confirm that the e-mail is not to be sent."
                ),
                extra_tags=REFUSED,
            )
            return back(request)
        if sent:
            if _letter_failed(note):
                text = _(
                    "The e-mail to the client could not be sent: the mail server refused it. The reminder is closed, write to the client yourself."
                )
            else:
                text = _(
                    "The e-mail to the client was already sent, so it cannot be called off. The reminder is closed."
                )
            messages.warning(request, text, extra_tags=REFUSED)
            return back(request)
        messages.success(request, _("Reminder closed."))
        return back(request)

    @window_answer
    def reminder_move(self, request, note_pk):
        if request.method != "POST":
            return HttpResponseNotAllowed(["POST"])
        note = _reminder(request.user, note_pk)
        if note is None or (
            note.notify == StepNote.Notify.CLIENT
            and not user_has_perm(request.user, "send_client_messages")
        ):
            return HttpResponseForbidden(_NO_RIGHT)
        form = MoveReminderForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Pick a date and a time."))
            return back(request)
        try:
            move_reminder(note, form.cleaned_data["when"])
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, _("The reminder was moved."))
        return back(request)
