# claude — to-do 17 "Kto co robi": who works on what. A manager opens one page
# and sees each of their people with open requests, open tasks and how many of
# those tasks are overdue; the busiest (overdue first) on top.
#
# Who is shown:
#   - the page needs ``assign_tasks`` (admin and department head among the
#     built-in roles);
#   - a viewer whose role sees all requests (``request_scope == all``) or a
#     superuser sees every department and "no department"; anyone else only
#     the departments in their ``head_of_departments``, compared with each
#     person's ``profile.departments``;
#   - on top of that the ladder (``visible_users_for``): nobody above the viewer.
#
# What is counted, so that every number equals the rows of the list it links to:
#   - requests: the viewer's visible requests first, then grouped by person
#     (filtering the visibility queryset by assignee directly would reuse its
#     join and lose co-assignees); open = active or open;
#   - tasks: the viewer's task list (``tasks_for``), status open; overdue =
#     due date before today.
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.utils import timezone

from crm.status_manager.services.statuses import RequestStatus
from crm.users.models import Role, Task
from crm.users.services import tasks as task_service
from crm.users.services.hierarchy import request_scope_of, visible_users_for
from crm.users.utils import user_has_perm
from crm.zetom.models import RequestMain, department_choices
from crm.zetom.services.visibility import visible_requests_for

NO_DEPARTMENT = "none"
OPEN_REQUEST_STATUSES = (RequestStatus.active, RequestStatus.open)


# claude
@dataclass
class PersonLoad:
    user: object
    role_name: str
    departments: list
    request_ids: set = field(default_factory=set)
    task_ids: set = field(default_factory=set)
    overdue_ids: set = field(default_factory=set)

    @property
    def name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def job_title(self):
        profile = getattr(self.user, "profile", None)
        return (getattr(profile, "job_title", None) or "") if profile else ""

    @property
    def department_names(self):
        names = dict(department_choices())
        return [names[code] for code in self.departments if code in names]

    @property
    def request_count(self):
        return len(self.request_ids)

    @property
    def task_count(self):
        return len(self.task_ids)

    @property
    def overdue_count(self):
        return len(self.overdue_ids)


# claude
@dataclass
class DepartmentLoad:
    code: str
    name: str
    heads: list
    people: list

    def _distinct(self, attr):
        # one request worked on by two people is one request of the department
        return set().union(*(getattr(p, attr) for p in self.people))

    @property
    def request_count(self):
        return len(self._distinct("request_ids"))

    @property
    def task_count(self):
        return len(self._distinct("task_ids"))

    @property
    def overdue_count(self):
        return len(self._distinct("overdue_ids"))


# claude
def busiest_first(item):
    """Overdue first, then more open things, then by name."""
    return (
        -item.overdue_count,
        -(item.request_count + item.task_count),
        item.name.casefold(),
    )


# claude
def can_open(user):
    return user_has_perm(user, "assign_tasks")


# claude
def sees_all_departments(viewer):
    return viewer.is_superuser or request_scope_of(viewer) == Role.RequestScope.ALL


# claude
def department_codes_for(viewer):
    """Departments the viewer walks through, in the order of the department list."""
    codes = [code for code, _name in department_choices()]
    if sees_all_departments(viewer):
        return codes + [NO_DEPARTMENT]
    headed = set(
        getattr(getattr(viewer, "profile", None), "head_of_departments", None) or []
    )
    return [code for code in codes if code in headed]


# claude
def _in_scope(person, codes):
    if not person.departments:
        return NO_DEPARTMENT in codes
    return bool(codes & set(person.departments))


# claude
def workload_for(viewer):
    """The viewer's people with their open requests and tasks, busiest first.
    Each person once, even when they sit in two departments. Also what the
    dashboard block reads."""
    if not can_open(viewer):
        return []
    codes = set(department_codes_for(viewer))
    users = visible_users_for(
        viewer, get_user_model().objects.filter(is_active=True, is_staff=True)
    ).select_related("profile__role")
    people = {}
    for user in users:
        profile = getattr(user, "profile", None)
        role = getattr(profile, "role", None) if profile else None
        person = PersonLoad(
            user=user,
            role_name=str(role.name) if role else "",
            departments=list(getattr(profile, "departments", None) or []),
        )
        if _in_scope(person, codes):
            people[user.pk] = person
    if not people:
        return []

    visible = visible_requests_for(viewer, RequestMain.objects.all()).values("pk")
    pairs = RequestMain.objects.filter(
        pk__in=visible, status__in=OPEN_REQUEST_STATUSES, assigned_to__in=people.keys()
    ).values_list("pk", "assigned_to")
    for request_id, user_id in pairs:
        people[user_id].request_ids.add(request_id)

    today = timezone.localdate()
    tasks = (
        task_service.tasks_for(viewer)
        .filter(status=Task.Status.OPEN, assigned_to__in=people.keys())
        .values_list("pk", "assigned_to", "due_date")
    )
    for task_id, user_id, due in tasks:
        people[user_id].task_ids.add(task_id)
        if due and due < today:
            people[user_id].overdue_ids.add(task_id)

    return sorted(people.values(), key=busiest_first)


# claude
def departments_for(viewer, people=None):
    """One entry per department the viewer walks through; "no department"
    only when someone is in it. Departments with overdue tasks first."""
    people = workload_for(viewer) if people is None else people
    names = dict(department_choices())
    result = []
    for code in department_codes_for(viewer):
        if code == NO_DEPARTMENT:
            members = [p for p in people if not p.departments]
            if not members:
                continue
        else:
            members = [p for p in people if code in p.departments]
        # A head need not be a member of the department they head.
        heads = [
            p
            for p in people
            if code
            in (
                getattr(getattr(p.user, "profile", None), "head_of_departments", None)
                or []
            )
        ]
        result.append(
            DepartmentLoad(
                code=code, name=names.get(code, ""), heads=heads, people=members
            )
        )
    return result


# claude
def department_for(viewer, code, people=None):
    """One department, or None when the viewer may not open it."""
    if code not in department_codes_for(viewer):
        return None
    people = workload_for(viewer) if people is None else people
    return next(
        (d for d in departments_for(viewer, people) if d.code == code),
        DepartmentLoad(
            code=code,
            name=dict(department_choices()).get(code, ""),
            heads=[],
            people=[],
        ),
    )


# claude
def matching(people, query):
    """The search box: name, username or job title."""
    query = (query or "").strip().casefold()
    if not query:
        return people
    return [
        p
        for p in people
        if query in p.name.casefold()
        or query in p.user.username.casefold()
        or query in p.job_title.casefold()
    ]
