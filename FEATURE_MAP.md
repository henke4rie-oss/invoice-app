# FEATURE_MAP: invoice-app
<!-- For AI agents: read before searching. Paths repo-relative; `file::name` = symbol in file. -->
<!-- Update a block in the same commit as its feature, then run `python scripts/check_feature_map.py`. -->
<!-- map-ignore: backend/tests/ -->
<!-- Keys: does, entry, consts (values), files, flow, tests, gotchas. map-ignore skips coverage only; every path here is still checked. -->
**Values:** all constants and settings with readers, copies, tests and UNREAD flags: `TUNABLES.md` (from `scripts/gen_tunables.py`; CI fails if stale). Check it before changing a value.
Map entries are leads: before editing a value, grep the old value (and other spellings/units) across code, tests, docs and sibling repos.

**What:** invoice + late-payment reminder SaaS: per-user clients and invoices, email/WhatsApp reminders (manual and daily job), dashboard, business logo, shared hourly-reset live demo.
**Stack:** Python 3.14, FastAPI, SQLAlchemy 2 on SQLite, Pydantic v2, python-jose JWT, bcrypt, APScheduler. Frontend: one `frontend/index.html` (inline CSS + vanilla JS, no build).
**Run:** `cd backend && python -m uvicorn app.main:app --reload` (API on :8000, frontend at `/`). **Test:** `cd backend && python -m pytest -q -W error::DeprecationWarning` (as CI).
**State on disk:** SQLite at `DATABASE_URL` (default `sqlite:///./data/app.db`, cwd-relative: run from `backend/`); logos in `LOGOS_DIR/` (default `backend/data/logos`). Both gitignored; wiped on each Render redeploy (free plan, no disk).

## Index
| ID | Feature | Status | Entry |
|---|---|---|---|
| F1 | App shell, config, DB init | done | `backend/app/main.py::lifespan` |
| F2 | Auth and tokens | done | `backend/app/routers/auth.py`, `backend/app/deps.py::get_current_user` |
| F3 | Rate limits and security headers | done | `backend/app/main.py::SecurityAndRateLimitMiddleware` |
| F4 | Clients CRUD | done | `backend/app/routers/clients.py` |
| F5 | Invoices CRUD and status machine | done | `backend/app/routers/invoices.py` |
| F6 | Reminders (send, dedup, cap, run-due) | done | `backend/app/services/reminder_service.py::send_reminder` |
| F7 | Daily scheduler | done | `backend/app/services/scheduler.py::start_scheduler` |
| F8 | Dashboard stats | done | `backend/app/routers/dashboard.py::get_summary` |
| F9 | Business profile and logo | done | `backend/app/routers/profile.py::upload_logo` |
| F10 | Account deletion | done | `backend/app/routers/profile.py::delete_account` |
| F11 | Live demo mode | done | `backend/app/services/demo_service.py::reset_demo_data` |
| F12 | Frontend SPA | done | `frontend/index.html::init` |
| F13 | API routes (frontend <-> backend) | done | `backend/app/main.py` (`include_router` prefixes) |
| F14 | Deploy and CI | done | `Dockerfile`, `render.yaml`, `.github/workflows/ci.yml` |

## Where to change X
| To change | Edit | Also touch |
|---|---|---|
| New env setting / default | `backend/app/config.py::Settings` | `backend/.env.example`, `README.md` config table |
| New DB column | `backend/app/models.py` | guarded ALTER list in `backend/app/db.py::init_db`, `backend/app/schemas.py` |
| Allowed invoice status moves | `backend/app/repositories/invoices.py::ALLOWED_TRANSITIONS` (draft->sent/paid/cancelled/overdue, sent->paid/overdue/cancelled, overdue->paid/cancelled) | `backend/tests/test_invoices.py`, `backend/tests/test_review_fixes.py::test_put_status_validation_and_transitions` (L45-60: paid is final, 409, no field written); UI L1722 `isOpen` in `frontend/index.html::renderInvoicesTable` hides mark-paid + both reminder buttons on paid/cancelled rows (view, delete stay) |
| Add an invoice status (e.g. disputed) | `backend/app/models.py::Invoice` CheckConstraint + `backend/app/schemas.py::InvoiceUpdate` status Literal | `ALLOWED_TRANSITIONS`; `backend/app/routers/dashboard.py::UNPAID_STATUSES`/`CLOSED_STATUSES`; tuple in `backend/app/repositories/invoices.py::get_invoices_by_user`; `backend/app/services/invoice_service.py::mark_overdue_if_needed`; inline ("paid","cancelled") in `send_reminder`; `frontend/index.html::STATUS_PILL`, `frontend/index.html::STATUS_ORDER`, `#invoice-status-filter` options, `isOpen` in `frontend/index.html::renderInvoicesTable`; `backend/tests/test_demo.py` asserts the 5-status set |
| Which statuses count as unpaid/overdue | `backend/app/routers/dashboard.py::UNPAID_STATUSES`, `backend/app/routers/dashboard.py::CLOSED_STATUSES` | `backend/app/repositories/invoices.py::get_invoices_by_user` (hardcoded tuple), `backend/app/services/invoice_service.py::mark_overdue_if_needed` |
| Reminder email / WhatsApp text | two copies: `backend/app/services/reminder_service.py::SmtpSender.send` (subject "Reminder: Invoice {number}" + body) and `backend/app/services/reminder_service.py::WhatsAppSender.send` (one line, URL-encoded into `https://wa.me/{digits}?text=`) | `LogSender`/`DemoSender` send nothing (return a reason only); `backend/tests/test_reminders.py` |
| Which sender is used (log vs SMTP) | `backend/app/services/reminder_service.py::get_sender` | `backend/tests/test_security.py` |
| Daily reminder cap (50) / dedup rule | `backend/app/config.py::max_reminders_per_day` (50, ge=1), enforced in `backend/app/services/reminder_service.py::send_reminder` | `backend/.env.example` (MAX_REMINDERS_PER_DAY), `backend/tests/test_security.py` (monkeypatches it), `backend/tests/test_review_fixes.py` |
| Scheduler time / jobs | `backend/app/config.py::scheduler_time` ("09:00" UTC), jobs in `backend/app/services/scheduler.py::start_scheduler` | `backend/.env.example`, `backend/tests/test_scheduler.py` |
| Rate-limited routes / limits | `backend/app/main.py::rate_limit_bucket`; `backend/app/config.py::auth_rate_limit` (10), `backend/app/config.py::auth_rate_window` (900 s) | `render.yaml` (30 on Render), `backend/tests/test_security.py` |
| CSP / security headers | `backend/app/main.py::SecurityAndRateLimitMiddleware` | `frontend/index.html` (inline script/style rely on `'unsafe-inline'`) |
| HSTS max-age | inline `max-age=31536000; includeSubDomains`, `backend/app/main.py::SecurityAndRateLimitMiddleware.dispatch` L146 (sent if https or not DEBUG) | tests in `backend/tests/test_security.py`: `test_hsts_is_sent_outside_debug_even_over_plain_http` (substring `max-age=31536000`), `test_hsts_is_not_sent_in_debug_over_http` |
| Token lifetime / claims | `backend/app/config.py::Settings.access_token_minutes` (120, int, min; env ACCESS_TOKEN_MINUTES); reader: `backend/app/auth.py::create_access_token` (when no `expires_delta`); claims (`sub`, `uat`) in `backend/app/auth.py::create_user_token`, which calls it | copies: `backend/.env.example`, `README.md` config table (120; `render.yaml` does not override); checked in `backend/app/deps.py::get_current_user`; tests in `backend/tests/test_security.py`: `test_default_token_lifetime_is_two_hours` (== 120), `test_token_lifetime_is_configurable` (monkeypatches 5). Expiry UX: a 401 -> `frontend/index.html::handle401` (L1152-1159): token dropped, login + "Session expired"; unsaved form lost |
| Demo seed data | `backend/app/services/demo_service.py` (`_CLIENTS`, `_INVOICES`, `_REMINDERS`) | `backend/tests/test_demo.py` |
| Logo upload rules (types, 2 MB) | inline in `backend/app/routers/profile.py::upload_logo`: `2 * 1024 * 1024` (int, bytes; no Settings field), `allowed_extensions` png/jpg/jpeg/gif/webp + magic-byte checks per type | copies: error text "File size must be <= 2MB" (same function), `frontend/index.html` label "PNG, JPG, GIF or WebP, up to 2 MB" (`#biz-logo-file`); tests: none pin 2 MB (`backend/tests/test_security.py` tests logo delete) |
| Dashboard KPI cards | `frontend/index.html::updateDashboard` | `backend/app/routers/dashboard.py::get_summary` |
| Status pill colours | `frontend/index.html::STATUS_PILL` | CSS `.p-*` classes in the `<style>` block (no red, per `AGENTS.md`) |
| Countries / currencies list | `frontend/index.html::COUNTRIES`, `frontend/index.html::CURRENCY_SYMBOLS` | `backend/app/schemas.py::InvoiceCreate` (3-letter pattern) |

## F1 App shell, config, DB init
does: FastAPI app, routers under `/api/...`, `GET /health`, `frontend/` static at `/`. Startup refuses a weak `SECRET_KEY` when `DEBUG=false`, creates `LOGOS_DIR/`, runs `init_db`, seeds demo (`demo_enabled`), starts scheduler (`scheduler_enabled`).
entry: `backend/app/main.py::lifespan`, `backend/app/main.py::app`
consts: `backend/app/main.py::FRONTEND_DIR`; `backend/app/config.py::Settings` (module singleton `settings`; env name = field upper-cased). field = default -> readers:
- `secret_key` dev placeholder (refused when DEBUG=false; Render generates) -> `backend/app/auth.py`, `backend/app/main.py`; `database_url` sqlite:///./data/app.db -> `backend/app/db.py`
- `debug` True (Render "false") -> `backend/app/main.py`; `cors_origins` localhost/127.0.0.1 on :8000/:5500 + `null` -> `backend/app/main.py`
- `auth_rate_limit` 10 (Render 30), `auth_rate_window` 900, `trusted_proxy_hops` 0 (ge=0; Render 1) -> `backend/app/main.py` (F3)
- `access_token_minutes` 120 -> `backend/app/auth.py::create_access_token`; `logos_dir` backend/data/logos -> `backend/app/main.py`, `backend/app/routers/profile.py`, `backend/app/repositories/users.py`, `backend/app/services/demo_service.py`
- `scheduler_enabled` True -> `backend/app/main.py::lifespan`; `scheduler_time` "09:00" -> `backend/app/services/scheduler.py`
- `demo_enabled` True -> `backend/app/main.py`, `backend/app/routers/auth.py`, `backend/app/services/scheduler.py`
- `max_reminders_per_day` 50 (ge=1), `allow_outbound_email` False, `smtp_host` "", `smtp_port` 587, `smtp_user`/`smtp_pass`/`smtp_from` "", `smtp_use_tls` True -> `backend/app/services/reminder_service.py`
files: `backend/app/main.py`, `backend/app/config.py`, `backend/app/db.py` (`engine`, `SessionLocal`, `get_db`, `utcnow`, `init_db`), `backend/app/models.py` (`User`, `Client`, `Invoice`, `Reminder`), `backend/app/schemas.py` (Pydantic in/out models)
tests: `backend/tests/conftest.py` (in-memory DB, scheduler and demo off, temp `LOGOS_DIR`)
gotchas: no Alembic: `create_all` + guarded `ALTER TABLE` list in `init_db` (errors swallowed). `utcnow` is naive UTC on purpose (SQLite). SQLite FK pragma is set per connection in `backend/app/db.py`. `DEBUG` defaults to true: hides `/docs` and drops `null`/`*` CORS origins only when false. Global 500 handler hides error text.

## F2 Auth and tokens
does: register, login, `GET /api/auth/me`; bcrypt; HS256 JWT with `sub` (user id) + `uat` (account creation stamp): a reused id never accepts an old token.
entry: `backend/app/routers/auth.py::register`, `backend/app/routers/auth.py::login`, `backend/app/deps.py::get_current_user`
consts: `backend/app/auth.py::ALGORITHM` ("HS256"), `backend/app/config.py::access_token_minutes` (120)
files: `backend/app/auth.py` (`hash_password`, `verify_password`, `user_stamp`, `create_access_token` (lifetime), `create_user_token`, `verify_token`), `backend/app/services/auth_service.py` (`register_user`, `login_user`), `backend/app/repositories/users.py`, `backend/app/deps.py`
flow: POST login -> `login_user` -> `create_user_token` -> `create_access_token` -> frontend stores token -> every route `Depends(get_current_user)` -> `verify_token` + `user_stamp` match
tests: `backend/tests/test_auth.py`, `backend/tests/test_security.py`
gotchas: login reuses `UserCreate` (login passwords need 8-72 chars too). Passwords over 72 UTF-8 bytes are rejected in `backend/app/schemas.py::_check_bcrypt_length`. Register gives a generic "Registration failed" for taken emails and the reserved `DEMO_EMAIL`. `User` uses `sqlite_autoincrement` so ids are not reused. `verify_password` takes (hash, plain) in that order.

## F3 Rate limits and security headers
does: in-memory per-IP sliding window, one bucket each: login/register (`auth`), `POST /api/auth/demo/reset` (`demo-reset`), `DELETE /api/profile` (`delete-account`); 429 + Retry-After. Adds nosniff, DENY framing, CSP, Permissions-Policy, HSTS (value: Where row).
entry: `backend/app/main.py::SecurityAndRateLimitMiddleware`
consts: `backend/app/config.py::auth_rate_limit` (10), `backend/app/config.py::auth_rate_window` (900 s), `backend/app/config.py::trusted_proxy_hops` (0; 1 on Render)
files: `backend/app/main.py` (`get_client_ip`, `rate_limit_bucket`, `rate_limit_data`)
tests: `backend/tests/test_security.py`
gotchas: limits OFF when `DEBUG=true`. Client IP = Nth-from-right X-Forwarded-For entry; uvicorn runs `--no-proxy-headers` (`Dockerfile`): keep it. State per process (lost on restart, not shared). HSTS is always sent outside debug, even over plain http.

## F4 Clients CRUD
does: CRUD clients scoped to the current user (name, phone, email, company, notes).
entry: `backend/app/routers/clients.py::create_client`, `backend/app/routers/clients.py::update_client`
files: `backend/app/routers/clients.py`, `backend/app/repositories/clients.py` (`get_client_by_id` always filters by user_id)
tests: `backend/tests/test_clients.py`
gotchas: delete is refused (409) while the client has any invoice (`backend/app/repositories/clients.py::delete_client`; FK is RESTRICT). Update ignores `None` fields (can't clear to null). Lists cap at 100 per call (`limit` le=100).

## F5 Invoices CRUD and status machine
does: per-user invoices (`amount_cents` int, 3-letter `currency`, issue/due dates, status draft/sent/paid/overdue/cancelled); list filters `status`, `client_id`, `overdue`; PATCH status and PUT both go through the transition check.
entry: `backend/app/routers/invoices.py::create_invoice`, `backend/app/routers/invoices.py::update_invoice_status`
consts: `backend/app/repositories/invoices.py::ALLOWED_TRANSITIONS` (paid/cancelled are final)
files: `backend/app/routers/invoices.py` (`_require_owned_client`), `backend/app/services/invoice_service.py` (`get_invoice_detail`, `list_invoices` with batched client names, `update_invoice`, `transition_invoice_status`, `mark_overdue_if_needed`), `backend/app/repositories/invoices.py` (`check_transition`, `update_invoice_status`)
flow: router -> `backend/app/services/invoice_service.py` -> `backend/app/repositories/invoices.py` -> response `InvoiceOut` with `client_name` joined
tests: `backend/tests/test_invoices.py`, `backend/tests/test_review_fixes.py`
gotchas: new invoices always start `draft`. Duplicate number per user -> 409 (`_user_number_uc`). Another user's client -> 404, not 403. `GET /api/invoices/{id}/mark-overdue` changes state on a GET. Status filter is an unvalidated string. Max amount 1e9 cents (`backend/app/schemas.py::InvoiceCreate`).

## F6 Reminders
does: one reminder per invoice per channel (`email`/`whatsapp`), logged sent/failed/skipped; `run-due` marks past-due unpaid invoices overdue and emails each.
entry: `backend/app/services/reminder_service.py::send_reminder`, `backend/app/services/reminder_service.py::trigger_overdue_reminders`
consts: `backend/app/config.py::max_reminders_per_day` (50, sent+failed per user per UTC day), `backend/app/config.py::allow_outbound_email` (false), `backend/app/services/reminder_service.py::_iter_overdue_invoices` page_size 500
files: `backend/app/services/reminder_service.py` (`Sender`, `LogSender`, `DemoSender`, `SmtpSender`, `WhatsAppSender`, `get_sender`, `ReminderLimitError`), `backend/app/routers/reminders.py`, `backend/app/repositories/reminders.py`
flow: POST `/api/invoices/{id}/reminders` -> `send_reminder`: inline ("paid","cancelled") -> ValueError; dedup query (same invoice + same channel + status "sent" + `sent_at` >= `utcnow()` at hour 0) -> `skipped` row "Duplicate today"; cap ("sent"/"failed" since UTC midnight >= cap, non-demo) -> `ReminderLimitError`; `DemoSender` (demo email) else `get_sender` -> `send`; only a `draft` moves to `sent` on success (overdue stays overdue) -> `create_reminder`
flow (run-due/daily): `trigger_overdue_reminders` -> `_iter_overdue_invoices` (pages of 500) -> `update_invoice_status(..., "overdue")` if not already -> `send_reminder(..., "email")`; `ReminderLimitError` breaks the loop (`limited: true`), other errors roll back and continue
tests: `backend/tests/test_reminders.py`, `backend/tests/test_review_fixes.py`, `backend/tests/test_security.py`
gotchas: real SMTP only when `SMTP_HOST` set AND `ALLOW_OUTBOUND_EMAIL=true`; else `LogSender` records "sent" with an `error` note. WhatsApp never sends: returns a wa.me `link` the frontend opens. Skipped rows don't count to the cap; another channel is no duplicate; failures don't block a retry. Demo user: email always `DemoSender`, cap not applied. Router maps ValueError to 409 by matching "paid"/"cancelled" in its text.

## F7 Daily scheduler
does: APScheduler background cron: overdue reminders for every non-demo user at `SCHEDULER_TIME` (UTC); demo reset at minute 0 every hour (inline in `start_scheduler`, only if `demo_enabled`).
entry: `backend/app/services/scheduler.py::start_scheduler`
consts: `backend/app/config.py::scheduler_time` ("09:00", parsed by `_parse_time`), `backend/app/config.py::scheduler_enabled` (True)
flow: `backend/app/main.py::lifespan` (if `scheduler_enabled`) -> `start_scheduler` -> cron `_run_daily_reminders` (skips `is_demo`) -> `backend/app/services/reminder_service.py::trigger_overdue_reminders` per user (F6); `backend/app/services/demo_service.py::reset_demo_job` hourly
files: `backend/app/services/scheduler.py` (`_run_daily_reminders`, `_parse_time`, `stop_scheduler`)
tests: `backend/tests/test_scheduler.py`, `backend/tests/test_security.py::test_demo_reset_job_is_scheduled_hourly`
gotchas: runs in the web process; Render free sleeps, so jobs can be missed. One user's failure is logged, the loop goes on.

## F8 Dashboard stats
does: `GET /api/dashboard/summary` (used by the UI): counts by status, outstanding by currency (cents), overdue count, reminders sent in 30 days. `GET /api/dashboard/` returns more (totals, 7-day counts, recent 5 invoices, top 5 clients); the frontend never calls it.
entry: `backend/app/routers/dashboard.py::get_summary`, `backend/app/routers/dashboard.py::get_dashboard`
consts: `backend/app/routers/dashboard.py::UNPAID_STATUSES` (sent, draft, overdue), `backend/app/routers/dashboard.py::CLOSED_STATUSES` (paid, cancelled); same unpaid tuple hardcoded in `get_invoices_by_user` and `mark_overdue_if_needed`
tests: `backend/tests/test_dashboard.py`
gotchas: aggregation in SQL. `get_summary` money is cents; `get_dashboard` money is units (`/ 100.0`).

## F9 Business profile and logo
does: get/update `business_name`; one logo per user (png/jpg/gif/webp, magic bytes checked, 2 MB max) at `LOGOS_DIR/{user_id}.{ext}`; `GET /api/profile/logo` serves it with auth.
entry: `backend/app/routers/profile.py::upload_logo`, `backend/app/routers/profile.py::get_logo`, `backend/app/routers/profile.py::update_business_profile`
files: `backend/app/routers/profile.py`, `backend/app/repositories/users.py` (`update_business_name`, `set_logo_path`, `get_user_profile`)
tests: `backend/tests/test_security.py`
gotchas: 2 MB limit + extensions are inline (Where row). DB stores `logos/{file}`; only the filename is joined onto `LOGOS_DIR/`. Logo needs the bearer token: frontend fetches a blob, not `<img src>`.

## F10 Account deletion
does: `DELETE /api/profile` with the current password removes reminders, invoices, clients, the user and the logo file.
entry: `backend/app/routers/profile.py::delete_account`
files: `backend/app/repositories/users.py::delete_user_and_data`, `backend/app/schemas.py::AccountDelete`
tests: `backend/tests/test_security.py`
gotchas: wrong password is 403, not 401 (frontend treats 401 as session expiry). Demo account -> 403. Bulk deletes in FK order; logo unlinked after commit. Rate-limited (F3).

## F11 Live demo mode
does: one shared account (`DEMO_EMAIL`, random password) via `POST /api/auth/demo`; seeded 6 clients, 15 invoices, 9 reminders, a logo; reset hourly or by `POST /api/auth/demo/reset`.
entry: `backend/app/services/demo_service.py::reset_demo_data`, `backend/app/routers/auth.py::demo_login`
consts: `backend/app/services/demo_service.py::DEMO_EMAIL` (demo@example.com), `backend/app/services/demo_service.py::DEMO_BUSINESS_NAME` ("Northwind Studio"), `backend/app/config.py::demo_enabled` (True)
files: `backend/app/services/demo_service.py` (`_wipe`, `_seed_logo`, `ensure_demo_user`, `reset_demo_job`), `backend/app/demo_assets/northwind-logo.png`, `backend/scripts/make_demo_logo.py` (stdlib PNG generator for that logo)
flow: startup `ensure_demo_user` -> seed if missing; frontend "Try the live demo" -> `/api/auth/demo` -> token; hourly `reset_demo_job` -> `reset_demo_data`
tests: `backend/tests/test_demo.py`, `backend/tests/test_security.py`
gotchas: seed dates relative to today (stable overdue/sent mix). If a real account owns `DEMO_EMAIL`, demo raises, route returns 503. Demo never sends email, skips the daily cap, is skipped by the daily job; can't be deleted.

## F12 Frontend SPA
does: single page: auth card (login/register/demo), tabs Dashboard, Clients, Invoices, Reminders, Settings; modals (client, invoice, printable view); dark/light theme; country/currency picker; health badge; demo banner with reset countdown.
entry: `frontend/index.html::init`, `frontend/index.html::switchTab`
consts: `frontend/index.html::API_BASE_URL` (`/api`; localhost:8000 from a file), `frontend/index.html::TOKEN_KEY`, `frontend/index.html::THEME_KEY`, `frontend/index.html::COUNTRY_KEY`, `frontend/index.html::STATUS_PILL` (paid p-sky, sent p-indigo, overdue p-violet, draft p-slate, cancelled p-muted, failed p-violet, skipped p-slate), `frontend/index.html::STATUS_ORDER` (draft, sent, overdue, paid, cancelled), `frontend/index.html::COUNTRIES`, `frontend/index.html::ICONS`
files: `frontend/index.html` (head theme script; `<style>` block; markup with tab `div`s `dashboard`, `clients`, `invoices`, `reminders`, `settings`; app `<script>` at the end)
flow: `init` -> `restoreSession` (`/auth/me`, retries up to 8 times every 4 s for a sleeping server) -> `onLoggedIn` -> `switchTab` -> `loadDashboard` / `loadClients` / `loadInvoices` / `loadReminders` / `loadProfile` -> `apiRequest` / `fetchAll` (pages of 100)
tests: none for JS; CI only `node --check`s each inline `<script>` (see F14)
gotchas: `apiRequest` calls `handle401` on any 401 except `AUTH_PATHS`. Row buttons call `window.*` globals (`editClient`, `deleteClient`, `markInvoicePaid`, `sendReminder`, `deleteInvoice`, `viewInvoice`) from inline `onclick`. WhatsApp: `sendReminder` opens a blank tab before the request (popup blockers). Dashboard "Outstanding" shows only the selected country's currency (`defaultCurrency`). Health ping every 15 s (`startHealthPing`). Client form has no company field. Escape user text with `escapeHtml` in `innerHTML`.

## F13 API routes (frontend <-> backend)
does: every route below needs `Authorization: Bearer` except register, login, demo and `/health`. Router prefixes are set in `backend/app/main.py`.
flow:
- auth `backend/app/routers/auth.py`: POST `/api/auth/register`, POST `/api/auth/login`, POST `/api/auth/demo`, POST `/api/auth/demo/reset`, GET `/api/auth/me`
- clients `backend/app/routers/clients.py`: POST/GET `/api/clients`, GET/PUT/DELETE `/api/clients/{id}`
- invoices `backend/app/routers/invoices.py`: POST/GET `/api/invoices`, GET/PUT/DELETE `/api/invoices/{id}`, PATCH `/api/invoices/{id}/status` (`{"status": ...}`), GET `/api/invoices/{id}/mark-overdue`
- reminders `backend/app/routers/reminders.py` (prefix `/api`): GET `/api/reminders`, POST `/api/reminders/run-due`, POST/GET `/api/invoices/{id}/reminders`, GET `/api/invoices/{id}/reminders/{rid}`
- dashboard `backend/app/routers/dashboard.py`: `GET /api/dashboard/`, GET `/api/dashboard/summary`
- profile `backend/app/routers/profile.py`: GET/PUT/DELETE `/api/profile`, POST/GET `/api/profile/logo`
gotchas: frontend never calls `GET /api/dashboard/`, `mark-overdue`. Logo upload is multipart via raw `fetch` in `frontend/index.html::uploadLogo`, not `apiRequest`. Error bodies are `{"detail": ...}`; `apiRequest` flattens 422 lists.

## F14 Deploy and CI
does: Docker image (python:3.14-slim, non-root, `DEBUG=false`, healthcheck `/health`); Render free blueprint; Actions runs pytest (deprecations = errors) and syntax-checks the frontend scripts.
entry: `Dockerfile`, `render.yaml`, `.github/workflows/ci.yml`
files: `Dockerfile`, `.dockerignore`, `render.yaml` (`TRUSTED_PROXY_HOPS=1`, `AUTH_RATE_LIMIT=30`, generated `SECRET_KEY`), `backend/requirements.txt` (pinned)
gotchas: CI asserts at least 2 inline `<script>` blocks in `frontend/index.html`. Container cwd is `/app/backend`, matching the relative DB path. Render restarts wipe accounts.

## Repo files that are not code
`README.md` (setup, config table, Render notes), `AGENTS.md` (stack, perf, UI palette and scope rules), `CLAUDE.md` (imports `AGENTS.md`), `backend/.env.example`, `backend/tests/TESTS_SUMMARY.md`, `docs/screenshot.png`, `.gitignore`, `scripts/check_feature_map.py` (this map's checker).
