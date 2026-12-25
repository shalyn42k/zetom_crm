# claude
"""The page with the list of requests: words, links and the panel of filters.
Which requests, in what order and in which group is services/request_list.py;
who sees them is still RequestMainAdmin.get_queryset."""

from django.contrib.admin.views.main import PAGE_VAR, ChangeList
from django.template.defaultfilters import truncatechars
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from crm.status_manager.services.statuses import RequestStatus
from crm.users.models import Role
from crm.zetom.models import RequestSource, StepNote, department_choices
from crm.zetom.services.dashboard import leads_people
from crm.zetom.services.request_list import (
    CHANGED,
    CLOSED,
    GROUPS,
    NEWEST,
    OLDEST,
    ORDERS,
    OURS,
    URGENT,
    WAITING,
    entries_of,
    overview,
    users_of,
)
from crm.zetom.services.request_way import State

from .document_window import client_name
from .filters import (
    AssigneeFilter,
    ClosedWeekFilter,
    DepartmentFilter,
    OpenFilter,
    ReceivedWeekFilter,
    StageFilter,
)
from .request_card import MISSING, SQUARE, _name, number_of, request_code

SCOPE, GROUP, ORDER, SHOW_CLOSED = "czyje", "grupa", "kolej", "koniec"
MINE, ALL = "moje", "wszystkie"
SOURCE, STATUS = "source__exact", "status__exact"

GROUP_TEXT = {
    URGENT: (
        gettext_lazy("Urgent"),
        gettext_lazy("late, due today or waiting for a decision"),
    ),
    OURS: (gettext_lazy("Our move"), gettext_lazy("the next step is ours")),
    WAITING: (
        gettext_lazy("Waiting for others"),
        gettext_lazy("for the client or for a check"),
    ),
    CLOSED: (
        gettext_lazy("Closed"),
        gettext_lazy("the offer, the order and the application are done"),
    ),
}
ORDER_TEXT = (
    ("", gettext_lazy("most urgent first")),
    (NEWEST, gettext_lazy("newest first")),
    (OLDEST, gettext_lazy("oldest first")),
    (CHANGED, gettext_lazy("recently changed")),
)
NEXT = {
    State.PREPARING: gettext_lazy("Finish the offer"),
    State.READY: gettext_lazy("Send it to the client"),
    State.CLIENT: gettext_lazy("The client decides"),
    State.OFFER_CLOSED: gettext_lazy("Create another offer or cancel the request"),
    State.ORDER: gettext_lazy("Fill in and send the order"),
    State.ORDER_SENT: gettext_lazy("Create the application"),
    State.ORDER_CLOSED: gettext_lazy("Create the application"),
    State.APPLICATION: gettext_lazy("Fill in and send the application"),
    State.APPLICATION_SENT: gettext_lazy("Mark the application as done"),
}


# claude
class RequestList(ChangeList):
    """Django reads the filters and the search; the order, the groups and the
    page are ours. `queryset` holds everything the filters left."""

    def get_filters_params(self, params=None):
        params = super().get_filters_params(params)
        for own in (SCOPE, GROUP, ORDER, SHOW_CLOSED):
            params.pop(own, None)
        return params

    def _asked(self, name, values):
        value = self.params.get(name, "")
        return value if value in values else ""

    def get_results(self, request):
        user = request.user
        self.scope = self._asked(SCOPE, (MINE, ALL))
        self.group = self._asked(GROUP, GROUPS)
        self.sort = self._asked(ORDER, ORDERS)
        self.narrow = bool(self.query or self.group or self.get_filters_params())
        # an address with a filter and no word whose means all: this is how the
        # charts of the dashboard and the search in the header come here
        scope = {MINE: True, ALL: False}.get(self.scope, False if self.narrow else None)
        dated = {
            STATUS,
            ReceivedWeekFilter.parameter_name,
            ClosedWeekFilter.parameter_name,
        }
        self.closed_shown = bool(
            self.query
            or self.group == CLOSED
            or self.params.get(SHOW_CLOSED)
            or dated & set(self.params)
        )
        view = self.overview = overview(
            user,
            self.root_queryset,
            self.queryset,
            scope=scope,
            group=self.group,
            order=self.sort,
            closed=self.closed_shown,
        )
        self.scope = MINE if view.only_mine else ALL
        size = self.list_per_page
        self.pages = max(1, -(-len(view.order) // size))
        self.page_num = min(max(1, self.page_num), self.pages)
        first = (self.page_num - 1) * size
        pks = view.order[first : first + size]
        entries = {pk: view.entries[pk] for pk in pks if pk in view.entries}
        closed = [pk for pk in pks if pk not in entries]
        if closed:
            entries |= entries_of(user, self.model.objects.filter(pk__in=closed))
        self.page_entries = [entries[pk] for pk in pks]
        self.first = first + 1
        self.last = first + len(pks)

        self.result_list = [entry.request for entry in self.page_entries]
        self.result_count = self.full_result_count = sum(view.found.values())
        self.show_full_result_count = True
        self.show_admin_actions = self.can_show_all = False
        self.multi_page = self.pages > 1
        self.paginator = self.model_admin.get_paginator(request, view.order, size)

    # ---- what the template shows ----------------------------------------------

    def link(self, **changes):
        """This list with a change: a value of None takes the filter away."""
        gone = [PAGE_VAR, *(name for name, value in changes.items() if value is None)]
        kept = {name: value for name, value in changes.items() if value is not None}
        return self.get_query_string({SCOPE: self.scope, **kept}, gone)

    def panel(self, request):
        user, view = request.user, self.overview
        chips = self._chips()
        fields = self._fields()
        chosen = sum(bool(field["value"]) for field in fields)
        elsewhere = view.urgent_elsewhere if leads_people(user) else 0
        numbers = sum(entry.late for entry in view.urgent)
        today = sum(entry.today for entry in view.urgent)
        waiting = len(view.urgent) - numbers - today
        parts = [
            text % {"n": number}
            for number, text in (
                (numbers, _("%(n)s late")),
                (today, _("%(n)s due today")),
                (waiting, _("%(n)s waiting for a decision")),
            )
            if number
        ]
        open_here = view.mine if view.only_mine else view.all
        turned = {NEWEST: OLDEST, OLDEST: None}.get(self.sort, NEWEST)
        return {
            "scopes": [
                {
                    "name": name,
                    "number": number,
                    "url": self.link(**{SCOPE: value}),
                    "current": self.scope == value,
                }
                for value, name, number in (
                    (MINE, _("Mine"), view.mine),
                    (ALL, _("All"), view.all),
                )
            ],
            "scope": self.scope,
            "urgent": len(view.urgent),
            "urgent_text": ", ".join(parts),
            "elsewhere": elsewhere,
            "elsewhere_url": f"?{SCOPE}={ALL}&{GROUP}={URGENT}",
            "has_open": bool(open_here),
            "orders": [
                {"value": value, "name": name, "current": value == self.sort}
                for value, name in ORDER_TEXT
            ],
            "sort": self.sort,
            "sort_url": self.link(**{ORDER: turned}),
            "fields": fields,
            "chosen": chosen,
            "chips": chips,
            # a value that has no field of its own goes on with the form
            "kept": [
                (name, self.params[name])
                for name in (
                    STATUS,
                    OpenFilter.parameter_name,
                    ReceivedWeekFilter.parameter_name,
                    ClosedWeekFilter.parameter_name,
                    SHOW_CLOSED,
                )
                if name in self.params
            ],
            "narrow": self.narrow,
            "clear_url": f"?{SCOPE}={self.scope}",
            "all_url": self.link(**{SCOPE: ALL}),
            "bodies": self._bodies(user),
            "found": self.result_count,
            "listed": len(view.order),
            "first": self.first,
            "last": self.last,
            "pages": self.pages,
            "before": self._page(self.page_num - 1),
            "after": self._page(self.page_num + 1),
        }

    def _page(self, number):
        if not 1 <= number <= self.pages:
            return ""
        return self.get_query_string({SCOPE: self.scope, PAGE_VAR: number})

    def _fields(self):
        specs = {type(spec): spec for spec in self.filter_specs}
        sources = [c for c in RequestSource.choices if c[0] != RequestSource.PARENT]
        made = []
        for name, label, kind, options in (
            (None, _("Stage"), StageFilter, ()),
            (GROUP, _("Show"), None, [(g, GROUP_TEXT[g][0]) for g in GROUPS]),
            (None, _("Who works on it"), AssigneeFilter, ()),
            (None, _("Department"), DepartmentFilter, ()),
            (SOURCE, _("Where it came from"), None, sources),
        ):
            if kind:
                if kind not in specs:
                    continue  # nothing to choose from
                name, options = kind.parameter_name, specs[kind].lookup_choices
            made.append({"name": name, "label": label, "options": options})
        for field in made:
            value = self.params.get(field["name"], "")
            field["value"] = value
            field["options"] = [
                {"value": key, "name": name, "current": str(key) == value}
                for key, name in field["options"]
            ]
        return made

    def _chips(self):
        """Filters that came with an address; there is no field for them."""
        made = []
        for spec in self.filter_specs:
            if not isinstance(spec, (OpenFilter, ReceivedWeekFilter, ClosedWeekFilter)):
                continue
            names = dict(spec.lookup_choices)
            if spec.value():
                name = names.get(spec.value(), spec.value())
                if not isinstance(spec, OpenFilter):
                    name = f"{spec.title}: {name}"
                made.append(
                    {"name": name, "url": self.link(**{spec.parameter_name: None})}
                )
        status = self.params.get(STATUS)
        if status:
            name = dict(RequestStatus.choices).get(status, status)
            made.append({"name": name, "url": self.link(**{STATUS: None})})
        return made

    def _bodies(self, user):
        """The groups that have a row on this page; without groups one body."""
        words = _Words(user, self.page_entries)
        made = []
        if self.sort:
            rows = [words.row(entry) for entry in self.page_entries]
            if rows:
                made.append({"rows": rows})
        for name in (CLOSED,) if self.sort else GROUPS:
            rows = [words.row(e) for e in self.page_entries if e.group == name]
            number = self.overview.found[name]
            folds = name == CLOSED and not (self.query or self.group)
            hidden = folds and not self.closed_shown and number
            opened = folds and bool(self.params.get(SHOW_CLOSED))
            if self.sort:  # the closed ones stand among the others
                rows = []
                hidden = hidden or (opened and number)
            if not rows and not (hidden and self.page_num == self.pages):
                continue
            made.append(
                {
                    "name": name,
                    "title": GROUP_TEXT[name][0],
                    "text": GROUP_TEXT[name][1],
                    "number": number,
                    "rows": rows,
                    "show_url": (
                        self.link(**{SHOW_CLOSED: "1"}) if hidden and not opened else ""
                    ),
                    "hide_url": self.link(**{SHOW_CLOSED: None}) if opened else "",
                }
            )
        return made


# claude
class _Words:
    """The rows of one page: names of people, roles and departments are read once."""

    def __init__(self, user, entries):
        self.user = user
        self.people = users_of(entries)
        self.departments = dict(department_choices())
        self.today = timezone.localdate()
        first = [entry.reminders[0] for entry in entries if entry.reminders]
        ids = [note.pk for note in first]
        notes = StepNote.objects.filter(pk__in=ids).select_related("author")
        self.notes = notes.prefetch_related("notify_users").in_bulk()
        self.roles = {}
        if any(note.notify == StepNote.Notify.ROLES for note in first):
            self.roles = {role.code: str(role) for role in Role.objects.all()}

    def row(self, entry):
        request = entry.request
        chain = entry.way.chain
        state = chain.state if chain else None
        closed = entry.group == CLOSED
        code = request_code(request)
        departments = [
            str(self.departments.get(c, c)) for c in request.departments or []
        ]
        title = request.company_name or client_name(request) or code
        main, others = self._team(entry)
        return {
            "pk": request.pk,
            "url": reverse("admin:zetom_requestmain_change", args=[request.pk]),
            "title": title,
            "code": code,
            "departments": ", ".join(departments),
            "square": "ready" if closed else SQUARE.get(state, "draft"),
            "state": (
                request.get_status_display()
                if closed
                else state.label if state else _("No offer yet")
            ),
            "text": "" if closed else self._next(entry, chain, state),
            "reminder": None if closed else self._reminder(entry),
            "you": self.user.pk in entry.main,
            "main": main,
            "others": others,
            "received": request.received_at,
            "offers": len(entry.offers),
            "net": entry.net,
        }

    def _team(self, entry):
        main = list(entry.main)
        if self.user.pk in main:
            main.remove(self.user.pk)
            main.insert(0, self.user.pk)
        rest = [*main[1:], *(pk for pk in entry.team if pk not in main)]
        names = [_name(self.people[pk]) for pk in (*main[:1], *rest)]
        return (names[0], names[1:]) if main else ("", names)

    def _next(self, entry, chain, state):
        if (entry.nobody or entry.way.nobody) and not entry.rights.asked:
            return _("Nobody leads it yet")
        if entry.way.missing:
            return " ".join(str(MISSING[part]) for part in entry.way.missing)
        if chain is None:
            return _("Create the offer")
        offer = chain.offer
        if state == State.CHECKING:
            if offer.pk in entry.rights.asked:
                text = _("%(name)s asks you to check it") % {
                    "name": _name(offer.verification_requested_by)
                }
            else:
                names = ", ".join(_name(u) for u in entry.asked[offer.pk])
                text = (
                    _("Checked by: %(names)s") % {"names": names}
                    if names
                    else _("Another person has to check it")
                )
        elif state == State.RETURNED:
            note = truncatechars(offer.verification_note, 120)
            text = _("Remark: %(note)s") % {"note": note}
        else:
            text = str(NEXT.get(state, ""))
        return f"{number_of(chain.last)}. {text}" if len(entry.chains) > 1 else text

    def _reminder(self, entry):
        if not entry.reminders:
            return None
        note = self.notes[entry.reminders[0].pk]
        when = timezone.localtime(note.next_contact_at)
        days = (self.today - when.date()).days
        if entry.late and days:
            text = ngettext("%(n)s day late", "%(n)s days late", days) % {"n": days}
        elif entry.late:
            text = _("Late, today %(time)s") % {"time": f"{when:%H:%M}"}
        elif entry.today:
            text = _("Today %(time)s") % {"time": f"{when:%H:%M}"}
        else:
            text = date_format(when, "d.m.Y")
        return {
            "when": text,
            "late": entry.late,
            "today": entry.today,
            "text": note.action or truncatechars(note.text, 120) or _("Reminder"),
            "who": self._whom(note),
            "more": len(entry.reminders) - 1,
        }

    def _whom(self, note):
        kinds = StepNote.Notify
        if note.notify == kinds.ROLES:
            return ", ".join(self.roles.get(code, code) for code in note.notify_roles)
        if note.notify == kinds.USERS:
            return ", ".join(_name(person) for person in note.notify_users.all())
        if note.notify == kinds.CLIENT:
            return note.notify_label
        return _name(note.author) if note.author else ""
