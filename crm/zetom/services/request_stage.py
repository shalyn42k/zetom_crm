# claude
"""At which stage a request is. One rule for the ring on the dashboard and the
filter of the list, computed by the database.

Stage lists them along the way of a request; so do the ring and the filter. A
request with several documents is at the first stage that still waits for us,
and that order is with_stage(): preparing, ready to send, being checked, work
in progress, the client decides."""

from django.db import models
from django.db.models import Case, Exists, OuterRef, Q, Value, When
from django.utils.translation import gettext_lazy as _

from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import Oferta, Wniosek, Zlecenie

# what update_parent() calls a request that is neither closed nor cancelled
OPEN_REQUEST = (RequestStatus.active, RequestStatus.open)
NOT_SENT = (Status.new, Status.in_progress)


# claude
class Stage(models.TextChoices):
    NO_OFFER = "none", _("No offer yet")
    PREPARING = "preparing", _("Offer in preparation")
    CHECKING = "checking", _("Offer being checked")
    READY = "ready", _("Offer ready to send")
    CLIENT = "client", _("Client decides")
    WORK = "work", _("Work in progress")
    FINISHED = "finished", _("Documents closed")


# claude
def with_stage(requests):
    """`requests` (RequestMain) with `stage` on each."""

    def has(model, *conditions, **filters):
        return Exists(
            model.objects.filter(*conditions, from_main=OuterRef("pk"), **filters)
        )

    V = Oferta.Verification
    return requests.annotate(
        stage=Case(
            When(
                has(
                    Oferta,
                    status__in=NOT_SENT,
                    verification_status__in=(V.NONE, V.REJECTED),
                ),
                then=Value(Stage.PREPARING),
            ),
            When(
                has(Oferta, status__in=NOT_SENT, verification_status=V.APPROVED),
                then=Value(Stage.READY),
            ),
            When(
                has(Oferta, status__in=NOT_SENT, verification_status=V.PENDING),
                then=Value(Stage.CHECKING),
            ),
            When(
                has(Zlecenie, ~Q(status=Status.done))
                | has(Wniosek, ~Q(status=Status.done)),
                then=Value(Stage.WORK),
            ),
            When(has(Oferta, status=Status.waiting), then=Value(Stage.CLIENT)),
            When(
                has(Oferta) | has(Zlecenie) | has(Wniosek), then=Value(Stage.FINISHED)
            ),
            default=Value(Stage.NO_OFFER),
            output_field=models.CharField(),
        )
    )
