"""Высокоуровневые сценарии рассылки по RequestMain и дочкам (Oferta/Zlecenie/Wniosek).

Точка входа для view'ев "Actions → Mail" и автотриггеров из сигналов.
Здесь живут выбор шаблона, рендер, резолв получателей и пост-эффекты
(журнал писем). Реальной
отправкой занимается mail_service; никаких прямых send_mail тут нет.
"""
# Stdlib
import hashlib
from datetime import timedelta

# Django imports
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone, translation

# Local imports
from crm.notification.models import EmailNotification, EmailStatus
from crm.notification.services import mail_service
from crm.notification.services.recipients import default_recipients_emails
from crm.status_manager.services.statuses import Status

# claude — Dispatch tables keyed by document class name (string).
# Using type(...).__name__ avoids importing the zetom models here (the
# top-level docstring asks to keep cross-app imports local) and lets the
# dispatch grow without restructuring the file.
_STAFF_TEMPLATE = {
    "Oferta": "notification/mail/oferta_staff.txt",
    "Zlecenie": "notification/mail/zlecenie_staff.txt",
    "Wniosek": "notification/mail/wniosek_staff.txt",
}
_DOC_PREFIX = {
    "Oferta": "OFR",
    "Zlecenie": "ZLC",
    "Wniosek": "WNI",
}

CLIENT_IN_PROGRESS_TEMPLATE = "notification/mail/client_in_progress.txt"
# the letter that carries a document (DocumentWindowMixin.send_to_client_action)
DOCUMENT_TO_CLIENT_TEMPLATE = "admin/zetom/shared/document_email.html"
# a letter still "being sent" after this long was cut off half way
PENDING_COUNTS_FOR = timedelta(minutes=10)


# claude
def _document_kind(document):
    return type(document).__name__


# claude
def _document_code(document):
    """Short human code like OFR-2026-0042; used in client template subjects."""
    prefix = _DOC_PREFIX.get(_document_kind(document), "DOC")
    year = document.created_at.year
    return f"{prefix}-{year}-{document.pk:04d}"


# claude
# claude — public name for the document window / print view.
document_code = _document_code


def _split_subject_body(rendered):
    """Convention: first non-empty line is the subject, the rest is the body.

    Leading whitespace (typical leftover from a `{% comment %}` block at the
    top of the file) is stripped before splitting.
    """
    stripped = rendered.lstrip()
    if "\n" in stripped:
        subject, body = stripped.split("\n", 1)
    else:
        subject, body = stripped, ""
    return subject.strip(), body.lstrip("\n")


# claude
def send_document_to_staff(document, actor=None):
    """True — sent. The status stays: a document waits only for the client,
    after a letter to the client."""
    if document.status != Status.in_progress:
        return False

    kind = _document_kind(document)
    template_name = _STAFF_TEMPLATE.get(kind)
    if template_name is None:
        return False

    parent = document.from_main
    rendered = render_to_string(template_name, {
        "document": document,
        "parent": parent,
        "sender": actor,
    })
    subject, body = _split_subject_body(rendered)

    recipients = default_recipients_emails(parent) if parent else []
    records = mail_service.send_to_staff(
        subject=subject,
        body=body,
        recipients=recipients,
        template_name=template_name,
        payload={
            "document_id": document.pk,
            "document_kind": kind,
            "request_id": parent.pk if parent else None,
        },
        actor=actor,
    )

    return mail_service.was_sent(records)


# claude
def on_its_way(sent_since=None):
    """Letters that went out (since then, when given) or are going out now."""
    sent = Q(status=EmailStatus.SENT)
    if sent_since is not None:
        sent &= Q(created_at__gte=sent_since)
    pending = Q(status=EmailStatus.PENDING, created_at__gte=timezone.now() - PENDING_COUNTS_FOR)
    return EmailNotification.objects.filter(sent | pending)


# claude
def _client_already_knows(document):
    """The letter about this request, or a document of it, went to the client.
    A document mailed to an address typed by hand does not count: only the
    addresses the send window offers are the client's."""
    from crm.zetom.services.reminder_targets import client_email_choices

    parent = document.from_main
    documents = [document] if parent is None else [
        *parent.oferta_set.all(), *parent.zlecenie_set.all(), *parent.wniosek_set.all(),
    ]
    about = Q()
    for item in documents:
        about |= Q(payload__document_id=item.pk, payload__document_kind=_document_kind(item))
    if parent is not None:
        about |= Q(payload__request_id=parent.pk)
    letters = on_its_way().filter(about)
    if letters.filter(template_name=CLIENT_IN_PROGRESS_TEMPLATE).exists():
        return True
    mailed_to = {
        email.lower()
        for email in letters.filter(template_name=DOCUMENT_TO_CLIENT_TEMPLATE).values_list("recipient_email", flat=True)
    }
    return bool(mailed_to) and any(
        email.lower() in mailed_to for item in documents for email in client_email_choices(item)
    )


# claude — "we are working on your request": one letter for a request, not one
# for every document, and none once the client has a document in hand. A letter
# that did not go out does not count. It leaves after the commit, so the mail
# server holds no lock and a save that fails mails nobody.
def send_request_started(document):
    parent = document.from_main
    to = document.email or (parent.email if parent else "")
    if not to:
        return
    if _client_already_knows(document):
        return

    with translation.override(settings.CLIENT_EMAIL_LANGUAGE):
        rendered = render_to_string(CLIENT_IN_PROGRESS_TEMPLATE, {
            "document": document,
            "parent": parent,
            "code": f"REQ-{parent.created_at.year}-{parent.pk:04d}" if parent else _document_code(document),
        })
    subject, body = _split_subject_body(rendered)

    letter = {"to": to, "subject": subject, "template_name": CLIENT_IN_PROGRESS_TEMPLATE}
    reserved = mail_service.reserve(**letter, payload={
        "document_id": document.pk,
        "document_kind": _document_kind(document),
        "request_id": parent.pk if parent else None,
    })
    transaction.on_commit(lambda: mail_service.send_to_client(**letter, body=body, reserved=reserved))


# claude
def _letter_mark(to, subject, body):
    """Tells one letter from another without keeping its text in the mail log."""
    return hashlib.sha256("\n".join((to, subject, body)).encode()).hexdigest()


# claude
def reserve_freeform(*, request_main, subject, body, from_user, again_after):
    """(the record of a letter about to go, True), or (the record of the very
    same letter, False) when that one went out within `again_after` or is still
    being sent. Call it with the request locked."""
    mark = _letter_mark(request_main.email, subject, body)
    recent = on_its_way(sent_since=timezone.now() - again_after)
    same = recent.filter(payload__request_id=request_main.pk, payload__letter=mark).order_by("-created_at").first()
    if same is not None:
        return same, False
    return mail_service.reserve(
        to=request_main.email, subject=subject, actor=from_user,
        payload={"request_id": request_main.pk, "letter": mark},
    ), True


# claude
def send_freeform_to_client(*, reserved, body, signature):
    """True — sent. `reserved` comes from reserve_freeform."""
    records = mail_service.send_to_client(
        to=reserved.recipient_email, subject=reserved.subject, body=f"{body}\n\n--\n{signature}", reserved=reserved,
    )
    return mail_service.was_sent(records)
