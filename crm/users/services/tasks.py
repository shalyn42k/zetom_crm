# claude — item 13: tasks a manager gives an employee. Who may give whom:
# the ``assign_tasks`` permission and the ladder (crm.users.services.hierarchy)
# — only people on your own step or below, never yourself.
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from crm.notification.models import NotificationKind
from crm.notification.services import inapp_service
from crm.users.models import Task
from crm.users.services.hierarchy import can_see_user, visible_users_for
from crm.users.utils import user_has_perm

TASK_GIVEN_TEMPLATE = "notification/inapp/staff/task_given.txt"


def can_give_tasks(user):
    return user_has_perm(user, "assign_tasks")


def assignee_choices(giver):
    """Active staff the giver may give a task to."""
    users = get_user_model().objects.filter(is_active=True, is_staff=True).exclude(pk=giver.pk)
    return visible_users_for(giver, users).order_by("first_name", "last_name", "username")


def check_can_give(giver, assignee):
    if not can_give_tasks(giver):
        raise PermissionDenied
    if assignee.pk == giver.pk or not assignee.is_active or not can_see_user(giver, assignee):
        raise ValidationError(_("You can't give a task to this person."))


def tasks_for(user):
    """Tasks the user may see: their own, the ones they gave, and — with
    ``assign_tasks`` — those of people below them on the ladder."""
    mine = Q(assigned_to=user) | Q(created_by=user)
    if can_give_tasks(user):
        mine |= Q(assigned_to__in=visible_users_for(user, get_user_model().objects.all()))
    return Task.objects.filter(mine).select_related("assigned_to", "created_by", "request").distinct()


def can_edit(user, task):
    """The giver (or a manager above the assignee) edits the task; the
    assignee only marks it done."""
    if task.created_by_id == user.pk:
        return True
    return can_give_tasks(user) and task.assigned_to_id != user.pk and can_see_user(user, task.assigned_to)


def can_mark_done(user, task):
    return task.assigned_to_id == user.pk or can_edit(user, task)


def notify_assignee(task, giver):
    label = task.title if not task.due_date else f"{task.title} ({task.due_date:%d.%m.%Y})"
    inapp_service.create_inapp(
        kind=NotificationKind.ASSIGNMENT,
        template_name=TASK_GIVEN_TEMPLATE,
        payload={
            "task_id": task.pk,
            "task_label": label,
            "actor_name": giver.get_full_name() or giver.username,
        },
        recipients=[task.assigned_to],
        actor=giver,
        target=task,
    )


def set_done(task, user, done=True):
    if not can_mark_done(user, task):
        raise PermissionDenied
    task.status = Task.Status.DONE if done else Task.Status.OPEN
    task.done_at = timezone.now() if done else None
    task.save(update_fields=["status", "done_at"])
    return task


def open_tasks_of(user):
    return Task.objects.filter(assigned_to=user, status=Task.Status.OPEN).select_related("created_by", "request")
