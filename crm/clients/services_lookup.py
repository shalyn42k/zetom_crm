# claude
"""Finding a client in the windows: companies with their people, then people
without a company. One search for "Link a client" and for the hints under the
company and NIP fields (`clients:lookup`)."""

import re

from django.db.models import Count, Exists, Max, OuterRef, Prefetch, Q
from django.db.models.functions import Lower
from django.utils import timezone

from crm.clients.models import Client, Company, CompanyPersonLink
from crm.clients.services import readable_requests_for
from crm.status_manager.services.statuses import RequestStatus
from crm.zetom.models import RequestMain

MIN_TEXT = 2  # "LG", "3M"
MIN_DIGITS = 3
PHONE_FROM = 4
LONGEST = 100  # of what was typed
HINTS = 12
PAGE = 20
LAST = 60  # further than that the search has to be narrowed
PEOPLE_OF_A_COMPANY = 50


# claude — Company keeps its postal address in street/post_code/city/country;
# `comments` only holds the free-text address the pre-normalization backfill
# dumped there (migration 0007). Prefer the structured fields, fall back to
# the backfilled blob so old rows still autofill something sensible.
def company_address(company) -> str:
    city_line = " ".join(filter(None, (company.post_code, company.city)))
    parts = (company.street, city_line, company.country)
    address = ", ".join(p.strip() for p in parts if p and p.strip())
    return address or company.comments or ""


# claude — what was typed is a NIP or a phone number, however it is spaced
def _digits(q):
    bare = re.sub(r"[\s().+-]", "", q)
    bare = re.sub(r"^(PL(?=\d)|00)", "", bare, flags=re.IGNORECASE)
    return bare if bare.isascii() and bare.isdigit() else ""


# claude — (company itself, person itself) or None: too little was typed
def _conditions(q, with_email):
    digits = _digits(q)
    if digits:
        if len(digits) < MIN_DIGITS:
            return None
        company, person = Q(nip__startswith=digits), Q(pk__in=[])
        if len(digits) >= PHONE_FROM:
            company |= Q(phone__icontains=digits)
            person = Q(phone__icontains=digits)
        return company, person
    if len(q) < MIN_TEXT:
        return None
    company, person = Q(), Q()
    for word in q.split():  # "Kowalski Jan" and "Jan Kowalski"
        company &= (
            Q(name__icontains=word)
            | Q(short_name__icontains=word)
            | Q(full_name__icontains=word)
        )
        one = Q(first_name__icontains=word) | Q(last_name__icontains=word)
        person &= one | Q(email__icontains=word) if with_email else one
    return company, person


# claude
def _person(client, extra):
    return {
        "id": client.pk,
        "first_name": client.first_name or "",
        "last_name": client.last_name or "",
        "phone": client.phone.as_international if client.phone else "",
        "email": client.email or "",
        **extra.get(client.pk, {}),
    }


# claude — for "Link a client": is the person linked already, and how many
# requests of theirs this user may see
def _about_requests(clients, request_obj, user):
    if request_obj is None or not clients:
        return {}
    ids = [c.pk for c in clients]
    linked = set(
        request_obj.client_links.filter(client__in=ids).values_list(
            "client_id", flat=True
        )
    )
    seen = readable_requests_for(user, RequestMain.objects.all())
    seen = seen.exclude(status__in=[RequestStatus.cancelled, RequestStatus.deleted])
    counted = {
        row["pk"]: row
        for row in Client.objects.filter(
            pk__in=ids, request_links__request__in=seen.values("pk")
        )
        .values("pk")
        .annotate(
            number=Count("request_links__request", distinct=True),
            last=Max("request_links__request__created_at"),
        )
    }
    return {
        pk: {
            "linked": pk in linked,
            "requests": counted[pk]["number"] if pk in counted else 0,
            "last": (
                timezone.localtime(counted[pk]["last"]).date().isoformat()
                if pk in counted
                else ""
            ),
        }
        for pk in ids
    }


# claude
def lookup(q, user, request_obj=None, offset=0):
    """Rows for what was typed. A row is a company, or a person without one.
    `found` counts everything, the rows stop at LAST."""
    answer = {
        "short": False,
        "found": {"companies": 0, "people": 0},
        "companies": [],
        "people": [],
        "more": False,
        "capped": False,
    }
    conditions = _conditions(q.strip()[:LONGEST], with_email=request_obj is not None)
    if conditions is None:
        return {**answer, "short": True}
    by_company, by_person = conditions
    matched = Client.objects.filter(by_person)
    direct = Company.objects.filter(by_company)
    links = CompanyPersonLink.objects.filter(company=OuterRef("pk"), person__in=matched)
    companies = Company.objects.annotate(itself=Q(pk__in=direct.values("pk"))).filter(
        Q(itself=True) | Exists(links)
    )
    companies = companies.order_by(Lower("name"), "pk")
    alone = matched.filter(company_links__isnull=True).order_by(
        Lower("last_name"), Lower("first_name"), "pk"
    )

    total_companies, total_alone = companies.count(), alone.count()
    size, end = (PAGE, LAST) if request_obj is not None else (HINTS, HINTS)
    start = min(max(offset, 0), end)
    stop = min(start + size, end)
    page = list(
        companies[start:stop].prefetch_related(
            Prefetch(
                "person_links",
                CompanyPersonLink.objects.select_related("person").order_by(
                    "-is_primary", "person__last_name", "pk"
                ),
            )
        )
    )
    people = list(
        alone[max(start - total_companies, 0) : max(stop - total_companies, 0)]
    )

    matched_here = set(
        matched.filter(company_links__company__in=page).values_list("pk", flat=True)
    )
    shown = {
        company.pk: [
            link.person
            for link in company.person_links.all()
            if company.itself or link.person_id in matched_here
        ]
        for company in page
    }
    extra = _about_requests(
        [*people, *(p for rows in shown.values() for p in rows[:PEOPLE_OF_A_COMPANY])],
        request_obj,
        user,
    )
    everyone = Client.objects.filter(
        Q(pk__in=matched.values("pk")) | Q(company_links__company__in=direct)
    )
    return {
        **answer,
        "found": {"companies": total_companies, "people": everyone.distinct().count()},
        "companies": [
            {
                "id": company.pk,
                "name": company.name,
                "nip": company.nip or "",
                "city": company.city,
                "address": company_address(company),
                "people": [
                    _person(p, extra) for p in shown[company.pk][:PEOPLE_OF_A_COMPANY]
                ],
            }
            for company in page
        ],
        "people": [_person(p, extra) for p in people],
        "more": stop < min(total_companies + total_alone, end),
        "capped": total_companies + total_alone > end,
    }
