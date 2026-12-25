import hmac
import json
import logging
from datetime import timedelta

# Django imports
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

# Notification app imports
from crm.notification.services.notification_service import (
    send_notification_to_staff,
)
from crm.users.utils import user_has_perm
# Zetom app imports
from crm.zetom.forms import AddRequestFormNull
from crm.zetom.models import Department, RequestAttachment, RequestNull, RequestSource
from crm.zetom.services import intake_limits

logger = logging.getLogger(__name__)


# claude — authenticated file download for RequestAttachment. Replaces the
# raw /media/ links: those were public in DEBUG (anyone with the URL) and
# 404 in production (no media serving there).
@staff_member_required
def attachment_download(request, pk):
    from crm.zetom.services.visibility import visible_requests_for

    att = get_object_or_404(RequestAttachment, pk=pk)
    owner = att.owner()
    if owner is None or not user_has_perm(request.user, "view_requests"):
        raise Http404
    if not visible_requests_for(request.user, type(owner).all_objects.filter(pk=owner.pk)).exists():
        raise Http404
    try:
        handle = att.file.open("rb")
    except FileNotFoundError:
        raise Http404
    response = FileResponse(handle, filename=att.display_name)
    # claude — files come from outside the office (attached by clients), and are
    # shown inline (saved document sheets are .html). An uploaded .html/.svg
    # would otherwise run its scripts on the CRM origin with the viewer's
    # session. The CSP sandbox opens it in an isolated origin with scripts
    # off; nosniff stops the browser second-guessing the content type.
    # Not for PDF: Chrome refuses to start its PDF viewer in a sandbox, and
    # that viewer doesn't give the file access to the CRM origin anyway.
    if response.get("Content-Type", "").split(";")[0] != "application/pdf":
        response["Content-Security-Policy"] = "sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response


# claude — intake for the client's WordPress site (zetomkatowice.eu): its
# Divi contact form forwards every submission here as JSON, authenticated by
# a shared token (SITE_INTAKE_TOKEN). The site keeps sending its own e-mail,
# so a rejected or failed call never loses a lead. Only the contact fields
# and the department are taken from the payload (never `client`, `status`, ...).
SITE_INTAKE_FIELDS = ("first_name", "last_name", "phone", "email", "company_name", "message")
# A double click or a retry from the site within this window returns the
# request already created instead of a second one.
SITE_INTAKE_DEDUP_WINDOW = timedelta(minutes=10)


def _site_token_ok(request, expected):
    header = request.headers.get("Authorization", "")
    scheme, _sep, token = header.partition(" ")
    # claude — bytes: compare_digest refuses non-ASCII strings with an error
    return scheme == "Bearer" and hmac.compare_digest(token.strip().encode(), expected.encode())


# claude — the department picked on the site, as a list for the lead. A code
# the list does not know is no reason to lose a lead: it arrives without one.
def _site_department(payload):
    code = payload.get("department")
    if not code:
        return []
    # compared here, not in the query: PostgreSQL refuses some characters
    if isinstance(code, str) and code.strip() in set(Department.objects.values_list("code", flat=True)):
        return [code.strip()]
    logger.warning("site intake: unknown department, the request is taken without one")
    return []


# claude — ({field: text}, {field: error}). A number is read as text; a list,
# an object or characters that can't be stored are refused, not written down
# as they are. Only the message may have more than one line.
def _site_contact(payload):
    data, errors = {}, {}
    for name in SITE_INTAKE_FIELDS:
        value = payload.get(name)
        text = "" if value is None else str(value)
        if isinstance(value, (bool, list, dict)) or not _can_be_stored(text):
            errors[name] = [{"message": "Text expected.", "code": "invalid"}]
        data[name] = text.strip() if name == "message" else " ".join(text.split())
    return data, errors


# claude — half of a surrogate pair passes as JSON but is not valid text
def _can_be_stored(text):
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True


# claude — the same person sending the same text again. Colleagues may share
# the company's email or phone number, and the message may be empty, so the
# name counts too; without an email also the phone and the company.
def _recent_duplicate(contact):
    fields = ["email", "message", "first_name", "last_name"]
    if not contact["email"]:
        fields += ["phone", "company_name"]
    same = {name: contact[name] for name in fields}
    return RequestNull.objects.filter(
        source=RequestSource.SITE, created_at__gte=timezone.now() - SITE_INTAKE_DEDUP_WINDOW, **same,
    ).order_by("-created_at").first()


# claude
def _too_many_requests():
    response = JsonResponse({"error": "too many requests"}, status=429)
    response["Retry-After"] = intake_limits.RETRY_AFTER
    return response


@csrf_exempt
@require_POST
def site_request(request):
    expected = getattr(settings, "SITE_INTAKE_TOKEN", "")
    if not expected:
        raise Http404
    if intake_limits.body_too_large(request):
        return JsonResponse({"error": "too large"}, status=413)
    if intake_limits.address_blocked(request):
        return _too_many_requests()
    if not _site_token_ok(request, expected):
        intake_limits.register_bad_token(request)
        return JsonResponse({"error": "unauthorized"}, status=401)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "invalid json"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "invalid json"}, status=400)

    data, errors = _site_contact(payload)
    if errors:
        return JsonResponse({"errors": errors}, status=400)
    form = AddRequestFormNull(data)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors.get_json_data()}, status=400)

    duplicate = _recent_duplicate(form.cleaned_data)
    if duplicate is not None:
        return JsonResponse({"id": duplicate.pk, "duplicate": True}, status=200)
    if intake_limits.hourly_cap_reached():
        return _too_many_requests()

    new_request = form.save(commit=False)
    new_request.source = RequestSource.SITE
    new_request.departments = _site_department(payload)
    new_request.save()
    try:
        send_notification_to_staff(new_request)
    except Exception:
        logger.exception("site_request: staff notification failed for RequestNull %s", new_request.pk)
    return JsonResponse({"id": new_request.pk}, status=201)
