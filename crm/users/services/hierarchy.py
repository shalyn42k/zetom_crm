# claude — item 12, "who sees whom": a ladder. The boss is on top, everyone
# else one step lower; a person sees themselves, their own level and what is
# below. Superusers (the CEO) are above every level and are seen only by other
# superusers. Levels live on Role.level (crm.users.signals seeds the built-in
# roles: admin 100, department head / auditor 50, specialist 10).
from django.db.models import Q

from crm.users.models import Role
from crm.users.utils import PRIVILEGED_ROLE_CODES, user_has_perm

NO_ROLE_LEVEL = 0

# claude — a broader scope sees more requests.
SCOPE_WIDTH = {Role.RequestScope.ASSIGNED: 0, Role.RequestScope.DEPARTMENTS: 1, Role.RequestScope.ALL: 2}


def user_level(user):
    """The user's step on the ladder; None for a superuser (above all)."""
    if user.is_superuser:
        return None
    profile = getattr(user, "profile", None)
    role = getattr(profile, "role", None) if profile else None
    return role.level if role else NO_ROLE_LEVEL


def visible_users_for(viewer, qs):
    """Users from ``qs`` that ``viewer`` may see: themselves + their level and below."""
    if not viewer.is_authenticated:
        return qs.none()
    if viewer.is_superuser:
        return qs
    level = user_level(viewer)
    below = Q(profile__role__level__lte=level) | Q(profile__role__isnull=True) | Q(profile__isnull=True)
    return qs.filter((below & Q(is_superuser=False)) | Q(pk=viewer.pk))


def can_see_user(viewer, target):
    if target.pk == viewer.pk or viewer.is_superuser:
        return True
    if target.is_superuser:
        return False
    return user_level(target) <= user_level(viewer)


# claude
def is_below(viewer, target):
    """Strictly below on the ladder. Enough for departments and for switching
    an account off or on; the rest needs ``can_manage_user``."""
    if viewer.is_superuser:
        return True
    if target.is_superuser or target.pk == viewer.pk:
        return False
    return user_level(target) < user_level(viewer)


# claude — seeing someone is not the same as acting on them: the same step is
# visible but read-only.
def can_manage_user(viewer, target):
    """Change the target's account, 2FA, rights or status.

    Strictly below, and holding nothing the viewer lacks: a separate permission,
    a wider request scope or a foreign department makes the person read-only too. A superuser
    manages everyone. Nobody else manages themselves here — own name, e-mail
    and password are allowed separately, by the user admin."""
    if viewer.is_superuser:
        return True
    if not is_below(viewer, target):
        return False
    if SCOPE_WIDTH[request_scope_of(target)] > SCOPE_WIDTH[request_scope_of(viewer)]:
        return False
    profile = getattr(target, "profile", None)
    if profile is None:
        return True
    # whatever the target's role shows now: another role would open them
    departments = {*(profile.departments or []), *(profile.head_of_departments or [])}
    if not all(can_give_department(viewer, code) for code in departments):
        return False
    return all(user_has_perm(viewer, code) for code in profile.permission_codes())


# claude
def can_set_departments(viewer, target):
    """Departments decide which requests a person sees, so nobody adds them to
    themselves — except an administrator, who sees every request anyway."""
    if target.pk == viewer.pk and not viewer.is_superuser:
        profile = getattr(viewer, "profile", None)
        role = getattr(profile, "role", None)
        return role is not None and role.code == "admin"
    return is_below(viewer, target)


# claude
def can_give_department(viewer, code):
    """A department opens its requests: give only one whose requests you see.

    Keep in step with ``visible_requests_for`` (crm/zetom/services/visibility.py)."""
    scope = request_scope_of(viewer)
    if viewer.is_superuser or scope == Role.RequestScope.ALL:
        return True
    if scope != Role.RequestScope.DEPARTMENTS:
        return False
    profile = viewer.profile
    codes = profile.head_of_departments if profile.role.code == "department_head" else profile.departments
    return code in (codes or [])


# claude
def request_scope_of(user):
    role = getattr(getattr(user, "profile", None), "role", None)
    return role.request_scope if role else Role.RequestScope.ASSIGNED


# claude
def can_grant_role(viewer, role):
    """Give a role only if it holds nothing the viewer doesn't have.

    Strictly below one's own level (an administrator must not appoint more
    administrators, only a superuser does), with permissions the viewer has,
    and seeing no more requests than the viewer does."""
    if viewer.is_superuser:
        return True
    if role is None or role.code in PRIVILEGED_ROLE_CODES or role.level >= user_level(viewer):
        return False
    if SCOPE_WIDTH[role.request_scope] > SCOPE_WIDTH[request_scope_of(viewer)]:
        return False
    return all(user_has_perm(viewer, permission.code) for permission in role.permissions.all())


# claude
def grantable_roles(viewer):
    roles = Role.objects.all()
    if viewer.is_superuser:
        return roles
    return roles.filter(pk__in=[r.pk for r in roles.prefetch_related("permissions") if can_grant_role(viewer, r)])


# claude — review of #169: superusers stay hidden in user management (Users,
# Departments, Tasks), but a CEO who works on requests himself must be
# pickable as assignee, owner or reminder addressee by everyone below.
def pickable_users_for(viewer, qs):
    """People ``viewer`` may pick to work on a request: the ladder + superusers."""
    if not viewer.is_authenticated:
        return qs.none()
    return qs.filter(Q(pk__in=visible_users_for(viewer, qs).values("pk")) | Q(is_superuser=True))


def can_pick_user(viewer, target):
    return target.is_superuser or can_see_user(viewer, target)
