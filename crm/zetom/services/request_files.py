# claude
"""All files of a request in one list: its own and those of its documents. A
file stays where it was put, nothing is copied or moved."""

from django.db.models import Q

from crm.zetom.models import RequestAttachment


# claude
def files_of(request):
    """The newest first. `owner()` of a file says where it lies. A deleted
    document stays in the database together with its files, so only the
    documents that are still on the request are asked for."""
    return list(
        RequestAttachment.objects.filter(
            Q(request_main=request)
            | Q(oferta__in=request.oferta_set.all())
            | Q(zlecenie__in=request.zlecenie_set.all())
            | Q(wniosek__in=request.wniosek_set.all())
        )
        .select_related("uploaded_by", "request_main", "oferta", "zlecenie", "wniosek")
        .order_by("-uploaded_at", "-pk")
    )
