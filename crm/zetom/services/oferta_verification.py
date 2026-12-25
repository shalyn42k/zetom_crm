"""Mandatory verification of an offer by a second person.

An Oferta may be emailed to the client only once someone other than the
person who asked for verification has approved it. Any change to the offer
after that puts it back to "not verified", so the client always gets the
version that was checked.

Who may verify (on top of "not the requester"):
  - admin (role or superuser),
  - head of one of the parent request's departments,
  - owner of the parent request,
  - anyone holding the `resolve_review` permission.
"""
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from crm.notification.models import Notification, NotificationKind
from crm.notification.services import inapp_service
from crm.notification.services.request_mail import document_code
from crm.status_manager.services.statuses import Status
from crm.users.utils import user_has_perm
from crm.zetom.models import Oferta, RequestMain
from crm.zetom.services.per_req_perms import (
    CLOSED_REQUEST, DOCUMENTS_CLOSED_TEXT, documents_closed, is_admin, is_dep_head_of_req, is_owner_of_req,
)
from crm.zetom.services.visibility import visible_requests_for

User = get_user_model()
V = Oferta.Verification

REQUEST_TEMPLATE = "notification/inapp/staff/review_requested.txt"
RESOLVED_TEMPLATE = "notification/inapp/staff/review_resolved.txt"
CHANGED_TEMPLATE = "notification/inapp/staff/offer_changed.txt"
DECISIONS = (V.APPROVED, V.REJECTED)


def _may_review(user, oferta):
    """Role side of the rule, without the "not the requester" part."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    if is_admin(user) or user_has_perm(user, "resolve_review"):
        return True
    req = oferta.from_main
    return bool(req and (is_dep_head_of_req(user, req) or is_owner_of_req(user, req)))


def can_verify(user, oferta):
    """May `user` approve/reject this offer right now?"""
    if oferta.verification_status != V.PENDING or documents_closed(oferta):
        return False
    if user.pk == oferta.verification_requested_by_id:
        return False
    return _may_review(user, oferta)


# claude — can_verify() for a list, in one query
def offers_to_verify(user):
    offers = Oferta.objects.filter(verification_status=V.PENDING, from_main__isnull=False)
    offers = visible_requests_for(user, offers.exclude(from_main__status__in=CLOSED_REQUEST))
    offers = offers.exclude(verification_requested_by=user)
    if is_admin(user) or user_has_perm(user, "resolve_review"):
        return offers
    mine = Q(from_main__in=RequestMain.owners.through.objects.filter(user=user).values("requestmain"))
    profile = getattr(user, "profile", None)
    if profile and profile.is_role("department_head"):
        mine |= Q(from_main__departments__overlap=profile.head_of_departments or [])
    return offers.filter(mine)


# claude — `resolve_review` alone does not open a request of another department
def _can_open(user, oferta):
    if not user_has_perm(user, "view_requests"):
        return False
    return visible_requests_for(user, Oferta.objects.filter(pk=oferta.pk)).exists()


def reviewer_candidates(oferta, requester):
    """Active staff, other than the requester, who could open and verify the offer."""
    users = (
        User.objects.filter(is_active=True, is_staff=True)
        .exclude(pk=requester.pk)
        .select_related("profile__role")
        .order_by("first_name", "last_name", "username")
    )
    return [u for u in users if _may_review(u, oferta) and _can_open(u, oferta)]


# claude — who was asked, and the message, live only in the notifications of
# the current request: those created since it was made.
def _requests_of(oferta):
    if not oferta.verification_requested_at:
        return Notification.objects.none()
    return Notification.objects.filter(
        kind=NotificationKind.REVIEW_REQUEST,
        target_content_type=ContentType.objects.get_for_model(Oferta),
        target_object_id=oferta.pk,
        created_at__gte=oferta.verification_requested_at,
    )


# claude
def asked(oferta):
    """(people asked to verify the offer, the message they got)."""
    sent = list(_requests_of(oferta).select_related("recipient").order_by("pk"))
    note = (sent[0].payload or {}).get("note", "") if sent else ""
    return [n.recipient for n in sent], note


# claude — the people of asked() for several offers, in one query
def asked_people(offers):
    waiting = {o.pk: o for o in offers if o.verification_status == V.PENDING and o.verification_requested_at}
    people = {offer.pk: [] for offer in offers}
    if waiting:
        sent = Notification.objects.filter(
            kind=NotificationKind.REVIEW_REQUEST, target_object_id__in=waiting,
            target_content_type=ContentType.objects.get_for_model(Oferta),
        ).select_related("recipient").order_by("pk")
        for row in sent:
            if row.created_at >= waiting[row.target_object_id].verification_requested_at:
                people[row.target_object_id].append(row.recipient)
    return people


# claude
def waiting_for(user):
    """Offers this person was asked to verify and still can, oldest first."""
    ids = Notification.objects.filter(
        kind=NotificationKind.REVIEW_REQUEST, recipient=user,
        target_content_type=ContentType.objects.get_for_model(Oferta),
    ).values("target_object_id")
    pending = visible_requests_for(
        user, Oferta.objects.filter(verification_status=V.PENDING, pk__in=ids),
    ).select_related("verification_requested_by", "from_main").order_by("verification_requested_at")
    result = []
    for oferta in pending:
        people, note = asked(oferta)
        if user in people and can_verify(user, oferta):
            oferta.asked_note = note
            result.append(oferta)
    return result


def can_send(oferta):
    return oferta.verification_status == V.APPROVED


def send_blocked_reason(oferta):
    """Why the offer can't be sent yet, or None when it can."""
    if can_send(oferta):
        return None
    if oferta.verification_status == V.PENDING:
        return _("The offer is waiting for verification. It can be sent once another person approves it.")
    if oferta.verification_status == V.REJECTED:
        return _("The offer was rejected at verification. Fix it and request verification again.")
    return _("The offer must be verified by another person before it can be sent.")


def _label(oferta):
    return oferta.offer_number or document_code(oferta)


def _payload(oferta, **extra):
    req = oferta.from_main
    request_label = (
        f"REQ-{req.created_at.year}-{req.pk:04d} — {req.company_name or '—'}" if req
        else (oferta.company_name or "—")
    )
    return {
        "request_id": req.pk if req else None,
        "request_label": request_label,
        "document_label": str(_("Offer %(number)s") % {"number": _label(oferta)}),
        **extra,
    }


def _close_open_requests(oferta):
    """Clear the unread REVIEW_REQUEST notifications about this offer."""
    Notification.objects.filter(
        kind=NotificationKind.REVIEW_REQUEST,
        target_content_type=ContentType.objects.get_for_model(Oferta),
        target_object_id=oferta.pk,
        is_read=False,
    ).update(is_read=True, read_at=timezone.now())


@transaction.atomic
def request_verification(oferta, requester, reviewers, note=""):
    # claude — the request, then the offer (lock_request_of keeps the same
    # order), and both read again: the offer may have been closed meanwhile
    if oferta.from_main_id:
        RequestMain.objects.select_for_update().filter(pk=oferta.from_main_id).first()
    Oferta.objects.select_for_update().filter(pk=oferta.pk).first()
    oferta.refresh_from_db()
    if documents_closed(oferta):
        raise ValidationError(DOCUMENTS_CLOSED_TEXT)
    if oferta.verification_status in (V.PENDING, V.APPROVED):
        raise ValidationError(_("This offer is already waiting for verification or verified."))
    allowed = {u.pk for u in reviewer_candidates(oferta, requester)}
    reviewers = [u for u in reviewers if u.pk in allowed]
    if not reviewers:
        raise ValidationError(_("Pick at least one person who can verify the offer."))

    oferta.verification_status = V.PENDING
    oferta.verification_requested_by = requester
    oferta.verification_requested_at = timezone.now()
    oferta.verified_by = None
    oferta.verified_at = None
    oferta.verification_note = ""
    oferta.save(update_fields=[
        "verification_status", "verification_requested_by", "verification_requested_at",
        "verified_by", "verified_at", "verification_note",
    ])
    inapp_service.create_inapp(
        kind=NotificationKind.REVIEW_REQUEST,
        template_name=REQUEST_TEMPLATE,
        payload=_payload(
            oferta,
            requester_name=requester.get_full_name() or requester.username,
            note=note,
        ),
        recipients=reviewers,
        actor=requester,
        target=oferta,
    )
    return reviewers


# claude
def seen_version(oferta):
    """Which version of the offer a page shows, for the decision form.

    Any edit cancels a pending request, so the moment verification was
    requested names exactly one version of the offer."""
    requested_at = oferta.verification_requested_at
    return requested_at.isoformat() if requested_at else ""


# claude — the row is locked and read again: the decision applies only to the
# version the reviewer had on screen (`seen`), not to one edited meanwhile.
@transaction.atomic
def resolve_verification(oferta, reviewer, decision, note="", *, seen):
    if decision not in DECISIONS:
        raise ValidationError(_("Unknown decision."))
    if decision == V.REJECTED and not note:
        raise ValidationError(_("Write what has to be corrected: the author has to know."))
    oferta = Oferta.objects.select_for_update().get(pk=oferta.pk)
    if not _may_review(reviewer, oferta):
        raise PermissionDenied(_("You can't verify this offer."))
    if documents_closed(oferta):  # the question waits: it is back with the request
        raise ValidationError(DOCUMENTS_CLOSED_TEXT)
    if oferta.status == Status.done and oferta.verification_status == V.NONE:  # closing took the question back
        raise ValidationError(_("The offer is closed, so there is nothing to decide any more."))
    edited = oferta.verification_status == V.NONE  # an edit cancelled the request
    if edited or (oferta.verification_status == V.PENDING and seen != seen_version(oferta)):
        raise ValidationError(_("The offer changed after you opened this page. Check the current version and decide again."))
    if not can_verify(reviewer, oferta):
        raise PermissionDenied(_("You can't verify this offer."))

    oferta.verification_status = decision
    oferta.verified_by = reviewer
    oferta.verified_at = timezone.now()
    oferta.verification_note = note
    oferta.save(update_fields=["verification_status", "verified_by", "verified_at", "verification_note"])

    _close_open_requests(oferta)
    requester = oferta.verification_requested_by
    if requester is not None:
        inapp_service.create_inapp(
            kind=NotificationKind.REVIEW_RESOLVED,
            template_name=RESOLVED_TEMPLATE,
            payload=_payload(
                oferta,
                resolver_name=reviewer.get_full_name() or reviewer.username,
                decision=decision,
                note=note,
            ),
            recipients=[requester],
            actor=reviewer,
            target=oferta,
        )


def invalidate(oferta, editor=None):
    """The offer changed: a pending or granted approval no longer applies.

    Returns True when something was reset (so the caller can tell the user).
    When `editor` is not the person who asked for verification, that person
    is told that the offer was changed.
    """
    if oferta.verification_status not in (V.PENDING, V.APPROVED):
        return False
    oferta.verification_status = V.NONE
    oferta.verified_by = None
    oferta.verified_at = None
    oferta.verification_note = ""
    oferta.save(update_fields=["verification_status", "verified_by", "verified_at", "verification_note"])
    _close_open_requests(oferta)
    author = oferta.verification_requested_by
    if editor is not None and author is not None and author.pk != editor.pk:
        inapp_service.create_inapp(
            kind=NotificationKind.SYSTEM,
            template_name=CHANGED_TEMPLATE,
            payload=_payload(oferta, editor_name=editor.get_full_name() or editor.username),
            recipients=[author],
            actor=editor,
            target=oferta,
        )
    return True
