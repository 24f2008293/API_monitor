# API Monitoring Tool

Checks registered APIs on a schedule, records the status code, response time and availability, and emails the development team when an API goes **DOWN** (after 3 failed checks in a row) and again when it **recovers** (with the total downtime). It also includes a dashboard, a history chart for each API, daily and weekly reports with CSV export, and five dummy e-commerce APIs with a switch for simulating failures.

**Stack:** Python 3.11+ · FastAPI · SQLAlchemy · SQLite · APScheduler · httpx (async) · Jinja2 + Chart.js · pytest

```
api-monitor/
├── dummy_apis/app.py        five dummy APIs + failure simulator (/admin)
├── monitor/
│   ├── main.py              web app: login, registration, dashboard, history, reports, alert log
│   ├── checker.py           monitoring engine (HTTP check, retries, state updates, alerts)
│   ├── status_logic.py      pure rules: UP/SLOW/DOWN and the 3-failure alert rule
│   ├── scheduler.py         one APScheduler job per API
│   ├── alerts.py            email (SMTP or .eml file) + optional Slack/Teams webhook, alert log
│   ├── reports.py           uptime %, avg/max response, incidents, downtime, CSV
│   ├── schemas.py           input validation for registration
│   ├── models.py / db.py    database tables
│   ├── auth.py              login (PBKDF2 hashes, signed session cookie)
│   └── templates/, static/  HTML pages, Chart.js
├── scripts/simulate.py      break/restore a dummy API from the command line
├── scripts/seed_dummy_apis.py  register all five dummy APIs in one go (optional)
├── tests/                   100 unit and integration tests
├── DESIGN.md                architecture, schema, key decisions
├── DEMO.md                  step-by-step demo script
└── TEST_RESULTS.md          latest test run
```

## 1. Setup

```bash
git clone <your-repo-url> api-monitor
cd api-monitor
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env
```

Then edit `.env`. At minimum, change `SECRET_KEY` and `ADMIN_PASSWORD`.

## 2. Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///monitor.db` | Any SQLAlchemy URL |
| `APP_TIMEZONE` | `Asia/Kolkata` | Used for displayed times and report day boundaries |
| `DEFAULT_INTERVAL_SECONDS` | `300` | Default check interval (5 minutes) |
| `DEFAULT_TIMEOUT_SECONDS` | `10` | Default request timeout |
| `DEFAULT_SLOW_THRESHOLD_MS` | `1000` | Responses slower than this are marked SLOW |
| `MIN_INTERVAL_SECONDS` | `10` | Lowest interval the form accepts |
| `FAILURE_THRESHOLD` | `3` | Consecutive failures before DOWN is declared |
| `RETRY_DELAY_SECONDS` | `5` | Gap between the quick confirmation retries |
| `REMINDER_AFTER_MINUTES` | `0` (off) | Send one reminder if an API is still DOWN this many minutes after the alert, for example `60` |
| `EMAIL_MODE` | `file` | `smtp` sends real email; `file` writes `.eml` files to `OUTBOX_DIR` |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USE_TLS` | | SMTP server |
| `SMTP_USER` / `SMTP_PASSWORD` | | SMTP login (**secret**, only in `.env`) |
| `ALERT_FROM` / `ALERT_TO` | | Sender and default comma-separated recipients. Each API can override them with its own **Alert emails** field |
| `WEBHOOK_URL` | empty | Optional Slack or Teams incoming webhook |
| `SECRET_KEY` | | Signs the login cookie (**secret**) |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / `admin123` | First login, created on first start |

`.env` is listed in `.gitignore`, so passwords are never committed. Only `.env.example` (placeholders) is in Git.

**Sending real email with Gmail:** turn on 2-step verification, create an *App password* (Google Account → Security → App passwords), then set:
`EMAIL_MODE=smtp`, `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER=you@gmail.com`, `SMTP_PASSWORD=<16-char app password>`, `ALERT_FROM=you@gmail.com`.
A free [Mailtrap](https://mailtrap.io) sandbox works too and is safer for testing.

## 3. Run

Use two terminals, both with the virtualenv activated:

```bash
# terminal 1 - dummy e-commerce APIs
uvicorn dummy_apis.app:app --port 8001

# terminal 2 - the monitoring tool
uvicorn monitor.main:app --port 8000
```

Open http://127.0.0.1:8000, log in, then click **Add API** and register the five dummy APIs:

| Name | URL |
|---|---|
| Login | `http://127.0.0.1:8001/api/login` |
| Products | `http://127.0.0.1:8001/api/products` |
| Orders | `http://127.0.0.1:8001/api/orders` |
| Payments | `http://127.0.0.1:8001/api/payments` |
| Customers | `http://127.0.0.1:8001/api/customers` |

For a quick start, `python scripts/seed_dummy_apis.py --interval 30` registers all five at once. Start or restart the monitor afterwards so they are scheduled.

**With Docker (stretch goal):** `docker compose up --build`. Inside Docker, register the dummy APIs as `http://dummy:8001/api/...`.

## 4. Simulating failures

Each dummy API has a mode, stored in `dummy_apis/sim_state.json` and read on every request, so no code change or restart is needed.

| Mode | What the monitor sees | Expected result |
|---|---|---|
| `normal` | 200 in ~10 ms | UP |
| `error500` | HTTP 500 | DOWN after 3 checks → alert |
| `slow` | 200 after 3 s (`SLOW_DELAY_SECONDS`) | SLOW (no alert) if the timeout is above 3 s |
| `timeout` | No answer for 120 s | DOWN (timeout) → alert |
| `offline` | Connection dropped | DOWN (connection error) → alert |

You can switch modes in three ways:
- **Browser:** http://127.0.0.1:8001/admin has a button for every mode
- **Command line:** `python scripts/simulate.py payments error500`, `python scripts/simulate.py payments normal`, `python scripts/simulate.py reset`, `python scripts/simulate.py status`
- **HTTP:** `POST http://127.0.0.1:8001/admin/mode` with `{"api": "payments", "mode": "timeout"}`

Note: in `offline` mode the dummy server logs a `ConnectionAbortedError` traceback. That's expected; it's how the connection gets dropped.

## 5. How detection works

1. Every enabled API has its own scheduled job (default every 5 minutes). Checks are async with a per-request timeout, so a hanging API never delays the others.
2. Each check is classified as follows. A connection error, timeout, wrong status code or missing required JSON field means **DOWN**. Otherwise, a response slower than the slow limit is **SLOW**, and anything else is **UP**.
3. When a healthy API fails, the monitor retries `RETRY_DELAY_SECONDS` apart. On the 3rd consecutive failure it declares the API **DOWN**, opens an incident and sends **one** email. While the API stays down, there is one check per interval and no further emails.
4. The first successful check closes the incident and sends a **recovery** email with the total downtime.
5. Every check, incident and alert is stored, so history and reports are built from them.

The dashboard shows **FAILING (n/3)** when an API has failed but isn't confirmed DOWN yet.

**Optional extras:**
- **Per-API recipients:** fill in *Alert emails* on the Add/Edit form (for example the payments team for Payments). Leave it empty to use `ALERT_TO`.
- **Reminder for long outages:** with `REMINDER_AFTER_MINUTES=60`, an API still DOWN an hour after its alert gets **one** reminder email, *Reminder: API Still Down - …*, with how long it has been down.
- **Send test email:** the button on the **Alert log** page sends one email to `ALERT_TO`, so you can check SMTP without breaking an API.

Upgrading from an older version: new database columns are added automatically on start-up, so your existing `monitor.db` keeps its APIs and history.

## 6. Reports

The **Reports** page lets you pick an API (or all), a date range, and Daily or Weekly grouping. It shows uptime %, average and maximum response time, number of incidents and total downtime, and **Export CSV** downloads the same rows.

## 7. Tests

```bash
pytest -v
```

100 tests cover the status rules, the alert rules (3-failure threshold, one email per outage, recovery, SLOW not counted as a failure, transient failures, one reminder per outage), per-API recipients, the test-email button, database upgrade, input validation, the engine against a fake HTTP server (including "a slow API does not block others"), report calculations, login protection, CSV export and the failure switch. See `TEST_RESULTS.md`.

## 8. API

`GET /api/status` (after logging in) returns the current table as JSON: API, HTTP status, response time and availability.
