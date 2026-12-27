# Zetom CRM

Проверено на коде `develop` 206dd33 (25.12.2026). [English](README.md)

CRM для ZETOM Katowice: заявки клиентов, оферты, zlecenia и wnioski, клиенты и фирмы, журнал контактов, напоминания и уведомления. Построена на Django-админке с [django-unfold](https://unfoldadmin.com/).
Python 3.13 · Django 5.2 LTS · PostgreSQL 16 · WeasyPrint (PDF) · gunicorn + WhiteNoise · Docker Compose · Cloudflare Tunnel.

## Что умеет

- Приём заявок: форма «Kontakt» сайта клиента (`POST /zetom/api/site-request/`), ручное создание.
- Окно валидации: проверка лида, поиск дублей среди заявок и клиентов, привязка клиента, отделы и ответственные, перевод в заявку.
- Карточка заявки, документы Oferta → Zlecenie → Wniosek: печать, PDF, отправка клиенту.
- Клиенты и фирмы, поиск фирмы по NIP в реестре VAT.
- Уведомления в приложении и по почте, напоминания о контакте.
- Роли и права, видимость по отделам, владельцы заявки. Обязательная 2FA.
- Интерфейс на польском и английском, тёмная тема, работает на телефоне.

## Локальный запуск

1. Скопировать `.env.example` в `.env` и заполнить (комментарии внутри).
2. База (порт `5434`): `docker compose up -d db`
3. Зависимости. Для `compilemessages` нужен `gettext`, для PDF — системные pango и шрифты: Debian/Ubuntu `apt install gettext libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-liberation`, Arch `pacman -S gettext pango`, macOS `brew install gettext pango`.
   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements-dev.txt
   ```
4. Миграции, переводы, суперпользователь:
   ```bash
   python manage.py migrate
   python manage.py compilemessages -l pl -l en
   python manage.py createsuperuser
   ```
5. `python manage.py runserver` → `http://127.0.0.1:8000/admin/` (путь задаёт `ADMIN_URL`). При первом входе попросит настроить 2FA.

Письма локально удобно печатать в консоль: `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend` и `EMAIL_ALLOWED_RECIPIENTS=*` (пока она пуста, письма не уходят даже в консоль). Проверить SMTP: `python manage.py check_smtp`.

Тесты: `python manage.py compilemessages -l pl -l en`, затем `python manage.py test --noinput` (без `--parallel`, не два прогона одновременно).

## Где что

- [architecture.md](architecture.md) — устройство, права, переводы, безопасность, выкатка, ветки и выпуск, как писать код. Единственный документ правды.
- [to-do.md](to-do.md) — список дел по версиям.
- [../CHANGELOG.md](../CHANGELOG.md) — история выпусков.
- [../CLAUDE.md](../CLAUDE.md) — правила для ИИ-помощника.
- [../LICENSE](../LICENSE) — все права сохранены: репозиторий открыт, но это не open source.
