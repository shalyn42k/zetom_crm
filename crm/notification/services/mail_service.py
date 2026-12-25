"""Низкоуровневая обёртка над django.core.mail.send_mail.

Единственная точка реальной отправки в модуле notification. Принимает уже
отрендеренные subject/body, шаблонной логики тут нет — это уровень
request_mail.py. На каждое письмо создаёт запись `EmailNotification` со
статусом PENDING → SENT/FAILED для аудита; SMTP-исключения гасятся, чтобы
не валить вызывающий view/сигнал.
"""
# Stdlib
import logging
import re

# Django imports
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.utils import timezone
from django.utils.translation import gettext as _

# Local imports
from crm.notification.models import EmailNotification, EmailStatus

# claude
logger = logging.getLogger(__name__)


# claude
def is_allowed_recipient(email):
    """EMAIL_ALLOWED_RECIPIENTS: "*", or a list of addresses and whole domains."""
    allowed = {item.strip().lower() for item in settings.EMAIL_ALLOWED_RECIPIENTS.split(",") if item.strip()}
    if "*" in allowed:
        return True
    # one plain address only: a list or "Name <address>" could hide another one
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+", email or ""):
        return False
    email = email.lower()
    return email in allowed or email.partition("@")[2] in allowed


# claude
def _record_blocked(recipients, **fields):
    logger.warning(
        "notification.mail: %d recipient(s) not in EMAIL_ALLOWED_RECIPIENTS, not sent (template=%r)",
        len(recipients), fields["template_name"],
    )
    return [
        EmailNotification.objects.create(
            recipient_email=email,
            status=EmailStatus.FAILED,
            status_reason=_("Not sent: the address is not in EMAIL_ALLOWED_RECIPIENTS."),
            **fields,
        )
        for email in recipients
    ]


# claude
def was_sent(records):
    return any(r.status == EmailStatus.SENT for r in records)


# claude
def _send(*, recipients, subject, body, template_name="", payload=None, actor=None, html_body=None, attachments=()):
    """One EmailNotification per recipient + send_mail per recipient.

    Records are created in PENDING before the SMTP call. On success — flip to
    SENT and stamp sent_at. On failure — flip to FAILED and store the exception
    string in status_reason. Exception is logged but NOT re-raised: SMTP fail
    must not break the calling view or signal.

    Per-recipient send_mail loop (vs one send_mail with the full list) so the
    log table tells us exactly which addresses succeeded.
    """
    if not recipients:
        logger.warning(
            "notification.mail: skipping send, no recipients "
            "(template=%r)",  # claude — no subject: it may name a client
            template_name,
        )
        return []

    records = []
    blocked = [email for email in recipients if not is_allowed_recipient(email)]
    if blocked:
        records = _record_blocked(
            blocked, actor=actor, template_name=template_name, subject=subject, payload=payload or {},
        )
        recipients = [email for email in recipients if email not in blocked]
        if not recipients:
            return records
    # claude — Open one SMTP connection for the whole batch. Was: `send_mail`
    # per recipient, which means TCP+STARTTLS+AUTH+QUIT each iteration. With
    # Gmail at ~1-2s per handshake a 5-recipient send took ~10s; with a shared
    # `get_connection()` context manager the handshake happens once.
    try:
        connection = get_connection()
    except Exception as connection_error:
        # Connection creation failed (e.g., DNS resolution at get_connection time)
        logger.error(
            "notification.mail: failed to create SMTP connection. "
            "SMTP Config: host=%s, port=%s, use_tls=%s, user=%s. Error: %s",
            settings.EMAIL_HOST,
            settings.EMAIL_PORT,
            settings.EMAIL_USE_TLS,
            settings.EMAIL_HOST_USER or "(empty)",
            connection_error,
        )
        # Create FAILED records for each recipient
        for email in recipients:
            record = EmailNotification.objects.create(
                recipient_email=email,
                actor=actor,
                template_name=template_name,
                subject=subject,
                payload=payload or {},
                status=EmailStatus.FAILED,
                # claude — "Connection failed:" is our own text, translated;
                # the exception text after it (e.g. "[Errno 111] Connection
                # refused") comes straight from the OS/socket layer, not
                # Django's i18n — same category as a stack trace, not
                # meaningfully translatable without a brittle per-exception
                # message-mapping table.
                status_reason=f"{_('Connection failed:')} {connection_error}",
            )
            records.append(record)
        return records

    # claude — `with connection:` calls connection.open() on __enter__, which
    # is where the actual socket connects. That was outside any try/except,
    # so a refused/unreachable SMTP server raised straight out of `_send()`
    # into whatever signal/view called it (e.g. saving an Oferta in the admin
    # triggers a status-change signal that emails the client — a dead SMTP
    # server turned that into an unhandled 500 on save). Open explicitly so
    # the same "no recipients reached, record FAILED, don't raise" contract
    # from the get_connection() branch above also covers the socket-open step.
    try:
        connection.open()
    except Exception as open_error:
        logger.error(
            "notification.mail: failed to open SMTP connection. "
            "SMTP Config: host=%s, port=%s, use_tls=%s, user=%s. Error: %s",
            settings.EMAIL_HOST,
            settings.EMAIL_PORT,
            settings.EMAIL_USE_TLS,
            settings.EMAIL_HOST_USER or "(empty)",
            open_error,
        )
        for email in recipients:
            record = EmailNotification.objects.create(
                recipient_email=email,
                actor=actor,
                template_name=template_name,
                subject=subject,
                payload=payload or {},
                status=EmailStatus.FAILED,
                status_reason=f"{_('Connection failed:')} {open_error}",
            )
            records.append(record)
        return records

    try:
        for email in recipients:
            record = EmailNotification.objects.create(
                recipient_email=email,
                actor=actor,
                template_name=template_name,
                subject=subject,
                payload=payload or {},
                status=EmailStatus.PENDING,
            )
            try:
                # claude — optional HTML alternative and attachments
                # (name, content, mimetype) for the document-to-client mail.
                msg = EmailMultiAlternatives(
                    subject=subject,
                    body=body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[email],
                    connection=connection,
                )
                if html_body:
                    msg.attach_alternative(html_body, "text/html")
                for attachment in attachments or ():
                    msg.attach(*attachment)
                msg.send(fail_silently=False)
            except Exception as exc:
                record.status = EmailStatus.FAILED
                record.status_reason = f"{_('Send failed:')} {exc}"
                record.save(update_fields=["status", "status_reason"])
                logger.exception(
                    "notification.mail: failed to send to %s. "
                    "SMTP Config: host=%s, port=%s, use_tls=%s. Error: %s",
                    email,
                    settings.EMAIL_HOST,
                    settings.EMAIL_PORT,
                    settings.EMAIL_USE_TLS,
                    exc,
                )
            else:
                record.status = EmailStatus.SENT
                record.sent_at = timezone.now()
                record.save(update_fields=["status", "sent_at"])
            records.append(record)
    finally:
        connection.close()
    return records


# claude
def send_to_client(*, to, subject, body, template_name="", payload=None, actor=None, html_body=None, attachments=()):
    """Send a single email to a client address."""
    return _send(
        recipients=[to],
        subject=subject,
        body=body,
        template_name=template_name,
        payload=payload,
        actor=actor,
        html_body=html_body,
        attachments=attachments,
    )


# claude
def send_to_staff(*, subject, body, recipients, template_name="", payload=None, actor=None):
    """Send an email to staff.

    `recipients` is required and is expected to be resolved dynamically via
    `services/recipients.py` (default_recipients_emails / specialists / etc.)
    for the specific Req context. Empty list is allowed — `_send` will skip
    with a warning instead of raising.
    """
    return _send(
        recipients=recipients,
        subject=subject,
        body=body,
        template_name=template_name,
        payload=payload,
        actor=actor,
    )
