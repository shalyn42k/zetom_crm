from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import RequestMain
from crm.zetom.services.visibility import visible_requests_for


# claude — cancelled and deleted requests live in the archive and the trash,
# so nothing on the request card may act on them.
def card_requests_for(user):
    """Requests the user may act on from the request card."""
    working = RequestMain.objects.exclude(status__in=[RequestStatus.cancelled, RequestStatus.deleted])
    return visible_requests_for(user, working)
