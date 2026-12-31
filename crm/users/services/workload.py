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
#     person's ``profile.departments``; a department that no longer exists
#     does not count, so its people land in "no department";
#   - on top of that the ladder (``visible_users_for``): nobody above the viewer.
#
# What is counted, so that every number equals the rows of the list it links to:
#   - requests: the requests the viewer may read (``readable_requests_for``:
#     visible and the ``view_requests`` right) first, then grouped by person
#     (filtering the visibility queryset by assignee directly would reuse its
#     join and lose co-assignees); open = active or open;
#   - tasks: the viewer's task list (``tasks_for``), status open; overdue =
#     due date before today.
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.utils import timezone

from crm.clients.services import readable_requests_for
from crm.users.models import Role, Task
from crm.users.services import tasks as task_service
from crm.users.services.hierarchy import request_scope_of, visible_users_for
from crm.users.utils import user_has_perm
from crm.zetom.models import RequestMain, department_choices
from crm.zetom.services.request_stage import OPEN_REQUEST

NO_DEPARTMENT = "none"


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
    known = {code for code, _name in department_choices()}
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
            departments=[
                code
                for code in getattr(profile, "departments", None) or []
                if code in known
            ],
        )
        if _in_scope(person, codes):
            people[user.pk] = person
    if not people:
        return []

    readable = readable_requests_for(viewer, RequestMain.objects.all()).values("pk")
    pairs = RequestMain.objects.filter(
        pk__in=readable, status__in=OPEN_REQUEST, assigned_to__in=people.keys()
    ).values_list("pk", "assigned_to")
    for request_id, user_id in pairs:
        people[user_id].request_ids.add(request_id)

    for user_id, (task_ids, overdue_ids) in open_tasks_by_person(
        viewer, people.keys()
    ).items():
        people[user_id].task_ids = task_ids
        people[user_id].overdue_ids = overdue_ids

    return sorted(people.values(), key=busiest_first)


# claude
def open_tasks_by_person(viewer, user_ids=None):
    """{user id: (open task ids, overdue task ids)} from the viewer's task list,
    one query; the numbers equal the rows of the task list. Also read by the
    "People" tab of the dashboard."""
    tasks = task_service.tasks_for(viewer).filter(status=Task.Status.OPEN)
    if user_ids is not None:
        tasks = tasks.filter(assigned_to__in=list(user_ids))
    today = timezone.localdate()
    found = {}
    for task_id, user_id, due in tasks.values_list("pk", "assigned_to", "due_date"):
        open_ids, overdue_ids = found.setdefault(user_id, (set(), set()))
        open_ids.add(task_id)
        if due and due < today:
            overdue_ids.add(task_id)
    return found


# claude
def reads_requests(viewer):
    """Without ``view_requests`` the page shows no request numbers at all."""
    return user_has_perm(viewer, "view_requests")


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
