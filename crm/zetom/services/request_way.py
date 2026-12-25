# claude
"""Where a request stands and what comes next: one rule for the card and the
list. Nothing here has words for the screen or asks the database; the page
loads the documents and says what this person may do."""

from dataclasses import dataclass, field
from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _

from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import Oferta
from crm.zetom.services.per_req_perms import CLOSED_REQUEST
from crm.zetom.services.request_stage import NOT_SENT, Stage


# claude
class State(models.TextChoices):
    """Of one chain: its last document decides."""

    RETURNED = "returned", _("Offer to correct")
    PREPARING = "preparing", Stage.PREPARING.label
    CHECKING = "checking", Stage.CHECKING.label
    READY = "ready", Stage.READY.label
    CLIENT = "client", Stage.CLIENT.label
    OFFER_CLOSED = "offer_closed", _("Offer closed")
    ORDER = "order", _("Order in progress")
    ORDER_SENT = "order_sent", _("Order sent")
    ORDER_CLOSED = "order_closed", _("Order closed")
    APPLICATION = "application", _("Application in progress")
    APPLICATION_SENT = "application_sent", _("Application sent")
    FINISHED = "finished", Stage.FINISHED.label


# claude — in the order of importance: with a few chains the first one wins
class Step(models.TextChoices):
    CHECK = "check", _("Check the offer")
    CORRECT = "correct", _("Correct the offer")
    SEND = "send", _("Send the offer to the client")
    CREATE_ORDER = "create_order", _("Client agreed, create the order")
    MARK_DONE = "mark_done", _("Mark the application as done")
    CREATE_APPLICATION = "create_application", _("Create the application")
    OPEN_ORDER = "open_order", _("Open the order")
    OPEN_APPLICATION = "open_application", _("Open the application")
    CONTINUE = "continue", _("Finish the offer")
    # of the request itself, not of a chain
    CHOOSE_MAIN = "choose_main", _("Choose the main person")
    CREATE_OFFER = "create_offer", _("Create the offer")
    ADD_DOCUMENT = "add_document", _("Add a document")


_STEP_OF = {
    State.RETURNED: Step.CORRECT,
    State.PREPARING: Step.CONTINUE,
    State.READY: Step.SEND,
    State.CLIENT: Step.CREATE_ORDER,
    State.ORDER: Step.OPEN_ORDER,
    State.ORDER_SENT: Step.CREATE_APPLICATION,
    State.ORDER_CLOSED: Step.CREATE_APPLICATION,
    State.APPLICATION: Step.OPEN_APPLICATION,
    State.APPLICATION_SENT: Step.MARK_DONE,
}
_ORDER = list(Step)
_ENDED = (State.OFFER_CLOSED, State.FINISHED)


# claude
@dataclass
class Chain:
    offer: Any = None
    order: Any = None
    application: Any = None
    # the orders of the request were closed by an application of another chain
    served: bool = False

    @property
    def last(self):
        return self.application or self.order or self.offer

    @property
    def state(self):
        status = self.last.status
        if self.application:
            if status == Status.done:
                return State.FINISHED
            return (
                State.APPLICATION_SENT
                if status == Status.waiting
                else State.APPLICATION
            )
        if self.order:
            if status == Status.done:
                return State.FINISHED if self.served else State.ORDER_CLOSED
            return State.ORDER_SENT if status == Status.waiting else State.ORDER
        if status not in NOT_SENT:
            return State.CLIENT if status == Status.waiting else State.OFFER_CLOSED
        V = Oferta.Verification
        return {
            V.REJECTED: State.RETURNED,
            V.PENDING: State.CHECKING,
            V.APPROVED: State.READY,
        }.get(self.offer.verification_status, State.PREPARING)

    @property
    def ended(self):
        return self.state in _ENDED


# claude
@dataclass(frozen=True)
class Rights:
    """What the person who looks may do with this request."""

    choose_main: bool = False
    add_offer: bool = False
    documents: bool = False  # change them, add an order or an application
    send: bool = False
    asked: frozenset = field(default_factory=frozenset)  # offers to check, by pk


# claude
@dataclass
class Way:
    chain: Chain | None = None  # the one the request is about now
    step: Step | None = None  # the one main button
    nobody: bool = False  # no main person, and the one who looks chooses it
    closed: bool = False
    # every document is done, yet a request closes only with all three of them
    missing: tuple = ()


# claude
def chains_of(offers, orders, applications):
    """Offer, order, application, each chain once and the newest first. A
    document whose link is empty starts a chain of its own, an offer with two
    orders is in two."""
    offers, orders, applications = list(offers), list(orders), list(applications)
    by_pk = {offer.pk: offer for offer in offers}
    chains, of_order = [], {}
    for order in orders:
        chain = Chain(offer=by_pk.get(order.from_oferta_id), order=order)
        chain.served = bool(applications)
        of_order[order.pk] = chain
        chains.append(chain)
    for application in applications:
        chain = of_order.get(application.from_zlecenie_id)
        if chain is None or chain.application:
            order = chain.order if chain else None
            chain = Chain(chain.offer if chain else None, order)
            chains.append(chain)
        chain.application = application
    used = {chain.offer.pk for chain in chains if chain.offer}
    chains += [Chain(offer=offer) for offer in offers if offer.pk not in used]

    def newest(chain):
        first = chain.offer or chain.order or chain.application
        return first.created_at, chain.last.created_at

    return sorted(chains, key=newest, reverse=True)


# claude
def step_of(chain, rights):
    """What this person may do next in this chain, or None."""
    state = chain.state
    if state == State.CHECKING:
        return Step.CHECK if chain.offer.pk in rights.asked else None
    if not rights.documents or (state == State.READY and not rights.send):
        return None
    return _STEP_OF.get(state)


# claude
def way_of(status, chains, has_main, rights):
    """`status` is the status of the request, `has_main`: somebody leads it."""
    if status in CLOSED_REQUEST or status == RequestStatus.closed:
        return Way(chain=chains[0] if chains else None, closed=True)
    going = [chain for chain in chains if not chain.ended]
    steps = {id(chain): step_of(chain, rights) for chain in going}

    def importance(chain):
        # what this person can do, then what the others are at
        mine = steps[id(chain)]
        step = mine or _STEP_OF.get(chain.state, Step.CONTINUE)
        return mine is None, _ORDER.index(step)

    chain = min(going, key=importance, default=chains[0] if chains else None)
    if not has_main and rights.choose_main:
        return Way(chain, Step.CHOOSE_MAIN, nobody=True)
    if not going:
        # nothing yet, or every offer was closed without an order
        if all(chain.state == State.OFFER_CLOSED for chain in chains):
            return Way(chain, Step.CREATE_OFFER if rights.add_offer else None)
        missing = tuple(
            part
            for part in ("offer", "order", "application")
            if not any(getattr(chain, part) for chain in chains)
        )
        step = None
        if "offer" in missing:
            step = Step.CREATE_OFFER if rights.add_offer else None
        elif missing and rights.documents:
            step = Step.ADD_DOCUMENT
        return Way(chain, step, missing=missing)
    return Way(chain, steps[id(chain)])
