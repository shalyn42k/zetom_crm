# claude
"""When a request came, when it was closed and whether something on it is late:
the same rule for the charts of the dashboard and the filters of the list."""

from datetime import date, datetime, time, timedelta

from django.contrib.contenttypes.models import ContentType
from django.db.models import OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from crm.status_manager.models import StatusHistory
from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import Oferta, RequestMain, StepNote, Wniosek, Zlecenie

WEEKS = 8  # seven past ones and the current one
DOCUMENTS = (Oferta, Zlecenie, Wniosek)


# claude
def week_starts(today=None):
    """Mondays, the oldest first."""
    today = today or timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(weeks=n) for n in range(WEEKS - 1, -1, -1)]


# claude — local midnight, also across the change of the clocks
def _moment(day: date):
    return timezone.make_aware(datetime.combine(day, time.min))


# claude
def since(requests, field, day):
    return requests.filter(**{f"{field}__gte": _moment(day)})


def in_week(requests, field, monday):
    return since(requests, field, monday).filter(
        **{f"{field}__lt": _moment(monday + timedelta(days=7))}
    )


# claude — the day the client wrote, not the day it was let through
def with_received(requests):
    return requests.annotate(
        received_at=Coalesce("from_null__created_at", "created_at")
    )


# claude — the last closing, and only of a request that is closed now
def with_closed(requests):
    last = StatusHistory.objects.filter(
        request=OuterRef("pk"), new_status=RequestStatus.closed
    ).order_by("-changed_at")
    return requests.filter(status=RequestStatus.closed).annotate(
        closed_at=Subquery(last.values("changed_at")[:1])
    )


# claude
def late_condition(now=None):
    """Requests with a reminder past its time, whoever it is for, on the request
    itself or on one of its documents."""
    notes = StepNote.objects.filter(
        kind=StepNote.Kind.REMINDER,
        done_at__isnull=True,
        next_contact_at__lt=now or timezone.now(),
    )
    types = ContentType.objects.get_for_models(RequestMain, *DOCUMENTS)

    def targets(model):
        return notes.filter(target_content_type=types[model]).values("target_object_id")

    late = Q(pk__in=targets(RequestMain))
    for model in DOCUMENTS:
        late |= Q(
            pk__in=model.objects.filter(
                pk__in=targets(model), from_main__isnull=False
            ).values("from_main")
        )
    return late
