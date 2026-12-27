# Zetom CRM

Checked against `develop` 206dd33 (2026-12-25). [Русский](README.ru.md)

A CRM for ZETOM Katowice: customer requests, offers (oferty), orders (zlecenia) and applications (wnioski), clients and companies, a contact log, reminders and notifications. Built on the Django admin with [django-unfold](https://unfoldadmin.com/).
Python 3.13 · Django 5.2 LTS · PostgreSQL 16 · WeasyPrint (PDF) · gunicorn + WhiteNoise · Docker Compose · Cloudflare Tunnel.

## What it does

- Request intake: the "Kontakt" form on the customer's website (`POST /zetom/api/site-request/`), manual entry.
- Validation window: lead check, duplicate search across requests and clients, client linking, departments and owners, conversion into a request.
- Request card; documents Oferta → Zlecenie → Wniosek: print, PDF, sending to the client.
- Clients and companies, company lookup by NIP in the VAT register.
- In-app and email notifications, contact reminders.
- Roles and permissions, visibility by department, per-request owners. Mandatory 2FA.
- Polish and English interface, dark theme, works on phones.

## Running locally

1. Copy `.env.example` to `.env` and fill it in (comments inside).
2. Database (port `5434`): `docker compose up -d db`
3. Dependencies. `compilemessages` needs `gettext`, PDF needs system pango and fonts: Debian/Ubuntu `apt install gettext libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-liberation`, Arch `pacman -S gettext pango`, macOS `brew install gettext pango`.
   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements-dev.txt
   ```
4. Migrations, translations, superuser:
   ```bash
   python manage.py migrate
   python manage.py compilemessages -l pl -l en
   python manage.py createsuperuser
   ```
5. `python manage.py runserver` → `http://127.0.0.1:8000/admin/` (path set by `ADMIN_URL`). The first login asks you to set up 2FA.

To print emails to the console locally: `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend` and `EMAIL_ALLOWED_RECIPIENTS=*` (while it is empty nothing is sent, not even to the console). SMTP check: `python manage.py check_smtp`.

Tests: `python manage.py compilemessages -l pl -l en`, then `python manage.py test --noinput` (no `--parallel`, never two runs at once).

## Where things are

- [architecture.md](architecture.md) — design, permissions, translations, security, deployment, branching and release, how to write code. The single source of truth (in Russian).
- [to-do.md](to-do.md) — the to-do list by version.
- [../CHANGELOG.md](../CHANGELOG.md) — release history.
- [../CLAUDE.md](../CLAUDE.md) — rules for the AI assistant.
- [../LICENSE](../LICENSE) — all rights reserved: the repository is public, but it is not open source.
