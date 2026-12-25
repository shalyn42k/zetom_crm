# claude
"""Contacts and history of a request in one list: the contact log, the changes
of the status, the questions and the checks of its offers with their answers."""

from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.utils.translation import gettext as _

from crm.notification.models import Notification, NotificationKind
from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import Oferta, RequestMain
from crm.zetom.services.history_labels import history_field_label, history_value_label

CHANGES = 50
# one question to a few people is a row for each, written one after another
TOGETHER = timedelta(seconds=5)


def _name(user):
    return (user.get_full_name() or user.username) if user else ""


# claude
def _of_log(notes, places):
    for note in notes:
        target = note.target_content_type_id, note.target_object_id
        about = [
            note.get_channel_display() if note.channel else "",
            str(note.person) if note.person else note.contact_person,
            f"→ {note.notify_label}" if note.notify_label else "",
        ]
        yield {
            "when": note.sort_at,
            "title": note.action or note.text,
            "text": note.text if note.action else "",
            "about": ", ".join(filter(None, about)),
            "who": _name(note.author),
            "place": places.get(target, ""),
        }


# claude — a reason written by the system is kept in English and translated
# here, in the language of the one who reads; a typed one passes unchanged
def _of_status(obj):
    for entry in obj.status_history.select_related("changed_by"):
        title = _("Status changed to: %(status)s") % {
            "status": RequestStatus(entry.new_status).label
        }
        yield {
            "when": entry.changed_at,
            "title": title,
            "text": _(entry.reason) if entry.reason else "",
            "who": _name(entry.changed_by) or _("automatically"),
        }


# claude
def _of_questions(obj, documents, places):
    """What was asked and answered. It lives in the notifications: the request
    itself is the target of a question, an offer that of a check."""
    ids = [d.pk for d in documents if isinstance(d, Oferta)]
    of = ContentType.objects.get_for_models(RequestMain, Oferta)
    rows = (
        Notification.objects.filter(
            Q(target_content_type=of[RequestMain], target_object_id=obj.pk)
            | Q(target_content_type=of[Oferta], target_object_id__in=ids),
            kind__in=(
                NotificationKind.REVIEW_REQUEST,
                NotificationKind.REVIEW_RESOLVED,
            ),
        )
        .select_related("actor", "recipient")
        .order_by("created_at", "pk")
    )
    groups = []
    for row in rows:
        last = groups[-1][-1] if groups else None
        if last and (
            (row.kind, row.actor_id, row.target_content_type_id, row.target_object_id)
            == (
                last.kind,
                last.actor_id,
                last.target_content_type_id,
                last.target_object_id,
            )
            and row.created_at - last.created_at < TOGETHER
        ):
            groups[-1].append(row)
        else:
            groups.append([row])
    for group in groups:
        row, payload = group[0], group[0].payload or {}
        offer = row.target_content_type_id == of[Oferta].pk
        if row.kind == NotificationKind.REVIEW_REQUEST:
            title = _("Asked to check the offer") if offer else _("Question")
            about = _("to: %(names)s") % {
                "names": ", ".join(_name(r.recipient) for r in group)
            }
        else:
            approved = payload.get("decision") == "approved"
            about = ""
            if offer:
                title = (
                    _("The offer was checked")
                    if approved
                    else _("The offer was returned")
                )
            else:
                title = _("Answer: approved") if approved else _("Answer: rejected")
        yield {
            "when": row.created_at,
            "title": title,
            "text": payload.get("note", ""),
            "about": about,
            "who": _name(row.actor),
            "place": places.get((row.target_content_type_id, row.target_object_id), ""),
        }


# claude
def feed_of(obj, notes, documents, places):
    """The newest first; `places` names a document by (content type, pk)."""
    rows = [
        *_of_log(notes, places),
        *_of_status(obj),
        *_of_questions(obj, documents, places),
        {
            "when": obj.created_at,
            "title": _("Request added, source: %(source)s")
            % {"source": obj.get_source_display()},
            "who": "",
        },
    ]
    return sorted(rows, key=lambda row: row["when"], reverse=True)


# claude
def changes_of(obj):
    """What was changed in the fields, the end of the common history."""
    records = list(
        obj.history.select_related("history_user").order_by("-history_date")[:CHANGES]
    )
    rows = []
    for number, record in enumerate(records):
        # the previous version is the next one here; prev_record is a query
        before = (
            records[number + 1] if number + 1 < len(records) else record.prev_record
        )
        if before is None:
            continue
        for change in record.diff_against(before).changes:
            rows.append(
                {
                    "when": record.history_date,
                    "who": _name(record.history_user) or _("automatically"),
                    "field": history_field_label(change.field),
                    "old": history_value_label(change.field, change.old),
                    "new": history_value_label(change.field, change.new),
                }
            )
    return rows
