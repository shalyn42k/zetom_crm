# claude
# To-do line 79: every service URL (admin get_urls and app urls) guarded by a
# permission code answers "allowed" with the code and "denied" without it.
#
# The user is an admin-role user; for the "denied" half one permission code is
# taken away from the admin role (inside the test's transaction). So the test
# isolates the code check: visibility and per-request rules let an admin
# through anyway.
#
# "Denied" is what the endpoint does today, the behaviour is not changed here:
#   403 (text or JSON), or a redirect with the "no permission" message, or 404
#   where an endpoint hides the object (print view).
# "Allowed" means the action really ran: a 2xx/3xx answer and no error
# message (the fixtures and request bodies below make that possible). The
# few routes in DENIAL_ONLY are checked only for the refusal.
#
# URLs removed by PR #178 (link-client/, create-client/, unlink-client/,
# apply-status/) are not listed. Dead screens /users/… (to-do line 56) are
# not listed either: their module team removes them.
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from crm.clients.models import Client, Company, CompanyPersonLink
from crm.status_manager.services.statuses import RequestStatus, Status
from crm.users.models import Permission, Role
from crm.zetom import models as zm

User = get_user_model()
DOC = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@client.pl",
    "company_name": "Acme",
    "departments": ["DEPARTMENT_0"],
}
_SIMPLE_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
_MEDIA = tempfile.mkdtemp(prefix="perm-matrix-")  # uploads never touch media/


# claude — checked only in one direction: without the code they are refused,
# with it the action itself is not reached (setting it up costs more than the
# check is worth). Everything else must really run with the code.
DENIAL_ONLY = {
    "admin:zetom_oferta_send_to_client": "needs an offer verified by a second person",
    "admin:zetom_oferta_resolve_verification": "needs an open verification request",
}


# claude — (route name, args from fixtures, method, permission code, options)
def _routes(f):
    r = []

    def add(name, args, method, perm, **opts):
        r.append((name, args, method, perm, opts))

    m = f["main"].pk
    for action in (
        "oferta_action",
        "zlecenie_action",
        "wniosek_action",
        "add_department",
        "create_client_json",
        "upload_attachment",
    ):
        add(f"admin:zetom_requestmain_{action}", [m], "post", "edit_requests")
    add(
        "admin:zetom_requestmain_remove_department",
        [m, "DEPARTMENT_0"],
        "post",
        "edit_requests",
    )
    add(
        "admin:zetom_requestmain_delete_attachment",
        [m, f["att_requestmain"].pk],
        "post",
        "edit_requests",
    )
    add(
        "admin:zetom_requestmain_link_client_json",
        [m, f["client"].pk],
        "post",
        "edit_requests",
    )
    add(
        "admin:zetom_requestmain_unlink_client_json",
        [m, f["client"].pk],
        "post",
        "edit_requests",
    )
    add(
        "admin:zetom_requestmain_edit_client_json",
        [m, f["client2"].pk],
        "get",
        "edit_requests",
    )
    add(
        "admin:zetom_requestmain_save_client_json",
        [m, f["client2"].pk],
        "post",
        "edit_requests",
    )
    add("admin:zetom_requestmain_check_duplicates", [], "get", "view_requests")
    add("admin:zetom_reminder_done", [f["note_requestmain"].pk], "post", "edit_requests")
    add("admin:zetom_reminder_move", [f["note_oferta"].pk], "post", "edit_requests")
    add("admin:zetom_requestmain_dup_request_action", [], "post", "edit_requests")
    add(
        "admin:zetom_requestmain_cancel", [m], "get", "change_request_status", html=True
    )
    add("admin:zetom_requestmain_mail_document", [m], "post", "send_documents")
    add("admin:zetom_requestmain_mail_freeform", [m], "post", "send_documents")
    add("admin:zetom_requestmain_request_review", [m], "post", "request_review")
    add(
        "admin:zetom_requestmain_activity_calendar",
        [],
        "get",
        "view_requests",
        html=True,
    )

    for model in ("requestnull", "requestmain", "oferta", "zlecenie", "wniosek"):
        obj = f[model].pk
        add(f"admin:zetom_{model}_step_note_create", [obj], "post", "edit_requests")
        add(
            f"admin:zetom_{model}_step_note_done",
            [obj, f[f"note_{model}"].pk],
            "post",
            "edit_requests",
        )

    for model in ("oferta", "zlecenie", "wniosek"):
        obj = f[model].pk
        add(
            f"admin:zetom_{model}_print",
            [obj],
            "get",
            "view_requests",
            denied_status=404,
            html=True,
        )
        add(f"admin:zetom_{model}_download_pdf", [obj], "get", "view_requests")
        add(f"admin:zetom_{model}_upload_files", [obj], "post", "edit_requests")
        add(
            f"admin:zetom_{model}_delete_file",
            [obj, f[f"att_{model}"].pk],
            "post",
            "edit_requests",
        )
        add(f"admin:zetom_{model}_create_document", [obj], "post", "edit_requests")
        add(f"admin:zetom_{model}_send_to_client", [obj], "post", "edit_requests")
        add(f"admin:zetom_{model}_send_to_client", [obj], "post", "send_documents")
    for model in ("oferta", "wniosek"):
        add(f"admin:zetom_{model}_mark_done", [f[model].pk], "post", "edit_requests")
    add(
        "admin:zetom_oferta_request_verification",
        [f["oferta"].pk],
        "post",
        "edit_requests",
    )
    add(
        "admin:zetom_oferta_resolve_verification",
        [f["oferta"].pk],
        "post",
        "view_requests",
    )

    add(
        "admin:zetom_requestnull_validate",
        [f["requestnull"].pk],
        "get",
        "view_requests",
        html=True,
    )
    add(
        "admin:zetom_requestnull_validate",
        [f["requestnull"].pk],
        "post",
        "edit_requests",
    )

    add(
        "admin:zetom_deletedvalidationrequest_restore",
        [f["trash_null"].pk],
        "post",
        "change_request_status",
    )
    add(
        "admin:zetom_deletedrequest_restore",
        [f["trash_main"].pk],
        "post",
        "change_request_status",
    )
    # these two deny with a silent redirect: denial is seen by the request
    # staying cancelled
    for key, route in (
        ("cancelled_main", "cancelledrequest"),
        ("cancelled_null", "cancelledvalidationrequest"),
    ):
        obj = f[key]
        add(
            f"admin:zetom_{route}_restore",
            [obj.pk],
            "post",
            "change_request_status",
            reset=lambda o=obj: type(o)
            .objects.filter(pk=o.pk)
            .update(status=RequestStatus.cancelled),
            still_denied=lambda o=obj: type(o).objects.get(pk=o.pk).status
            == RequestStatus.cancelled,
        )

    c, co, link = f["client"].pk, f["company"].pk, f["link"].pk
    add("admin:clients_client_create", [], "post", "edit_clients")
    add("admin:clients_client_request_suggest", [], "get", "view_clients")
    add("admin:clients_client_request_suggest", [], "get", "view_requests")
    add("admin:clients_client_request_search", [], "get", "view_clients")
    add("admin:clients_client_request_search", [], "get", "view_requests")
    add("admin:clients_client_person_save", [c], "post", "edit_clients")
    add("admin:clients_client_company_search", [c], "get", "view_clients")
    add("admin:clients_client_attach_company", [c], "post", "edit_clients")
    add("admin:clients_client_company_link_save", [c, link], "post", "edit_clients")
    add("admin:clients_client_company_link_detach", [c, link], "post", "edit_clients")
    add("admin:clients_client_step_note_create", [c], "post", "edit_clients")
    add(
        "admin:clients_client_step_note_done",
        [c, f["note_client"].pk],
        "post",
        "edit_clients",
    )
    add("admin:clients_company_save", [co], "post", "edit_clients")
    add("admin:clients_company_person_add", [co], "post", "edit_clients")
    add(
        "admin:clients_company_person_edit",
        [f["company2"].pk, f["link_edit"].pk],
        "post",
        "edit_clients",
    )
    add(
        "admin:clients_company_person_delete",
        [f["company2"].pk, f["link_del"].pk],
        "post",
        "edit_clients",
    )
    add("admin:clients_company_person_search", [co], "get", "view_clients")
    add("admin:clients_company_person_attach", [co], "post", "edit_clients")
    add("clients:search", [], "get", "view_clients")
    add("clients:lookup", [], "get", "view_clients")
    add("clients:autofill", [], "get", "view_clients")
    add("clients:nip_lookup", [], "get", "view_clients")

    add("notification:inbox", [], "get", "view_inbox", html=True)
    add(
        "notification:user_preferences",
        [f["other"].pk],
        "post",
        "manage_notification_settings",
    )

    t = f["other"].pk
    add("admin:auth_user_toggle_active", [t], "post", "edit_users")
    add("admin:auth_user_add_department", [t], "post", "edit_users")
    add("admin:auth_user_remove_department", [t, "DEPARTMENT_0"], "post", "edit_users")
    lab = f["lab"].code
    for action in ("promote", "demote"):
        add(f"admin:auth_user_{action}_department", [t, lab], "post", "edit_users")
    for action in ("grant_head", "revoke_head"):
        add(
            f"admin:auth_user_{action}_department",
            [t, lab],
            "post",
            "grant_head",
        )
    add("admin:auth_user_search_departments", [t], "get", "view_users")

    # HTML screens of the admin: lists and cards. Django opens them with the
    # view OR the change permission, so both codes are taken away.
    view_req, view_cl, view_us = (
        ("view_requests", "edit_requests"),
        ("view_clients", "edit_clients"),
        ("view_users", "edit_users"),
    )
    for model in ("requestmain", "requestnull", "oferta", "zlecenie", "wniosek"):
        add(f"admin:zetom_{model}_changelist", [], "get", view_req, html=True)
    for model in ("requestmain", "oferta", "zlecenie", "wniosek"):
        add(f"admin:zetom_{model}_change", [f[model].pk], "get", view_req, html=True)
    add("admin:clients_client_changelist", [], "get", view_cl, html=True)
    add("admin:clients_client_change", [c], "get", view_cl, html=True)
    add("admin:clients_company_change", [co], "get", view_cl, html=True)
    add("admin:auth_user_changelist", [], "get", view_us, html=True)

    # claude — request bodies, so that "allowed" runs the action itself and
    # not only passes the gate. A callable gets the fixtures (a fresh upload
    # file for each call).
    soon = (timezone.localtime() + timezone.timedelta(days=1)).strftime(
        "%Y-%m-%dT%H:%M"
    )
    note = {"kind": "reminder", "next_contact_at": soon, "action": "Call", "text": "x"}
    data = {
        "admin:zetom_requestmain_add_department": lambda f: {
            "dept_code": f["lab"].code
        },
        "admin:zetom_requestmain_upload_attachment": lambda f: {"attachments": _pdf()},
        # the "Wniosek" action above closes the Zlecenie: put it back in progress
        "admin:zetom_requestmain_mail_document": lambda f: (
            zm.Zlecenie.objects.filter(pk=f["zlecenie"].pk).update(
                status=Status.in_progress
            )
            and {"kind": "zlecenie", "document_id": f["zlecenie"].pk}
        ),
        "admin:zetom_requestmain_mail_freeform": {"subject": "S", "body": "B"},
        "admin:zetom_reminder_move": {"when": "2099-01-01T10:00"},
        "admin:zetom_requestmain_request_review": lambda f: {
            "recipient_ids": [f["boss2"].pk]
        },
        "admin:zetom_requestmain_zlecenie_action": lambda f: {"from_oferta": f["oferta"].pk},
        "admin:zetom_oferta_request_verification": lambda f: {
            "reviewer_ids": [f["boss2"].pk]
        },
        "admin:clients_client_attach_company": lambda f: {
            "company_id": f["company2"].pk
        },
        "admin:clients_company_person_attach": lambda f: {"person_id": f["client2"].pk},
        "admin:clients_company_save": {"section": "podstawowe", "name": "Acme"},
        "admin:clients_client_create": {
            "kind": "osoba",
            "first_name": "Ewa",
            "last_name": "Lis",
            "phone": "+48501600302",
        },
        "admin:zetom_requestmain_dup_request_action": {"action": "delete_all_dupes"},
        "admin:clients_client_person_save": {"first_name": "Jan"},
        "admin:clients_company_person_add": {"first_name": "Jan"},
        "admin:clients_company_person_edit": {
            "first_name": "Jan",
            "last_name": "Kowalski",
            "phone": "+48501600300",
        },
        "clients:autofill": {"nip": "5260250274"},
        "admin:auth_user_add_department": lambda f: {"code": f["lab2"].code},
    }
    for model in ("requestnull", "requestmain", "oferta", "zlecenie", "wniosek"):
        data[f"admin:zetom_{model}_step_note_create"] = note
    for model in ("oferta", "zlecenie", "wniosek"):
        data[f"admin:zetom_{model}_upload_files"] = lambda f: {"files": _pdf()}
    for model in ("zlecenie", "wniosek"):
        data[f"admin:zetom_{model}_send_to_client"] = {
            "to": "jan@client.pl",
            "subject": "S",
            "message": "M",
        }
    for name, _args, _method, _perm, opts in r:
        if name in data:
            opts["data"] = data[name]
    return r


# claude
def _pdf():
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(
        "a.pdf", b"%PDF-1.4\n%%EOF\n", content_type="application/pdf"
    )


# claude
@override_settings(STORAGES=_SIMPLE_STATIC, MEDIA_ROOT=_MEDIA)
class PermissionMatrixTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            "boss", "boss@zetom.pl", "x", is_staff=True
        )
        cls.admin.profile.role = Role.objects.get(code="admin")
        cls.admin.profile.save()
        other = User.objects.create_user("spec", "spec@zetom.pl", "x", is_staff=True)
        boss2 = User.objects.create_user("boss2", "boss2@zetom.pl", "x", is_staff=True)
        boss2.profile.role = Role.objects.get(code="admin")
        boss2.profile.save()
        lab = zm.Department.objects.create(name="Lab")
        lab2 = zm.Department.objects.create(name="Lab 2")
        other.profile.departments = ["DEPARTMENT_0", lab.code]
        other.profile.save()

        main = zm.RequestMain.objects.create(**DOC)
        client = Client.objects.create(
            first_name="Jan", last_name="Kowalski", phone="+48501600300"
        )
        company = Company.objects.create(name="Acme")
        trash_null = zm.RequestNull.objects.create(**DOC)
        trash_null.delete()
        trash_main = zm.RequestMain.objects.create(**DOC)
        trash_main.delete()
        cls.f = {
            "main": main,
            "requestmain": main,
            "requestnull": zm.RequestNull.objects.create(**DOC),
            "oferta": zm.Oferta.objects.create(from_main=main, **DOC),
            "zlecenie": zm.Zlecenie.objects.create(from_main=main, **DOC),
            "wniosek": zm.Wniosek.objects.create(from_main=main, **DOC),
            "client": client,
            "company": company,
            "link": CompanyPersonLink.objects.create(company=company, person=client),
            "trash_null": trash_null,
            "trash_main": trash_main,
            "cancelled_main": zm.RequestMain.objects.create(
                status=RequestStatus.cancelled, **DOC
            ),
            "cancelled_null": zm.RequestNull.objects.create(
                status=RequestStatus.cancelled, **DOC
            ),
            "other": other,
            "boss2": boss2,
            "lab": lab,
            "lab2": lab2,
            "company2": Company.objects.create(name="Beta"),
            "client2": Client.objects.create(
                first_name="Anna", last_name="Nowak", phone="+48501600301"
            ),
        }
        # claude — the client window works only on clients linked to the
        # request; client2 stays linked (the unlink route uses client).
        zm.RequestClientLink.objects.create(request=main, client=cls.f["client2"])
        for key, person in (("link_edit", cls.f["client2"]), ("link_del", client)):
            cls.f[key] = CompanyPersonLink.objects.create(
                company=cls.f["company2"], person=person
            )
        for key in ("requestmain", "oferta", "zlecenie", "wniosek"):
            cls.f[f"att_{key}"] = zm.RequestAttachment.objects.create(
                file=_pdf(),
                **{"request_main" if key == "requestmain" else key: cls.f[key]},
            )
        soon = timezone.now() + timezone.timedelta(days=1)
        for key in ("requestnull", "requestmain", "oferta", "zlecenie", "wniosek"):
            cls.f[f"note_{key}"] = zm.StepNote.objects.create(
                author=cls.admin,
                target=cls.f[key],
                kind=zm.StepNote.Kind.REMINDER,
                text="x",
                next_contact_at=soon,
            )
        cls.f["note_client"] = zm.StepNote.objects.create(
            author=cls.admin,
            person=client,
            kind=zm.StepNote.Kind.REMINDER,
            text="x",
            next_contact_at=soon,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def _call(self, name, args, method, opts=None):
        url = reverse(name, args=args)
        data = (opts or {}).get("data") or {}
        if callable(data):
            data = data(self.f)
        return getattr(self.client, method)(url, data)

    def _denied(self, response, denied_status=None):
        if response.status_code == 403 or response.status_code == denied_status:
            return True
        # only messages added by this request: an unfollowed redirect leaves
        # the previous request's message in storage
        queued = getattr(get_messages(response.wsgi_request), "_queued_messages", [])
        return any("permission" in str(m).lower() for m in queued)

    # claude — the action really ran: a 2xx/3xx answer and no error message.
    # A 400, a 404 or a "not found" message only proves the gate was passed.
    def _ran(self, response):
        from django.contrib import messages as msg

        if response.status_code >= 400:
            return False
        queued = getattr(get_messages(response.wsgi_request), "_queued_messages", [])
        return not any(m.level >= msg.ERROR for m in queued)

    def test_every_route_allows_with_code_and_denies_without(self):
        admin_role = Role.objects.get(code="admin")
        for name, args, method, perm, opts in _routes(self.f):
            label = f"{method.upper()} {name} [{perm}]"
            with self.subTest(label):
                response = self._call(name, args, method, opts)
                self.assertLess(
                    response.status_code, 500, f"{label}: allowed, server error"
                )
                if name not in DENIAL_ONLY:
                    self.assertTrue(
                        self._ran(response),
                        f"{label}: with the code the action did not run "
                        f"(status {response.status_code})",
                    )
                if opts.get("html"):
                    self.assertEqual(
                        response.status_code, 200, f"{label}: screen does not open"
                    )
                self.assertFalse(
                    self._denied(response, opts.get("denied_status"))
                    or ("still_denied" in opts and opts["still_denied"]()),
                    f"{label}: denied although the role has the code",
                )

                codes = list(
                    Permission.objects.filter(
                        code__in=[perm] if isinstance(perm, str) else perm
                    )
                )
                if "reset" in opts:
                    opts["reset"]()
                admin_role.permissions.remove(*codes)
                try:
                    response = self._call(name, args, method, opts)
                    denied = self._denied(response, opts.get("denied_status"))
                    if "still_denied" in opts:
                        denied = denied or opts["still_denied"]()
                    self.assertTrue(
                        denied,
                        f"{label}: not denied without the code (status {response.status_code})",
                    )
                finally:
                    admin_role.permissions.add(*codes)
