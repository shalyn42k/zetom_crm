# claude
"""What the dashboard and the day page show: what waits for this person, what
is late, what is for today, and the charts. Everything starts from the requests
the person may read; the number of queries does not depend on the rows."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, Q
from django.db.models.functions import TruncWeek
from django.utils import timezone

from crm.clients.services import readable_requests_for
from crm.users.models import Role, Task
from crm.users.services.calendar_reminders import open_reminders_of
from crm.users.services.tasks import open_tasks_of
from crm.users.utils import user_has_perm
from crm.zetom.models import Oferta, RequestMain, RequestNull, StepNote
from crm.zetom.services.oferta_verification import offers_to_verify
from crm.zetom.services.per_req_perms import CLOSED_REQUEST, is_admin
from crm.zetom.services.request_periods import (
    DOCUMENTS,
    late_condition,
    since,
    week_starts,
    with_closed,
    with_received,
)
from crm.zetom.services.request_stage import NOT_SENT, OPEN_REQUEST, Stage, with_stage

OLD_AFTER = timedelta(days=30)
PORTION = 20


# claude
@dataclass
class Item:
    """One line. `kind` says what is to be done, the page has the words."""

    kind: str  # returned, approved, verify, new_lead, new_leads, nobody, task, reminder
    subject: Any = None  # the task, the reminder or the document
    request: Any = None  # the request or the lead it is about
    when: Any = None
    count: int = 0
    can_change: bool = False  # "Done" and "Move" are offered
    mails_client: bool = False  # the reminder is a letter that has not gone yet


# claude
@dataclass
class Portion:
    items: list
    total: int


# claude — who sees what is decided by rights, never by the name of a role
def _scope(user):
    if user.is_superuser:
        return Role.RequestScope.ALL
    role = getattr(getattr(user, "profile", None), "role", None)
    return role.request_scope if role else None


def leads_people(user):
    """Leads the work of others: decides who works on a request, in a department or everywhere."""
    return user_has_perm(user, "manage_owners") and _scope(user) in (
        Role.RequestScope.ALL,
        Role.RequestScope.DEPARTMENTS,
    )


def receives_requests(user):
    """The reception: lets new requests in, everywhere, and leads nobody."""
    return (
        user_has_perm(user, "edit_requests")
        and _scope(user) == Role.RequestScope.ALL
        and not leads_people(user)
    )


def sees_only_own(user):
    """The ring shows the person's own requests; to the others, all they may read."""
    return not leads_people(user) and _scope(user) != Role.RequestScope.ALL


# claude — a plain queryset again: visible_requests_for() joins the people and
# needs DISTINCT, which multiplies the rows of a grouping
def _readable(user, model=RequestMain):
    return model.objects.filter(
        pk__in=readable_requests_for(user, model.objects.all()).values("pk")
    )


def working_requests(user):
    return _readable(user).exclude(status__in=CLOSED_REQUEST)


def open_requests(user):
    return _readable(user).filter(status__in=OPEN_REQUEST)


# ---- the columns ------------------------------------------------------------


# claude — one list out of several querysets that follow each other
def _join(sources, offset, limit):
    items, total = [], 0
    end = None if limit is None else offset + limit
    for queryset, make in sources:
        count = queryset.count()
        start = max(offset - total, 0)
        stop = count if end is None else min(end - total, count)
        if start < stop:
            items += [make(row) for row in queryset[start:stop]]
        total += count
    return Portion(items, total)


# claude
def waiting_for(user, offset=0, limit=PORTION):
    """Offers that came back, offers to check, new requests, requests nobody works on."""
    working = working_requests(user).values("pk")
    mine = Oferta.objects.filter(
        verification_requested_by=user, status__in=NOT_SENT, from_main__in=working
    )
    V = Oferta.Verification
    if not (user_has_perm(user, "edit_requests")):
        mine = mine.none()
    elif not _changes_all(user):
        mine = mine.filter(from_main__in=_team_requests(user))
    mine = mine.select_related("from_main", "verified_by").order_by("verified_at", "pk")
    to_verify = Oferta.objects.filter(
        pk__in=offers_to_verify(user).values("pk"), from_main__in=working
    )
    to_verify = to_verify.select_related("from_main", "verification_requested_by")
    sources = [
        (
            mine.filter(verification_status=V.REJECTED),
            lambda o: Item("returned", o, o.from_main, o.verified_at),
        ),
        (
            (
                mine.filter(verification_status=V.APPROVED)
                if user_has_perm(user, "send_documents")
                else mine.none()
            ),
            lambda o: Item("approved", o, o.from_main, o.verified_at),
        ),
        (
            to_verify.order_by("verification_requested_at", "pk"),
            lambda o: Item("verify", o, o.from_main, o.verification_requested_at),
        ),
    ]
    leads = _readable(user, RequestNull).order_by("created_at", "pk")
    one_line = leads_people(user) and _scope(user) == Role.RequestScope.ALL
    if (
        user_has_perm(user, "edit_requests")
        and (leads_people(user) or receives_requests(user))
        and not one_line
    ):
        sources.append((leads, lambda r: Item("new_lead", None, r, r.created_at)))
    if leads_people(user):
        nobody = (
            open_requests(user)
            .filter(assigned_to__isnull=True, owners__isnull=True)
            .order_by("created_at", "pk")
        )
        sources.append((nobody, lambda r: Item("nobody", None, r, r.created_at)))
    if not (one_line and user_has_perm(user, "edit_requests")):
        return _join(sources, offset, limit)
    # the administrator: all new requests are one line, the first one
    count = leads.count()
    oldest = leads.first() if count and not offset and limit != 0 else None
    first = 1 if count else 0
    room = limit if offset or limit is None else limit - first
    rest = _join(sources, max(offset - first, 0), room)
    if oldest:
        rest.items.insert(
            0, Item("new_leads", None, oldest, oldest.created_at, count=count)
        )
    rest.total += first
    return rest


# claude — the people side of is_on_documents_team(), for many requests at once
def _changes_all(user):
    return is_admin(user) or _scope(user) == Role.RequestScope.ALL


def _team_requests(user):
    mine = Q(
        pk__in=RequestMain.assigned_to.through.objects.filter(user=user).values(
            "requestmain"
        )
    )
    profile = getattr(user, "profile", None)
    if profile and profile.is_role("department_head"):
        mine |= Q(departments__overlap=profile.head_of_departments or [])
    return RequestMain.objects.filter(mine).values("pk")


# claude
def _reminders(user):
    working = working_requests(user)
    models = (RequestMain, *DOCUMENTS)
    types = ContentType.objects.get_for_models(*models)
    here = Q(
        target_content_type=types[RequestMain],
        target_object_id__in=working.values("pk"),
    )
    for model in DOCUMENTS:
        documents = model.objects.filter(from_main__in=working.values("pk"))
        here |= Q(
            target_content_type=types[model],
            target_object_id__in=documents.values("pk"),
        )
    found = open_reminders_of(user, working, models, types).filter(here)
    return found.select_related("person")


def _tasks(user):
    return open_tasks_of(user).exclude(request__status__in=CLOSED_REQUEST)


# claude — tasks and reminders of one column, the earliest first. A task has a
# day, a reminder a minute: on the same day the task goes first.
def _dated(user, tasks, reminders, offset, limit):
    total = tasks.count() + reminders.count()
    end = None if limit is None else offset + limit
    task_rows = list(tasks.order_by("due_date", "pk")[:end])
    reminder_rows = list(reminders.order_by("next_contact_at", "pk")[:end])
    rows = [((t.due_date, 0, 0, t.pk), t) for t in task_rows]
    for note in reminder_rows:
        moment = timezone.localtime(note.next_contact_at)
        rows.append(((moment.date(), 1, moment.timestamp(), note.pk), note))
    rows = [row for _key, row in sorted(rows, key=lambda pair: pair[0])][offset:end]
    return Portion(_as_items(user, rows), total)


def _as_items(user, rows):
    readable = set(
        _readable(user)
        .filter(
            pk__in=[r.request_id for r in rows if isinstance(r, Task) and r.request_id]
        )
        .values_list("pk", flat=True)
    )
    notes = [row for row in rows if isinstance(row, StepNote)]
    types = ContentType.objects.get_for_models(RequestMain, *DOCUMENTS)
    targets = {}
    for model, kind in types.items():
        ids = [n.target_object_id for n in notes if n.target_content_type_id == kind.pk]
        found = model.objects.filter(pk__in=ids)
        found = found if model is RequestMain else found.select_related("from_main")
        targets.update({(kind.pk, target.pk): target for target in found})
    may_edit = user_has_perm(user, "edit_requests")
    team = (
        None
        if _changes_all(user)
        else set(
            _team_requests(user)
            .filter(
                pk__in=[
                    t.from_main_id
                    for t in targets.values()
                    if not isinstance(t, RequestMain)
                ]
            )
            .values_list("pk", flat=True)
        )
    )
    items = []
    for row in rows:
        if isinstance(row, Task):
            request = (
                row.request if row.request_id in readable else None
            )  # the task is mine, the request may not be
            items.append(Item("task", row, request, row.due_date, can_change=True))
            continue
        target = targets[row.target_content_type_id, row.target_object_id]
        on_request = isinstance(target, RequestMain)
        items.append(
            Item(
                "reminder",
                row,
                target if on_request else target.from_main,
                row.next_contact_at,
                can_change=may_edit
                and (on_request or team is None or target.from_main_id in team),
                mails_client=row.notify == StepNote.Notify.CLIENT,
            )
        )
    return items


# claude
def late_for(user, offset=0, limit=PORTION, old=False):
    """Past their time, at most a month; `old` — the ones before that."""
    now = timezone.now()
    today, border = timezone.localdate(now), timezone.localdate(now) - OLD_AFTER
    tasks, reminders = _tasks(user).filter(due_date__lt=today), _reminders(user).filter(
        next_contact_at__lt=now
    )
    if old:
        tasks, reminders = tasks.filter(due_date__lt=border), reminders.filter(
            next_contact_at__date__lt=border
        )
    else:
        tasks, reminders = tasks.filter(due_date__gte=border), reminders.filter(
            next_contact_at__date__gte=border
        )
    return _dated(user, tasks, reminders, offset, limit)


# claude
def due_on(user, day, offset=0, limit=PORTION):
    """What is for that day; today without what is late already."""
    reminders = _reminders(user).filter(next_contact_at__date=day)
    if day == timezone.localdate():
        reminders = reminders.filter(next_contact_at__gte=timezone.now())
    return _dated(user, _tasks(user).filter(due_date=day), reminders, offset, limit)


# claude
def undated_for(user, offset=0, limit=PORTION):
    tasks = _tasks(user).filter(due_date__isnull=True).order_by("created_at", "pk")
    stop = None if limit is None else offset + limit
    return Portion(_as_items(user, list(tasks[offset:stop])), tasks.count())


# claude — how many things stand on each day, and the first of them in words
def month_for(user, first, last):
    days = {}
    for item in _dated(
        user,
        _tasks(user).filter(due_date__range=(first, last)),
        _reminders(user).filter(next_contact_at__date__range=(first, last)),
        0,
        None,
    ).items:
        day = item.when if item.kind == "task" else timezone.localtime(item.when).date()
        days.setdefault(day, []).append(item)
    return days


# ---- the charts -------------------------------------------------------------


# claude
def ring(user):
    """[(stage, number)] of the open requests; a stage with none is 0."""
    requests = open_requests(user)
    if sees_only_own(user):
        requests = requests.filter(assigned_to=user)
    found = dict(
        with_stage(requests)
        .values_list("stage")
        .annotate(number=Count("pk"))
        .order_by()
    )
    return [(stage, found.get(stage.value, 0)) for stage in Stage]


# claude
def weeks(user):
    """[(monday, received, closed)], only for those who lead."""
    if not leads_people(user):
        return []
    mondays = week_starts()

    def by_week(requests, field):
        rows = (
            since(requests, field, mondays[0])
            .annotate(week=TruncWeek(field))
            .values_list("week")
            .annotate(n=Count("pk"))
            .order_by()
        )
        return {timezone.localtime(week).date(): n for week, n in rows}

    requests = working_requests(user)
    received, closed = by_week(with_received(requests), "received_at"), by_week(
        with_closed(requests), "closed_at"
    )
    return [
        (monday, received.get(monday, 0), closed.get(monday, 0)) for monday in mondays
    ]


# claude
def people(user):
    """[{id, first_name, last_name, username, number, late}]: open requests by
    the people who work on them, nobody (id None) first, only for those who lead.
    A request of two people counts for both, so the sum is no total."""
    if not leads_people(user):
        return []
    rows = (
        open_requests(user)
        .values(
            "assigned_to",
            "assigned_to__first_name",
            "assigned_to__last_name",
            "assigned_to__username",
        )
        .annotate(number=Count("pk"), late=Count("pk", filter=late_condition()))
        .order_by()
    )
    found = [
        {key.removeprefix("assigned_to__"): value for key, value in row.items()}
        for row in rows
    ]
    for row in found:
        row["id"] = row.pop("assigned_to")
    return sorted(
        found,
        key=lambda r: (
            r["id"] is not None,
            -r["number"],
            r["last_name"] or "",
            r["username"] or "",
        ),
    )
