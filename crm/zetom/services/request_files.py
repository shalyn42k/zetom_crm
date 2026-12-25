# claude
"""All files of a request in one list: its own and those of its documents. A
file stays where it was put, nothing is copied or moved."""

from django.db.models import Q

from crm.zetom.models import RequestAttachment


# claude
def files_of(request):
    """The newest first. `owner()` of a file says where it lies."""
    return list(
        RequestAttachment.objects.filter(
            Q(request_main=request)
            | Q(oferta__from_main=request)
            | Q(zlecenie__from_main=request)
            | Q(wniosek__from_main=request)
        )
        .select_related("uploaded_by", "request_main", "oferta", "zlecenie", "wniosek")
        .order_by("-uploaded_at", "-pk")
    )
