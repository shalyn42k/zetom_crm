# claude — to-do 17 "Kto co robi": the page. Rules and numbers are in
# crm.users.services.workload; here only which screen to show and the links.
from urllib.parse import urlencode

from django.contrib.admin import site
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from crm.users.services import workload
from crm.zetom.admin.filters import OpenFilter
from crm.zetom.models import Department


def _person_links(person, today):
    """Each number opens exactly those rows; the name opens the open requests."""
    pk = person.user.pk
    # the same filter as the "People" tab of the dashboard (dashboard_page.py)
    requests = (
        reverse("admin:zetom_requestmain_changelist")
        + "?"
        + urlencode({"przypisany": pk, OpenFilter.parameter_name: OpenFilter.OPEN})
    )
    tasks_query = {"assigned_to__id__exact": pk, "status__exact": "open"}
    tasks = reverse("admin:users_task_changelist") + "?" + urlencode(tasks_query)
    overdue = (
        reverse("admin:users_task_changelist")
        + "?"
        + urlencode({**tasks_query, "due_date__lt": today.isoformat()})
    )
    return {"requests": requests, "tasks": tasks, "overdue": overdue}


# claude
def _rows(people, viewer, everyone):
    """One row per person. The bar is measured against ``everyone`` (all the
    people before the search): measured against the found ones, after a search
    anybody's bar would be full. Busy people first, the rest are folded away
    by the template, so they must come last."""
    today = timezone.localdate()
    top = max([1, *(p.request_count + p.task_count for p in everyone)])
    rows = []
    for p in people:
        total = p.request_count + p.task_count
        rows.append(
            {
                "person": p,
                "links": _person_links(p, today),
                "is_you": p.user.pk == viewer.pk,
                "busy": total > 0,
                "width": f"{100 * total / top:.2f}",
                "rest": total - p.overdue_count,
            }
        )
    return sorted(rows, key=lambda row: not row["busy"])  # stable: order kept


# claude
def _department_admin_links(request, departments):
    """Add and edit a department from this screen: the department pages of the
    admin, behind their own rights (edit_users). No second editor here."""
    model_admin = site._registry[Department]
    if not model_admin.has_change_permission(request):
        for d in departments:
            d.edit_url = ""
    else:
        pks = dict(Department.objects.values_list("code", "pk"))
        for d in departments:
            pk = pks.get(d.code)  # "no department" has no page
            d.edit_url = (
                reverse("admin:zetom_department_change", args=[pk]) if pk else ""
            )
    if model_admin.has_add_permission(request):
        return reverse("admin:zetom_department_add")
    return ""


@login_required
@require_GET
def kto_co_robi(request):
    viewer = request.user
    if not workload.can_open(viewer):
        raise PermissionDenied
    query = request.GET.get("q", "").strip()
    code = request.GET.get("dzial", "")
    by_departments = request.GET.get("widok") == "dzialy"
    sees_all = workload.sees_all_departments(viewer)
    people = workload.workload_for(viewer)
    page_url = reverse("user_workload")

    context = {
        **site.each_context(request),
        "title": _("Who does what"),
        "query": query,
        "page_url": page_url,
        "sees_all": sees_all,
        "dzial": code,
        "reads_requests": workload.reads_requests(viewer),
    }

    if code:
        department = workload.department_for(viewer, code, people)
        if department is None:
            raise Http404
        context.update(
            screen="department",
            department=department,
            rows=_rows(
                workload.matching(department.people, query),
                viewer,
                department.people,
            ),
        )
    elif sees_all and by_departments:
        departments = sorted(
            workload.departments_for(viewer, people), key=workload.busiest_first
        )
        context.update(
            screen="departments",
            departments=departments,
            add_department_url=_department_admin_links(request, departments),
        )
    elif sees_all:
        context.update(
            screen="everyone",
            rows=_rows(workload.matching(people, query), viewer, people),
        )
    else:
        # a department head: one card per department they head; the bars of all
        # cards share one measure, or a quiet department would look as busy
        cards = [
            {
                "department": d,
                "rows": _rows(workload.matching(d.people, query), viewer, people),
            }
            for d in workload.departments_for(viewer, people)
        ]
        context.update(screen="mine", cards=cards)
    return render(request, "users/kto_co_robi.html", context)
