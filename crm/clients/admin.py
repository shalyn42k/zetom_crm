import json

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, IntegerField, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from crm.status_manager.services.statuses import RequestStatus, Status
from crm.users.utils import user_has_perm
from crm.zetom.models import (
    Oferta, OfertaClientLink, RequestClientLink, RequestMain, StepNote,
    Wniosek, WniosekClientLink, Zlecenie, ZlecenieClientLink, department_choices,
)
from crm.zetom.services.step_notes import create_step_note, mark_reminder_done

from . import views
from .models import Client, Company, CompanyPersonLink, SupplierType
from .services import (
    build_request_rows, get_client_request_summary, readable_requests_for,
)
from .services_contacts import (
    contact_rows_for_company, contact_rows_for_person,
    reminder_rows_for_company, reminder_rows_for_person,
    timeline_notes_for_company, timeline_notes_for_person,
)


# claude — per-client document counts as one correlated subquery each.
# Four Count(..., distinct=True) over four M2M joins in one GROUP BY
# multiplied every client's rows (links × links × links × links) before
# DISTINCT folded them back: 300 ms on nine clients, growing with every
# link. Link tables are unique per (request, client), so a row count is the
# distinct count; they're read directly, like the joins did (soft-deleted
# documents included).
def _link_count(link_qs):
    counted = (
        link_qs.filter(client=OuterRef("pk")).order_by()
        .values("client").annotate(n=Count("pk")).values("n")
    )
    return Coalesce(Subquery(counted, output_field=IntegerField()), 0)


# claude — a row of the contact people of a company; `fill` is what its
# "Edytuj" button puts into the window (data-fill, static/js/dialog.js).
def _contact_row(link):
    row = views.company_person_row(link)
    return {**row, "fill": json.dumps({
        "first_name": row["imie"], "last_name": row["nazwisko"], "phone": row["telefon"],
        "email": row["email"], "position": row["stanowisko"], "is_primary": row["glowny"],
    })}


# claude — Phase 3a Task 3: RequestStatus → the four status-badge CSS classes
# the design defines (company_card.css `.st.*`). RequestMain's real statuses
# don't map 1:1 onto the handoff's Aktywne/Oczekuje/Wygrane/Zamknięte set (no
# "won" concept here), so closed/inactive/cancelled/deleted all fall back to
# the neutral "zamkniete" bucket.
_ZGLOSZENIE_STATUS_CLASS = {
    RequestStatus.active: "aktywne",
    RequestStatus.open: "oczekuje",
    RequestStatus.closed: "zamkniete",
    RequestStatus.inactive: "zamkniete",
    RequestStatus.cancelled: "zamkniete",
    RequestStatus.deleted: "zamkniete",
    # claude — Phase 3b Task 1: Oferta/Zlecenie/Wniosek use the separate
    # Status enum (new/in_progress/waiting/done), not RequestStatus. Same
    # dict so the Person card's combined "Powiązane zgłoszenia" list can map
    # either enum's raw value straight to a badge class.
    Status.new: "oczekuje",
    Status.in_progress: "aktywne",
    Status.waiting: "oczekuje",
    Status.done: "zamkniete",
}

# claude — Phase 3b Task 1: human PL name per request type, used to build
# "<Typ> nr <pk> / <rok>" row titles on the Person card (no raw model names
# in UI, same rule as _zgloszenie_label above).
_PERSON_REQ_TYPE_LABEL = {
    "main": _("Zgłoszenie"),
    "oferta": _("Oferta"),
    "zlecenie": _("Zlecenie"),
    "wniosek": _("Wniosek"),
}

# claude — build_request_rows() only returns the raw status value (not its
# display label), and RequestMain/Oferta/Zlecenie/Wniosek pull from two
# different TextChoices (RequestStatus vs Status — no overlapping values),
# so one merged value→label dict covers every row the Person card builds.
_STATUS_DISPLAY = dict(RequestStatus.choices) | dict(Status.choices)


# claude — human, non-technical row title for a RequestMain on the Company
# card (README §"НЕ делать": no raw model names like RequestMain in UI).
def _zgloszenie_label(req: RequestMain) -> str:
    return _("Zgłoszenie nr %(pk)s / %(year)s") % {
        "pk": req.pk, "year": req.created_at.year,
    }


# claude — first department code of a request → its PL label (ArrayField).
def _zgloszenie_dept_label(codes) -> str:
    if not codes:
        return ""
    labels = dict(department_choices())
    return str(labels.get(codes[0], codes[0]))


# claude — Phase 3b Task 1: id-hero avatar initials for the Person card.
# Prefers first_name/last_name (uppercased first letters); if both are
# blank, falls back to the first two characters of str(client) (e.g. a
# person recorded under a company-style display name); "?" if there's
# nothing at all to build initials from.
def _person_initials(client) -> str:
    first = (client.first_name or "").strip()
    last = (client.last_name or "").strip()
    if first or last:
        return (first[:1] + last[:1]).upper()
    fallback = str(client).strip()
    return fallback[:2].upper() if fallback else "?"


# claude — Phase 3b Task 1: combined "Powiązane zgłoszenia" rows for the
# Person card (RequestMain + Oferta + Zlecenie + Wniosek together, newest
# first). Reuses build_request_rows for the per-type query shaping (same
# querysets/prefetches the old change_view's tabs used) and just relabels
# each row for the flat list; get_client_request_summary still backs the
# panel's total count so it stays in sync with the four underlying counts.
def _person_zgloszenia_rows(client, user) -> list[dict]:
    # claude — only the documents this user may see.
    sources = [
        (
            "main",
            readable_requests_for(
                user,
                client.requests.exclude(
                    status__in=[RequestStatus.cancelled, RequestStatus.deleted]
                ),
            )
            .prefetch_related("owners")
            .order_by("-created_at"),
            "owners", "admin:zetom_requestmain_change",
        ),
        (
            "oferta", readable_requests_for(user, client.ofertas.all()).prefetch_related("assigned_to", "from_main__assigned_to").order_by("-created_at"),
            "current_assignees", "admin:zetom_oferta_change",
        ),
        (
            "zlecenie", readable_requests_for(user, client.zlecenia.all()).prefetch_related("assigned_to", "from_main__assigned_to").order_by("-created_at"),
            "current_assignees", "admin:zetom_zlecenie_change",
        ),
        (
            "wniosek", readable_requests_for(user, client.wnioski.all()).prefetch_related("assigned_to", "from_main__assigned_to").order_by("-created_at"),
            "current_assignees", "admin:zetom_wniosek_change",
        ),
    ]
    rows = []
    for type_key, qs, owners_attr, change_name in sources:
        for row in build_request_rows(qs, type_key, owners_attr=owners_attr):
            rows.append({
                "label": _("%(type)s nr %(pk)s / %(year)s") % {
                    "type": _PERSON_REQ_TYPE_LABEL[type_key],
                    "pk": row["pk"], "year": row["date"].year,
                },
                "data": row["date"],
                "dept": row["dept"],
                "status_label": _STATUS_DISPLAY.get(row["status"], row["status"]),
                "status_class": _ZGLOSZENIE_STATUS_CLASS.get(row["status"], "zamkniete"),
                "url": row["change_url"],
            })
    rows.sort(key=lambda r: r["data"], reverse=True)
    return rows


# claude — Task 9: "log a contact / plan a reminder" form for
# ClientAdmin.step_note_create_action. Mirrors zetom's StepNoteCreateForm
# (crm/zetom/admin/base.py) field for field, because both are posted by the
# very same shared modal (admin/zetom/shared/step_notes_modal.html) — which
# sends `kind` along with either the contact-mode fields (channel,
# contacted_at, contact_person) or the reminder-mode ones (next_contact_at,
# action, text).
#
# claude — Fix-round: `kind` used to be absent here and the view hardcoded
# kind=contact, so choosing "Przypomnienie" on a client card silently wrote a
# CONTACT with a fabricated contacted_at=now. `required=False` (unlike the
# zetom form) keeps a bare POST without `kind` working as a contact — the
# view defaults it — so older/scripted callers don't start 400-ing.
#
# `target` is a plain pk, resolved and ownership-checked in the view (see
# _clean_step_note_target) rather than a ModelChoiceField, because its valid
# queryset (RequestMain rows linked to *this* client) is only known once the
# view has the client in hand.
class ClientStepNoteCreateForm(forms.Form):
    kind = forms.ChoiceField(
        choices=StepNote.Kind.choices,
        required=False,
        initial=StepNote.Kind.CONTACT,
        label=_("Kind"),
    )
    action = forms.CharField(max_length=255, required=False, label=_("What was done"))
    text = forms.CharField(required=False, label=_("Note"))
    channel = forms.ChoiceField(
        choices=[("", "---------"), *StepNote.Channel.choices],
        required=False,
        label=_("Channel"),
    )
    contact_person = forms.CharField(max_length=255, required=False, label=_("Contact person"))
    contacted_at = forms.DateTimeField(
        required=False,
        input_formats=["%Y-%m-%dT%H:%M"],
        label=_("Contacted at"),
    )
    next_contact_at = forms.DateTimeField(
        required=False,
        input_formats=["%Y-%m-%dT%H:%M"],
        label=_("Next client contact at"),
    )
    target = forms.IntegerField(required=False)


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    # claude — list_display/search_fields feed Django's default changelist
    # fallback only; the live list is the custom changelist_view below. Kept
    # off the dead company_name/client_type fields (Company data now lives on
    # Company via company_links; those columns drop in a later phase).
    list_display = (
        "first_name", "last_name", "email", "phone",
        "col_requests", "col_ofertas", "col_zlecenia", "col_wnioski",
    )
    search_fields = ("first_name", "last_name", "email", "phone")
    # claude — Phase 3b Task 2: page size for the unified Klienci list
    # (changelist_view paginates a plain list, not list_display's QuerySet).
    list_per_page = 25

    # claude — custom List + Detail screens (see design_handoff_client_pages).
    # Phase 3b Task 1: Detail is the Person (Osoba) card from
    # design_handoff_clients_unified §3. Phase 3b Task 2: List is the unified
    # Klienci list (Company + private Client rows, see changelist_view below),
    # replacing the old client_type-segmented view. The old change_list.html /
    # change_form.html templates were removed once these took over.
    change_list_template = "admin/clients/client/klienci_list.html"
    # claude — the Person card is NOT change_form_template: Django renders that
    # same template from add_view too, and the card needs an existing object
    # (its {% url %} tags take client.pk), so setting it there made
    # /admin/clients/client/add/ die with NoReverseMatch. change_view below
    # renders this template explicitly; add stays on the stock admin form.
    person_card_template = "admin/clients/client/person_card.html"

    # claude
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            _request_count=_link_count(RequestClientLink.objects.all()),
            _oferta_count=_link_count(OfertaClientLink.objects.all()),
            _zlecenie_count=_link_count(ZlecenieClientLink.objects.all()),
            _wniosek_count=_link_count(WniosekClientLink.objects.all()),
        )

    # claude
    @admin.display(description=_("Requests"), ordering="_request_count")
    def col_requests(self, obj):
        return obj._request_count

    # claude
    @admin.display(description=_("Offers"), ordering="_oferta_count")
    def col_ofertas(self, obj):
        return obj._oferta_count

    # claude
    @admin.display(description=_("Orders"), ordering="_zlecenie_count")
    def col_zlecenia(self, obj):
        return obj._zlecenie_count

    # claude
    @admin.display(description=_("Applications"), ordering="_wniosek_count")
    def col_wnioski(self, obj):
        return obj._wniosek_count

    # claude — раньше тут не было гейтов: любой is_staff видел и менял
    # базу клиентов. Привязываем к RBAC-кодам view_clients / edit_clients
    # (см. crm/users/signals.py). superuser получает всё через user_has_perm.
    def has_module_permission(self, request):
        return user_has_perm(request.user, "view_clients")

    def has_view_permission(self, request, obj=None):
        return user_has_perm(request.user, "view_clients")

    def has_add_permission(self, request):
        return user_has_perm(request.user, "edit_clients")

    def has_change_permission(self, request, obj=None):
        return user_has_perm(request.user, "edit_clients")

    def has_delete_permission(self, request, obj=None):
        return user_has_perm(request.user, "delete_clients")

    # claude — attach/detach/search endpoints for the Detail request tabs.
    # Mounted under the admin so admin_view enforces auth; the views also
    # re-check edit_clients. Names live in the admin: namespace.
    def get_urls(self):
        urls = super().get_urls()
        view = self.admin_site.admin_view
        custom = [
            # claude — Add Client modal endpoints (see design_handoff_add_client).
            # create writes either a Company or a Client depending on `kind`;
            # suggest/search feed the optional "Powiąż zgłoszenie" picker and
            # narrow themselves to RequestMain when kind=firma.
            path(
                "create/",
                view(views.client_create),
                name="clients_client_create",
            ),
            path(
                "request-suggest/",
                view(views.request_suggest),
                name="clients_client_request_suggest",
            ),
            path(
                "request-search/",
                view(views.request_search),
                name="clients_client_request_search",
            ),
            # claude — Dane osobowe save endpoint for the Person card
            # (mOsobowe modal, Phase 3b Task 1). RBAC edit_clients, enforced
            # again inside the view itself (views.person_save).
            path(
                "<int:pk>/person/save/",
                view(views.person_save),
                name="clients_client_person_save",
            ),
            # claude — Firmy panel on the Person card: search + attach an
            # existing Company, then edit (stanowisko/główny) or detach the
            # link. view_clients to search, edit_clients to write — re-checked
            # inside each view.
            path(
                "<int:pk>/company-search/",
                view(views.company_search),
                name="clients_client_company_search",
            ),
            path(
                "<int:pk>/attach-company/",
                view(views.attach_company),
                name="clients_client_attach_company",
            ),
            path(
                "<int:pk>/company-link/<int:link_pk>/save/",
                view(views.company_link_save),
                name="clients_client_company_link_save",
            ),
            path(
                "<int:pk>/company-link/<int:link_pk>/detach/",
                view(views.detach_company),
                name="clients_client_company_link_detach",
            ),
            # claude — Task 9: log-a-contact / close-a-reminder, both
            # addressed by PERSON pk (see task-9-brief.md — the Company card
            # has no urls of its own: its "Dodaj kontakt" flow picks a person
            # first, then posts here). Bound methods (not views.py functions)
            # to mirror the pattern in crm/zetom/admin/base.py's
            # step_note_create_action — both just call the step_notes
            # service, no logic of their own.
            path(
                "<int:pk>/step-notes/create/",
                view(self.step_note_create_action),
                name="clients_client_step_note_create",
            ),
            path(
                "<int:pk>/step-notes/<int:note_pk>/done/",
                view(self.step_note_done_action),
                name="clients_client_step_note_done",
            ),
        ]
        return custom + urls

    # claude — Task 9: shared permission+lookup guard for both step-note
    # endpoints below. Mirrors crm/zetom/admin/base.py's
    # _get_obj_for_step_note (403 for both "not found" and "no permission",
    # rather than a 404/403 split — matches this admin's other write
    # endpoints, e.g. views.person_save).
    def _get_client_for_step_note(self, request, pk):
        client = Client.objects.filter(pk=pk).first()
        if client is None:
            return None, HttpResponseForbidden(_("Client not found."))
        if not user_has_perm(request.user, "edit_clients"):
            return None, HttpResponseForbidden(
                _("You don't have permission for this action.")
            )
        return client, None

    def _client_change_url(self, pk):
        return reverse("admin:clients_client_change", args=[pk])

    # claude — Task 9: resolves the optional `target` POST field (a raw
    # RequestMain pk) into a model instance, but only if that request is
    # actually linked to `client` via RequestMain.clients (through
    # RequestClientLink). This is the security check the brief calls out:
    # without it, a crafted pk could attach a note to an unrelated
    # customer's request. Returns (target_or_None, ok); ok=False means the
    # pk was supplied but didn't resolve to a linked request — the caller
    # must reject the whole submission, not silently drop the target.
    def _clean_step_note_target(self, client, target_pk, user):
        if not target_pk:
            return None, True
        # claude — and only a request this user may see.
        target = readable_requests_for(
            user, RequestMain.objects.filter(pk=target_pk, clients=client)
        ).first()
        if target is None:
            return None, False
        return target, True

    # claude — Task 9: "log a contact / plan a reminder" from the Person or
    # Company card. POST-only, edit_clients-gated, all validation happens in
    # create_step_note() (full_clean() before save) — this method never
    # touches StepNote.objects.create directly.
    #
    # claude — Fix-round: honours the `kind` the shared modal posts instead of
    # hardcoding contact. The two kinds carry disjoint field sets, so each is
    # built explicitly rather than passing everything through:
    #   contact  — channel / contacted_at / contact_person; contacted_at
    #              defaults to now, because a logged conversation did just
    #              happen. next_contact_at is the optional "call again on…".
    #   reminder — next_contact_at only. contacted_at MUST stay None: filling
    #              it in would invent a conversation that never took place and
    #              put it in "Historia kontaktów". channel/contact_person are
    #              likewise dropped: the modal disables those inputs in
    #              reminder mode, and a channel on a call that hasn't happened
    #              yet is a guess.
    # A reminder with no next_contact_at fails StepNote's invariant inside
    # create_step_note() and surfaces as messages.error — the reason this
    # method must not pre-fill or "repair" anything itself.
    def step_note_create_action(self, request, pk):
        if request.method != "POST":
            return redirect(self._client_change_url(pk))

        client, forbidden = self._get_client_for_step_note(request, pk)
        if forbidden is not None:
            return forbidden

        form = ClientStepNoteCreateForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("Could not add note. Check note text/date format."))
            return redirect(self._client_change_url(pk))

        target, target_ok = self._clean_step_note_target(
            client, form.cleaned_data["target"], request.user,
        )
        if not target_ok:
            messages.error(
                request,
                _("Could not add note: the selected request is not linked to this client."),
            )
            return redirect(self._client_change_url(pk))

        kind = form.cleaned_data["kind"] or StepNote.Kind.CONTACT
        is_contact = kind == StepNote.Kind.CONTACT

        try:
            create_step_note(
                author=request.user,
                kind=kind,
                action=form.cleaned_data["action"],
                text=form.cleaned_data["text"],
                target=target,
                person=client,
                contact_person=form.cleaned_data["contact_person"] if is_contact else "",
                channel=form.cleaned_data["channel"] if is_contact else "",
                contacted_at=(
                    (form.cleaned_data["contacted_at"] or timezone.now())
                    if is_contact else None
                ),
                next_contact_at=form.cleaned_data["next_contact_at"],
            )
        except ValidationError as exc:
            messages.error(
                request,
                _("Could not add note: %(error)s") % {"error": "; ".join(exc.messages)},
            )
            return redirect(self._client_change_url(pk))

        messages.success(
            request,
            _("Reminder scheduled.") if not is_contact else _("Step note added."),
        )
        return redirect(self._client_change_url(pk))

    # claude — Task 9: "close a reminder" from the Person/Company card.
    # `note_pk` is scoped to `person=client` in the lookup itself — a note
    # belonging to a different client 404s (via the same "not found" 403
    # HttpResponseForbidden as a missing client), so a crafted note_pk can't
    # be used to close someone else's reminder either.
    def step_note_done_action(self, request, pk, note_pk):
        if request.method != "POST":
            return redirect(self._client_change_url(pk))

        client, forbidden = self._get_client_for_step_note(request, pk)
        if forbidden is not None:
            return forbidden

        note = StepNote.objects.filter(pk=note_pk, person=client).first()
        if note is None:
            return HttpResponseForbidden(_("Note not found."))

        try:
            mark_reminder_done(note, request.user)
        except ValidationError as exc:
            messages.error(
                request,
                _("Could not close reminder: %(error)s") % {"error": "; ".join(exc.messages)},
            )
            return redirect(self._client_change_url(pk))

        messages.success(request, _("Reminder closed."))
        return redirect(self._client_change_url(pk))

    # claude — Phase 3b Task 2: row builders for the unified Klienci list.
    # Company rows never touch Client.company_*/client_type (per the
    # normalization); private-person rows are Client objects with zero
    # company_links (contacts are excluded — they live under their Company's
    # Osoby kontaktowe panel, not in this top-level list).
    def _company_row(self, company):
        return {
            "kind": "company",
            "pk": company.pk,
            "nazwa": company.name,
            "nip": company.nip or "",
            "typ_value": company.type_supplier,
            "typ_label": company.get_type_supplier_display(),
            "telefon": company.phone,
            "email": company.email,
            "zgloszenia_count": company._zgloszenia_count,
            "url": reverse("admin:clients_company_change", args=[company.pk]),
        }

    def _person_row(self, client):
        # claude — люди, привязанные к фирме, больше не прячутся из списка,
        # поэтому «Osoba prywatna» перестало быть правдой для всех строк:
        # у контактного лица подписью идёт его фирма. company/company_url
        # нужны шаблону, чтобы дать ссылку прямо на карточку фирмы.
        company = client.primary_company()
        return {
            "kind": "person",
            "pk": client.pk,
            "nazwa": client.full_name() or _("Client #%(pk)s") % {"pk": client.pk},
            "nip": "",
            "typ_value": "",
            "typ_label": company.name if company else _("Osoba prywatna"),
            "company": company.name if company else "",
            "company_url": (
                reverse("admin:clients_company_change", args=[company.pk])
                if company else ""
            ),
            "telefon": client.phone,
            "email": client.email,
            # claude — the Person card counts all four document types
            # (get_client_request_summary), so the list column has to as well
            # or the same person shows two different numbers. Company rows stay
            # RequestMain-only because only RequestMain has a Company FK.
            "zgloszenia_count": (
                client._c_main + client._c_oferta + client._c_zlecenie + client._c_wniosek
            ),
            "url": reverse("admin:clients_client_change", args=[client.pk]),
        }

    # claude — Phase 3b Task 2: unified "Klienci" list = Company rows +
    # private-person rows (Client with no company_links) merged into one
    # table. Fully custom (no ModelAdmin ChangeList machinery — same pattern
    # as change_view above) because the merged result is a plain Python
    # list, not a QuerySet, and the two very different row shapes need
    # normalizing before they can share one Paginator/table. Filters
    # (?rodzaj=firmy|osoby, ?typ=<supplier>, ?q=<search>) are applied at
    # build time, before pagination.
    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied

        rodzaj = request.GET.get("rodzaj", "")
        typ = request.GET.get("typ", "")
        q = request.GET.get("q", "").strip()
        typ_active = typ and typ != "all"

        excluded_statuses = [RequestStatus.cancelled, RequestStatus.deleted]

        # claude — annotate() (not a per-row query) keeps this N+1-free: one
        # extra join per queryset, not one query per row. Four separate
        # distinct counts rather than one summed expression — joining four M2Ms
        # in a single aggregate multiplies rows and inflates every count.
        # claude — counts cover only the requests this user may see.
        visible_main = readable_requests_for(
            request.user, RequestMain.all_objects.all()
        ).values("pk")
        companies = Company.objects.annotate(
            _zgloszenia_count=Count(
                "requests",
                filter=(
                    ~Q(requests__status__in=excluded_statuses)
                    & Q(requests__pk__in=visible_main)
                ),
                distinct=True,
            ),
        )
        if typ_active:
            companies = companies.filter(type_supplier=typ)
        if q:
            companies = companies.filter(Q(name__icontains=q) | Q(nip__icontains=q))

        # claude — раньше здесь стоял `.filter(company_links__isnull=True)`:
        # человек, привязанный к фирме, полностью пропадал из Klienci и его
        # можно было найти только зайдя внутрь карточки фирмы. Теперь в
        # списке видны все люди; принадлежность к фирме не прячет строку, а
        # показывается подписью под именем (см. _person_row).
        # prefetch — модель прямо предупреждает (Client.primary_company), что
        # без него на каждую строку уходит отдельный запрос.
        visible_of, visible_zl, visible_wn = (
            readable_requests_for(request.user, model.all_objects.all()).values("pk")
            for model in (Oferta, Zlecenie, Wniosek)
        )
        persons = Client.objects.prefetch_related("company_links__company").annotate(
            _c_main=_link_count(
                RequestClientLink.objects
                .exclude(request__status__in=excluded_statuses)
                .filter(request__in=visible_main)
            ),
            _c_oferta=_link_count(
                OfertaClientLink.objects.filter(request__in=visible_of)
            ),
            _c_zlecenie=_link_count(
                ZlecenieClientLink.objects.filter(request__in=visible_zl)
            ),
            _c_wniosek=_link_count(
                WniosekClientLink.objects.filter(request__in=visible_wn)
            ),
        )
        if typ_active:
            # claude — Typ dostawcy only exists on Company; a person can
            # never match a supplier type, so selecting one zeroes this side.
            persons = persons.none()
        if q:
            # claude — по названию фирмы тоже: контактное лицо теперь в списке,
            # и искать его по работодателю — первое, что приходит в голову.
            persons = persons.filter(
                Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
                | Q(company_links__company__name__icontains=q)
            ).distinct()

        # claude — sort/paginate on identity tuples, not on built rows. Two
        # models can't share a QuerySet, so the merge has to happen in Python;
        # pulling just (pk, name) keeps that to a couple of scalar columns
        # instead of materializing every Company and Client on every page view.
        company_keys = list(companies.values_list("pk", "name"))
        person_keys = list(persons.values_list("pk", "first_name", "last_name"))

        counts = {
            "all": len(company_keys) + len(person_keys),
            "firmy": len(company_keys),
            "osoby": len(person_keys),
        }

        # claude — one global alphabetical order across both kinds. Sorting
        # each side separately and concatenating buried every private person
        # behind every company, so on a 200-company base page 1 was all firms.
        keys = []
        if rodzaj != "osoby":
            keys += [((name or "").lower(), "company", pk) for pk, name in company_keys]
        if rodzaj != "firmy":
            keys += [
                (" ".join(filter(None, (first, last))).lower(), "person", pk)
                for pk, first, last in person_keys
            ]
        keys.sort()

        paginator = Paginator(keys, self.list_per_page)
        page_obj = paginator.get_page(request.GET.get("page"))

        # claude — only now, for the ≤list_per_page keys on this page, fetch the
        # objects (with their count annotations) and build display rows.
        page_keys = list(page_obj)
        company_pks = [pk for _k, kind, pk in page_keys if kind == "company"]
        person_pks = [pk for _k, kind, pk in page_keys if kind == "person"]
        companies_by_pk = {c.pk: c for c in companies.filter(pk__in=company_pks)}
        persons_by_pk = {p.pk: p for p in persons.filter(pk__in=person_pks)}
        rows = [
            self._company_row(companies_by_pk[pk]) if kind == "company"
            else self._person_row(persons_by_pk[pk])
            for _k, kind, pk in page_keys
        ]

        context = {
            **self.admin_site.each_context(request),
            "title": _("Clients"),
            # claude — deliberately NOT passing `opts`: Unfold's header_title
            # builds the "Clients › Companies › …" chain from it, and those
            # links point at the stock changelists these designed pages
            # replaced. Each page carries its own header and "Wróć".
            "has_add_permission": self.has_add_permission(request),
            "counts": counts,
            "current_rodzaj": rodzaj,
            "current_typ": typ,
            "current_q": q,
            "supplier_types": SupplierType.choices,
            "rows": rows,
            "page_obj": page_obj,
            "paginator": paginator,
            "page_range": list(paginator.get_elided_page_range(page_obj.number)),
            **(extra_context or {}),
        }
        return TemplateResponse(request, self.change_list_template, context)

    # claude — Phase 3b Task 1: panel data-contract for the Person (Osoba)
    # card. Firmy comes only from company_links (never Client.company_*, per
    # the normalization — a Person can sit in N companies via
    # CompanyPersonLink). Zgłoszenia/historia mirror CompanyAdmin's
    # _build_company_context so both cards share one visual language.
    def _build_person_context(self, request, client):
        can_edit = user_has_perm(request.user, "edit_clients")
        # client.company_links is prefetched by change_view (see below);
        # list(...) reads the prefetch cache — calling .first() here instead
        # would silently re-query and defeat that prefetch.
        links = sorted(
            list(client.company_links.all()),
            key=lambda link: (not link.is_primary, link.company.name),
        )
        # claude — summary's counts (request_main/oferta/zlecenie/wniosek)
        # sum to exactly len(zgloszenia) below; kept as the panel's header
        # count so it comes from the same shared service as the old tabs did.
        summary = get_client_request_summary(client, request.user)
        return {
            **self.admin_site.each_context(request),
            "title": _("Person Detail"),
            # claude — deliberately NOT passing `opts`: Unfold's header_title
            # builds the "Clients › Companies › …" chain from it, and those
            # links point at the stock changelists these designed pages
            # replaced. Each page carries its own header and "Wróć".
            "client": client,
            "can_edit": can_edit,
            "has_view_permission": True,
            # claude — id-hero avatar initials: first_name[0]+last_name[0]
            # uppercased; falls back to str(client)'s first two chars, then
            # "?" if there's nothing at all to build initials from.
            "person_initials": _person_initials(client),
            # claude — Dane osobowe panel + mOsobowe modal seed. Never reads
            # Client.company_name/company_nip/client_type — only the
            # person's own identity fields.
            "dane_osobowe": {
                "imie": client.first_name or "",
                "nazwisko": client.last_name or "",
                "telefon": client.phone.as_international if client.phone else "",
                "email": client.email or "",
            },
            "firmy": [
                {
                    # claude — link_pk drives the panel's edit/detach buttons
                    # (clients_client_company_link_save / _detach); those act on
                    # the CompanyPersonLink, never on the Company itself.
                    "link_pk": link.pk,
                    "nazwa": link.company.name,
                    "stanowisko": link.position,
                    "is_primary": link.is_primary,
                    "url": reverse("admin:clients_company_change", args=[link.company_id]),
                    "fill": json.dumps({"position": link.position, "is_primary": link.is_primary}),
                }
                for link in links
            ],
            # claude — Powiązane zgłoszenia: combined RequestMain/Oferta/
            # Zlecenie/Wniosek list (see _person_zgloszenia_rows above).
            "zgloszenia": _person_zgloszenia_rows(client, request.user),
            "total_requests": sum(summary.values()),
            # claude — Historia kontaktów (read-only), same row shape as
            # CompanyAdmin._build_company_context's historia (README §3:
            # "Historia kontaktów (read-only, как выше)" — reuse as-is).
            # Task 7: now reads zetom.StepNote (contact notes + closed
            # reminders) instead of clients.ClientInteraction — see
            # services_contacts.py.
            "historia": contact_rows_for_person(client, request.user),
            # claude — Task 7: open reminders ("Zaplanowane"), sorted by
            # next_contact_at ascending.
            "zaplanowane": reminder_rows_for_person(client, request.user),
            # claude — Task 9: seeds for the shared work-log modal
            # (crm/zetom/templates/admin/zetom/shared/step_notes_modal.html),
            # same four keys _build_step_notes_context hands the zetom-side
            # cards (crm/zetom/admin/base.py). The Person card always logs
            # against itself, so the create url and the person list are both
            # fixed to `client` — no picker needed here (that's the Company
            # card's job, below).
            "step_notes_enabled": True,
            # claude — Fix-round: `step_notes` was missing, so the modal's
            # timeline rendered "No notes yet." forever, even on a person with
            # a full history. Same notes and order as `historia` above, just
            # as StepNote objects (which is what the shared template's loop
            # reads) instead of row dicts.
            "step_notes": timeline_notes_for_person(client, request.user),
            "step_notes_create_url": reverse(
                "admin:clients_client_step_note_create", args=[client.pk],
            ),
            "step_notes_target_label": str(client),
            "step_notes_persons": [client],
        }

    # claude — fully custom Detail (change_form). Renders the Person (Osoba)
    # card (Dane osobowe + Firmy + Powiązane zgłoszenia + Historia kontaktów).
    # Bypasses the default change_view rendering but keeps the permission gate.
    # claude — gate is view_clients, not edit_clients: the card is a read
    # surface (every write control is behind its own can_edit check), and
    # requiring edit here locked read-only users out of it while the Company
    # card next door let them in.
    def change_view(self, request, object_id, form_url="", extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied

        client = get_object_or_404(
            Client.objects.prefetch_related("company_links__company"),
            pk=object_id,
        )
        context = {
            **self._build_person_context(request, client),
            **(extra_context or {}),
        }
        return render(request, self.person_card_template, context)


# claude — контактные лица фирмы прямо в карточке Company (Osoby kontaktowe).
class CompanyPersonLinkInline(admin.TabularInline):
    model = CompanyPersonLink
    extra = 0
    fields = ("person", "position", "is_primary", "linked_by")
    autocomplete_fields = ("person",)
    readonly_fields = ("created_at",)


# claude — базовая регистрация фирмы (Klient/Firma). Кастомные List/Detail
# поверхности — Фаза 3. Права через те же RBAC-коды, что и ClientAdmin.
@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "nip", "type_supplier", "city", "phone", "email")
    search_fields = ("name", "short_name", "full_name", "nip")
    list_filter = ("type_supplier",)
    inlines = [CompanyPersonLinkInline]

    # claude — Фаза 3a: кастомная карточка фирмы (см. design_handoff_clients_unified §2).
    # claude — same trap as ClientAdmin.person_card_template, plus one more:
    # even with change_form_template unset, Django's add_view falls back to
    # "admin/<app>/<model>/change_form.html" by convention — which is exactly
    # where this card used to live, so add_view kept picking it up and dying on
    # {% url ... company.pk %}. Hence the deliberately off-convention filename.
    company_card_template = "admin/clients/company/company_card.html"

    # claude — Osoby kontaktowe add/edit/delete + Dane podstawowe/szczegółowe
    # save JSON endpoints. Same admin_view + RBAC pattern as ClientAdmin.
    # get_urls above; the view functions live in views.py alongside the other
    # client-admin endpoints.
    def get_urls(self):
        urls = super().get_urls()
        view = self.admin_site.admin_view
        custom = [
            # claude — the only write path for the Company's own fields:
            # change_view renders a custom template and never builds a
            # ModelForm, so the card's "Edytuj" buttons post here.
            path(
                "<int:pk>/save/",
                view(views.company_save),
                name="clients_company_save",
            ),
            path(
                "<int:pk>/person/add/",
                view(views.company_person_add),
                name="clients_company_person_add",
            ),
            path(
                "<int:pk>/person/<int:link_pk>/edit/",
                view(views.company_person_edit),
                name="clients_company_person_edit",
            ),
            path(
                "<int:pk>/person/<int:link_pk>/delete/",
                view(views.company_person_delete),
                name="clients_company_person_delete",
            ),
            # claude — add an EXISTING person from the client base
            path(
                "<int:pk>/person/search/",
                view(views.company_person_search),
                name="clients_company_person_search",
            ),
            path(
                "<int:pk>/person/attach/",
                view(views.company_person_attach),
                name="clients_company_person_attach",
            ),
        ]
        return custom + urls

    def has_module_permission(self, request):
        return user_has_perm(request.user, "view_clients")

    def has_view_permission(self, request, obj=None):
        return user_has_perm(request.user, "view_clients")

    def has_add_permission(self, request):
        return user_has_perm(request.user, "edit_clients")

    def has_change_permission(self, request, obj=None):
        return user_has_perm(request.user, "edit_clients")

    def has_delete_permission(self, request, obj=None):
        return user_has_perm(request.user, "delete_clients")

    # claude — panel data-contract for the change_form template. Osoby/
    # zgloszenia/historia are wired for real (Task 3 polishes their visuals);
    # empty querysets render the `.empty` panel states from the handoff.
    def _build_company_context(self, request, company):
        can_edit = user_has_perm(request.user, "edit_clients")
        return {
            **self.admin_site.each_context(request),
            "title": _("Company Detail"),
            # claude — deliberately NOT passing `opts`: Unfold's header_title
            # builds the "Clients › Companies › …" chain from it, and those
            # links point at the stock changelists these designed pages
            # replaced. Each page carries its own header and "Wróć".
            "company": company,
            "can_edit": can_edit,
            "has_view_permission": True,
            "dane_podstawowe": {
                "nazwa": company.name,
                "nip": company.nip,
                "regon": company.regon,
                "typ_label": company.get_type_supplier_display(),
            },
            "dane_szczegolowe": {
                "kraj": company.country,
                "miasto": company.city,
                "wojewodztwo": company.voivodeship,
                "kod": company.post_code,
                "ulica": company.street,
                "email": company.email,
                "telefon": company.phone,
            },
            # claude — values for the two "Edytuj" windows, by the names of the
            # model fields that views._COMPANY_SECTIONS reads.
            "dane_podstawowe_form": {
                "name": company.name,
                "nip": company.nip or "",
                "regon": company.regon,
                "type_supplier": company.type_supplier,
            },
            "dane_szczegolowe_form": {
                "country": company.country,
                "city": company.city,
                "voivodeship": company.voivodeship,
                "post_code": company.post_code,
                "street": company.street,
                "email": company.email,
                "phone": company.phone.as_international if company.phone else "",
            },
            "supplier_types": SupplierType.choices,
            # claude — Osoby kontaktowe panel: the rows of the table; `osoby` is
            # kept only to build them.
            "osoby": (osoby := list(
                company.person_links.select_related("person").order_by(
                    "-is_primary", "person__last_name",
                )
            )),
            "osoby_data": [_contact_row(link) for link in osoby],
            # claude — Powiązane zgłoszenia (Task 3). Real RequestMain rows,
            # newest first; whole `.req` row links to the standard admin
            # change view (see change_form.html). Cancelled/deleted excluded,
            # matching ClientAdmin.change_view's main_qs.
            "zgloszenia": [
                {
                    "label": _zgloszenie_label(req),
                    "data": req.created_at,
                    "dept": _zgloszenie_dept_label(req.departments),
                    "status_label": req.get_status_display(),
                    "status_class": _ZGLOSZENIE_STATUS_CLASS.get(req.status, "zamkniete"),
                    "url": reverse("admin:zetom_requestmain_change", args=[req.pk]),
                }
                for req in readable_requests_for(
                    request.user, RequestMain.objects.filter(company=company)
                )
                .exclude(status__in=[RequestStatus.cancelled, RequestStatus.deleted])
                .order_by("-created_at")
            ],
            # claude — Historia kontaktów (Task 3), read-only. Notes of every
            # person linked to this company (CompanyPersonLink), newest
            # first. No write endpoint — the template shows the readonly-note.
            # Task 7: now reads zetom.StepNote (contact notes + closed
            # reminders) instead of clients.ClientInteraction — see
            # services_contacts.py.
            "historia": contact_rows_for_company(company, request.user),
            # claude — Task 7: open reminders ("Zaplanowane") of every person
            # linked to this company, sorted by next_contact_at ascending.
            "zaplanowane": reminder_rows_for_company(company, request.user),
            # claude — Task 9: seeds for the shared work-log modal, same four
            # keys the Person card supplies above. The Company card has no
            # step-note urls of its own (see ClientAdmin.get_urls) — its
            # "Dodaj kontakt" flow has to pick one of `step_notes_persons`
            # first, then post to that person's own create url. So the base
            # url here carries a `0` placeholder pk for the person id,
            # exactly like `linkBase` in person_card.html's firmyPanel(): the
            # future modal's JS does `.replace(/0\/create\/$/, personPk +
            # '/create/')` rather than round-tripping to the server per pick.
            "step_notes_enabled": True,
            # claude — Fix-round: see the Person card above — without this the
            # modal's timeline was permanently empty. Mirrors `historia`:
            # every linked person's notes, newest conversation first.
            "step_notes": timeline_notes_for_company(company, request.user),
            "step_notes_create_url": reverse(
                "admin:clients_client_step_note_create", args=[0],
            ),
            "step_notes_target_label": company.name,
            "step_notes_persons": [link.person for link in osoby],
        }

    # claude — fully custom Detail (change_form). Bypasses the default
    # change_view rendering (renders the id-hero + Dane panels layout from
    # the design handoff) but keeps the standard permission gate.
    def change_view(self, request, object_id, form_url="", extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied

        company = get_object_or_404(Company, pk=object_id)
        context = {
            **self._build_company_context(request, company),
            **(extra_context or {}),
        }
        return render(request, self.company_card_template, context)
