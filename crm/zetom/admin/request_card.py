# claude
"""The request card: words, links and rows of the page. What comes next is
decided in services/request_way.py, who may do what in services/per_req_perms.py;
every address checks the right again."""

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from crm.notification.services.recipients import review_candidates_for
from crm.notification.services.request_mail import document_code
from crm.status_manager.services.statuses import Status
from crm.users.services.hierarchy import pickable_users_for
from crm.users.utils import user_has_perm
from crm.zetom.models import Oferta, RequestMain, RequestNull, department_choices
from crm.zetom.services.duplicate_matcher import find_candidates
from crm.zetom.services.oferta_verification import (
    _label as offer_name,
)
from crm.zetom.services.oferta_verification import (
    asked_people,
    can_verify,
    send_blocked_reason,
)
from crm.zetom.services.per_req_perms import (
    can_assign_target,
    can_change_documents_of,
    can_manage_owners,
    can_resolve_review,
    can_unassign_target,
    is_on_documents_team,
)
from crm.zetom.services.request_files import files_of
from crm.zetom.services.request_way import (
    Rights,
    State,
    Step,
    chains_of,
    step_of,
    way_of,
)
from crm.zetom.services.visibility import visible_requests_for

from .document_window import (
    DOCUMENT_TITLES,
    client_name,
    document_state,
    signature,
    signature_text,
)
from .request_feed import changes_of, feed_of, was_asked
from .requestmain_resolve_review import latest_open_review

DOCUMENTS_TEAM_TEXT = gettext_lazy(
    "Only the people working on this request add orders and applications. "
    "The head of its department, its main person or an administrator can add you to the team."
)

MISSING = {
    "offer": gettext_lazy("The offer is missing."),
    "order": gettext_lazy("The order is missing."),
    "application": gettext_lazy("The application is missing."),
}

LAST_ENTRIES = 4
LAST_FILES = 5
# on the card only those with the same phone, e-mail or NIP; the window shows all
SIMILAR, SIMILAR_FROM = 3, 40

# the square by the title: static/css/shell.css, .zs-state
SQUARE = {
    State.RETURNED: "back",
    State.CHECKING: "wait",
    State.READY: "ready",
    State.CLIENT: "sent",
    State.ORDER_SENT: "sent",
    State.APPLICATION_SENT: "sent",
    State.OFFER_CLOSED: "ready",
    State.ORDER_CLOSED: "ready",
    State.FINISHED: "ready",
}


def request_code(obj):
    return f"REQ-{obj.created_at.year}-{obj.pk:04d}"


def number_of(document):
    """The number people call it by: an offer has one of its own."""
    return (
        offer_name(document)
        if isinstance(document, Oferta)
        else document_code(document)
    )


def _kind(document):
    return type(document).__name__


def name_of(document):
    if isinstance(document, RequestMain):
        return _("Request")
    return f"{DOCUMENT_TITLES[_kind(document)]} {number_of(document)}"


def _page(document):
    return reverse(f"admin:zetom_{_kind(document).lower()}_change", args=[document.pk])


def _act(name, obj, *args):
    return reverse(f"admin:zetom_requestmain_{name}", args=[obj.pk, *args])


# ---- what comes next ----------------------------------------------------------


# claude
def say(chain, user, rights, asked):
    """One sentence under the title: how things are in this chain."""
    offer = chain.offer
    state = chain.state
    if state == State.CHECKING:
        people = asked[offer.pk]
        if offer.pk in rights.asked:
            return _("%(name)s asks you to check the offer.") % {
                "name": _name(offer.verification_requested_by)
            }
        names = ", ".join(_name(u) for u in people)
        text = (
            _("The offer is being checked by: %(names)s.") % {"names": names}
            if names
            else _("Another person has to check the offer.")
        )
        if offer.verification_requested_by_id == user.pk:
            text = f"{text} {_('You will get a notification with the answer.')}"
        return text
    if state == State.RETURNED:
        return _("The offer came back with a remark: “%(note)s”") % {
            "note": offer.verification_note
        }
    if state == State.PREPARING and not rights.documents:
        return _("The team is preparing the offer.")
    return {
        State.PREPARING: _("Finish the offer, then ask another person to check it."),
        State.READY: _("The offer is checked and can go to the client."),
        State.CLIENT: _(
            "The client has the offer. When the client agrees, create the order."
        ),
        State.OFFER_CLOSED: _("The offer is closed and has no order."),
        State.ORDER: _("The work is ordered. Fill in the order and send it."),
        State.ORDER_SENT: _("The client has the order. Next comes the application."),
        State.ORDER_CLOSED: _("The order is closed. Next comes the application."),
        State.APPLICATION: _("Fill in the application and send it."),
        State.APPLICATION_SENT: _("When it is settled, mark it as done."),
        State.FINISHED: _("The documents of this row are done."),
    }[state]


def _name(user):
    return (user.get_full_name() or user.username) if user else _("Someone")


# claude
def _closing(documents):
    """The documents that a new one closes by itself, by name."""
    return ", ".join(number_of(d) for d in documents if d.status != Status.done)


# claude
def button(obj, chain, step, orders, number=False):
    """What the button of the step is: a link, a window or a form with a question."""
    label = str(step.label)
    if number and chain:
        label = f"{label}: {number_of(chain.last)}"
    if step == Step.CHOOSE_MAIN:
        return {"label": label, "open": "rm-main"}
    if step == Step.ADD_DOCUMENT:
        return {"label": label, "open": "rm-document"}
    if step == Step.CREATE_OFFER:
        if chain and chain.offer:
            label = _("Create another offer")
        return {"label": label, "post": _act("oferta_action", obj)}
    if step == Step.CREATE_ORDER:
        return {
            "label": label,
            "post": _act("zlecenie_action", obj),
            "fields": {"from_oferta": chain.offer.pk},
            "ask": _("Create the order?"),
            "note": _("The offer %(number)s will be closed.")
            % {"number": number_of(chain.offer)},
            "yes": _("Create the order"),
        }
    if step == Step.CREATE_APPLICATION:
        made = {
            "label": label,
            "post": _act("wniosek_action", obj),
            "fields": {"from_zlecenie": chain.order.pk},
        }
        closing = _closing(orders)
        if closing:
            made.update(
                ask=_("Create the application?"),
                note=_("These orders will be closed: %(numbers)s.")
                % {"numbers": closing},
                yes=str(Step.CREATE_APPLICATION.label),
            )
        return made
    if step == Step.MARK_DONE:
        return {
            "label": label,
            "post": reverse(
                "admin:zetom_wniosek_mark_done", args=[chain.application.pk]
            ),
            "ask": _("Mark the application as done?"),
            "note": _("It will not be possible to change it back here."),
            "yes": _("Mark as done"),
        }
    url = _page(chain.last)
    return {"label": label, "url": f"{url}#send" if step == Step.SEND else url}


# claude
def _next(obj, user, way, chains, rights, orders, asked):
    """State by the title, the line under it and the main button."""
    many = len(chains) > 1
    chain = way.chain
    made = {"button": None}
    if way.step:
        own = way.step in (Step.CHOOSE_MAIN, Step.CREATE_OFFER, Step.ADD_DOCUMENT)
        made["button"] = button(obj, chain, way.step, orders, many and not own)
    state = chain.state if chain else None
    made["state"] = {
        "kind": SQUARE.get(state, "draft"),
        "label": state.label if state else _("No offer yet"),
    }
    if way.closed:
        made["state"] = {"kind": "ready", "label": obj.get_status_display()}
        made["title"] = _("Everything is done, the request is closed.")
        made["text"] = _("A new offer opens it again.")
    elif way.nobody:
        made["title"] = _("Nobody leads this request yet.")
        made["text"] = _("Choose the main person, that person takes care of the offer.")
    elif way.missing:
        made["title"] = _("The documents are done, but the request is still open.")
        made["text"] = " ".join(
            [
                _("It closes when an offer, an order and an application are done."),
                *(str(MISSING[part]) for part in way.missing),
            ]
        )
    elif chain is None:
        made["title"] = _("There is no offer yet.")
        made["text"] = (
            _(
                "Read the client message, then create the offer. Client details fill in by themselves."
            )
            if rights.add_offer
            else _("The team will prepare it.")
        )
    else:
        made["title"] = (
            f"{number_of(chain.last)}: {state.label}." if many else f"{state.label}."
        )
        made["text"] = say(chain, user, rights, asked)
    return made


# claude
def _cells(chain):
    """Offer, order, application: what is there and what will come."""
    gone = chain.state in (State.OFFER_CLOSED, State.FINISHED)
    empty = {
        "offer": _("without an offer"),
        "order": (
            _("none") if gone or chain.application else _("after the client agrees")
        ),
        "application": _("none") if gone else _("after the order"),
    }
    cells = []
    for part, title in (
        ("offer", _("Offer")),
        ("order", _("Order")),
        ("application", _("Application")),
    ):
        document = getattr(chain, part)
        cell = {"title": title, "empty": empty[part]}
        if document:
            cell.update(
                number=number_of(document),
                url=_page(document),
                state=document_state(document),
                created=document.created_at,
            )
        cells.append(cell)
    return cells


# claude
def _rows(obj, user, chains, way, rights, orders, asked):
    """The chains; the ones the main button is not about have their own small one."""
    rows = []
    for chain in chains:
        row = {
            "cells": _cells(chain),
            "net": chain.offer.price if chain.offer else None,
            "name": number_of(chain.offer or chain.last),
        }
        if chain is not way.chain or way.nobody:
            row["text"] = "" if way.closed else say(chain, user, rights, asked)
        if not way.closed:
            row["button"] = _side_button(obj, user, chain, way, rights, orders)
        rows.append(row)
    return rows


# claude
def _side_button(obj, user, chain, way, rights, orders):
    if chain.state == State.CHECKING and chain.offer.pk not in rights.asked:
        if can_verify(user, chain.offer):
            return {"label": _("Check it yourself"), "url": _page(chain.offer)}
        return None
    if chain is way.chain and not way.nobody:
        return None
    step = step_of(chain, rights)
    return button(obj, chain, step, orders) if step else None


# claude
def _new_documents(obj, rights, offers, orders):
    """Rows of the window "Add a document". Each says what it closes."""
    rows = []
    nothing = _("Nothing is closed.")
    if rights.add_offer:
        rows.append(
            {
                "label": _("Offer"),
                "action": _act("oferta_action", obj),
                "note": _("With the client details of this request"),
            }
        )
    if not rights.documents:
        return rows
    for offer in offers:
        rows.append(
            {
                "label": _("Order from the offer %(number)s")
                % {"number": number_of(offer)},
                "action": _act("zlecenie_action", obj),
                "value": offer.pk,
                "note": (
                    nothing
                    if offer.status == Status.done
                    else _("This offer will be closed.")
                ),
            }
        )
    closing = _closing(orders)
    rows += [
        {
            "label": _("Order without an offer"),
            "action": _act("zlecenie_action", obj),
            "value": "none",
            "note": nothing,
        },
    ]
    note = (
        _("These orders will be closed: %(numbers)s.") % {"numbers": closing}
        if closing
        else nothing
    )
    address = _act("wniosek_action", obj)
    if len(orders) < 2:
        return [*rows, {"label": _("Application"), "action": address, "note": note}]
    return rows + [
        {
            "label": _("Application from the order %(number)s")
            % {"number": number_of(order)},
            "action": f"{address}?from_zlecenie={order.pk}",
            "note": note,
        }
        for order in orders
    ]


# ---- people, files, client -----------------------------------------------------


# claude
def _role(user):
    role = getattr(getattr(user, "profile", None), "role", None)
    return str(role) if role else ""


# claude
def _about(user):
    profile = getattr(user, "profile", None)
    departments = profile.departments_summary() if profile else ""
    return ", ".join(filter(None, [_role(user), departments]))


# claude
def _team(obj, user):
    main = set(obj.owners.values_list("pk", flat=True))
    team = set(obj.assigned_to.values_list("pk", flat=True))
    leads = can_manage_owners(user, obj)
    # a main person may lead without being in the team
    people = (
        User.objects.filter(pk__in=main | team)
        .select_related("profile__role")
        .order_by("first_name", "last_name", "username")
    )
    rows = [
        {
            "user": person,
            "main": person.pk in main,
            "about": _about(person),
            "make_main": (
                _act("set_owner", obj, person.pk)
                if leads and person.is_active and person.pk not in main
                else ""
            ),
            "unmake_main": (
                _act("unset_owner", obj, person.pk)
                if leads and person.pk in main
                else ""
            ),
            "remove": (
                _act("unassign_user", obj, person.pk)
                if person.pk in team and can_unassign_target(user, person, obj)
                else ""
            ),
        }
        for person in people
    ]
    rows.sort(key=lambda row: not row["main"])
    others = (
        pickable_users_for(user, User.objects.filter(is_active=True))
        .exclude(pk__in=team)
        .select_related("profile__role")
        .order_by("first_name", "last_name", "username")
    )
    to_add = [
        {
            "user": person,
            "about": _about(person),
        }
        for person in others
        if can_assign_target(user, person, obj)
    ]
    to_lead = []
    if leads and not main:
        to_lead = [
            {"user": row["user"], "about": f"{_('in the team')}, {row['about']}"}
            for row in rows
            if row["make_main"]
        ] + to_add
    return rows, to_add, to_lead


# claude
def _files(obj, changes_request, changes_documents):
    rows = []
    for file in files_of(obj):
        place = file.owner()
        if isinstance(place, RequestMain):
            address = _act("delete_attachment", obj, file.pk) if changes_request else ""
        else:
            address = (
                reverse(
                    f"admin:zetom_{_kind(place).lower()}_delete_file",
                    args=[place.pk, file.pk],
                )
                if changes_documents
                else ""
            )
        rows.append({"file": file, "place": name_of(place), "delete": address})
    return rows


# claude
def _lead_url(obj, user):
    """The message as it came lies among the leads that were let in."""
    if not obj.from_null_id:
        return ""
    leads = visible_requests_for(user, RequestNull.deleted_objects.all())
    if not leads.filter(pk=obj.from_null_id).exists():
        return ""
    return reverse(
        "admin:zetom_deletedvalidationrequest_change", args=[obj.from_null_id]
    )


# claude
def _client(obj, user, can_change):
    linked = list(obj.clients.prefetch_related("company_links__company"))
    can_link = (
        can_change
        # the search of the window asks for both
        and user_has_perm(user, "view_clients")
        and user_has_perm(user, "view_requests")
    )
    similar = [] if linked or not can_link else find_candidates(obj)
    return {
        "linked_clients": linked,
        "suggested_clients": similar,
        "similar_clients": [c for c in similar if c.score >= SIMILAR_FROM][:SIMILAR],
        "can_link_clients": can_link,
        # unlinking does not open the client base: the server asks for edit_requests only
        "can_unlink_clients": can_change,
        "can_edit_clients": user_has_perm(user, "edit_clients"),
        "can_open_clients": user_has_perm(user, "view_clients"),
        "lead_url": _lead_url(obj, user),
    }


# ---- the page ------------------------------------------------------------------


# claude
def card_context(obj, user, can_change, notes, reminders):
    """Everything on the card but the form. `notes` and `reminders` come from
    the contact log (BaseRequestAdmin)."""
    offers = list(obj.oferta_set.select_related("verification_requested_by"))
    orders = list(obj.zlecenie_set.all())
    applications = list(obj.wniosek_set.all())
    documents = [*offers, *orders, *applications]
    for document in documents:
        document.from_main = obj  # one object for every question about rights
    may_change_documents = can_change_documents_of(user, obj)
    team, to_add, to_lead = _team(obj, user)
    asked = asked_people(offers)
    rights = Rights(
        choose_main=bool(to_lead),
        add_offer=can_change,
        documents=can_change and may_change_documents,
        send=user_has_perm(user, "send_documents"),
        asked=frozenset(
            offer.pk
            for offer in offers
            if user in asked[offer.pk] and can_verify(user, offer)
        ),
    )
    chains = chains_of(offers, orders, applications)
    way = way_of(obj.status, chains, any(row["main"] for row in team), rights)
    places = {
        (ContentType.objects.get_for_model(d).pk, d.pk): name_of(d) for d in documents
    }
    labels = dict(department_choices())
    departments = [(code, labels.get(code, code)) for code in obj.departments or []]
    title = obj.company_name or client_name(obj) or request_code(obj)
    following = _next(obj, user, way, chains, rights, orders, asked)
    feed = feed_of(obj, user, notes, documents, places)
    files = _files(obj, can_change, rights.documents)
    for reminder in reminders:
        target = reminder.target_content_type_id, reminder.target_object_id
        reminder.place = places.get(target, "")
    asks = user_has_perm(user, "request_review")
    locked, optional, extras = _reviewers(obj, user) if asks else ([], [], [])
    sends = user_has_perm(user, "send_documents")
    question, answers = latest_open_review(obj), can_resolve_review(user, obj)
    return {
        "shell_heading": {
            "title": title,
            "note": " · ".join(
                [request_code(obj), *(str(label) for _code, label in departments)]
            ),
            "state": following["state"],
            "back_url": reverse("admin:zetom_requestmain_changelist"),
            "back_title": _("Requests"),
        },
        "request_about": " · ".join([request_code(obj), title]),
        "following": following,
        "chains": _rows(obj, user, chains, way, rights, orders, asked),
        "new_documents": _new_documents(obj, rights, offers, orders),
        "documents_outsider": (
            DOCUMENTS_TEAM_TEXT
            if can_change and not is_on_documents_team(user, obj)
            else ""
        ),
        "docs_count": len(documents),
        "can_change_documents": may_change_documents,
        "staff_documents": [
            {
                "document": d,
                "kind": _kind(d).lower(),
                "code": number_of(d),
                "title": DOCUMENT_TITLES[_kind(d)],
            }
            for d in documents
            if d.status == Status.in_progress
        ],
        # a letter carries no document: it is sent from its own page, where the
        # sheet and all the checks are
        "sendable_documents": (
            [
                {"code": number_of(d), "url": _page(d)}
                for d in documents
                if d.status != Status.done
                and not (isinstance(d, Oferta) and send_blocked_reason(d))
            ]
            if sends and rights.documents
            else []
        ),
        "feed": feed[:LAST_ENTRIES],
        "feed_rest": feed[LAST_ENTRIES:],
        "feed_count": len(feed),
        "changes": changes_of(obj),
        "files": files[:LAST_FILES],
        "files_rest": files[LAST_FILES:],
        "files_count": len(files),
        "team": team,
        "people_to_add": to_add,
        "people_to_lead": to_lead,
        "departments": [
            {"name": label, "remove": _act("remove_department", obj, code)}
            for code, label in departments
        ],
        "departments_to_add": [
            (code, label)
            for code, label in department_choices()
            if code not in (obj.departments or [])
        ],
        "can_send_mail": sends,
        "letter_signature": signature_text(signature(user)) if sends else "",
        "can_request_review": asks,
        "review_default_locked": locked,
        "review_default_optional": optional,
        "review_extras": extras,
        "review_extras_count": len(extras),
        "can_resolve_review": answers,
        "open_review": question,
        "open_review_read": answers or was_asked(user, question),
        "can_change_request_status": user_has_perm(user, "change_request_status"),
        **_client(obj, user, can_change),
    }


# claude — the main people always get the question; the rest is a choice
def _reviewers(obj, user):
    default, extras = review_candidates_for(obj, user)
    main = set(obj.owners.values_list("pk", flat=True))
    return (
        [u for u in default if u.pk in main],
        [u for u in default if u.pk not in main],
        extras,
    )
