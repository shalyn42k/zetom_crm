# Changelog

## 0.3 "Interface", in progress

- New look of the whole CRM: one set of colours for the light and the dark theme, the IBM Plex Sans font served from the CRM itself, a menu without icons whose groups fold (the choice is kept in the browser, Archive and Administration start folded), a header with search, language, theme and the user's menu.
- "New requests" in the menu shows how many are waiting. A page has the name of its menu item, a page inside a section has a link back to it.
- Search in the header finds requests by company, person, NIP or e-mail (Ctrl+K).
- Lists and the user card fit a phone.
- Offer: the form on the left and the sheet on the right, which follows the form while you type and scrolls on its own. Items are one line each, added from the keyboard or pasted from a spreadsheet, and can be moved, duplicated and restored after removal. Amounts can be typed the Polish way (1.250,50). The page says what is still missing and what comes next.
- "Ask for verification" saves the form first, so nothing typed is lost. Returning an offer needs a remark. The person who verifies reads the offer as four questions next to the sheet and edits it only on purpose.
- Offers waiting for your verification are on top of the inbox. When someone else changes an offer you asked to verify, you are told.
- Orders and applications use the same screen.
- Every screen, the older ones too, has the same buttons, fields, text sizes and links. On a wide monitor the header and the page share the same edges, and the offer sheet gets the extra width.
- Clients and contact persons read as cards on a phone; no screen scrolls sideways on a tablet. The list of all changes of a request is a link on its card.
- Dates of offers and orders are typed and shown as on the sheet (04.01.2027), with a calendar button. Files are added in one step.
- A document waits for the client only after a letter to the client; mailing it to staff no longer changes its status.
- A contact or a reminder can be added from the client and company cards again: the window opened without its form.
- Documents of a cancelled request are read-only for everybody: they open, print and download; a restored request gives them back. An open verification waits. Reminders to the client are not mailed while the request is cancelled; one missed in that time goes to its author.
- The client gets one letter for a request, "we are working on your request", in the language set by `CLIENT_EMAIL_LANGUAGE`; it no longer says that an offer was accepted. Once a document was mailed to the client, the letter is not sent any more.
- Letters to the client leave after the data is saved: a slow mail server no longer holds the request, and a failed save mails nobody.
- A reminder to the client that was ticked off before its time is not mailed, on any request.
- A new order closes only the offer it grew out of, not every offer of the request. With two offers and more you say which one.
- Windows of a request and of a document look and behave the same: what the window is about on top, the buttons always in sight, a question before written text is lost, errors by the field, a button that works once. With unsaved changes on the page a window asks before it sends. A window is offered only to those who may use it.
- The windows of clients and companies are the same as those of a request. An error is shown in the window and nothing typed is lost. Taking a person off a company says that both stay in the base; before, it asked about deleting the person.
- A contact person needs a first or a last name; an empty one could be saved from the cards of clients and companies.
- The contact log of a request opens as a list; a new entry has a window of its own, the same on the cards of clients and companies. "When" starts with the current time, a reminder asks for its date, colleagues and address before it is sent. On the company card you pick the person in the window.
- Deleting a document asks for the reason on the spot. Deleting a role, a task, a department or picked requests, deactivating a user and taking a department off a user ask in the same window and say whether it can be brought back. The other lists keep the page that says what else goes and what may not be deleted.
- When the server refuses what was sent from a window of a request or a document (a missing field, a mail server that does not answer), the reason is shown in the window and everything typed stays.
- "Link a client" finds companies together with their people, by surname, company, NIP or phone however it is typed, and can add a new person to a company it found.
- The access log of the server keeps addresses without the search words.
- "Who does what" (menu, next to Tasks, for those who give tasks): each person with open requests, open tasks and late tasks, the busiest on top; a department head sees the people of their departments, an administrator everyone or department by department. Every number next to a person opens the list with the same rows; the totals of a department are plain numbers. The "People" tab of the dashboard shows open tasks too and links to the page (to-do 17).
- The window that sends a document to the client shows the sheet next to the letter, and the letter from the request card leads to it.
- A letter to the client is signed with the lines of its author's profile and kept in the contact log of the request. The same letter pressed twice goes once.
- A letter to the client shows what the client wrote next to it. Sending a document to staff has a window of its own, with only the documents that can be sent. Linking a client: pick from the list, then confirm. Cancelling and deleting a request ask for the reason on the spot.
- Orders and applications are added by the people working on the request, the head of its department and the roles that see every request. Others read on the card who can add them to the team.
- An offer mailed to an address other than the client's no longer stops the letter "we are working on your request".
- A closed offer no longer waits for verification: the open question is taken back.
- The client's phone is in the summary of an offer and on the page of the person who verifies it.
- VAT of an offer is rounded half up; half a grosz could be rounded down.
- Client details of a request: while a NIP or a company is typed, companies and people from the client base stand next to the fields (under the field on a phone), one press fills them in and "Undo" brings the old values back. Another company or person replaces the one before whole: what the base does not have is emptied, and the window says so. Nothing is filled in by itself any more. A message that came from the website can only be read.
- The list of requests says what to take up now: urgent, our move, waiting for others, closed, with the next step, the nearest reminder, the main person and the net value in each row. It opens with your own requests. Search also finds a phone, the number of a request and of a document; there is a filter by department. Several requests go to the trash with one reason. On a phone the rows are cards.
- The list of requests can be filtered by stage, by open or late, and by the week a request came or was closed.
- A request remembers the lead it came from, and with it the day the client wrote. The link used to be lost on approval; requests approved before keep only the day of approval.
- A reminder that was moved while the reminders were being sent does not go out at the old time.
- New dashboard: what waits for you, what is late and what is for today, each with one button that does it; it fits a screen of 1440 by 900 without scrolling. Below it the requests in charts, each opening the list it counts, and the month. Those who lead people see the requests received and closed by week, the stages and the people; the others see the stages of their own requests.
- New page of a day: everything to do on it, moving a reminder, adding a reminder or a task, and one's own entries of that day. A task marked as done can be taken back at once.
- New request card: one line says how things are and what comes next, with one main button for it; offers, orders and applications stand as chains with the amount; contacts, statuses, questions, checks of offers and changes of the data are one history on the page; files of the request and of its documents are one list. The client's phone, e-mail and message are in sight at once. The main person is chosen in a window, also from outside the team. Clients of the base that look the same are offered with one button. On a phone the main button stays at the bottom of the screen.
- A reminder that mails the client asks before it is called off; when the letter has already left, the CRM says so.
- Only people who can open an offer are offered as those who verify it: before, the head of another department could be asked and then could not open it.
- The day page keeps words whole at 1280 px; the lists of deleted and cancelled new requests have a proper heading.
- Linking a client whose company has a name longer than 50 characters gave an error page; the name is now shortened in the request.
- `LICENSE`: all rights reserved. The repository is public so that its authors can work on it, it is not open source.

### Requests from the site
- A request needs a phone number or an email address, one of the two is enough: on the site intake, on the request card and on the documents. Before, a request from the site without a phone number was refused.
- The site may send the department the client picked (`department`, a code from the department list). The request goes straight to that department; an unknown code does not refuse it.
- A request without an email says so on its card and in its documents: automatic letters to the client are not sent.
- Two clients without an email who send the same text are two requests, not a repeated one.
- Merging duplicates never replaces a filled field with an empty one.
- When no head of the department has an email address, the letter about a new request goes to the administrators.

## 0.2 "Security", 2026-12-25

To-do lines 2, 4, 21, 22, 35, 36, 43, 47, 48, 51, 53, 79, 97, 101, 111, 123. PRs #193, #196, #197, #198, approved by Litivan1.
**Before deploying:** set `EMAIL_ALLOWED_RECIPIENTS` in `.env`, otherwise no mail is sent.

### Security
- The website intake `/zetom/api/site-request/` has limits: body up to 32 KB (413), a rate limit after repeated wrong tokens from one address (429, only when the Cloudflare address header is trusted), and at most 60 site requests per hour (429). Wrong tokens are written to the log.
- The anonymous request form `/zetom/email/` is removed: leads come from the website intake (token) and manual entry. Its per-IP limit and the `PUBLIC_FORM_*` settings went with it.
- Opening, linking, creating and editing a client record from the request card needs client rights (`view_clients` to read and link, `edit_clients` to create and edit); reading and editing work only for clients linked to that request; client and company cards, their counters and the unowned-request reminder show only requests the user can see, and none without the right to view requests.
- Offers, orders and applications follow their request: whoever sees the request sees them, and only the people assigned to it, the head of its department and the roles that see every request can change, send or delete them (within the rights of the role). The list of people copied onto a document when it is created no longer gives access. Deleting a request still follows the rights on the request and takes its documents to the trash. Downloading a PDF needs only the right to view. The lists and the signature on the sheet use the people assigned to the request now, reminders and the calendar its owners first. Without the right to change a document its work log is read-only.
- Trash and cancelled archives are read-only; restoring keeps its own right. Request card actions (creating documents, people, review, mail, departments) no longer apply to cancelled or deleted requests; cancelling a request closes its open review request.
- A request accepts department codes only from the department list; a stored code the list does not know can still be removed from the request card.
- Approving or rejecting an offer applies to the version the reviewer had open; after an edit and a new request the old page is refused. Sending reads the offer again and checks the approval once more right before the mail.
- People are changed only from a higher step, and only if they hold no right the editor lacks: the account, password, 2FA, role, permissions, departments and status of someone on the same step are read-only, so an administrator's account is changed by a superuser or on the server. Permissions, roles and departments can be given only out of one's own; nobody lifts the 2FA requirement from themselves or adds themselves to a department (administrators still can do the latter). The separate profile page of the admin is gone: the user card covers it, except the photo, which everyone changes in their own profile.
- Logging in: a limit of failed attempts per login from all addresses, the password again after 12 hours, and a separate 2FA secret for every setup session. A 2FA reset is written to the log.
- `manage.py admin_access restore|retire`: gives an administrator access back on the server and switches the setup superuser off.
- Cancelling a request as a duplicate needs the right to change its status.
- Mail leaves only to addresses and domains listed in `EMAIL_ALLOWED_RECIPIENTS` (`*` is everyone); without the setting nothing is sent, so a test installation can't write to strangers.
- Small hardening of links, the intake token, staff mail texts and logs.
- The request card scripts insert client data as text. Avatar uploads are limited to 2 MB on the profile page and in the admin.

### Fixes
- An administrator can save their own card again, and saving a card no longer fails when the person has a role the editor can't give.
- A contact or a reminder can be added from the client and company cards again: the window opened without its form.
- A user card opened only for viewing shows its values instead of empty fields.
- A letter sent from the request card says when it could not be sent, and the document keeps its status.
- An offer that isn't for the calibration team asks to confirm that its text was checked before it is sent.
- A document can be sent to the client right after its first save: the automatic "in progress" mail no longer counts as sending the document.
- Order and application windows: the notes and the price stay inside their column instead of sliding under the sheet.
- Deleting several requests at once from the list now moves them and their documents to the trash completely, the same as deleting one.
- The Polish note on the request trash no longer mentions permanent deletion.
- Assigning a user with a non-numeric id shows a message instead of a server error.
- The "nobody picked this request up" reminder is not sent twice when two scheduler runs overlap.
- Reminder e-mails go out after the reminder is saved, not inside its transaction.
- Failed notifications on restore and approve, and a broken link target in the inbox, are written to the log instead of being swallowed.
- The reminder scheduler waits for migrations before its first run and logs a failed run instead of hiding it.
- Requests and leads in the trash can no longer be deleted permanently by hand; the trash screens offer only "Restore". Automatic clean-up comes later (to-do 112).

- Polish texts call a request "zgłoszenie" everywhere; in 21 places it was "zlecenie", which means an order.

### Structure
- Styles, scripts and translations of a module live in the module (`crm/<module>/static`, `crm/<module>/locale`); the pages look and work as before. A branch started earlier: merge `develop`, take the new `.po` files, run `makemessages` from the project root and enter your strings again.
- Tests: no Polish text is missing, and a string used in two modules reads the same in both.

### Tests
- Passwords in the new tests are random for every run, so secret scanners have nothing to report.
- Tests of the client card addresses of a request (`*_json`): refusal without the right or on a request the user cannot see; unlinking removes only that link.
- Permission tests for 91 of 110 service URLs and 13 admin screens: with the permission code the action runs, without it it is refused (88 URLs both ways, 3 only the refusal); request actions decided by owner and department rules; the 2FA backup codes page.
- Tests that a reminder can be addressed to a colleague or a client only with the matching permission.

### Dependencies
- 20 packages updated (minor and patch versions), among them `django-otp` 1.8.1 with security fixes; `actions/checkout` and `actions/setup-python` v7 in CI.

### Documentation
- `docs/architecture.md` and both READMEs were read against the code in full: 24 statements corrected.
- `docs/to-do.md`: done items leave their version section for a "Done" table at the top (number, what, who, when, PR); a version with nothing open is removed. CI no longer runs on the old `django/test` branch.

## 0.1 "Order", 2026-12-25

To-do lines 3, 34, 55, 56, 59, 73-76, 80-88, 96, 102, 107. PRs #173, #174, #176-#178, #190-#193, approved by Litivan1 and bildd11. Went to `test` together with 0.2, without a tag of its own.

### Offer sheet
- The offer sheet follows the customer's form OF-01 (services column, items table, terms, signature), with a "Download PDF" button in the document window.
- The sheet fills a full A4 page and its footer sits at the bottom of every PDF page; a long offer continues on the next page without cutting or tearing a position row.
- Amounts are written as `1.250,00` (dot between thousands, comma before grosze), the same in the live preview and in the PDF.
- The company details in the footer include the Facebook address (`COMPANY_FACEBOOK`, default `www.facebook.com/zetomkatowice`; empty hides it).
- The "www.pca.gov.pl" link on the sheet is underlined.
- Places for the round mark, the three PCA marks and the form number line are left empty until the customer sends them.

### Cleanup
- Removed unused code in the users and status modules: the old `/users/` screens (list, create, edit, deactivate, detail) with their templates, the `/users/activity-calendar/` redirect and the unused `delete_request` service; users are managed in the admin, and requests are deleted through the admin delete view (to-do 56).
- Removed dead code: the unused `client_pages.css`; four request admin URLs nothing called (`link-client`, `create-client`, `unlink-client`, `apply-status`; the client card uses the `*-json` URLs, cancelling uses `cancel/`); `config/unfold_sidebar.py` with the `SIDEBAR["filter"]` and `EXTENSIONS["modeltranslation"]` keys; the unused `python-stdnum` dependency.

### Tests
- `crm/zetom/tests/test_docs.py` checks the docs against the code: environment names vs `.env.example`, system roles, levels and permission count vs the architecture, the modules table, the `manage.py` commands and the "checked on code" mark in every doc.

### Configuration
- `.env.example` lists every setting the code reads: added the reminder settings (`FOLLOWUP_REMINDERS_AUTOSTART`, `FOLLOWUP_REMINDERS_INTERVAL_SECONDS`, `STALE_REQUEST_REMINDER_DAYS`, `STALE_REQUEST_REMINDER_EPOCH`, `CLIENT_EMAIL_LANGUAGE`) and the e-mail signature (`COMPANY_NAME`, `COMPANY_ADDRESS`, `COMPANY_WWW`), commented out with their defaults.

### Build
- `.dockerignore` excluded `DOCS`, but the folder is `docs`: the documentation no longer goes into the image.
- Dependabot: weekly PRs into `develop`, at most one per ecosystem (pip minor and patch, GitHub Actions, Dockerfile, compose images), security updates grouped per ecosystem. By hand: pip major versions until 1.0, `django-unfold`, the Python minor version and Postgres.
- `cloudflared` is pinned to `2026.12.2` instead of `latest`; new versions come through Dependabot PRs.

### Dependencies
- Pillow 13.0.0 (was 12.3.0). New end-to-end test of avatar upload on the profile page: PNG and JPEG are stored, a non-image or cut-off file is refused.
- Django 5.2.19 → 5.2.20, certifi 2026.2.25 → 2026.10.18, sqlparse 0.6.0 → 0.6.1 (security releases).

### Documentation
- One source of truth: `docs/architecture.md` (design, permissions, release rules, how to write code), `docs/to-do.md` (to-do by version), `docs/README.md` and `docs/README.ru.md`; short `CLAUDE.md`. Old module READMEs, `CONTRIBUTING.md`, `rbac.md`, the WordPress guide, business requirements and diagrams are absorbed and removed.

> Versions up to 0.8.0 were beta builds. Numbering started again from 0.1 with the plan for release 1.0, so 0.1 and 0.2 are newer than 0.8.0.

## 0.8.0 (beta), 2026-11-27

First version prepared for `main`.

### Documents as PDF
- "Create document" saves the sheet as a PDF, and "Send to client" attaches a PDF (both used to be `.html` files the client had to open in a browser). The copy of what was sent is a PDF too.
- Rendered server-side with WeasyPrint from the same self-contained HTML as the print view, so screen, print and PDF match. The renderer may load only inline `data:` resources, never URLs or local files.
- If the PDF can't be built, nothing is sent and the status doesn't change; the user sees an error.
- The Docker image installs pango and fonts with Polish characters (Liberation Sans for the offer's Arial, Inter, DejaVu).

### Security
- 2FA is required on every page after login, not only under the admin path (before, `/users/`, `/clients/`, `/notifications/` and file downloads opened with just a password).
- django-axes locks the username+IP pair. The previous setting locked by IP alone, and behind Cloudflare every visitor shares one IP, so five wrong passwords from anyone locked everybody out. The real visitor IP is now taken from `CF-Connecting-IP`.
- Uploaded files are served in a CSP sandbox, so an uploaded HTML/SVG file can't run scripts in the CRM.
- One upload size limit for every place files are accepted.
- SMTP timeout, so a hanging mail server can't block a request.
- Django 5.2.15 → 5.2.19 (security releases), plus django-otp, requests, urllib3, idna and whitenoise patch updates.

### Data safety
- Two people editing the same request or document: a save no longer silently overwrites changes made after the page was opened. The user sees who changed what, and pressing Save again overwrites on purpose.
- Approving the same lead twice at once no longer overwrites the first approval.
- Concurrent department edits on one request are all kept (row lock).
- Uploaded files are kept in a Docker volume. Before, they lived inside the container and were lost on every redeploy.

### Performance
- Permission checks are cached per request: 60–125 fewer SQL queries per page for non-superusers (request card 171 → 50 queries).
- Request history, owner checks and department labels no longer run one query per row.
- Client list counts rewritten with subqueries: 300 ms → ~1 ms on the dev data, and the cost no longer multiplies as links grow.
- Persistent DB connections; gunicorn serves 12 requests at once (3 processes × 4 threads) instead of 3.

### Mobile
- Fixed horizontal overflow on phone screens (client list filters, company card header, text areas).

### Housekeeping
- `requirements.txt` holds runtime dependencies only; tools moved to `requirements-dev.txt`. Removed the unused `localflavor` package, which conflicted with `django-localflavor`, and the stale `poetry.lock`.
- Documentation consolidated into `docs/`. Internal notes, TODO lists and agent plans removed from the main branch; they remain in git history.
- Fixed Polish plural forms that made `msgfmt --check` fail.
