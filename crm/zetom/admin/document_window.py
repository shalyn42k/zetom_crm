# claude
"""The document window shared by Oferta / Zlecenie / Wniosek admins.

Layout (templates/admin/zetom/shared/document_change_form.html): the form,
or the same data to read, on the left with the team's files under it, the
sheet on the right.

Every action leaves a trace where the project already keeps one: files and
created document versions list who and when, reminders go to the work log
(Dziennik kontaktów), mark-done/delete to the request history.

The document text itself is a placeholder until the real templates arrive;
"Create document" saves the current sheet as a PDF in the files list.
"""
import base64
import json
import logging
from datetime import date, timedelta
from email.mime.image import MIMEImage

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.utils import flatten_fieldsets
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.validators import validate_email
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils import timezone, translation
from django.utils.text import capfirst, slugify
from django.utils.translation import gettext_lazy as _

from crm.notification.services import mail_service
from crm.notification.services.request_mail import (
    DOCUMENT_TO_CLIENT_TEMPLATE,
    document_code,
    on_its_way,
)
from crm.status_manager.services.status_service import handle_child_change
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.users.utils import user_has_perm
from crm.zetom.models import RequestAttachment, StepNote
from crm.zetom.services.per_req_perms import (
    DOCUMENTS_CLOSED_TEXT,
    documents_closed,
)
from crm.zetom.services.reminder_targets import client_email_choices
from crm.zetom.services.status_orchestration import lock_request_of
from crm.zetom.services.uploads import upload_errors
from crm.zetom.window_answer import REFUSED, window_answer

logger = logging.getLogger(__name__)

DOCUMENT_TITLES = {
    "Oferta": _("Offer"),
    "Zlecenie": _("Order"),
    "Wniosek": _("Application"),
}

# claude — what document_form.js says
SCRIPT_WORDS = {
    "removed": _("Removed:"),
    "undo": _("Undo"),
    "unnamed": _("no name yet"),
    "name_first": _("Enter a name first."),
    "pasted": _("Items pasted:"),
    "items": _("offer items"),
    "price": _("price of item"),
    "calendar": _("Calendar"),
}

# claude — signer's name / department / phone, one place for the sheet's
# "Sprawę prowadzi" line, its signature and the mail signature.
def signer_lines(user):
    from crm.zetom.models import department_choices

    if not user:
        return {"name": "", "department": "", "phone": settings.COMPANY_SIGNATURE.get("phone", "")}
    profile = getattr(user, "profile", None)
    codes = (profile.main_departments or profile.departments) if profile else []
    labels = dict(department_choices())
    return {
        "name": user.get_full_name() or user.get_username(),
        "department": ", ".join(str(labels.get(c, c)) for c in codes),
        "phone": settings.COMPANY_SIGNATURE.get("phone", ""),
    }


def document_context(obj, user):
    """What the paper (preview, print page, saved version) renders. Kept
    free of request state so all three can never disagree."""
    kind = type(obj).__name__
    parent = getattr(obj, "from_main", None)
    signer = obj.current_assignees.first() if obj.pk else None
    signer = signer or user
    return {
        "doc": obj,
        "kind": kind,
        "doc_title": DOCUMENT_TITLES.get(kind, kind),
        "doc_code": document_code(obj) if obj.pk else "",
        "doc_date": timezone.localtime(obj.created_at) if obj.created_at else timezone.localtime(),
        "parent": parent,
        "signer_name": (signer.get_full_name() or signer.get_username()) if signer else "",
        # claude — signer lines and company details for the offer sheet (OF-01)
        "signer": signer_lines(signer),
        "company": settings.COMPANY_SIGNATURE,
        # claude — channel code -> Polish phrase, for the live preview of the offer
        "inquiry_phrases_json": json.dumps(getattr(type(obj), "INQUIRY_PHRASES_PL", {}), ensure_ascii=False),
    }


# claude — the client data copied onto a document. Changing any of them on
# the document needs a note of where the new data came from (a contact-log
# entry), asked for by the "Skąd te dane?" dialog on save.
CLIENT_FIELDS = ("first_name", "last_name", "company_name", "company_nip", "email", "phone")


def _send_subject(obj, paper):
    number = getattr(obj, "offer_number", "") or paper["doc_code"]
    return f"{paper['doc_title']} {number} — ZETOM"


# Default mail text — Polish (the client's language), worded like the mails
# ZETOM staff send by hand. The signature is added below it on sending, so it
# is not part of the editable text.
_SEND_MESSAGES = {
    "Oferta": (
        "Dzień dobry.\n\nW załączniku umieściłem ofertę cenową {number} na wykonanie wzorcowania "
        "przyrządu pomiarowego wyszczególnionego w zapytaniu ofertowym."
    ),
    "Zlecenie": "Dzień dobry.\n\nW załączniku umieściłem zlecenie {number}.",
    "Wniosek": "Dzień dobry.\n\nW załączniku umieściłem wniosek {number}.",
}


def _send_message(obj, paper):
    number = getattr(obj, "offer_number", "") or paper["doc_code"]
    text = _SEND_MESSAGES.get(type(obj).__name__, "Dzień dobry.\n\nW załączniku umieściłem dokument {number}.")
    return text.format(number=number)


def signature(user):
    """The sender's mail signature: their own lines from the user profile,
    the company's from settings.COMPANY_SIGNATURE."""
    profile = getattr(user, "profile", None)
    lines = signer_lines(user)
    return {
        **settings.COMPANY_SIGNATURE,
        "name": lines["name"],
        "job_title": (profile.job_title or "") if profile else "",
        "department": lines["department"],
        "email": user.email,
    }


def signature_text(sig):
    lines = [sig["name"], sig["job_title"], "", sig["company"], sig["department"]]
    if sig.get("phone"):
        lines.append(f"tel. {sig['phone']}")
    if sig["email"]:
        lines.append(f"e-mail: {sig['email']}")
    lines += [sig["www"], sig["address"]]
    return "\n".join(line for i, line in enumerate(lines) if line or i == 2)


def _logo_png():
    from django.contrib.staticfiles import finders

    path = finders.find("img/logo_mail.png")
    if not path:
        return b""
    with open(path, "rb") as f:
        return f.read()


def standalone_sheet(paper):
    """The document as one .html file that opens anywhere: inlined CSS and
    the logo as a data: URI (the mail attachment and saved versions)."""
    logo = _logo_png()
    with translation.override(settings.CLIENT_EMAIL_LANGUAGE):
        return render_to_string("admin/zetom/shared/document_standalone.html", {
            **paper,
            "email_css": email_css(),
            "logo_url": f"data:image/png;base64,{base64.b64encode(logo).decode()}" if logo else "",
        })


# claude — the document as a PDF: what "Create document" saves to the files
# and what "Send to client" attaches (was an .html file the client had to
# open in a browser and print). Rendered by WeasyPrint from the same
# self-contained HTML as standalone_sheet(), so screen, print and PDF can
# never disagree; @page / @media print in document_editor.css apply.
class DocumentPdfError(Exception):
    pass


def pdf_url_fetcher():
    # The sheet carries everything inline (CSS, logo as data: URI). Allow
    # only data: URIs, so no value on the sheet can make the server fetch a
    # URL or read a local file.
    from weasyprint.urls import URLFetcher

    return URLFetcher(allowed_protocols={"data"})


def document_pdf(paper):
    from weasyprint import HTML

    try:
        return HTML(string=standalone_sheet(paper), url_fetcher=pdf_url_fetcher()).write_pdf()
    except Exception as exc:  # noqa: BLE001 — shown to the user, logged by caller
        raise DocumentPdfError(str(exc)) from exc


def pdf_name(paper, suffix=""):
    return f"{slugify(paper['doc_code'])}{suffix}.pdf"


_EMAIL_CSS = None


def email_css():
    """tokens.css + document_editor.css with every var(--x) replaced by its
    light value: mail clients (Gmail…) don't support CSS custom properties."""
    global _EMAIL_CSS
    if _EMAIL_CSS is None:
        import re

        from django.contrib.staticfiles import finders

        def read(name):
            path = finders.find(name)
            return open(path, encoding="utf-8").read() if path else ""

        tokens = read("css/tokens.css")
        root = tokens[tokens.find(":root"):]
        root = root[:root.find("}")]
        values = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", root))

        def resolve(match):
            name, fallback = match.group(1), match.group(2)
            value = values.get(name, fallback or "")
            return resolve_all(value.strip())

        def resolve_all(text):
            return re.sub(r"var\((--[\w-]+)(?:\s*,\s*([^()]+))?\)", resolve, text)

        _EMAIL_CSS = resolve_all(read("zetom/css/document_editor.css"))
    return _EMAIL_CSS


# claude — a cancelled request lives in the archive, its card does not open
def _request_url(parent):
    page = "cancelledrequest" if parent.status == RequestStatus.cancelled else "requestmain"
    return reverse(f"admin:zetom_{page}_change", args=[parent.pk])


# claude
def client_name(obj):
    return f"{obj.first_name or ''} {obj.last_name or ''}".strip()


# claude
def document_state(obj):
    """The one word on the state by the title. An offer being checked says how
    the check stands; once it is with the client or done, that is what counts."""
    if obj.status in (Status.waiting, Status.done):
        return {"kind": "sent" if obj.status == Status.waiting else "ready", "label": obj.get_status_display()}
    verification = getattr(obj, "verification_status", "none")
    if verification == "none":
        return {"kind": "draft", "label": obj.get_status_display()}
    kind = {"pending": "wait", "approved": "ready", "rejected": "back"}[verification]
    label = _("Ready to send") if verification == "approved" else obj.get_verification_status_display()
    return {"kind": kind, "label": label}


# claude
def form_errors(context):
    """The refused fields, for the list with links on top of the form."""
    found = []

    def collect(form, prefix=""):
        for name, errors in form.errors.items():
            if name in form.fields:
                field = form[name]
                found.append({"id": field.id_for_label, "label": f"{prefix}{field.label}", "text": errors[0]})

    form = context["adminform"].form
    if form.is_bound:
        collect(form)
        for inline in context.get("inline_admin_formsets") or []:
            for number, item in enumerate(inline.formset.forms, start=1):
                collect(item, prefix=_("Item %(number)s: ") % {"number": number})
    return found


class DocumentWindowMixin:
    change_form_template = "admin/zetom/shared/document_change_form.html"

    def get_form(self, request, obj=None, change=False, **kwargs):
        form_class = super().get_form(request, obj, change=change, **kwargs)
        if obj is None:
            return form_class

        class SourceLoggedForm(form_class):
            def clean(self):
                cleaned = super().clean()
                self.client_changes = [f for f in CLIENT_FIELDS if f in self.changed_data]
                if self.client_changes and not (self.data.get("source_channel") or "").strip():
                    raise forms.ValidationError(
                        _("Client data changed. Say where the new data came from (contact log)."),
                        code="source_required",
                    )
                return cleaned

        return SourceLoggedForm

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        changes = getattr(form, "client_changes", None)
        if change and changes:
            obj = form.instance
            labels = ", ".join(str(capfirst(obj._meta.get_field(f).verbose_name)) for f in changes)
            channel = request.POST.get("source_channel", "")
            StepNote.objects.create(
                author=request.user,
                kind=StepNote.Kind.CONTACT,
                channel=channel if channel in StepNote.Channel.values else StepNote.Channel.OTHER,
                contacted_at=timezone.now(),
                contact_person=(request.POST.get("source_person") or "").strip()[:255],
                action=str(_("Client data changed: %(fields)s") % {"fields": labels})[:255],
                text=(request.POST.get("source_note") or "").strip(),
                target_content_type=ContentType.objects.get_for_model(type(obj)),
                target_object_id=obj.pk,
            )
    # Oferta / Wniosek can be closed by hand; Zlecenie only through the chain.
    can_mark_done = False

    # claude — hooks a document type can override (OfertaVerificationMixin does)
    def send_blocked_reason(self, obj):
        """Why "Send to client" is not allowed yet, or None."""
        return None

    # claude
    def send_warning(self, obj):
        """What the sender must confirm by a tick before sending, or None."""
        return None

    def extra_doc_window_context(self, request, obj):
        return {}

    def get_urls(self):
        urls = super().get_urls()
        opts = self.model._meta
        prefix = f"{opts.app_label}_{opts.model_name}"
        wrap = self.admin_site.admin_view
        return [
            path("<path:object_id>/print/", wrap(self.print_view), name=f"{prefix}_print"),
            path("<path:object_id>/download-pdf/", wrap(self.download_pdf_action), name=f"{prefix}_download_pdf"),
            path("<path:object_id>/files/upload/", wrap(self.upload_files_action), name=f"{prefix}_upload_files"),
            path(
                "<path:object_id>/files/<int:attachment_id>/delete/",
                wrap(self.delete_file_action),
                name=f"{prefix}_delete_file",
            ),
            path("<path:object_id>/create-document/", wrap(self.create_document_action), name=f"{prefix}_create_document"),
            path("<path:object_id>/send-to-client/", wrap(self.send_to_client_action), name=f"{prefix}_send_to_client"),
        ] + urls

    # ---- helpers ---------------------------------------------------------

    def _fk_name(self):
        return self.model._meta.model_name  # "oferta" / "zlecenie" / "wniosek"

    def _change_url(self, obj_or_id):
        opts = self.model._meta
        pk = getattr(obj_or_id, "pk", obj_or_id)
        return reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[pk])

    def _get_doc(self, request, object_id, *, change=False):
        obj = self.get_queryset(request).filter(pk=object_id).first()
        if obj is None:
            raise Http404
        allowed = self.has_change_permission(request, obj) if change else self.has_view_permission(request, obj)
        return obj, allowed

    def _files(self, obj):
        return list(
            RequestAttachment.objects.filter(**{self._fk_name(): obj})
            .select_related("uploaded_by")
            .order_by("-uploaded_at")
        )

    def _files_with_urls(self, obj, prefix):
        files = self._files(obj)
        for att in files:
            att.delete_url = reverse(f"{prefix}_delete_file", args=[obj.pk, att.pk])
        return files

    # ---- views -----------------------------------------------------------

    def print_view(self, request, object_id):
        obj, allowed = self._get_doc(request, object_id)
        if not allowed:
            raise Http404
        return render(request, "admin/zetom/shared/document_print.html", document_context(obj, request.user))

    # claude — "Pobierz PDF": the saved state of the document as a download;
    # nothing is stored in the request's files, so the right to view is enough,
    # the same as for printing.
    def download_pdf_action(self, request, object_id):
        obj, allowed = self._get_doc(request, object_id)
        if not allowed:
            return HttpResponseForbidden(_("You don't have permission for this action."))
        paper = document_context(obj, request.user)
        try:
            pdf = document_pdf(paper)
        except DocumentPdfError:
            logger.exception("document PDF failed for %s %s", type(obj).__name__, obj.pk)
            messages.error(request, _("The PDF could not be created. Try again or contact the administrator."))
            return redirect(self._change_url(obj))
        response = HttpResponse(pdf, content_type="application/pdf")
        # claude — opened from the send window: to read in a tab, not to keep
        kind = "inline" if "inline" in request.GET else "attachment"
        response["Content-Disposition"] = f'{kind}; filename="{pdf_name(paper)}"'
        return response

    @transaction.atomic
    def upload_files_action(self, request, object_id):
        if request.method != "POST":
            return redirect(self._change_url(object_id))
        lock_request_of(self.model, object_id)
        obj, allowed = self._get_doc(request, object_id, change=True)
        if not allowed:
            return HttpResponseForbidden(_("You don't have permission for this action."))
        files = request.FILES.getlist("files")
        if not files:
            messages.error(request, _("No files selected."))
            return redirect(self._change_url(obj) + "#files")
        errors = upload_errors(files)
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect(self._change_url(obj) + "#files")
        for f in files:
            RequestAttachment.objects.create(**{self._fk_name(): obj}, file=f, uploaded_by=request.user)
        messages.success(request, _("%(n)d file(s) uploaded.") % {"n": len(files)})
        return redirect(self._change_url(obj) + "#files")

    @transaction.atomic
    def delete_file_action(self, request, object_id, attachment_id):
        if request.method != "POST":
            return redirect(self._change_url(object_id))
        lock_request_of(self.model, object_id)
        obj, allowed = self._get_doc(request, object_id, change=True)
        if not allowed:
            return HttpResponseForbidden(_("You don't have permission for this action."))
        att = RequestAttachment.objects.filter(pk=attachment_id, **{self._fk_name(): obj}).first()
        if att is not None:
            att.delete()
            transaction.on_commit(lambda: att.file.delete(save=False))
            messages.success(request, _("Attachment deleted."))
        # claude — deleted from the list of the whole request: back to its card
        if request.POST.get("back") == "request" and obj.from_main_id:
            return redirect(_request_url(obj.from_main) + "#files")
        return redirect(self._change_url(obj) + "#files")

    @transaction.atomic
    def create_document_action(self, request, object_id):
        """Save the current sheet as a new file version in the files list."""
        if request.method != "POST":
            return redirect(self._change_url(object_id))
        lock_request_of(self.model, object_id)
        obj, allowed = self._get_doc(request, object_id, change=True)
        if not allowed:
            return HttpResponseForbidden(_("You don't have permission for this action."))
        paper = document_context(obj, request.user)
        try:
            pdf = document_pdf(paper)
        except DocumentPdfError:
            logger.exception("document PDF failed for %s %s", type(obj).__name__, obj.pk)
            messages.error(request, _("The PDF could not be created. Try again or contact the administrator."))
            return redirect(self._change_url(obj) + "#files")
        version = sum(
            1 for a in self._files(obj) if a.file.name.rsplit("/", 1)[-1].startswith(slugify(paper["doc_code"]))
        ) + 1
        name = pdf_name(paper, f"-v{version}")
        RequestAttachment.objects.create(
            **{self._fk_name(): obj}, file=ContentFile(pdf, name=name), uploaded_by=request.user,
        )
        messages.success(request, _("Document saved to files: %(name)s") % {"name": name})
        return redirect(self._change_url(obj) + "#files")

    @window_answer
    def send_to_client_action(self, request, object_id):
        """Email the finished document to the client: a short message in the
        mail body + the document as a PDF attachment. Then: status -> waiting
        (sent, waiting for the client), a copy of what was sent in the files,
        an entry in the work log."""
        from crm.users.utils import user_has_perm

        if request.method != "POST":
            return redirect(self._change_url(object_id))
        obj, allowed = self._get_doc(request, object_id, change=True)
        if not allowed or not user_has_perm(request.user, "send_documents"):
            return HttpResponseForbidden(_("You don't have permission for this action."))
        # claude — e.g. an offer that no second person has verified yet
        blocked = self.send_blocked_reason(obj)
        if blocked:
            messages.error(request, blocked)
            return redirect(self._change_url(obj))

        to = (request.POST.get("to") or "").strip()
        subject = (request.POST.get("subject") or "").strip()
        message = (request.POST.get("message") or "").strip()
        # claude — known client addresses are suggested, any valid one may be typed
        try:
            validate_email(to)
        except ValidationError:
            messages.error(request, _("Enter a valid email address."))
            return redirect(self._change_url(obj))
        if not subject:
            messages.error(request, _("Subject is required."))
            return redirect(self._change_url(obj))
        warning = self.send_warning(obj)
        if warning and not request.POST.get("text_checked"):
            messages.error(request, warning)
            return redirect(self._change_url(obj))

        # claude — every extra click on "Send" used to mail the client again.
        # The letter is built and written down as "being sent" under the lock:
        # a parallel click waits here, then sees it and stops. The document is
        # read again under the lock, and the block is checked again: an edit
        # saved a moment ago takes the approval back, and the client must get
        # the current text. A request cancelled a moment ago stops it too.
        # The mail server is slow, so it is asked after the commit.
        with transaction.atomic():
            lock_request_of(type(obj), obj.pk)
            obj = type(obj).objects.select_for_update().filter(pk=obj.pk).first()
            if obj is None:
                raise Http404
            if documents_closed(obj):
                messages.error(request, DOCUMENTS_CLOSED_TEXT)
                return redirect(self._change_url(obj))
            blocked = self.send_blocked_reason(obj)
            if blocked:
                messages.error(request, blocked)
                return redirect(self._change_url(obj))
            if self._sent_recently(obj):
                messages.warning(
                    request, _("This document was just sent. Wait a moment before sending it again."),
                    extra_tags=REFUSED,  # the letter did not go out: the window stays
                )
                return redirect(self._change_url(obj))
            letter = self._letter(request, obj, to, subject, message)
        if letter is None:
            messages.error(request, _("The PDF could not be created. Try again or contact the administrator."))
        elif not mail_service.was_sent(mail_service.send_to_client(**letter)):
            messages.error(request, _("The email could not be sent. See the email log."))
        else:
            return self._after_sending(request, obj, letter, message)
        return redirect(self._change_url(obj))

    SEND_AGAIN_AFTER_SECONDS = 120

    def _sent_recently(self, obj):
        since = timezone.now() - timedelta(seconds=self.SEND_AGAIN_AFTER_SECONDS)
        # only the document itself: the automatic "in progress" mail about it
        # goes out on the first save and must not hold the sending back
        return on_its_way(sent_since=since).filter(
            template_name=DOCUMENT_TO_CLIENT_TEMPLATE,
            payload__document_id=obj.pk,
            payload__document_kind=type(obj).__name__,
        ).exists()

    # claude
    def _letter(self, request, obj, to, subject, message):
        """Arguments for mail_service.send_to_client, or None: no PDF."""
        paper = document_context(obj, request.user)
        try:
            pdf = document_pdf(paper)
        except DocumentPdfError:
            logger.exception("document PDF failed for %s %s", type(obj).__name__, obj.pk)
            return None
        sig = signature(request.user)
        logo = _logo_png()
        attachments = [(pdf_name(paper), pdf, "application/pdf")]
        if logo:
            image = MIMEImage(logo, "png")
            image.add_header("Content-ID", "<zetom-logo>")
            image.add_header("Content-Disposition", "inline", filename="zetom.png")
            attachments.append((image,))
        html_body = render_to_string(DOCUMENT_TO_CLIENT_TEMPLATE, {
            "subject": subject, "message": message, "signature": sig, "logo_cid": "zetom-logo" if logo else "",
        })
        return {
            "to": to, "subject": subject, "body": f"{message}\n\n--\n{signature_text(sig)}",
            "html_body": html_body, "attachments": attachments, "template_name": DOCUMENT_TO_CLIENT_TEMPLATE,
            "reserved": mail_service.reserve(
                to=to, subject=subject, template_name=DOCUMENT_TO_CLIENT_TEMPLATE, actor=request.user,
                payload={
                    "document_id": obj.pk, "document_kind": type(obj).__name__, "request_id": obj.from_main_id,
                },
            ),
        }

    # claude — the client has the letter: its copy and the entry in the work log
    # are kept even if the request was cancelled meanwhile; the status then stays.
    @transaction.atomic
    def _after_sending(self, request, obj, letter, message):
        to, subject = letter["to"], letter["subject"]
        lock_request_of(type(obj), obj.pk)
        obj = type(obj).objects.select_for_update().filter(pk=obj.pk).first()
        if obj is None:  # deleted while the letter was on its way
            messages.success(request, _("Sent to %(email)s.") % {"email": to})
            return redirect(f"admin:zetom_{self._fk_name()}_changelist")
        closed = documents_closed(obj)
        # status: sent to the client, waiting for an answer (the FSM only
        # allows new -> in_progress -> waiting, so walk it; no "in progress"
        # auto-mail on the way — the client is getting the document itself).
        obj._skip_in_progress_mail = True
        if obj.status == Status.new and not closed:
            handle_child_change(obj, Status.in_progress, reason=None, user=request.user)
        if obj.status == Status.in_progress and not closed:
            handle_child_change(obj, Status.waiting, reason=None, user=request.user)

        stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
        name, pdf, _type = letter["attachments"][0]
        RequestAttachment.objects.create(
            **{self._fk_name(): obj},
            file=ContentFile(pdf, name=f"{name.removesuffix('.pdf')}-wyslane-{stamp}.pdf"),
            uploaded_by=request.user,
        )
        StepNote.objects.create(
            author=request.user, kind=StepNote.Kind.CONTACT, channel=StepNote.Channel.EMAIL,
            contacted_at=timezone.now(), contact_person=to,
            action=str(_("Document sent to the client: %(subject)s") % {"subject": subject})[:255],
            text=message,
            target_content_type=ContentType.objects.get_for_model(type(obj)), target_object_id=obj.pk,
        )
        text = _("Sent to %(email)s.") if closed else _("Sent to %(email)s. Status: waiting for the client.")
        messages.success(request, text % {"email": to})
        return redirect(self._change_url(obj))

    def response_change(self, request, obj):
        # claude — "Send to client" with unsaved edits saves first
        # (document_form.js sets _open_send) and comes back with the send
        # dialog open, so the client always gets what is on the screen.
        response = super().response_change(request, obj)
        if request.POST.get("_open_send") and response.status_code == 302:
            response["Location"] = response["Location"].split("#")[0] + "#send"
        return response

    # ---- page context ----------------------------------------------------

    def render_change_form(self, request, context, *args, **kwargs):
        obj = context.get("original")
        if obj is not None and obj.pk:
            window = context["doc_window"] = self._doc_window_context(request, obj)
            window["reading"] = self._is_reading(request, window)
            window["errors"] = form_errors(context)
            window["facts"] = self._facts(obj)
            to_verify = (window.get("verification") or {}).get("can_resolve")
            context["shell_heading"] = self._heading(obj, window, to_verify)
            heading = context["shell_heading"]
            context["dialog_about"] = " · ".join(filter(None, [heading["title"], heading["note"]]))
        return super().render_change_form(request, context, *args, **kwargs)

    # claude
    def _heading(self, obj, window, to_verify):
        number = window["title_number"] or window["doc_code"]
        heading = {
            "title": f"{window['doc_title']} {number}",
            "note": obj.company_name or client_name(obj),
            "state": document_state(obj),
        }
        if to_verify:
            heading.update(back_url=reverse("notification:inbox"), back_title=_("Inbox"))
        elif window["parent_url"]:
            heading.update(back_url=window["parent_url"], back_title=window["parent_code"])
        else:
            heading.update(back_url=reverse(f"admin:zetom_{self._fk_name()}_changelist"),
                           back_title=capfirst(self.model._meta.verbose_name_plural))
        return heading

    # claude — label and value of every field of the document, for reading
    def _facts(self, obj):
        rows = []
        for name in flatten_fieldsets(self.fieldsets):
            value = getattr(obj, f"get_{name}_display", lambda name=name: getattr(obj, name))()
            if isinstance(value, date):
                value = value.strftime("%d.%m.%Y")
            rows.append((capfirst(obj._meta.get_field(name).verbose_name), value))
        return rows

    # claude — the form, or the same data to read. A person who can verify the
    # offer reads it first and opens the form on purpose ("Edit offer").
    def _is_reading(self, request, window):
        if not window["can_change"]:
            return True
        to_verify = (window.get("verification") or {}).get("can_resolve")
        return bool(to_verify and request.method != "POST" and "edit" not in request.GET)

    def _doc_window_context(self, request, obj):
        opts = self.model._meta
        prefix = f"admin:{opts.app_label}_{opts.model_name}"
        paper = document_context(obj, request.user)
        parent = paper["parent"]
        can_change = self.has_change_permission(request, obj)
        return {
            **paper,
            "status_label": obj.get_status_display(),
            # claude — the offer's own number leads the header when it has one
            "title_number": getattr(obj, "offer_number", "") or "",
            "parent_url": _request_url(parent) if parent else "",
            "closed": DOCUMENTS_CLOSED_TEXT if documents_closed(obj) else "",
            "parent_code": f"REQ-{parent.created_at.year}-{parent.pk:04d}" if parent else "",
            "print_url": reverse(f"{prefix}_print", args=[obj.pk]),
            "mark_done_url": (
                reverse(f"{prefix}_mark_done", args=[obj.pk])
                if self.can_mark_done and obj.status != "done" and can_change else ""
            ),
            "delete_url": reverse(f"{prefix}_delete", args=[obj.pk]) if self.has_delete_permission(request, obj) else "",
            "can_change": can_change,
            "files": self._files_with_urls(obj, prefix),
            "upload_url": reverse(f"{prefix}_upload_files", args=[obj.pk]),
            "download_pdf_url": reverse(f"{prefix}_download_pdf", args=[obj.pk]),
            "create_document_url": reverse(f"{prefix}_create_document", args=[obj.pk]),
            "notes_count": obj.step_notes.count(),
            "client_fields": CLIENT_FIELDS,
            "send_url": reverse(f"{prefix}_send_to_client", args=[obj.pk]),
            "client_emails": client_email_choices(obj),
            # claude — the address request_mail writes to on its own
            "no_client_email": not (obj.email or (parent and parent.email)),
            "send_subject": _send_subject(obj, paper),
            "send_message": _send_message(obj, paper),
            "can_send": can_change and user_has_perm(request.user, "send_documents"),
            "send_blocked": self.send_blocked_reason(obj),
            "send_warning": self.send_warning(obj),
            "source_channels": StepNote.Channel.choices,
            "source": {k: request.POST.get(f"source_{k}", "") for k in ("channel", "person", "note")},
            "request_files": list(
                parent.attachments.select_related("uploaded_by").order_by("-uploaded_at")
            ) if parent else [],
            "words": {key: str(text) for key, text in SCRIPT_WORDS.items()},
            "history_url": reverse(f"{prefix}_history", args=[obj.pk]),
            **self.extra_doc_window_context(request, obj),
        }
