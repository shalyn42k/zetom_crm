# Django imports
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _

from crm.status_manager.services.status_service import update_parent
from crm.status_manager.services.statuses import Status
# Zetom app imports
from crm.zetom.models import (
    Oferta, RequestMain, RequestNull, RequestSource, Wniosek, Zlecenie,
)
from crm.zetom.services.per_req_perms import CLOSED_REQUEST
from crm.zetom.services.status_orchestration import (
    close_oferta_on_zlecenie, close_zlecenie_on_wniosek,
)


# claude — the request remembers its lead: when the client wrote is there.
# Moving the lead to the trash clears the link (safedelete runs SET_NULL on a
# soft delete too), so the link is set after it.
@transaction.atomic
def approve_null_action(null_id):
    null_obj = get_object_or_404(RequestNull, pk=null_id)
    # a lead brought back from the trash and approved again makes a new request;
    # the first one stays as people left it, without the link
    RequestMain.all_objects.filter(from_null=null_obj).update(from_null=None)

    main_obj = RequestMain.objects.create(
        first_name=null_obj.first_name,
        last_name=null_obj.last_name,
        phone=null_obj.phone,
        company_name=null_obj.company_name,
        company_nip=null_obj.company_nip,
        email=null_obj.email,
        message=null_obj.message,
        departments=[],
        source=null_obj.source,
    )

    null_obj.delete()
    main_obj.from_null = null_obj
    main_obj.save(update_fields=["from_null"])

    return main_obj


def _approve_child(model, main_id, **extra):
    # claude — select_for_update serializes concurrent "Create offer/order/
    # application" clicks on the same RequestMain, so update_parent() below
    # always reads a consistent, fully-committed state instead of racing
    # another transaction's half-finished child-creation. This does NOT
    # dedupe deliberate repeated creates — a request can legitimately carry
    # several Oferta/Zlecenie/Wniosek (see test_approve_*_allows_multiple_
    # per_request) — it only closes the window for data corruption, not for
    # a user (or a flood of raw concurrent POSTs) choosing to create many.
    with transaction.atomic():
        main_obj = get_object_or_404(
            # cancelled meanwhile: no document, and update_parent() must not
            # bring the request back to life
            RequestMain.objects.select_for_update().exclude(status__in=CLOSED_REQUEST), pk=main_id
        )
        # claude — the whole "Client information" copy goes over (names were
        # missing), and so do the linked client records; the document's own
        # copy is edited from here on.
        child = model.objects.create(
            from_main=main_obj,
            first_name=main_obj.first_name,
            last_name=main_obj.last_name,
            phone=main_obj.phone,
            company_name=main_obj.company_name,
            company_nip=main_obj.company_nip,
            email=main_obj.email,
            source=RequestSource.PARENT,
            **{**_template_defaults(model, main_obj), **extra},
        )

        child.assigned_to.set(main_obj.assigned_to.all())
        for client in main_obj.clients.all():
            child.clients.through.objects.get_or_create(request=child, client=client)

        update_parent(main_obj)
    return child


# claude — offer: "W odpowiedzi na <kanał> z dnia <data>" from the request
# itself (when it came in and how), so the sheet is filled before anyone types.
_SOURCE_TO_CHANNEL = {"email": "email", "phone": "phone", "site": "form"}


def _template_defaults(model, main_obj):
    if model is not Oferta:
        return {}
    from django.utils import timezone

    defaults = {"inquiry_date": timezone.localtime(main_obj.created_at).date(), "offer_date": timezone.localdate()}
    channel = _SOURCE_TO_CHANNEL.get(main_obj.source)
    if channel:
        defaults["inquiry_channel"] = channel
    return defaults


def approve_oferta_action(main_id):
    return _approve_child(Oferta, main_id, price=0)


NO_OFFER = "none"  # "an order without an offer", said on purpose


# claude
def _offer_for_order(offers, named):
    """The offer an order grows out of: the one that was named, or the only
    open one. Two open offers and no name is a question for a person."""
    if named == NO_OFFER:
        return None
    if named:
        offer = next((o for o in offers if str(o.pk) == str(named)), None)
        if offer is None:
            raise ValidationError(_("This offer is not on the request any more. Choose again."))
        return offer
    still_open = [o for o in offers if o.status != Status.done]
    if len(still_open) > 1:
        raise ValidationError(_("The request has several open offers. Choose the one the order comes from."))
    if still_open:
        return still_open[0]
    return offers[0] if len(offers) == 1 else None


# claude — only the offer the order grew out of (from_oferta) is closed; the
# other offers of the request stay as they are and are closed by hand.
@transaction.atomic
def approve_zlecenie_action(main_id, user=None, oferta_id=None):
    # the offers are read under the lock of the request
    main_obj = get_object_or_404(RequestMain.objects.select_for_update(), pk=main_id)
    oferta = _offer_for_order(list(main_obj.oferta_set.order_by("pk")), oferta_id)
    zlecenie = _approve_child(Zlecenie, main_id, price=0, from_oferta=oferta)
    if oferta:
        # read again: its request was loaded before the document was added
        close_oferta_on_zlecenie(Oferta.objects.get(pk=oferta.pk), user)
        zlecenie.refresh_from_db()
    return zlecenie


# claude — closes every order of the request: an order has no button of its own.
# It follows the order that was named; with none named, the newest one.
@transaction.atomic
def approve_wniosek_action(main_id, user=None, zlecenie_id=None):
    # the orders are read under the lock of the request
    main_obj = get_object_or_404(RequestMain.objects.select_for_update(), pk=main_id)
    orders = list(main_obj.zlecenie_set.order_by("-id"))
    if zlecenie_id:
        orders = [z for z in orders if str(z.pk) == str(zlecenie_id)]
        if not orders:
            raise ValidationError(_("This order is not on the request any more. Choose again."))
    wniosek = _approve_child(Wniosek, main_id, from_zlecenie=orders[0] if orders else None)
    for zlecenie in wniosek.from_main.zlecenie_set.all():
        close_zlecenie_on_wniosek(zlecenie, user)
    return wniosek
