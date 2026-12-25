from django.db.models import Q

from crm.zetom.models import RequestMain


# claude — an offer, order or application is visible to whoever can see its
# request. Its own `assigned_to` / `departments` are a copy made when it was
# created and are never updated, so they decide only for a document that has
# no request at all.
def _filter(qs, rule):
    if any(field.name == "from_main" for field in qs.model._meta.fields):
        requests = RequestMain.all_objects.filter(rule).values("pk")
        rule = Q(from_main__in=requests) | (Q(from_main__isnull=True) & rule)
    return qs.filter(rule).distinct()


def visible_requests_for(user, qs):
    """
    Возвращает qs, отфильтрованный под права текущего юзера.

    qs — любой queryset модели, унаследованной от RequestTemplate
    (RequestNull, RequestMain, Oferta, Zlecenie, Wniosek).

    Правила:
      - суперюзер / админ → всё;
      - спец → назначенное ему или из его отделов;
      - документ (Oferta, Zlecenie, Wniosek) виден, если видна его заявка;
      - нет профиля или роли → ничего (защитный случай).
    """
    if user.is_superuser:
        return qs

    profile = getattr(user, "profile", None)
    if not profile or not profile.role:
        return qs.none()

    # claude — item 9: a role made in the admin sees what was picked for it
    # (Role.request_scope). Without this it fell through to "everything"
    # below, which is only meant for the built-in admin / auditor.
    role = profile.role
    if not role.is_system:
        scope = role.request_scope
        if scope == role.RequestScope.ALL:
            return qs
        personal = Q(assigned_to=user)
        if scope == role.RequestScope.DEPARTMENTS and profile.departments:
            return _filter(qs, personal | Q(departments__overlap=profile.departments))
        return _filter(qs, personal)

    if profile.is_role("specialist"):
        personal = Q(assigned_to=user)

        # claude — было: одиночное profile.department + departments__contains=[code].
        # Теперь юзер может состоять в N отделах → пересечение через __overlap.
        if profile.departments:
            same_dept = Q(departments__overlap=profile.departments)
            return _filter(qs, personal | same_dept)

        return _filter(qs, personal)

    # claude — per docs/architecture.md, раздел 7 «Видимость заявок»: dep_head раньше видел/редактировал ВСЕ
    # отделы, не только свой (ничем не отличался от auditor по видимости).
    # Сужаем до head_of_departments + личные назначения (как у specialist),
    # чтобы dep_head не был слеп на Req, назначенный лично ему вне его отделов.
    if profile.is_role("department_head"):
        personal = Q(assigned_to=user)
        if profile.head_of_departments:
            return _filter(qs, personal | Q(departments__overlap=profile.head_of_departments))
        return _filter(qs, personal)

    # admin, auditor, all_seeing — на демо видят всё
    return qs
