# claude
"""The list of requests: whose they are, what waits longest and in which group
each one stands. The next step comes from request_way.py, the same as on the
card. The number of queries does not depend on the number of requests; there
are no words for the screen here."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.utils import timezone

from crm.status_manager.services.statuses import RequestStatus
from crm.users.models import Role
from crm.users.utils import user_has_perm
from crm.zetom.models import Oferta, RequestMain, StepNote, Wniosek, Zlecenie
from crm.zetom.services.oferta_verification import asked_people, can_verify
from crm.zetom.services.per_req_perms import (
    can_manage_owners,
    is_admin,
    is_dep_head_of_req,
)
from crm.zetom.services.request_periods import with_received
from crm.zetom.services.request_way import Rights, State, Way, chains_of, way_of
from crm.zetom.services.step_notes import OPEN_REMINDER_FILTER

URGENT, OURS, WAITING, CLOSED = GROUPS = ("pilne", "nasz-ruch", "czekamy", "zamkniete")
NEWEST, OLDEST, CHANGED = ORDERS = ("nowe", "stare", "zmiana")


# claude
@dataclass
class Entry:
    request: RequestMain
    main: list = field(default_factory=list)  # people, by pk
    team: list = field(default_factory=list)
    offers: list = field(default_factory=list)
    chains: list = field(default_factory=list)
    asked: dict = field(default_factory=dict)  # offer pk → people
    rights: Rights = field(default_factory=Rights)
    way: Way = field(default_factory=Way)
    reminders: list = field(default_factory=list)  # open ones, the soonest first
    group: str = OURS
    late: bool = False
    today: bool = False

    @property
    def nobody(self):
        """Neither a main person nor anybody in the team."""
        return not self.main and not self.team

    @property
    def net(self):
        return sum(offer.price or 0 for offer in self.offers)

    def concerns(self, user):
        """Mine: I work on it, I lead it, I was asked, or I say who leads it."""
        return (
            user.pk in self.main
            or user.pk in self.team
            or bool(self.rights.asked)
            or (not self.main and self.rights.choose_main)
        )


# claude
def _by_request(rows):
    found = defaultdict(list)
    for row in rows:
        found[row.from_main_id].append(row)
    return found


# claude
def _people(relation, ids):
    """request pk → pks of the people, by their names."""
    found = defaultdict(list)
    names = ("user__first_name", "user__last_name", "user__username")
    rows = relation.objects.filter(requestmain__in=ids).order_by(*names)
    for request, user in rows.values_list("requestmain_id", "user_id"):
        found[request].append(user)
    return found


# claude
def _reminders(ids, documents):
    """Of the request and of its documents, whoever they are for."""
    types = ContentType.objects.get_for_models(RequestMain, Oferta, Zlecenie, Wniosek)
    home = {(types[RequestMain].pk, pk): pk for pk in ids}
    for document in documents:
        home[types[type(document)].pk, document.pk] = document.from_main_id
    targets = defaultdict(list)
    for kind, pk in home:
        targets[kind].append(pk)
    where = Q(pk__in=[])
    for kind, pks in targets.items():
        where |= Q(target_content_type=kind, target_object_id__in=pks)
    found = defaultdict(list)
    notes = StepNote.objects.filter(where, OPEN_REMINDER_FILTER)
    for note in notes.exclude(next_contact_at=None).order_by("next_contact_at", "pk"):
        found[home[note.target_content_type_id, note.target_object_id]].append(note)
    return found


# claude — is_on_documents_team() with the people already read: that one asks
# the database about each request (test_request_list.py compares the two)
def _on_team(user, request, team):
    if is_admin(user):
        return True
    role = getattr(getattr(user, "profile", None), "role", None)
    if role is None:
        return False
    return (
        role.request_scope == Role.RequestScope.ALL
        or is_dep_head_of_req(user, request)
        or user.pk in team
    )


# claude
def _group(entry, state):
    if entry.request.status == RequestStatus.closed:
        return CLOSED
    if entry.late or entry.today or entry.nobody or entry.rights.asked:
        return URGENT
    if entry.way.nobody:  # the step of the card: choose the main person
        return OURS
    return WAITING if state in (State.CHECKING, State.CLIENT) else OURS


# claude
def entries_of(user, requests):
    """{pk: Entry} of a queryset of RequestMain, for the eyes of `user`."""
    entries = {r.pk: Entry(r) for r in with_received(requests).order_by()}
    ids = list(entries)
    offers = list(
        Oferta.objects.filter(from_main__in=ids).select_related(
            "verification_requested_by"
        )
    )
    orders = list(Zlecenie.objects.filter(from_main__in=ids))
    applications = list(Wniosek.objects.filter(from_main__in=ids))
    of_offers, of_orders, of_applications = map(
        _by_request, (offers, orders, applications)
    )
    main = _people(RequestMain.owners.through, ids)
    team = _people(RequestMain.assigned_to.through, ids)
    reminders = _reminders(ids, [*offers, *orders, *applications])
    asked = asked_people(offers)
    edits, sends = (
        user_has_perm(user, code) for code in ("edit_requests", "send_documents")
    )
    now = timezone.now()
    today = timezone.localdate(now)
    for pk, entry in entries.items():
        request = entry.request
        entry.main, entry.team = main[pk], team[pk]
        # is_owner_of_req() keeps its answer here
        request.__dict__["_owner_ids_cache"] = frozenset(entry.main)
        entry.offers = of_offers[pk]
        for offer in entry.offers:
            offer.from_main = request
            entry.asked[offer.pk] = asked[offer.pk]
        entry.rights = Rights(
            choose_main=can_manage_owners(user, request),
            add_offer=edits,
            documents=edits and _on_team(user, request, entry.team),
            send=sends,
            asked=frozenset(
                offer.pk
                for offer in entry.offers
                if user in asked[offer.pk] and can_verify(user, offer)
            ),
        )
        entry.chains = chains_of(entry.offers, of_orders[pk], of_applications[pk])
        entry.way = way_of(request.status, entry.chains, bool(entry.main), entry.rights)
        entry.reminders = reminders[pk]
        if entry.reminders:
            first = entry.reminders[0].next_contact_at
            entry.late = first < now
            entry.today = not entry.late and timezone.localdate(first) == today
        entry.group = _group(entry, entry.way.chain and entry.way.chain.state)
    return entries


# claude
def _urgency(entry):
    received = entry.request.received_at
    if entry.group == URGENT:
        if entry.late or entry.today:
            return 0, entry.reminders[0].next_contact_at, received
        return (1 if entry.rights.asked else 2), received, received
    returned = entry.way.chain and entry.way.chain.state == State.RETURNED
    return (0 if returned else 1), received, received


# claude
@dataclass
class Overview:
    """All open requests a person may see and those of them the filters left."""

    mine: int = 0
    all: int = 0
    urgent: list = field(default_factory=list)  # entries of the chosen side
    urgent_elsewhere: int = 0
    only_mine: bool = True
    found: dict = field(default_factory=dict)  # group → number
    order: list = field(default_factory=list)  # pks, in the order of the page
    entries: dict = field(default_factory=dict)  # the open ones


# claude
def overview(user, visible, matching, *, scope=None, group="", order="", closed=False):
    """`matching` is `visible` after the filters. `scope`: True mine, False
    all, None mine if there is anything. `closed`: the closed ones stand in
    the list too, else they are only counted."""
    view = Overview()
    is_closed = Q(status=RequestStatus.closed)
    view.entries = entries_of(user, _plain(visible.exclude(is_closed)))
    mine = {pk for pk, entry in view.entries.items() if entry.concerns(user)}
    view.mine, view.all = len(mine), len(view.entries)
    view.only_mine = bool(mine) if scope is None else scope
    side = mine if view.only_mine else set(view.entries)
    view.urgent = [view.entries[pk] for pk in side if view.entries[pk].group == URGENT]
    view.urgent_elsewhere = sum(
        entry.group == URGENT and pk not in side for pk, entry in view.entries.items()
    )

    left = set(matching.exclude(is_closed).order_by().values_list("pk", flat=True))
    rows = defaultdict(list)
    for pk in side & left:
        rows[view.entries[pk].group].append(pk)
    done = _plain(matching.filter(is_closed))
    if view.only_mine:
        done = done.filter(
            Q(pk__in=_of(user, RequestMain.owners.through))
            | Q(pk__in=_of(user, RequestMain.assigned_to.through))
        )
    dates = {
        pk: (received, updated)
        for pk, received, updated in with_received(done)
        .order_by()
        .values_list("pk", "received_at", "updated_at")
    }
    rows[CLOSED] = list(dates)
    if group:
        rows = {group: rows[group]}
    view.found = {name: len(rows.get(name, ())) for name in GROUPS}

    for pk in side & left:
        request = view.entries[pk].request
        dates[pk] = request.received_at, request.updated_at

    def newest(pks, which=0):
        return sorted(pks, key=lambda pk: (dates[pk][which], pk), reverse=True)

    if order:
        shown = GROUPS if closed else (URGENT, OURS, WAITING)
        pks = newest(
            [pk for name in shown for pk in rows.get(name, ())], order == CHANGED
        )
        view.order = pks[::-1] if order == OLDEST else pks
        return view
    for name in (URGENT, OURS, WAITING):
        view.order += sorted(
            rows.get(name, ()), key=lambda pk: (*_urgency(view.entries[pk]), pk)
        )
    if closed:
        view.order += newest(rows.get(CLOSED, ()))
    return view


def _of(user, relation):
    return relation.objects.filter(user=user).values("requestmain")


# claude — visible_requests_for() joins the people and adds DISTINCT; the rows
# are read by their keys, without the joins
def _plain(requests):
    return RequestMain.objects.filter(pk__in=requests.order_by().values("pk"))


# claude
def users_of(entries):
    """{pk: User} of everybody on these requests, in one query."""
    return User.objects.in_bulk({pk for e in entries for pk in (*e.main, *e.team)})


# ---- search -------------------------------------------------------------------

_CODE = re.compile(
    r"(?:(REQ|OFR|ZLC|WNI)-)?(?:([2-9]\d{3})-)?0*(\d{1,9})", re.ASCII | re.IGNORECASE
)
_DOCUMENTS = {"OFR": Oferta, "ZLC": Zlecenie, "WNI": Wniosek}


# claude
def by_number(text):
    """Q for what people read from a paper or a phone: a telephone or a NIP
    written in any way, REQ-2026-0042, the number of a document."""
    text = text.strip()
    found = Q(pk__in=[])
    if len(text) < 2:
        return found
    digits = re.sub(r"[\s().+/-]", "", text)
    if re.fullmatch(r"\d{3,}", digits, re.ASCII):
        found |= Q(phone__contains=digits) | Q(company_nip__contains=digits)
    found |= Q(
        pk__in=Oferta.objects.filter(offer_number__icontains=text).values("from_main")
    )
    code = _CODE.fullmatch(text)
    if code:
        kind, year, number = code.groups()
        same = {"pk": int(number)}
        if year:
            # the number is made of the year in UTC (reminder_targets.request_code)
            same["created_at__gte"] = datetime(int(year), 1, 1, tzinfo=UTC)
            same["created_at__lte"] = datetime(
                int(year), 12, 31, 23, 59, 59, 999999, tzinfo=UTC
            )
        kind = (kind or "").upper()
        if kind in ("", "REQ"):
            found |= Q(**same)
        for name, model in _DOCUMENTS.items():
            if kind in ("", name):
                found |= Q(pk__in=model.objects.filter(**same).values("from_main"))
    return found
