# claude — item 12, "who sees whom": a ladder. The boss is on top, everyone
# else one step lower; a person sees themselves, their own level and what is
# below. Superusers (the CEO) are above every level and are seen only by other
# superusers. Levels live on Role.level (crm.users.signals seeds the built-in
# roles: admin 100, department head / auditor 50, specialist 10).
from django.db.models import Q

NO_ROLE_LEVEL = 0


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


def can_grant_role(viewer, role):
    """Give a role to someone (or create / edit it) only BELOW your own level.

    Strictly below: otherwise an administrator could make a role at their own
    level with all their permissions and so appoint more administrators, which
    only a superuser may do (PRIVILEGED_ROLE_CODES)."""
    if viewer.is_superuser:
        return True
    return role is not None and role.level < user_level(viewer)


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
