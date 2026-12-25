"""
Django settings for zetom_crm project.

Django 5.2 LTS. Every value that differs between dev and production comes
from the environment (.env), see .env.example for the full list.
"""


import os
from pathlib import Path

from django.utils.translation import gettext_lazy as _
from dotenv import load_dotenv

from .test_run import is_test_run
from .unfold_config import UNFOLD

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("SECRET_KEY")
DEBUG = os.getenv("DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = [
    host.strip() for host in os.getenv("ALLOWED_HOSTS", "").split(",") if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

# claude — путь до Django admin, вынесен в переменную окружения, чтобы на
# проде можно было сменить с угадываемого "admin/" на случайную строку
# (security through obscurity — не замена нормальной auth/2FA/rate-limit
# защиты, но убирает самый дешёвый вектор: automated-сканеры и боты бьют
# по /admin/ вообще не разбирая, что за сайт). Должен заканчиваться "/".
# Используется в config/urls.py, crm/users/middleware.py (Enforce2FAMiddleware)
# и config/unfold_config.py (ссылка на Activity Log).
ADMIN_URL = os.getenv("ADMIN_URL", "admin/")
if not ADMIN_URL.endswith("/"):
    ADMIN_URL += "/"

# claude — unset before this, so Django's built-in default
# (/accounts/profile/, which this project doesn't have) 404'd for anyone
# landing on the login page without a `?next=` param (e.g. a bookmarked or
# typed-in login URL). The normal flow always carries `next=` already, but
# this is the sane fallback for when it doesn't.
LOGIN_REDIRECT_URL = "/" + ADMIN_URL
LOGIN_URL = "/" + ADMIN_URL + "login/"

# claude — дефолтный размер страницы для всех changelist'ов (Django admin + Unfold)
# и кастомного inbox-paginator'а. Применяется через monkey-patch
# `django.contrib.admin.ModelAdmin.list_per_page` в NotificationConfig.ready().
PAGE_SIZE = int(os.getenv("PAGE_SIZE", "20"))

# Автообработка next_contact_at прямо при runserver (dev/local):
# если True, в NotificationConfig.ready стартует фоновый поток, который
# каждые FOLLOWUP_REMINDERS_INTERVAL_SECONDS запускает обработку дедлайнов.
# По умолчанию включено в DEBUG-режиме.
FOLLOWUP_REMINDERS_AUTOSTART = os.getenv(
    "FOLLOWUP_REMINDERS_AUTOSTART",
    "True" if DEBUG else "False",
).lower() == "true"
FOLLOWUP_REMINDERS_INTERVAL_SECONDS = int(os.getenv("FOLLOWUP_REMINDERS_INTERVAL_SECONDS", "60"))

# claude — the same scheduler tick (create_followup_reminders) also flags
# RequestMain rows nobody has picked up: created STALE_REQUEST_REMINDER_DAYS+
# ago, still no owner, no StepNote against it. One in-app reminder per
# request (guarded by an existing Notification with the same target +
# template, not a new field on RequestMain — see stale_request_reminders.py).
STALE_REQUEST_REMINDER_DAYS = int(os.getenv("STALE_REQUEST_REMINDER_DAYS", "3"))

# claude — first rollout of this feature (2026-08-24) mass-backfired on
# every pre-existing untouched RequestMain the moment it shipped: 54 months-
# old demo/test rows all qualified at once, one in-app notification per
# recipient per row (693 rows created within the first scheduler tick,
# on someone's own running dev server — found and cleaned up the same day).
# Only requests created on/after this date are ever eligible, so the
# feature can only ever fire on things that go stale *after* it exists,
# never on a backlog it just inherited.
STALE_REQUEST_REMINDER_EPOCH = os.getenv("STALE_REQUEST_REMINDER_EPOCH", "2026-08-24")

# claude — language of reminder emails sent to clients from the background
# tick (no request, so no active language there; LANGUAGE_CODE is "en").
CLIENT_EMAIL_LANGUAGE = os.getenv("CLIENT_EMAIL_LANGUAGE", "pl")

# claude — signature under e-mails sent to clients (document sent from the
# document window). The sender's own name, job title and e-mail come from
# their user profile; these are the company's lines.
COMPANY_SIGNATURE = {
    "company": os.getenv(
        "COMPANY_NAME",
        "Zakłady Badań i Atestacji „ZETOM” im. Prof. F. Stauba w Katowicach sp. z o.o.",
    ),
    "address": os.getenv("COMPANY_ADDRESS", "ul. Ks. Bpa H. Bednorza 17, 40-384 Katowice"),
    "www": os.getenv("COMPANY_WWW", "www.zetom.eu"),
    "phone": os.getenv("COMPANY_PHONE", ""),
    "tagline": "BADANIA | CERTYFIKACJA | SZKOLENIA | WZORCOWANIE",
    # claude — lines of the offer sheet footer (form OF-01); public company data.
    # "company_email" (not "email"): signature() overrides "email" with the sender's.
    "address_doc": os.getenv("COMPANY_ADDRESS_DOC", "40-384 Katowice, ul. Ks. Bpa H. Bednorza 17"),
    "office_phone": os.getenv("COMPANY_OFFICE_PHONE", "+48 32/2569 257"),
    "fax": os.getenv("COMPANY_FAX", "+48 32/2569 305"),
    "company_email": os.getenv("COMPANY_EMAIL", "biuro@zetom.eu"),
    "facebook": os.getenv("COMPANY_FACEBOOK", "www.facebook.com/zetomkatowice"),
    "regon": os.getenv("COMPANY_REGON", "012064730"),
    "nip": os.getenv("COMPANY_NIP", "634-012-53-30"),
    "court": os.getenv(
        "COMPANY_COURT", "Sąd Rejonowy Katowice-Wschód w Katowicach Wydz. VIII Gospodarczy"
    ),
    "krs": os.getenv("COMPANY_KRS", "0000304257"),
    "capital": os.getenv("COMPANY_CAPITAL", "500 000 zł"),
}

# claude — shared secret for POST /zetom/api/site-request/ (the client's
# WordPress site forwards its contact form there). Empty = endpoint off (404).
SITE_INTAKE_TOKEN = os.getenv("SITE_INTAKE_TOKEN", "")

# Прод-настройки безопасности (включаются автоматически при DEBUG=False).
# Cloudflare терминирует TLS, поэтому редирект и сертификаты не наша забота.
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # HSTS — прод уже подтверждённо работает по HTTPS (проверено вживую,
    # 2026-09), поэтому включаем. Начинаем с часа, а не сразу с года: если
    # что-то со связкой Cloudflare/HTTPS всё же сломается, браузеры быстро
    # забудут HSTS вместо годового залипания на https для всех, кто уже
    # заходил. Через пару недель без проблем можно поднять до 31536000.
    SECURE_HSTS_SECONDS = 3600
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# Application definition

INSTALLED_APPS = [
    "simple_history",  # использовать для логов 
    "unfold",  # before django.contrib.admin
    "unfold.contrib.filters",  # optional, if special filters are needed
    "unfold.contrib.forms",  # optional, if special form elements are needed
    "unfold.contrib.inlines",  # optional, if special inlines are needed
    "unfold.contrib.import_export",  # optional, if django-import-export package is used
    "unfold.contrib.guardian",  # optional, if django-guardian package is used
    "unfold.contrib.simple_history",
    "crispy_forms",
    "django.contrib.admin",
    "django.contrib.auth",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "axes",  # брутфорс-защита логина (см. AXES_* ниже)
    "crm.users.apps.UsersConfig",
    "crm.status_manager",
    "crm.zetom.apps.ZetomConfig",
    "crm.notification.apps.NotificationConfig",
    "phonenumber_field",  # библиотека для валидации телефона
    "localflavor",  # библиотеки для валидациия NIP
    "safedelete",  # библиотека для безопасного удаления данных в таблицах
    "crm.clients.apps.ClientsConfig",  
]


MIDDLEWARE = [
    "simple_history.middleware.HistoryRequestMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "crm.zetom.middleware.RequestCacheMiddleware",  # claude — кэш на один запрос
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "crm.users.middleware.Enforce2FAMiddleware", 
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.locale.LocaleMiddleware",  # для переводов от unfold
    "axes.middleware.AxesMiddleware",  # обязательно последним (см. доки django-axes)
]

# claude — AxesStandaloneBackend первым, иначе он не встревает раньше
# стандартной проверки пароля и лок не срабатывает. ModelBackend вторым —
# без него отваливается обычный логин (django-axes сам не проверяет пароль,
# только считает попытки и блокирует).
# Тот же приём, что уже есть в crm/users/middleware.py (_RUNNING_TESTS):
# AxesBackend требует объект request в authenticate(), а self.client.login()
# в тестах Django его не передаёт — уронило 2 существующих теста
# (test_user_deactivation) с AxesBackendRequestParameterRequired. На
# реальном сайте (runserver/gunicorn) request всегда есть, байпас не нужен.
if is_test_run():
    AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
else:
    AUTHENTICATION_BACKENDS = [
        "axes.backends.AxesStandaloneBackend",
        "django.contrib.auth.backends.ModelBackend",
    ]

# claude — брутфорс на /admin/login/ был подтверждён вживую (2026-09):
# 10 подряд неверных попыток без единой блокировки. Лочим по паре
# username+IP (не по одному IP — иначе один сосед в NAT/офисе может
# залочить всех) на FAILURE_LIMIT попыток, снимается через COOLOFF_TIME.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # часов
# claude — вложенный список = ОДНА комбинация (username И ip). Плоский
# ["username", "ip_address"] в django-axes значит "или": лочило по одному
# IP, а за cloudflared у всех один IP — 5 чужих ошибок запирали весь офис.
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
# claude — a second limit: all failures for one login from every address
# within the same hour (see crm/users/axes_handler.py).
AXES_HANDLER = "crm.users.axes_handler.LoginLimitHandler"
LOGIN_FAILURES_PER_ACCOUNT = 30
# claude — the password is asked again 12 hours after logging in (Django's
# default is two weeks). Counted from the login, not from the last click: an
# open tab polls for notifications and would keep the session alive forever.
SESSION_COOKIE_AGE = 12 * 60 * 60
# claude — настоящий IP посетителя за Cloudflare (см. config/client_ip.py).
AXES_CLIENT_IP_CALLABLE = "config.client_ip.get_client_ip"
TRUST_CF_CONNECTING_IP = os.getenv(
    "TRUST_CF_CONNECTING_IP", "False" if DEBUG else "True",
).lower() == "true"

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "builtins": ["crm.users.templatetags.admin_dashboard"],
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Database psql
# https://docs.djangoproject.com/en/6.0/ref/settings/#databases

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME"),
        "USER": os.getenv("DB_USER"),
        "PASSWORD": os.getenv("DB_PASSWORD"),
        "HOST": os.getenv("DB_HOST"),
        "PORT": os.getenv("DB_PORT"),
        # claude — keep the connection between requests instead of a new
        # Postgres handshake on every page (default 0 = reconnect each time).
        # Health checks drop a connection the server has closed meanwhile.
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
    }
}

# claude — per-process cache for Django internals. Good enough for one
# server; a shared Redis/DB cache only matters when running several hosts.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "zetom-crm",
    }
}


# Email SMTP — все переменные читаются под стандартными Django-именами,
# чтобы .env совпадал с https://docs.djangoproject.com/en/5.0/topics/email/
# EMAIL_BACKEND по дефолту smtp; в dev'е удобно ставить
# `django.core.mail.backends.console.EmailBackend` — письма печатаются в stdout.

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "False").lower() == "true"
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
# `os.getenv("X") or fallback` — `os.getenv("X", default)` вернёт пустую строку, если
# переменная объявлена без значения (например DEFAULT_FROM_EMAIL= в .env), и SMTP
# отобьёт "Invalid address". Через `or` пустая строка падает в фоллбек.
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL") or EMAIL_HOST_USER or "noreply@localhost"
# claude — without a timeout a hanging SMTP server blocks the request (and
# the gunicorn worker) until gunicorn kills it; mail is sent inline from
# the site intake and from the document window.
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "15"))
# claude — who may get mail from this installation: addresses and domains,
# comma-separated; "*" is everyone (production). Empty: nobody, so a test
# installation without the setting stays silent instead of writing to strangers.
EMAIL_ALLOWED_RECIPIENTS = "*" if is_test_run() else os.getenv("EMAIL_ALLOWED_RECIPIENTS", "")

# claude — uploads (request card, document window). One limit
# for every place a file is accepted, see crm/zetom/services/uploads.py.
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))


# Password validation
# https://docs.djangoproject.com/en/6.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.0/topics/i18n/

LANGUAGE_CODE = "en"

TIME_ZONE = "Europe/Warsaw"

USE_I18N = True

USE_TZ = True

LANGUAGES = (
    ("en", _("English")),
    ("pl", _("Polish")),
)

# claude — locale_overrides/ holds hand-maintained translations for strings
# owned by third-party packages that ship no locale/ of their own (currently
# django-unfold's sidebar search). Kept separate from locale/ so
# `makemessages --no-obsolete` (which only scans our own source, never
# .venv) can't prune these on its next run. Listed first, so they win over our
# own translation of the same string.
# claude — each module keeps its translations in crm/<module>/locale. They are
# listed here, not only found as app catalogs: those lose to Unfold and
# Django for the same string, because these apps stand higher in INSTALLED_APPS.
LOCALE_PATHS = [
    BASE_DIR / "locale_overrides", BASE_DIR / "locale", *sorted(BASE_DIR.glob("crm/*/locale")),
]

# настройка дефолтного региона для библиотеки для валидации телефонов
PHONENUMBER_DEFAULT_REGION = "PL"
# claude — INTERNATIONAL даёт `+48 12 345 67 89` (с кодом страны и пробелами);
# единый формат для отображения и в карточке клиента, и в заявке.
PHONENUMBER_DEFAULT_FORMAT = "INTERNATIONAL"

# crispy-forms: используем template pack от Unfold, чтобы рендер совпадал со стилем админки
CRISPY_ALLOWED_TEMPLATE_PACKS = "unfold_crispy"
CRISPY_TEMPLATE_PACK = "unfold_crispy"


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.0/howto/static-files/

STATIC_URL = "static/"

STATICFILES_DIRS = [BASE_DIR / "static"]

STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "/media/"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    # claude — Manifest-хранилище раздаёт файлы по хэшу содержимого, а хэш
    # обновляется только через `collectstatic`. В деве это означало, что
    # любая правка CSS/JS не показывалась в браузере, пока кто-нибудь не
    # вспоминал вручную прогнать collectstatic (сам манифест до этого не
    # существовал вовсе — collectstatic ни разу не запускался). В DEBUG
    # используем обычное хранилище — правки видно сразу; хэш и сжатие
    # (нужны для кэш-бастинга на реальном домене) остаются только в проде.
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if not DEBUG else
            "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
