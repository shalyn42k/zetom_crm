"""The menu, the header and the page title around every screen."""

from django import template

from crm.zetom.models import RequestNull
from crm.zetom.services.visibility import visible_requests_for

register = template.Library()


# claude — badge of the "New requests" menu item (config/unfold_config.py);
# empty when there is nothing to do
def new_requests_count(request):
    count = visible_requests_for(request.user, RequestNull.objects.all()).count()
    return str(count) if count else ""


# claude
def _active_item(context):
    for group in context.get("sidebar_navigation") or []:
        for item in group["items"]:
            if item.get("active") and item.get("has_permission"):
                return item
    return None


# claude — a group with nothing to open is not shown at all
@register.filter
def permitted(items):
    return [item for item in items if item["has_permission"]]


# claude
@register.filter
def person(user):
    """How a person is called on the screen; the account may be gone."""
    return (user.get_full_name() or user.get_username()) if user else "—"


# claude
@register.simple_tag(takes_context=True)
def page_heading(context):
    """Title of the page and the way back.

    A page that the menu opens is called the same as its menu item. A page
    under it (one request, a form) leads back to that item.
    """
    if context.get("shell_heading"):  # the view knows better: an offer leads back to its request
        return context["shell_heading"]
    item = _active_item(context)
    title = context.get("original") if context.get("adminform") else None
    title = title or context.get("title") or context.get("content_title") or ""
    if item is None:
        return {"title": title}
    link = str(item["link"])
    if context["request"].path == link:
        return {"title": item["title"]}
    return {"title": title or item["title"], "back_url": link, "back_title": item["title"]}


# claude — the group of the menu that holds the open page
@register.filter
def has_current(items):
    return any(item.get("active") for item in items)
