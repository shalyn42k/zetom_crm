# Django imports
from django.db import transaction
from django.shortcuts import get_object_or_404

from crm.status_manager.services.status_service import update_parent
# Zetom app imports
from crm.zetom.models import (
    Oferta, RequestMain, RequestNull, RequestSource, Wniosek, Zlecenie,
)
from crm.zetom.services.per_req_perms import CLOSED_REQUEST
from crm.zetom.services.status_orchestration import (
    close_oferta_on_zlecenie, close_zlecenie_on_wniosek,
)


def approve_null_action(null_id):
    null_obj = get_object_or_404(RequestNull, pk=null_id)

    main_obj, created = RequestMain.objects.update_or_create(
        from_null=null_obj,
        defaults={
            "first_name": null_obj.first_name,
            "last_name": null_obj.last_name,
            "phone": null_obj.phone,
            "company_name": null_obj.company_name,
            "company_nip": null_obj.company_nip,
            "email": null_obj.email,
            "message": null_obj.message,
            "departments": [],
            "source": null_obj.source,
        },
    )

    null_obj.delete()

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


# claude — the button lives on the request, so the newest offer is taken as the
# one the order grew out of (from_oferta). Only that offer is closed; the other
# offers of the request stay as they are and are closed by hand.
@transaction.atomic
def approve_zlecenie_action(main_id, user=None):
    main_obj = get_object_or_404(RequestMain, pk=main_id)
    latest_oferta = main_obj.oferta_set.order_by("-id").first()
    zlecenie = _approve_child(Zlecenie, main_id, price=0, from_oferta=latest_oferta)
    if latest_oferta:
        # read again: its request was loaded before the row was locked
        close_oferta_on_zlecenie(Oferta.objects.get(pk=latest_oferta.pk), user)
        zlecenie.refresh_from_db()
    return zlecenie


# claude — closes every order of the request: an order has no button of its own.
@transaction.atomic
def approve_wniosek_action(main_id, user=None):
    main_obj = get_object_or_404(RequestMain, pk=main_id)
    latest_zlecenie = main_obj.zlecenie_set.order_by("-id").first()
    wniosek = _approve_child(Wniosek, main_id, from_zlecenie=latest_zlecenie)
    for zlecenie in wniosek.from_main.zlecenie_set.all():
        close_zlecenie_on_wniosek(zlecenie, user)
    return wniosek
