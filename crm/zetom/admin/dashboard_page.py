# claude
"""The dashboard and the day page: words, links and shapes for the numbers of
crm.zetom.services.dashboard. No rule about who sees what lives here."""

import calendar
from datetime import date, timedelta
from math import cos, pi, sin
from urllib.parse import urlencode

from django.template.defaultfilters import capfirst
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import ngettext, npgettext, pgettext

from crm.users.models import Task
from crm.users.services import tasks as task_service
from crm.users.services import workload
from crm.users.utils import user_has_perm
from crm.zetom.models import department_choices
from crm.zetom.services import dashboard
from crm.zetom.services.oferta_verification import _label as offer_name

ON_DASHBOARD = 6  # rows of a column; the script shows as many as fit the screen
PORTION = dashboard.PORTION
MOST = 1000
CHARTS = ("weeks", "stages", "people")


# claude — "?waiting=40": how many rows are open already
def _asked(request, name, default=PORTION):
    raw = request.GET.get(name, "")
    return min(int(raw), MOST) if raw.isdecimal() and len(raw) < 6 else default


def _person(user):
    return (user.get_full_name() or user.username) if user else ""


def _day(moment):
    return timezone.localtime(moment).date() if hasattr(moment, "hour") else moment


def _since(moment):
    return _("since %(day)s") % {"day": f"{_day(moment):%d.%m}"} if moment else ""


# ---- one line of what is to be done -------------------------------------------


# claude
def row(item, user, back):
    """What the row says. `back` is the address the buttons return to."""
    made = globals()[f"_{item.kind}"](item, user)
    request = item.request
    made.setdefault("about", None)
    if request is not None and "about_text" not in made:
        made["about"] = {
            "name": str(request),
            "url": reverse("admin:zetom_requestmain_change", args=[request.pk]),
        }
    return {"late": False, "why": "", "back": back, "item": item, **made}


def _offer(item, title, why, button, mark=""):
    name = offer_name(item.subject)
    url = reverse("admin:zetom_oferta_change", args=[item.subject.pk])
    return {
        "title": title % {"number": name},
        "sort": _("Offer"),
        "why": why,
        "when": _since(item.when),
        "open": {"name": button, "url": url + mark},
    }


def _returned(item, user):
    note = item.subject.verification_note
    why = _("returned: %(note)s") % {"note": note} if note else _("returned")
    return _offer(item, _("Correct the offer %(number)s"), why, _("Correct"))


def _approved(item, user):
    why = _("approved, the client is waiting")
    return _offer(item, _("Send the offer %(number)s"), why, _("Send"), "#send")


def _verify(item, user):
    asks = _person(item.subject.verification_requested_by)
    why = (
        _("asks: %(person)s") % {"person": asks}
        if asks
        else _("asked for verification")
    )
    return _offer(item, _("Check the offer %(number)s"), why, _("Check"))


def _new_lead(item, user):
    names = dict(department_choices())
    where = [str(names.get(code, code)) for code in item.request.departments or []]
    return {
        "title": _("Check the new request"),
        "sort": _("Request"),
        "about_text": str(item.request),
        "why": ", ".join([item.request.get_source_display(), *where]),
        "when": _since(item.when),
        "open": {
            "name": _("Check"),
            "url": reverse("admin:zetom_requestnull_validate", args=[item.request.pk]),
        },
    }


def _new_leads(item, user):
    return {
        "title": _("Check the new requests: %(number)s") % {"number": item.count},
        "sort": _("Request"),
        "about_text": _("the oldest: %(name)s") % {"name": item.request},
        "why": _("nobody checked them"),
        "when": _since(item.when),
        "open": {
            "name": _("Check"),
            "url": reverse("admin:zetom_requestnull_changelist"),
        },
    }


def _nobody(item, user):
    return {
        "title": _("Choose who leads the request"),
        "sort": _("Request"),
        "why": _("nobody leads it"),
        "when": _("request of %(day)s") % {"day": f"{_day(item.when):%d.%m}"},
        "open": {
            "name": _("Choose"),
            "url": reverse("admin:zetom_requestmain_change", args=[item.request.pk]),
        },
    }


# claude — "2 days late", "today, 14:00", "28.12"
def _when(day, clock=""):
    today = timezone.localdate()
    late = (today - day).days
    if late > 0:
        return ngettext("%(n)s day late", "%(n)s days late", late) % {"n": late}
    said = _("today") if not late else f"{day:%d.%m}"
    return f"{said}, {clock}" if clock else said


def _task(item, user):
    task = item.subject
    giver = _person(task.created_by)
    return {
        "title": task.title,
        "title_url": reverse("admin:users_task_change", args=[task.pk]),
        "sort": _("Task"),
        "why": _("from: %(person)s") % {"person": giver} if giver else "",
        "when": _when(task.due_date) if task.due_date else _("no date"),
        "late": bool(task.due_date and task.due_date < timezone.localdate()),
        "done": {"url": reverse("admin:users_task_done", args=[task.pk]), "task": task},
    }


def _reminder(item, user):
    note, moment = item.subject, timezone.localtime(item.when)
    who = str(note.person or "") or note.contact_person
    letter = item.mails_client
    if letter:
        why = _("will e-mail the client")
    else:
        why = _("your reminder") if item.can_change else _("for your information")
        why = f"{why}, {who}" if who else why
    made = {
        "title": note.action or note.text or _("Reminder"),
        "sort": _("Reminder"),
        "why": why,
        "letter": letter,
        "when": _when(moment.date(), f"{moment:%H:%M}"),
        "late": moment < timezone.now(),
    }
    if item.can_change:
        made["done"] = {
            "url": reverse("admin:zetom_reminder_done", args=[note.pk]),
            "note": note,
        }
        if not letter or user_has_perm(user, "send_client_messages"):
            made["move"] = {
                "url": reverse("admin:zetom_reminder_move", args=[note.pk]),
                "fill": {"when": f"{moment:%Y-%m-%dT%H:%M}"},
            }
    return made


# ---- the charts ---------------------------------------------------------------


def _list(**params):
    url = reverse("admin:zetom_requestmain_changelist")
    return f"{url}?{urlencode(params)}" if params else url


# claude
def _weeks(user):
    rows = dashboard.weeks(user)
    top = max([1, *(max(r[1:]) for r in rows)])

    def bar(kind, number, text, **params):
        return {
            "kind": kind,
            "number": number,
            "height": f"{number / top:.4f}",
            "text": text,
            "url": _list(**params) if number else "",
        }

    columns = []
    for monday, received, closed in rows:
        span = f"{monday:%d.%m}–{monday + timedelta(days=6):%d.%m}"
        columns.append(
            {
                "name": f"{monday:%d.%m}",
                "bars": [
                    bar(
                        "received",
                        received,
                        _("received %(days)s") % {"days": span},
                        przyjete=monday.isoformat(),
                    ),
                    bar(
                        "closed",
                        closed,
                        _("closed %(days)s") % {"days": span},
                        zamkniete=monday.isoformat(),
                    ),
                ],
            }
        )
    columns[-1]["name"] = _("now")
    return {
        "columns": columns,
        "received": sum(r[1] for r in rows),
        "closed": sum(r[2] for r in rows),
    }


# claude — a ring in a box of 200 by 200; a piece is the part of the whole
def _piece(start, share):
    def at(radius, turn):
        angle = (turn - 0.25) * 2 * pi
        return f"{100 + radius * cos(angle):.2f} {100 + radius * sin(angle):.2f}"

    if share > 0.9999:
        path = (
            "M100 2A98 98 0 1 1 100 198A98 98 0 1 1 100 2Z"
            "M100 42A58 58 0 1 0 100 158A58 58 0 1 0 100 42Z"
        )
    else:
        end, big = start + share, int(share > 0.5)
        path = (
            f"M{at(98, start)}A98 98 0 {big} 1 {at(98, end)}"
            f"L{at(58, end)}A58 58 0 {big} 0 {at(58, start)}Z"
        )
    x, y = at(78, start + share / 2).split()
    return {"path": path, "x": x, "y": y, "wide": share > 0.035}


# claude
def _stages(user):
    own = {"przypisany": "me"} if dashboard.sees_only_own(user) else {}
    rows = dashboard.ring(user)
    total = sum(number for _stage, number in rows)
    start, stages = 0, []
    for index, (stage, number) in enumerate(rows):
        if stage == dashboard.Stage.FINISHED and not number:
            continue  # rare: every document is closed, the request is not
        share = number / total if total else 0
        stages.append(
            {
                "index": index,
                "name": stage.label,
                "number": number,
                "url": _list(etap=stage.value, **own) if number else "",
                "piece": _piece(start, share) if number else None,
            }
        )
        start += share
    return {"stages": stages, "total": total}


# claude
def _people(user):
    rows = dashboard.people(user)
    # claude — to-do 17: open tasks next to the requests, from the same task
    # list the number opens, only for those who give tasks; people with tasks
    # only come last and only those of the "Kto co robi" page (workload_for),
    # so a head sees nobody from another department
    gives_tasks = workload.can_open(user)
    tasks = workload.open_tasks_by_person(user) if gives_tasks else {}
    shown = {r["id"] for r in rows}
    rows += [
        {"id": p.user.pk, "first_name": p.user.first_name, "last_name": p.user.last_name, "username": p.user.username, "number": 0, "late": 0}
        for p in sorted(workload.workload_for(user) if gives_tasks else [], key=lambda p: (p.user.last_name, p.user.username))
        if p.task_count and p.user.pk not in shown
    ]
    top = max([1, *(r["number"] for r in rows)])
    made = []
    for r in rows:
        open_tasks = len(tasks.get(r["id"], ((), ()))[0]) if r["id"] else 0
        who = {"przypisany": r["id"] or "none"}
        name = f"{r['first_name'] or ''} {r['last_name'] or ''}".strip()
        made.append(
            {
                "name": (name or r["username"]) if r["id"] else _("Unassigned"),
                "number": r["number"],
                "late": r["late"],
                "rest": r["number"] - r["late"],
                "width": f"{100 * r['number'] / top:.2f}",
                "url": _list(stan="otwarte", **who),
                "late_url": _list(stan="po-terminie", **who),
                "tasks": open_tasks,
                "tasks_url": _tasks_of(r["id"]) if open_tasks else "",
            }
        )
    page = reverse("user_workload") if gives_tasks else ""
    return {"rows": made, "page": page, "tasks": gives_tasks}


# claude — the same rows as the number next to a person
def _tasks_of(user_id):
    query = urlencode({"assigned_to__id__exact": user_id, "status__exact": Task.Status.OPEN})
    return f"{reverse('admin:users_task_changelist')}?{query}"


# claude — a tab is a link, so the page works without a script; the script only
# saves the trip and remembers the choice
def charts(request):
    user = request.user
    leads = dashboard.leads_people(user)
    asked = request.GET.get("chart") or request.COOKIES.get("zt_chart")
    current = asked if leads and asked in CHARTS else CHARTS[0] if leads else "stages"
    own = dashboard.sees_only_own(user)
    links = {
        "weeks": (_("List of all requests"), _list(czyje="wszystkie")),
        "stages": (
            (_("List of my requests"), _list(stan="otwarte", przypisany="me"))
            if own
            else (_("List of open requests"), _list(stan="otwarte"))
        ),
        "people": (_("List of late requests"), _list(stan="po-terminie")),
    }
    names = {
        "weeks": _("Received and closed"),
        "stages": _("Stages"),
        "people": pgettext("those who work here", "People"),
    }
    data = {"stages": _stages(user)}
    if leads:
        data |= {"weeks": _weeks(user), "people": _people(user)}
        title = _("Requests in charts")
    else:
        title = _("Where my requests are") if own else _("Where the requests are")
    return {
        "title": title,
        "leads": leads,
        "tabs": [
            {
                "key": key,
                "name": names[key],
                "on": key == current,
                "list": {"name": links[key][0], "url": links[key][1]},
                "data": data[key],
            }
            for key in CHARTS
            if key in data
        ],
    }


# ---- the month ------------------------------------------------------------------


# claude
def month(request, first, selected=None, entries=None):
    """Days with words in them. `entries` ({day: number}) are the person's own
    actions; they are counted only when asked for, that is the dear part."""
    user, today = request.user, timezone.localdate()
    first = first.replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    can_ask = user_has_perm(user, "edit_requests")
    asked = can_ask and request.COOKIES.get("zt_entries") == "1"
    if asked and entries is None:
        entries = own_entries(user, first)
    found = dashboard.month_for(user, first, last)
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(
        first.year, first.month
    ):
        cells = []
        for day in week:
            if day.month != first.month:
                cells.append(None)
                continue
            items, late = found.get(day, []), day < today
            words = {"n": len(items)}
            long = short = ""
            if items and late:
                long = _("%(n)s late") % words
                short = (
                    npgettext("a narrow cell", "%(n)s late", "%(n)s late", len(items))
                    % words
                )
            elif items:
                long = short = (
                    ngettext("%(n)s to do", "%(n)s to do", len(items)) % words
                )
            cells.append(
                {
                    "date": day,
                    "full": date_format(day, "l, j E Y"),
                    "today": day == today,
                    "on": day == (selected or today),
                    "late": late,
                    "long": long,
                    "short": short,
                    "number": len(items),
                    "first": _title(items[0]) if items else "",
                    "entries": (entries or {}).get(day, 0) if asked else 0,
                }
            )
        weeks.append(cells)
    before = first - timedelta(days=1)
    after = last + timedelta(days=1)
    return {
        "title": capfirst(date_format(first, "F Y")),
        "first": first,
        "weeks": weeks,
        "day_names": [
            _("Mon"),
            _("Tue"),
            _("Wed"),
            _("Thu"),
            _("Fri"),
            _("Sat"),
            _("Sun"),
        ],
        "previous": before.replace(day=1) if first.year > 1900 else None,
        "next": after if last.year < 9998 else None,
        "selected": selected,
        "can_ask_entries": can_ask,
        "entries": asked,
        "url": reverse("admin:zetom_requestmain_activity_calendar"),
        "part_url": reverse("admin:zetom_dashboard_month"),
    }


def _title(item):
    if isinstance(item.subject, Task):
        return item.subject.title
    return item.subject.action or item.subject.text


def own_entries(user, first):
    from crm.users.services.activity_calendar import calendar_activity

    return entries_of(calendar_activity(user, first, first))


def entries_of(activity):
    return {
        cell["date"]: cell["count"]
        for week in activity["weeks"]
        for cell in week
        if cell["in_month"]
    }


# ---- the dashboard ----------------------------------------------------------------


# claude — the bar with "Undo" after a task was marked done here
def _just_done(request):
    raw = request.GET.get("done", "")
    if not raw.isdecimal() or len(raw) > 9:
        return None
    return Task.objects.filter(
        pk=raw,
        assigned_to=request.user,
        status=Task.Status.DONE,
        done_at__gte=timezone.now() - timedelta(minutes=5),
    ).first()


# claude — "2026-11", or None
def month_of(raw):
    try:
        first = date.fromisoformat(f"{raw}-01")
    except ValueError:
        return None
    return first if 1900 <= first.year <= 9998 else None


# claude — DASHBOARD_CALLBACK of Unfold (config/unfold_config.py)
def dashboard_callback(request, context):
    user, today = request.user, timezone.localdate()
    may_view = user_has_perm(user, "view_requests")
    day_url = reverse("admin:zetom_requestmain_activity_calendar")
    here = reverse("admin:index")
    old = dashboard.late_for(user, limit=0, old=True).total
    undated = dashboard.undated_for(user, limit=0).total
    more_url = day_url if may_view else reverse("admin:users_task_changelist")
    columns = [
        {
            "key": "waiting",
            "title": _("Waiting for you"),
            "found": dashboard.waiting_for(user, limit=ON_DASHBOARD),
        },
        {
            "key": "late",
            "title": _("Late"),
            "found": dashboard.late_for(user, limit=ON_DASHBOARD),
            "more": old
            and {
                "text": _("Show those late by more than 30 days: %(n)s") % {"n": old},
                "url": f"{more_url}?old=1#old" if may_view else more_url,
            },
        },
        {
            "key": "today",
            "title": _("For today"),
            "found": dashboard.due_on(user, today, limit=ON_DASHBOARD),
            "more": undated
            and {
                "text": _("Show those with no date: %(n)s") % {"n": undated},
                "url": f"{more_url}#undated" if may_view else more_url,
            },
        },
    ]
    for column in columns:
        found = column.pop("found")
        column["total"] = found.total
        column["rows"] = [row(item, user, here) for item in found.items]
        column["shown"] = len(found.items)
        column["narrow"] = not (found.total or column.get("more"))
    page = {
        "columns": columns,
        "empty": all(c["narrow"] for c in columns),
        "tracks": " ".join(
            "172px" if c["narrow"] else "minmax(0, 1fr)" for c in columns
        ),
        "most": max([1, *(c["shown"] for c in columns)]),
        "total": sum(c["total"] for c in columns) + old + undated,
        "only_looks": may_view and not user_has_perm(user, "edit_requests"),
        "just_done": _just_done(request),
        "here": here,
        "day_url": more_url,
        "may_view": may_view,
        "may_add": user_has_perm(user, "edit_requests") and may_view,
    }
    if may_view:
        page["charts"] = charts(request)
        page["month"] = month(request, month_of(request.GET.get("month")) or today)
    name = user.first_name or user.username
    return {
        **context,
        "page": page,
        "shell_heading": {
            "title": _("Hello, %(name)s") % {"name": name},
            "note": date_format(today, "l, j E Y"),
        },
    }


# ---- the day ------------------------------------------------------------------------


# claude — a time still ahead for a reminder set for today
def _next_hour():
    now = timezone.localtime()
    return f"{now.hour + 1:02d}:00" if now.hour < 23 else "23:59"


# claude
def day_context(request, day, activity):
    """Everything for one day; for today also what waits, what is late and what
    has no date. `activity` is calendar_activity() of that day."""
    user, today = request.user, timezone.localdate()
    url = reverse("admin:zetom_requestmain_activity_calendar")
    # the buttons return to the same day with the same parts open
    kept = {
        name: str(_asked(request, name))
        for name in ("waiting", "old")
        if day == today and name in request.GET
    }
    if day != today:
        kept = {"date": day.isoformat()}
    here = f"{url}?{urlencode(kept)}" if kept else url
    distance = (day - today).days
    groups = []

    def group(key, title, found, late=False, parameter=""):
        if not found.total:
            return
        left = found.total - len(found.items)
        more = None
        if left and parameter:
            asked = {**request.GET.dict(), parameter: len(found.items) + PORTION}
            more = {
                "url": f"?{urlencode(asked)}#{key}",
                "text": _("Show more: %(n)s") % {"n": min(left, PORTION)},
            }
        rows = [row(item, user, here) for item in found.items]
        groups.append(
            {
                "key": key,
                "title": title,
                "total": found.total,
                "shown": len(rows),
                "rows": rows,
                "late": late,
                "more": more,
            }
        )

    if distance:
        group("day", "", dashboard.due_on(user, day, limit=None))
    else:
        waiting = dashboard.waiting_for(user, limit=_asked(request, "waiting"))
        group("waiting", _("Waiting for you"), waiting, parameter="waiting")
        group("late", _("Late"), dashboard.late_for(user, limit=None), late=True)
        open_old = "old" in request.GET
        old = dashboard.late_for(
            user,
            limit=max(_asked(request, "old"), PORTION) if open_old else 0,
            old=True,
        )
        if open_old:
            group("old", _("Late by more than 30 days"), old, True, "old")
        elif old.total:
            groups.append(
                {
                    "key": "old",
                    "line": {
                        "url": "?old=1#old",
                        "text": _("Show those late by more than 30 days: %(n)s")
                        % {"n": old.total},
                    },
                }
            )
        group("today", _("For today"), dashboard.due_on(user, today, limit=None))
        group("undated", _("No date"), dashboard.undated_for(user, limit=None))

    may_edit = user_has_perm(user, "edit_requests")
    gives_tasks = task_service.can_give_tasks(user)
    near = {0: _("today"), 1: _("tomorrow"), -1: _("yesterday")}
    if distance in near:
        note = near[distance]
    elif distance > 0:
        note = _("days from today: %(n)s") % {"n": distance}
    else:
        note = _("days ago: %(n)s") % {"n": -distance}
    add = None
    if distance >= 0 and (may_edit or gives_tasks):
        add = {
            "url": reverse("admin:zetom_day_add"),
            "requests_url": reverse("admin:zetom_day_requests"),
            "reminder": may_edit,
            "task": gives_tasks,
            "people": task_service.assignee_choices(user) if gives_tasks else [],
            "time": "09:00" if distance else _next_hour(),
        }
    entries = entries_of(activity)
    return {
        "page": {
            "day": day,
            "distance": distance,
            "groups": groups,
            "only_looks": not may_edit,
            "just_done": _just_done(request),
            "here": here,
            "url": url,
            "previous": day - timedelta(days=1),
            "next": day + timedelta(days=1),
            "add": add,
            "min": f"{today.isoformat()}T00:00",
            "month": month(request, day, selected=day, entries=entries),
        },
        "shell_heading": {
            "title": capfirst(date_format(day, "l, j E Y")),
            "note": note,
            "back_url": reverse("admin:index"),
            "back_title": _("Dashboard"),
        },
    }
