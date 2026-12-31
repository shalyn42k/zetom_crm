from django.templatetags.static import static
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext_lazy as _

from crm.users.utils import user_has_perm

UNFOLD = {
    "SITE_TITLE": "Zetom CRM",
    # claude — the numbers of templates/admin/index.html
    "DASHBOARD_CALLBACK": "crm.zetom.admin.dashboard_page.dashboard_callback",
    "SITE_HEADER": "Zetom CRM",
    # claude — was a plain string, not wrapped in gettext_lazy, unlike every
    # other label in this file; renders in Unfold's sidebar header on every
    # authenticated admin page regardless of active language.
    "SITE_SUBHEADER": _("Control Panel"),

# дропдаун снизу
    # claude — Fix-round: was reverse("admin:auth_user_change", args=[pk]),
    # the raw Django admin User page — that requires view_users/edit_users,
    # which only admin-ish roles hold (see crm/users/signals.py's default
    # permission catalogue). A specialist (the default role, most users)
    # clicking their own "View profile" in this dropdown landed on a 403.
    # user_profile_edit ("/users/me/", crm/users/urls.py) is the app's own
    # self-service page — no separate permission needed.
    "ACCOUNT": {
        "navigation": [
            {
                "title": _("View profile"),
                "link": lambda request: reverse("user_profile_edit"),
            },
            # claude — own NotificationPreference switches + scheduled messages.
            {
                "title": _("Notification settings"),
                "link": lambda request: reverse("user_profile_edit") + "#notifications",
            },
            # claude — own links replace Unfold's menu, its password link included
            {
                "title": _("Change password"),
                "link": lambda request: reverse("admin:password_change"),
            },
        ],
    },

    "SITE_ICON": {
        "light": lambda request: static("img/icon.png"),
        "dark": lambda request: static("img/icon.png"),
    },
    "SITE_LOGO": {
        "light": lambda request: static("img/logo.avif"),
        "dark": lambda request: static("img/logo.avif"),
    },

    "LOGIN": {},

    # claude — глобальные ассеты Unfold-админки.
    # clickable_rows: клик по любой ячейке changelist открывает change-view.
    # notification_badge: polling /notifications/unread-count/ → бейдж в
    # sidebar/account-dropdown + префикс "(N) " в title вкладки.
    "STYLES": [
        lambda request: static("admin/css/clickable_rows.css"),
        lambda request: static("notification/css/notification_badge.css"),
        # claude — searchable dropdowns (client picker, <select data-combobox>)
        lambda request: static("admin/css/combobox.css"),
    ],
    "SCRIPTS": [
        lambda request: static("admin/js/clickable_rows.js"),
        lambda request: static("notification/js/notification_badge.js"),
        lambda request: static("admin/js/combobox.js"),
    ],

    "SITE_URL": "https://www.zetom.eu/",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "SHOW_BACK_BUTTON": True,
    "SHOW_LANGUAGES": True,
    "BORDER_RADIUS": "6px",

    # claude — one neutral and one green scale; the roles in
    # static/css/tokens.css ride on them, so a colour changes here.
    "COLORS": {
        "base": {
            "50": "#f8f9fa",
            "100": "#eef0f2",
            "200": "#dcdfe3",
            "300": "#c9cfd4",
            "400": "#a5adb6",
            "500": "#5f6771",
            "600": "#555d66",
            "700": "#33383f",
            "800": "#25292e",
            "900": "#1d2024",
            "950": "#15171a",
        },
        "primary": {
            "50": "#f1f8f4",
            "100": "#e6f2ea",
            "200": "#c5e3cf",
            "300": "#9cd6b1",
            "400": "#6fd19a",
            "500": "#4fbf7e",
            "600": "#007f36",
            "700": "#006a2d",
            "800": "#00541f",
            "900": "#1f3326",
            "950": "#0f1a14",
        },
        "font": {
            "subtle-light": "var(--color-base-500)",
            "subtle-dark": "var(--color-base-400)",
            "default-light": "var(--color-base-600)",
            "default-dark": "var(--color-base-300)",
            "important-light": "var(--color-base-900)",
            "important-dark": "var(--color-base-100)",
        },
    },

    "SIDEBAR": {
        "show_search": False,
        "navigation": [

            # claude — Inbox without a group, on top. No permission gate —
            # каждый staff юзер имеет inbox (в т.ч. system-нотификации).
            {
                "items": [
                    {
                        "title": _("Dashboard"),
                        "icon": "home",
                        "link": reverse_lazy("admin:index"),
                        # claude — every admin address starts with this one
                        "active": lambda request: request.path in (
                            reverse("admin:index"),
                            reverse("admin:zetom_requestmain_activity_calendar"),
                        ),
                    },
                    {
                        "title": _("Inbox"),
                        "icon": "inbox",
                        "link": reverse_lazy("notification:inbox"),
                    },
                    # claude — item 13: everyone sees their own tasks
                    {
                        "title": _("Tasks"),
                        "icon": "checklist",
                        "link": reverse_lazy("admin:users_task_changelist"),
                    },
                    # claude — to-do 17: who works on what, for those who give tasks
                    {
                        "title": _("Who does what"),
                        "icon": "groups",
                        "link": reverse_lazy("user_workload"),
                        "permission": lambda request: user_has_perm(
                            request.user, "assign_tasks"
                        ),
                    },
                ],
            },

            # claude — a group with a title folds in the menu (nav_sidebar.html):
            # "name" keeps the reader's choice, "folded" is how it starts.
            # Рабочие сущности в порядке workflow: Null -> Main -> документы
            {
                "title": _("Sales"),
                "name": "sales",
                "items": [
                    {
                        "title": _("New requests"),
                        "icon": "task_alt",
                        "badge": "crm.zetom.templatetags.shell.new_requests_count",
                        "link": reverse_lazy("admin:zetom_requestnull_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                    {
                        "title": _("Requests"),
                        "icon": "folder",
                        "link": reverse_lazy("admin:zetom_requestmain_changelist"),
                        # claude — the day page lives under this address, but belongs to the dashboard
                        "active": lambda request: request.path.startswith(reverse("admin:zetom_requestmain_changelist"))
                        and request.path != reverse("admin:zetom_requestmain_activity_calendar"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                    {
                        "title": _("Offers"),
                        "icon": "request_quote",
                        "link": reverse_lazy("admin:zetom_oferta_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                    {
                        "title": _("Orders"),
                        "icon": "receipt_long",
                        "link": reverse_lazy("admin:zetom_zlecenie_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                    {
                        "title": _("Applications"),
                        "icon": "article",
                        "link": reverse_lazy("admin:zetom_wniosek_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                ],
            },

            {
                "title": _("Clients"),
                "name": "clients",
                "items": [
                    {
                        "title": _("Clients"),
                        "icon": "business",
                        "link": reverse_lazy("admin:clients_client_changelist"),
                        # claude — the card of a company belongs here too
                        "active": lambda request: request.path.startswith(
                            reverse("admin:app_list", args=["clients"])
                        ),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_clients"
                        ),
                    },
                ],
            },

            # claude — терминальные/мусор. TODO[other dev]: Trash, возможно,
            # надо закрыть `delete_requests` отдельно. Пока — `view_requests`.
            {
                "title": _("Archive"),
                "name": "archive",
                "folded": True,
                "items": [
                    {
                        "title": _("Cancelled"),
                        "icon": "cancel",
                        "link": reverse_lazy("admin:zetom_cancelledrequest_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                    {
                        "title": _("Trash"),
                        "icon": "delete",
                        "link": reverse_lazy("admin:zetom_deletedrequest_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_requests"
                        ),
                    },
                ],
            },

            {
                "title": _("Administration"),
                "name": "administration",
                "folded": True,
                "items": [
                    {
                        "title": _("Users"),
                        "icon": "manage_accounts",
                        "link": reverse_lazy("admin:auth_user_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_users"
                        ),
                    },
                    {
                        "title": _("Departments"),
                        "icon": "groups",
                        "link": reverse_lazy("admin:zetom_department_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_users"
                        ),
                    },
                    {
                        "title": _("Roles"),
                        "icon": "shield",
                        "link": reverse_lazy("admin:users_role_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_roles"
                        ),
                    },
                    # claude — Гейты совпадают с теми, что стоят на самих
                    # ModelAdmin'ах, иначе пункт виден без доступа.
                    {
                        "title": _("Activity Log"),
                        "icon": "history",
                        "link": reverse_lazy("admin:admin_logentry_changelist"),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_logs"
                        ),
                    },
                    {
                        "title": _("Notification log"),
                        "icon": "monitor_heart",
                        "link": reverse_lazy(
                            "admin:notification_notification_changelist"
                        ),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_notification_log"
                        ),
                    },
                    {
                        "title": _("Email log"),
                        "icon": "outbox",
                        "link": reverse_lazy(
                            "admin:notification_emailnotification_changelist"
                        ),
                        "permission": lambda request: user_has_perm(
                            request.user, "view_email_log"
                        ),
                    },
                ],
            },
        ],
    },
}
