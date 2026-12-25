"""Per-Req permission model.

owners это per-Req флаг (M2M `RequestMain.owners`), который даёт
дополнительные права поверх роли — но только на конкретном Req'е.

Иерархия на одном Req:
    admin > dep_head_of_Req_departments > owner > specialist

Помощники здесь возвращают bool и собраны в одном месте, чтобы не
расползались дублирующиеся проверки по admin/template коду. Логика и
обоснование — в memory/project_per_req_permissions.md.
"""
# Django imports
from django.contrib.auth import get_user_model

from django.utils.translation import gettext_lazy as _

# Local imports
from crm.status_manager.services.statuses import RequestStatus
from crm.users.utils import user_has_perm

# claude
User = get_user_model()

ROLE_ADMIN = "admin"
ROLE_DEP_HEAD = "department_head"
ROLE_SPECIALIST = "specialist"


# claude
def _role_code(user):
    """Return role.code or None for active users."""
    if not getattr(user, "is_authenticated", False):
        return None
    profile = getattr(user, "profile", None)
    role = getattr(profile, "role", None) if profile else None
    return getattr(role, "code", None)


# claude
def is_admin(user):
    """admin = role.code == 'admin' OR is_superuser."""
    if not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    return _role_code(user) == ROLE_ADMIN


# claude
def is_dep_head_of_req(user, req):
    """User counts as dep_head for this Req only when they head one of
    the Req's departments. dep_head чужого отдела на этом Req — обычный юзер.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if _role_code(user) != ROLE_DEP_HEAD:
        return False
    profile = getattr(user, "profile", None)
    head = set(getattr(profile, "head_of_departments", None) or [])
    return bool(head & set(req.departments or []))


# claude
def is_owner_of_req(user, req):
    if not getattr(user, "is_authenticated", False):
        return False
    # claude — the request card asks this ~a dozen times per render (once per
    # assignee row and per helper below); one query per req instance instead.
    # Reset by the m2m_changed handler in crm/zetom/signals.py.
    owner_ids = req.__dict__.get("_owner_ids_cache")
    if owner_ids is None:
        owner_ids = frozenset(req.owners.values_list("pk", flat=True))
        req.__dict__["_owner_ids_cache"] = owner_ids
    return user.pk in owner_ids


# claude
def can_manage_owners(user, req):
    """Right to set/unset the owner flag on this Req.

    Контекстно: admin / dep_head_of_Req. Плюс — глобальный permission
    `manage_owners` (выдаётся через role или extra_permissions), чтобы
    админ мог делегировать управление owners например auditor'у или
    отдельному «PM» без выдачи полной роли dep_head.
    """
    if is_admin(user) or is_dep_head_of_req(user, req):
        return True
    return user_has_perm(user, "manage_owners")


# claude
def can_assign_anyone(user, req):
    """admin / dep_head_of_Req can add/remove ANY user to/from assigned_to."""
    return is_admin(user) or is_dep_head_of_req(user, req)


# claude
def can_assign_target(user, target, req):
    """Right to ADD `target` to `req.assigned_to`.

    Matrix:
      - admin / dep_head_of_Req → any active target.
      - owner_of_Req → only specialists (any role with code 'specialist').
      - non-owner specialist → no rights.
    """
    if not target.is_active:
        return False
    if can_assign_anyone(user, req):
        return True
    if is_owner_of_req(user, req):
        return _role_code(target) == ROLE_SPECIALIST
    return False


# claude
def can_unassign_target(user, target, req):
    """Mirror of `can_assign_target` for unassign. Owners may unassign
    other specialists (including specialist-owners). Removing an assigned
    user also clears their owner flag (handled by the action)."""
    if can_assign_anyone(user, req):
        return True
    if is_owner_of_req(user, req):
        return _role_code(target) == ROLE_SPECIALIST
    return False


# claude
def can_resolve_review(user, req):
    """`resolve_review` role permission OR owner_of_Req."""
    if user_has_perm(user, "resolve_review"):
        return True
    return is_owner_of_req(user, req)


# claude
def request_review_eligible(sender, target, req):
    """Can `sender` request review FROM `target` on this `req`?

    Sender → eligible targets (per per-Req hierarchy):
      specialist → owners(any role) + dep_heads(any) + admins
      dep_head   → admins only
      admin      → anyone in the same pool (owners + dep_heads + admins)

    Always excludes self and inactive users.
    """
    if not target.is_active or target.pk == sender.pk:
        return False

    target_role = _role_code(target)
    target_is_owner = is_owner_of_req(target, req)
    target_is_admin = is_admin(target)
    target_is_dep_head = target_role == ROLE_DEP_HEAD

    if is_admin(sender):
        return target_is_owner or target_is_dep_head or target_is_admin
    if _role_code(sender) == ROLE_DEP_HEAD:
        return target_is_admin
    # specialist (and anything else) — escalates up
    return target_is_owner or target_is_dep_head or target_is_admin


# claude — the documents of a request that is cancelled or in the trash are
# read-only for everybody, administrators too; a restored request gives them back.
CLOSED_REQUEST = (RequestStatus.cancelled, RequestStatus.deleted)
DOCUMENTS_CLOSED_TEXT = _(
    "The request is cancelled, so its documents are read-only. Restore the request to change them."
)


# claude
def documents_closed(document):
    return document.from_main is not None and document.from_main.status in CLOSED_REQUEST


# claude
def can_change_documents_of(user, holder):
    """Whether `user` may change, send or delete the documents of a request
    (`holder`; the document itself when it has no request)."""
    return holder.status not in CLOSED_REQUEST and is_on_documents_team(user, holder)


# claude
def is_on_documents_team(user, holder):
    """The people side of can_change_documents_of, whatever the request's status.

    Narrower than seeing them: the people on the request, the head of one of
    its departments, the roles that see every request. This comes on top of
    the right of the role (`edit_requests`, `delete_requests`, ...), it never
    replaces it.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if is_admin(user):
        return True
    role = getattr(getattr(user, "profile", None), "role", None)
    if role is None:
        return False
    if role.request_scope == role.RequestScope.ALL:
        return True
    return is_dep_head_of_req(user, holder) or holder.assigned_to.filter(pk=user.pk).exists()


# claude — a document page asks this about ten times; the answer is kept on
# the instance, which lives as long as the page request.
def can_change_document(user, document):
    answers = document.__dict__.setdefault("_can_change_by_user", {})
    if user.pk not in answers:
        answers[user.pk] = can_change_documents_of(user, document.from_main or document)
    return answers[user.pk]
