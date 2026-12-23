# Архитектура и принятые решения

Проверено на коде develop 5e642b7 (23.12.2026)
Здесь то, чего не видно из кода: почему сделано так, какие развилки пройдены и где ловушки. Подробности по модулям — в `crm/<модуль>/README.md`. Документ расходится с кодом —
прав код, документ правится в том же заходе. Номера строк кода в документах не ставим: только файл и имя функции.

## 1. Модули и кто ведёт

| Модуль | Что в нём | Кто ведёт |
|---|---|---|
| `crm/zetom` | Заявки и документы, окно валидации, отделы, лента заметок, публичная форма, приём с сайта | владелец |
| `crm/notification` | Уведомления в приложении и по почте, напоминания, настройки уведомлений | владелец |
| `crm/clients` | Клиенты и фирмы, поиск по NIP | владелец |
| `config/unfold_config.py` | Настройка Unfold и боковое меню (`SIDEBAR.navigation`) | владелец |
| `crm/users` | Пользователи, роли и права, 2FA, задачи, календарь активности | другие разработчики |
| `crm/status_manager` | Статусы, пересчёт статуса заявки, `StatusHistory` | другие разработчики |

Приложений в `crm/` пять, все в таблице. Интерфейс (шаблоны, CSS, JS) во всех модулях ведёт владелец. Чужие модули движутся параллельно: сверяй их состояние по коду.

**`config/unfold_sidebar.py` не работает.** `SIDEBAR.filter` в `unfold_config.py` указывает на `dcrm.unfold_sidebar.filter_sidebar_items`, а пакета `dcrm` нет: фильтр по правам
не подключён. Подключить правильным путём или удалить файл — решить владельцу.

## 2. Слои и где что лежит

Django-админка поверх Unfold. Слои внутри `crm/<app>/`:
| Слой | Где | Что |
|---|---|---|
| Модели | `models.py` (в `zetom` все пять документов, отделы и `StepNote` в одном файле) | данные |
| Админка | `crm/zetom/admin/` (19 файлов; `requestmain.py` самый большой), `crm/users/admin/`, `crm/clients/admin.py`, `crm/notification/admin.py` | экраны и адреса `get_urls` |
| Сервисы | `crm/<app>/services/` (в `clients` — `services*.py` рядом с моделью) | логика без HTTP: права, статусы, дубли, рассылка |
| Представления вне админки | `views.py` (`zetom`: публичная форма, `site_request`, скачивание вложений; `users`; `clients`; `notification`) | |
| Сигналы | `signals.py` (в `users` — права и роли при `post_migrate`) | |
| Команды | `crm/notification/management/commands/` (`create_followup_reminders`, `check_smtp`) | |
| Шаблоны | `crm/<app>/templates/` (подхватывает `APP_DIRS`) и корневой `templates/admin`, `templates/unfold` (переопределения) | |
| Статика | два корня, см. ниже | |
| Переводы | один корневой `locale/`, ручные — `locale_overrides/` | |
| Настройки | `config/settings.py`, `config/urls.py`, `config/client_ip.py` | |

**Статика лежит в двух корнях.** Корневая `static/` (`STATICFILES_DIRS`): `static/css/tokens.css`, `static/zetom/`, `static/clients/`, `static/admin/`, `static/img/`. Внутри
приложений: `crm/zetom/static/zetom/`, `crm/clients/static/client/` (единственное число), `crm/users/static/users/`, `crm/notification/static/notification/`. Префикс `zetom/`
есть в обоих корнях, поэтому файл ищи по имени, а не по пути.

## 3. Поток: лид → заявка → оферта → заказ → wniosek

`RequestNull` (лид) → окно валидации → `RequestMain` (заявка) → `Oferta` → `Zlecenie` → `Wniosek`. Все пять наследуют `RequestTemplate` (`crm/zetom/models.py`), а он —
`SafeDeleteModel` с `SOFT_DELETE_CASCADE`: удаление мягкое, с каскадом на дочерние документы.

- **Откуда приходит лид:** публичная форма `/zetom/email/`; форма сайта клиента через `POST /zetom/api/site-request/` (заголовок Bearer с `SITE_INTAKE_TOKEN`; пустой токен —
  адрес отвечает 404; повтор той же почты и текста в течение 10 минут отбрасывается); ручное создание в админке.
- **Лид → заявка:** `approve_null_action` (`services/request_service.py`) создаёт `RequestMain` со ссылкой `from_null` и мягко удаляет лид. Документы создаются кнопками на
  заявке: `approve_oferta_action`, `approve_zlecenie_action`, `approve_wniosek_action`. Документов каждого типа у заявки может быть несколько.
- **Цепочка документов мягкая.** `from_oferta` и `from_zlecenie` могут быть пустыми, `from_main` заполнен всегда. На этом держатся видимость и адресаты заметок.
- **Отделы** — модель `Department` (`department_choices()`); `DepartmentsVariants` остался только для первой миграции.
- **Одновременное редактирование** — `crm/zetom/admin/concurrency.py` (`OptimisticLockMixin`): сохранение не затирает молча правки, сделанные после открытия страницы.

### Статусы и кто пишет историю

Два набора в `crm/status_manager/services/statuses.py`: у документов `Status` (`new`, `in_progress`, `waiting`, `done`), у лида и заявки `RequestStatus` (`active`, `open`,
`closed`, `inactive`, `cancelled`, `deleted`).

- **Статус заявки считается сам.** `update_parent` (`status_service.py`) после любой правки или удаления дочернего документа: нет документов → `active`; есть все три типа и
  все `done` → `closed`; иначе `open`, если есть документ в `in_progress` или `waiting`, и `active`, если нет. Для `cancelled` и `deleted` пересчёта нет.
- **Вручную у заявки ставится только `cancelled`** (`apply_status_change` в `services/status_orchestration.py`, нужна причина, иначе `ReasonRequired`). `deleted` идёт через
  стандартное удаление админки (`delete_request`). `inactive` есть в списке, но ни один код его не ставит.
- **У документа ход по таблице** `change_status`: `new → in_progress → waiting → done`, из `done` назад в `waiting` или `in_progress`. Мимо таблицы идут системные переходы в
  `status_orchestration.py`: `close_oferta_on_zlecenie`, `close_zlecenie_on_wniosek`, `mark_child_done`; они ставят `done` напрямую и пересчитывают заявку.
- **Историю (`StatusHistory`) пишут три места:** `update_parent` (автопереход, `changed_by` пуст), `cancel_request` и `delete_request` (с причиной и автором). Ходы дочерних
  документов в `StatusHistory` не попадают: таблица привязана к `RequestMain`. Удаление документа пишет `ChildDocumentDeletion` (`delete_child_document`, причина обязательна).

### Окно валидации

Шаблон `validate.html`, стили `static/zetom/css/validation_window.css` (всё внутри `.vw-stage`). Три зоны: снимок лида, проверка (дубли и клиенты), назначение.

- Поиск дублей — `services/request_duplicate_finder.py` (`find_request_duplicates`); принимает и лид, и заявку.
- Действия с дублями идут одним полем `__action="<операция>:<тип>:<id>"` и разбираются до проверки формы.
- **Все удаления в окне и в окне дублей мягкие.** Лид уходит в корзину, заявка отменяется. Восстановление: лид — в окно валидации, заявка — в список заявок.
- Заявка привязывается к нескольким клиентам через `RequestClientLink`. При ручном создании дубли проверяет `static/zetom/js/requestmain_dupe_check.js` (адрес
  `check-duplicates/`); без JS проверки нет.

### Лента заметок и напоминания

- Контакты с клиентом и заметки — одна модель `StepNote` (`services/step_notes.py`); напоминание с адресатом — её поле.
- Рассылает напоминания команда `create_followup_reminders`: в разработке — фоновый поток `runserver`, в проде — контейнер `scheduler`. Второй механизм рассылки не заводить.
- Настройки уведомлений — `NotificationPreference`; чужие правятся с правом `manage_notification_settings`.
- **Отклонено сознательно, не предлагать заново:** страница «Мои напоминания»; значки «следующий контакт» в списках; автозакрытие `Zlecenie` при создании `Wniosek`; кнопка «+
  персона» внутри модального окна.

### Документы

- Окно документа — `crm/zetom/admin/document_window.py` и `shared/document_change_form.html`: печать, PDF, отправка клиенту.
- PDF строит WeasyPrint из того же HTML, что и печать; разрешены только ресурсы `data:`. Не собрался PDF — ничего не отправляется и статус не меняется. Шаблон оферты сделан по
  образцу заказчика, `Zlecenie` и `Wniosek` — заглушки.

### Клиенты и фирмы

- Человек — `Client`, фирма — `Company`, связь — `CompanyPersonLink`. Создать человека с фирмой — `create_person_with_company` (`crm/clients/services.py`). Экраны:
  `klienci_list.html`, `person_card.html`, `company/change_form.html`; CSS — `static/clients/css/company_card.css` (`.cc-stage`) и `client_pages.css` (`.cl-stage`).
- Привязка, отвязка и поиск клиента — `ClientAdmin.get_urls`, логика в `crm/clients/views.py`, право `edit_clients`. Без JS эти действия не работают (всё через fetch).
- **Ловушка «создать заявку из карточки клиента».** `?client=<id>` не может поставить связь (модель-посредник без поля формы): форма заполняется снимком контактов, связь
  делается привязкой или в окне валидации.
- **Ловушка стилей.** Блок `{% block extrastyle %}` есть только в `unfold/layouts/skeleton.html`, в `unfold/base.html` его нет.
- NIP: свой валидатор `crm/clients/validators.py`, сверен с `python-stdnum` на 200 тысячах номеров. Телефон хранится в международном формате.

## 4. Права

Три слоя: роль с правами из каталога, иерархия на конкретную заявку, лестница ролей. Проверка кода права — `user_has_perm` (`crm/users/utils.py`): суперпользователь проходит
всегда, остальным — `profile.permission_codes()`. Новое представление вне админки — с `RBACRequiredMixin` (`crm/users/views.py`) или `user_has_perm`.

### Иерархия на заявку (`crm/zetom/services/per_req_perms.py`)

`админ > руководитель отдела этой заявки > владелец заявки > специалист`

- **Админ** (`is_admin`) — роль `admin` или суперпользователь.
- **Руководитель отдела заявки** (`is_dep_head_of_req`) — роль `department_head` и пересечение `head_of_departments` с отделами заявки. На заявках чужих отделов он обычный
  пользователь.
- **Владелец** (`is_owner_of_req`) — пользователь в `RequestMain.owners`; это отметка на заявке, не роль. У дочерних документов владельцев нет.
- **`main_departments` — не руководство**, а «основной отдел» для показа и сортировки. Руководство — только `head_of_departments`, назначает админ.

| Действие | Кто может (функция) |
|---|---|
| Назначить или снять владельца | админ, руководитель отдела заявки; или право `manage_owners` (`can_manage_owners`) |
| Назначить исполнителя | админ и руководитель — любого; владелец — только специалистов (`can_assign_target`) |
| Снять исполнителя | то же (`can_unassign_target`) |
| Закрыть ревью | право `resolve_review` или владелец заявки (`can_resolve_review`) |
| Запросить ревью | только вверх: специалист → владельцы, руководители, админы; руководитель → админы; админ → любой из этого круга (`request_review_eligible`) |

### Лестница ролей (`crm/users/services/hierarchy.py`)

У роли есть `Role.level`: админ и `all_seeing` 100, руководитель отдела и аудитор 50, специалист 10.

- Человек видит себя, свой уровень и ниже. Суперпользователь выше всех, виден только другим суперпользователям (`visible_users_for`). Исполнителем, владельцем и адресатом
  напоминания суперпользователя выбрать можно (`pickable_users_for`).
- Роли создаются в админке (право `manage_roles`): имя, уровень, `request_scope`, права. Выдать роль можно только **строго ниже своего уровня** (`can_grant_role`). Встроенные
  роли (`is_system`) — только чтение, пересоздаются при каждой миграции (`post_migrate`, `crm/users/signals.py`). Роль, выданную кому-то, удалить нельзя.
- Задачи сотрудникам (`Task`, `crm/users/services/tasks.py`, право `assign_tasks`): руководитель даёт задачу тому, кто на его ступени или ниже.
- **Пользователей не удаляют, а деактивируют** (`crm/users/services/deactivation.py`): пользователь — автор, исполнитель и владелец заявок, а журнал действий Django удаляется
  каскадом вместе с ним. Настоящее удаление — только суперпользователю.

### Встроенные роли и права (источник: `permissions_data` и `roles_data` в `crm/users/signals.py`)

Прав в каталоге 27. Админ получает все. Остальные:

| Роль | Права |
|---|---|
| `admin` | все 27 |
| `department_head` (17) | `view_users`, `assign_tasks`, `view_requests`, `edit_requests`, `delete_requests`, `view_logs`, `change_request_status`, `send_documents`, `assign_requests`, `resolve_review`, `manage_owners`, `view_inbox`, `view_clients`, `edit_clients`, `send_client_messages`, `send_staff_messages`, `message_roles` |
| `specialist` (10) | `view_requests`, `edit_requests`, `send_documents`, `assign_requests`, `request_review`, `view_inbox`, `view_clients`, `edit_clients`, `send_client_messages`, `send_staff_messages` |
| `auditor` (8) | `view_users`, `view_roles`, `view_requests`, `view_logs`, `view_inbox`, `view_notification_log`, `view_email_log`, `view_clients` |
| `all_seeing` (0) | пустая роль-шаблон: права выдаются человеку отдельно через `extra_permissions` |

Только у админа: `edit_users`, `edit_roles`, `manage_roles`, `grant_head`, `delete_clients`, `manage_notification_settings`; ещё и у аудитора: `view_roles`,
`view_notification_log`, `view_email_log`. Аудитор «только чтение» лишь по набору прав: режима «кнопка видна, но ничего не делает» нет.

### Видимость заявок (`crm/zetom/services/visibility.py`, `visible_requests_for`)

- Суперпользователь — всё. Нет профиля или роли — ничего.
- Роль, созданная в админке (не `is_system`), смотрит на `Role.request_scope`: `all` — всё; `departments` — свои отделы и назначенные лично; `assigned` — только назначенные.
- `specialist`: назначенные лично или заявки с пересечением `departments` и его `profile.departments`.
- `department_head`: назначенные лично или пересечение отделов заявки с его `head_of_departments`.
- `admin`, `auditor`, `all_seeing`: всё. Видимость относится ко всем пяти типам документов.

## 5. Интерфейс и правила фронта

- Тёмная тема — `class="dark"` на `<html>` (Unfold). Селектор — `html.dark …`; безопасно `html.dark, [data-theme="dark"] { … }`, потому что макеты приходят с
  `[data-theme="dark"]`, а он сам по себе молча не срабатывает.
- **Цвета и размеры — из `static/css/tokens.css`**: роли `--surface`, `--border`, `--text`, `--accent`, статусные `--green/--red/--amber/--blue/--slate`, тени `--shadow-*`,
  радиусы `--r-sm/md/lg`. Цвета берутся из шкалы Unfold (`--color-base-*`), поэтому тема переключается сама. Тест `crm/zetom/tests/test_visual_tokens.py` проверяет CSS
  проекта. Долг (аудит 23.12): переменные стилей объявлены ещё в девяти файлах, есть двойники токенов (`--rm-*`, `--vw-*` и др.).
- **Корневые классы экранов**: `.cc-stage` (карточка фирмы), `.cl-stage` (списки и карточки клиентов), `.vw-stage` (окно валидации), `.ns-stage` (сообщения), `.rm-scrim` (окно
  заявки). Стили ограничены корнем, чтобы не задеть админку. Свои экраны наследуют `admin/base_site.html`.
- **Правила вида (CLAUDE.md):** без градиентов, тяжёлых теней и фиолетового; один радиус; шрифт админки; без длинного тире в текстах интерфейса; контраст не ниже 4.5:1 в обеих
  темах. Сейчас кода под правило мало: радиусов в CSS больше десяти при трёх токенах, а `--purple` остаётся в токенах как цвет статуса. Новый макет («Тихий кабинет») и перенос
  в токены — в `docs/to-do.md`.
- Комментарий в шаблоне `{# … #}` — одна строка; многострочный — `{% comment %}…{% endcomment %}`.
- Редизайн = разгрузка: меньше кнопок, действия привязаны к существующим журналам. Скриншоты — только с одноразового тестового сервера на тестовой базе.

## 6. Переводы

- `LANGUAGE_CODE = "en"`: исходные строки в коде английские. Языки — `en` и `pl`.
- **Переводим на польский.** `locale/en/…/django.po` в основном пустой намеренно: пустой перевод отдаёт исходную строку. Исключение — экраны клиентов: их исходные строки
  польские, поэтому для них в английском каталоге стоит настоящий английский.
- Оборачивать: `verbose_name`, `help_text`, `label`, `choices`, `messages.*`, `ValidationError`, заголовки админки, видимый текст шаблонов. Не оборачивать: логи, отладочные
  строки, ключи API. Польский текст бланка оферты зашит в шаблон намеренно (документ для клиента).
- `makemessages` видит только `_`, `gettext`, `gettext_lazy`; другое короткое имя (`_g`) он пропустит.
```bash
python manage.py makemessages -l pl -l en --no-obsolete --ignore=.venv --add-location=file
# заполнить новые строки в locale/pl/LC_MESSAGES/django.po
python manage.py compilemessages -l pl -l en
```

`--add-location=file` оставляет в `.po` имя файла без номера строки; CI не пропустит `.po` с номерами. Проверка (обе команды должны показать 0):
```bash
msgattrib --untranslated --no-obsolete locale/pl/LC_MESSAGES/django.po | grep -c '^msgid '
msgattrib --only-fuzzy   --no-obsolete locale/pl/LC_MESSAGES/django.po | grep -c '^msgid '
```

Ловушки: (1) `makemessages` подставляет новым строкам похожие старые переводы с `#, fuzzy` (так «RequestMain» получил перевод «Zlecenie»): впиши верный и убери `fuzzy`,
сохранив `python-format`. (2) Длинные строки переносятся: пустые ищи через `msgattrib`. (3) `polib` не установлен. (4) `.mo` в git нет: без `compilemessages` падают тесты на
польский. (5) Перенос шаблона между папками меняет пути в `.po`.

## 7. Тесты и CI

Команды — раздел «Проверка» в `CLAUDE.md`. Тестам нужна живая Postgres. **Порт базы:** локально `5434` (`docker compose up -d db`, маппинг `5434:5432`, так в `.env.example`);
в CI `5432` (сервис `postgres` в `.github/workflows/tests.yml`, `DB_PORT: "5432"`); внутри контейнеров прода `5432`. Тестовую базу Django создаёт сам.

CI (`tests.yml`) на каждый пуш в `develop`, `test`, `main`, `django/test` и на каждый pull request, Python 3.13 как в образе: `manage.py check`, `makemigrations --check
--dry-run`, `compilemessages`, проверка `.po` без номеров строк, `manage.py test --noinput`; отдельная задача — `gitleaks` по всей истории. Форматтеры и `ruff` в CI не
включены. Локально Python 3.14, в образе 3.13: новый синтаксис 3.14 в код не тащить.

## 8. Деплой

Прод — `docker-compose.prod.yml`: `db` (Postgres 16.4), `web` (gunicorn, 3 процесса × 4 потока), `scheduler` (`docker/followup_scheduler.sh`, напоминания раз в минуту),
`cloudflared` (туннель). Порты наружу не открыты.

- `./deploy.sh` на сервере: `git pull` → `pull` и сборка образа → вспомогательный контейнер перезапускает стек. Выкатывается ветка, на которой стоит рабочая копия сервера:
  проверь её до деплоя. Деплой — только по команде владельца.
- Миграции, `compilemessages` и `collectstatic` выполняет `docker/entrypoint.sh` при старте `web`. У `scheduler` стоит `SKIP_DJANGO_INIT=1`, он миграций не делает.
- **Известная ловушка: `scheduler` ждёт только `db`** (`depends_on`), а не миграции `web`. После выкатки с новой миграцией он может бить по старой схеме, а `|| true` в скрипте
  прячет ошибку: напоминания молча не идут. После деплоя с миграцией проверь логи `zetom-scheduler`.
- Файлы — том `media_data`, база — `postgres_data_prod`. **Бэкап базы** делает таймер на сервере (настроен вне репозитория). **Копии тома `media` нет**: команда `tar` в README
  ручная, по расписанию не запускается.
- Переход со старой версии (до 0.8.0 файлы лежали в контейнере): перед первым деплоем с томом вытащи их `docker cp zetom-web:/app/media …`.
- Публичная форма при сбое почты заново показывает форму, а не «спасибо». Так задумано.

## 9. Правила документов

- Правка, которая меняет описанное в документации (поведение, команду, путь, настройку, право, число), идёт тем же коммитом, что и правка документа.
- Перед каждым выпуском, включая патч, вся документация перечитывается; в начале каждого файла стоит строка «Проверено на коде develop <хеш> (<дата>)» или на версии релиза.
- Что можно посчитать по коду, в документах не пишется числом от руки, а сверяется тестом (`crm/<модуль>/tests/test_docs_sync.py`; тестов пока нет, завести вместе с первым
  выпуском по этим правилам): 1. переменные `settings.py` (`os.getenv`) против `.env.example`; 2. роли, уровни и права (`roles_data`, `permissions_data`) против таблицы в
  разделе 4; 3. каталоги `crm/*` против таблицы раздела 1; 4. команды `manage.py` против README; 5. число значений `DepartmentsVariants` против README модуля `zetom`.
- Номера строк кода в документах не ставятся. Упоминание файла и имени функции — да.
- Документ про модуль — по `docs/module_doc_template.md`. Дела и обещания живут только в `docs/to-do.md`.

## 10. «Красная зона»

Файлы, которые правятся только по спеке с рисками (что меняется, кого заденет, как откатить) и после критика.

| Файл | Почему |
|---|---|
| `crm/zetom/services/per_req_perms.py` | матрица действий на заявку: ошибка даёт чужому право назначать, закрывать ревью |
| `crm/zetom/services/visibility.py` | видимость заявок: ошибка раскрывает или прячет чужие данные клиентов |
| `crm/zetom/services/status_orchestration.py` | единственный ручной ход статуса и системные закрытия документов |
| `crm/status_manager/services/status_service.py` | пересчёт статуса заявки и запись `StatusHistory` |
| `crm/users/signals.py` | при каждой миграции пересоздаёт права и встроенные роли; удаляет права вне каталога |
| `crm/users/services/hierarchy.py` | лестница ролей: кто кого видит и кому выдаёт роль |
| `crm/users/admin/userprofile.py`, `crm/users/admin/user.py`, `crm/users/admin/_dept_actions.py` | роль, права, отделы, 2FA и пароль других людей: ошибка даёт права выше своих |
| `crm/users/middleware.py` | обязательная 2FA; сбой запирает всех или открывает вход без неё |
| `config/settings.py` | безопасность, middleware, база, письма для всего сайта |
| `docker-compose.prod.yml`, `docker/entrypoint.sh`, `deploy.sh` | боевой запуск, порядок миграций и перезапуск |
| `crm/*/migrations/` | данные боевой базы; миграции не переписывать, только добавлять |
| `crm/zetom/services/uploads.py`, `crm/zetom/views.py` (`site_request`) | приём файлов и запросов извне |

Список утверждает владелец.

## 11. Что ещё не сделано

Весь список дел — в [to-do.md](to-do.md); здесь только то, что меняет картину выше: шаблоны `Zlecenie` и `Wniosek`; владельцы у дочерних документов; обезличивание пользователя
по GDPR; мониторинг ошибок в проде; планировщик раньше миграций (раздел 8); рабочий фильтр бокового меню (раздел 1); общий слой компонентов и один словарь токенов (раздел 5);
форматтеры и `ruff` в CI; копия тома `media`; тесты сверки документов (раздел 9).

