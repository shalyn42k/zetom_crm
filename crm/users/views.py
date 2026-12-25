import base64
import secrets
from datetime import timedelta
from io import BytesIO
from urllib.parse import quote

import qrcode
import qrcode.image.svg
from django.contrib import messages
from django.contrib.admin.sites import site as admin_site
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views import View
from django_otp import login as otp_login
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from crm.users import otp_trust
from crm.users.utils import user_has_perm

from .forms import UserProfileEditForm


# claude — образец закрытия адреса вне админки правом (docs/architecture.md §3):
# вход обязателен, без кода права — 403.
class RBACRequiredMixin(LoginRequiredMixin):
    """Логин + один permission-код из RBAC-каталога (crm/users/signals.py)."""

    required_perm = None

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not user_has_perm(
            request.user, self.required_perm
        ):
            # 403, а не редирект на логин: юзер аутентифицирован, ему просто
            # не положено — так же ведёт себя админка.
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


# claude — своя страница профиля: отдельного permission не нужно, но
# аноним сюда попадать не должен (request.user был бы AnonymousUser,
# и форма привязалась бы к нему).
class UserProfileEditView(LoginRequiredMixin, View):
    """Редактирование своего профиля"""

    # claude — обычный render() не даёт шаблону admin/unfold-контекст
    # (is_nav_sidebar_enabled, has_permission и т.д.), поэтому сайдбар и
    # шапка молча не рендерились — страница выглядела голым HTML без стилей
    # сайта. each_context(request) — то же самое, что и обычные страницы
    # админки получают через AdminSite.
    def _context(self, request, form):
        # claude — own notification switches live on this page now (the
        # separate /notifications/settings/ page redirects here). The block
        # posts to notification:settings, which saves and comes back.
        from crm.notification.services import preferences
        from crm.notification.views_messages import preference_rows

        return {
            **admin_site.each_context(request),
            "title": _("My profile"),
            "form": form,
            "notif_groups": preference_rows(preferences.get_preferences(request.user)),
        }

    def get(self, request):
        form = UserProfileEditForm(instance=request.user)
        return render(request, "users/user_profile_edit.html", self._context(request, form))

    def post(self, request):
        form = UserProfileEditForm(request.POST, request.FILES, instance=request.user)

        if form.is_valid():
            form.save()
            messages.success(request, _("Profile updated."))
            return redirect("user_profile_edit")

        return render(request, "users/user_profile_edit.html", self._context(request, form))


# claude — SvgImage рисует модули как <svg:rect> с неймспейс-префиксом:
# валидно как отдельный .svg-файл, но инлайновый HTML-парсер браузера такие
# теги не узнаёт и просто не рисует (были пустые страницы). SvgPathImage
# собирает всё в один плоский <path> без префикса — рендерится инлайново.
def _qr_svg(otpauth_url: str) -> str:
    img = qrcode.make(
        otpauth_url,
        image_factory=qrcode.image.svg.SvgPathImage,
        box_size=8,
        border=2,
    )
    buf = BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode()
    # claude — explicit fill: инлайновый SVG наследует стили окружающей
    # страницы; Unfold массово использует fill="none" на своих иконках,
    # а path без явного fill теоретически может отнаследовать это через
    # CSS-каскад в браузере. Явный чёрный fill убирает саму возможность.
    return svg.replace("<svg ", '<svg fill="#000000" ', 1)


def _generate_backup_codes(user, count=10):
    device, _created = StaticDevice.objects.get_or_create(
        user=user, name="backup", defaults={"confirmed": True},
    )
    device.confirmed = True
    device.save()
    device.token_set.all().delete()  # регенерация затирает старые
    codes = []
    for _ in range(count):
        code = "-".join(secrets.token_hex(2) for _ in range(2))  # "a1b2-c3d4"
        StaticToken.objects.create(device=device, token=code)
        codes.append(code)
    return codes


# claude — request.GET["next"] приходит от юзера (мы сами кладём его в
# ссылку в middleware.py, но это всё ещё GET-параметр, который любой может
# подделать в адресной строке). Без проверки — open redirect: ?next=
# https://evil.example уведёт юзера с сайта сразу после успешного 2FA.
def _safe_next(request):
    next_url = request.GET.get("next") or request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return next_url
    return reverse("admin:index")


# claude — each session sets up its own secret; the first to confirm wins.
_PENDING_KEY = "otp_setup_device"
_PENDING_LIFETIME = timedelta(hours=1)


# claude
def _pending_device(request):
    """(device, is_new): the unconfirmed device of this session."""
    pending = TOTPDevice.objects.filter(user=request.user, confirmed=False)
    pending.filter(created_at__lt=timezone.now() - _PENDING_LIFETIME).delete()
    device = pending.filter(pk=request.session.get(_PENDING_KEY)).first()
    if device is not None:
        return device, False
    device = TOTPDevice.objects.create(user=request.user, name="default", confirmed=False)
    request.session[_PENDING_KEY] = device.pk
    return device, True


# claude
@transaction.atomic
def _confirm_device(user, device, token):
    """True — bound, False — wrong code, None — another session was first."""
    get_user_model().objects.select_for_update().get(pk=user.pk)
    if TOTPDevice.objects.filter(user=user, confirmed=True).exists():
        return None
    if not device.verify_token(token):
        return False
    device.confirmed = True
    device.save()
    TOTPDevice.objects.filter(user=user, confirmed=False).delete()
    return True


@login_required
def otp_gate(request):
    user = request.user
    if user.is_verified():
        return redirect(_safe_next(request))

    confirmed = TOTPDevice.objects.filter(user=user, confirmed=True).first()

    # ---------- ветка A: устройства ещё нет — регистрация ----------
    if confirmed is None:
        device, is_new = _pending_device(request)
        if request.method == "POST" and is_new:
            # claude — the code on the screen belonged to a secret that is gone
            messages.error(request, _("This setup has expired. Scan the new code."))
        elif request.method == "POST":
            token = request.POST.get("token", "").strip()
            bound = _confirm_device(user, device, token)
            if bound is None:
                # claude — someone finished the setup in another browser
                messages.error(request, _("Two-factor authentication is already set up for this account."))
                return render(request, "users/otp_verify.html", admin_site.each_context(request))
            if bound:
                codes = _generate_backup_codes(user)
                otp_login(request, device)
                request.session["otp_setup_codes"] = codes  # покажем один раз
                response = redirect("otp_backup_codes")
                otp_trust.remember(request, response, user)
                return response
            messages.error(request, _("Invalid code. Please try again."))

        secret_b32 = base64.b32encode(device.bin_key).decode()
        return render(request, "users/otp_setup.html", {
            **admin_site.each_context(request),
            "qr_svg": _qr_svg(device.config_url),
            "secret": " ".join(secret_b32[i:i+4] for i in range(0, len(secret_b32), 4)),
        })

    # ---------- ветка B: устройство уже подтверждено — просто код ----------
    if request.method == "POST":
        token = request.POST.get("token", "").strip()
        matched = confirmed if confirmed.verify_token(token) else None
        if matched is None:
            static = StaticDevice.objects.filter(user=user, confirmed=True).first()
            if static and static.verify_token(token):
                matched = static
        if matched:
            otp_login(request, matched)
            response = redirect(_safe_next(request))
            otp_trust.remember(request, response, user)
            return response
        messages.error(request, _("Invalid code."))
    return render(request, "users/otp_verify.html", admin_site.each_context(request))


@login_required
def otp_backup_codes(request):
    codes = request.session.pop("otp_setup_codes", None)
    if not codes:
        # claude — повторно открыть страницу нельзя (коды одноразовые), но
        # редиректить прямиком на admin:index незачем — если юзер ещё не
        # verified, Enforce2FAMiddleware всё равно завернёт его обратно
        # следующим запросом; отправляем на otp_gate явно, а не намёком.
        return redirect("otp_gate")
    # claude — data: URI со скачиваемым файлом, без отдельной вьюхи: коды и
    # так одноразово в этом контексте, отдельный GET-эндпоинт под них не
    # завести (session-ключ уже вычитан строкой выше).
    codes_text = "Zetom CRM — 2FA backup codes\n\n" + "\n".join(codes) + "\n"
    download_href = "data:text/plain;charset=utf-8," + quote(codes_text)
    return render(request, "users/otp_backup_codes.html", {
        **admin_site.each_context(request),
        "codes": codes,
        "download_href": download_href,
    })

