"""Thin wrappers для двух исторических точек интеграции:
сайтовая форма (RequestNull → стафф) и admin-валидация (RequestMain → стафф).

Оставлены отдельно от request_mail.py для обратной совместимости имён,
импортируемых из crm/zetom. Никакой бизнес-логики тут нет — только сборка
контекста и зов mail_service с получателями из services/recipients.
"""
# Django imports
from django.template.loader import render_to_string
from django.utils.text import Truncator

# Local imports
from crm.notification.services import mail_service
from crm.notification.services.recipients import (
    default_recipients_emails,
    new_lead_emails,
)
from crm.notification.services.request_mail import _split_subject_body
from crm.zetom.models import RequestMain, RequestNull

REQUEST_NEW_TEMPLATE = "notification/mail/staff/request_new.txt"
REQUEST_VALIDATED_TEMPLATE = "notification/mail/staff/request_validated.txt"


# claude
def _one_line(text, limit=80):
    return Truncator(" ".join((text or "").split())).chars(limit)


# claude
def send_notification_to_staff(request_object: RequestNull):
    """Triggered by the website intake (`views.site_request`).

    A lead that names a department (picked on the site) goes to the heads of
    that department, any other one to the administrators.
    """
    # claude — typed by a stranger on the site: one short line each, so the
    # text can't pose as a part of our own mail.
    rendered = render_to_string(REQUEST_NEW_TEMPLATE, {
        "request": request_object,
        "company": _one_line(request_object.company_name),
        "contact": _one_line(request_object.full_name),
    })
    subject, body = _split_subject_body(rendered)
    mail_service.send_to_staff(
        subject=subject,
        body=body,
        recipients=new_lead_emails(request_object),
        template_name=REQUEST_NEW_TEMPLATE,
        payload={"request_id": request_object.pk, "stage": "new"},
    )


# claude
def send_notification_approve_null(request_object: RequestMain):
    """Triggered when staff validates a RequestNull and a RequestMain is born."""
    rendered = render_to_string(REQUEST_VALIDATED_TEMPLATE, {
        "request": request_object,
        "company": _one_line(request_object.company_name),
        "contact": _one_line(request_object.full_name),
    })
    subject, body = _split_subject_body(rendered)
    mail_service.send_to_staff(
        subject=subject,
        body=body,
        recipients=default_recipients_emails(request_object),
        template_name=REQUEST_VALIDATED_TEMPLATE,
        payload={"request_id": request_object.pk, "stage": "validated"},
    )
