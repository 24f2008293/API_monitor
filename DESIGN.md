# Design Note: API Monitoring Tool

## 1. Architecture

```mermaid
flowchart LR
    subgraph Dummy["Dummy e-commerce APIs :8001"]
        D1["/api/login, /api/products, /api/orders,<br>/api/payments, /api/customers"]
        SIM["Failure simulator<br>/admin · sim_state.json"]
        SIM -. mode per API .-> D1
    end

    subgraph Monitor["Monitoring tool :8000 (one FastAPI process)"]
        WEB["Web UI + login<br>registration · dashboard · history · reports · alert log"]
        SCH["Scheduler<br>(APScheduler, one job per API)"]
        ENG["Monitoring engine<br>checker.py: async HTTP check + retries"]
        RULES["Status & alert rules<br>status_logic.py (pure functions)"]
        ALR["Alerts<br>alerts.py: SMTP / .eml file / webhook"]
        DB[("SQLite<br>apis · checks · incidents · alert_logs · users")]
    end

    DEV["Dev team<br>email inbox"]

    WEB -- add/edit/enable --> SCH
    WEB -- Check now --> ENG
    SCH -- every N seconds --> ENG
    ENG -- GET with timeout --> D1
    ENG --> RULES
    RULES -- DOWN / RECOVERED event --> ALR
    ENG --> DB
    ALR --> DB
    ALR -- email --> DEV
    WEB -- read --> DB
```

**Flow of one check:**
1. The scheduler fires the API's job.
2. `checker.run_check` sends the request with `httpx.AsyncClient` (timeout set), measures the time and calls `classify_check` (UP / SLOW / DOWN).
3. `next_state` updates `consecutive_failures` and `alert_state`.
4. On a `WENT_DOWN` or `RECOVERED` event an incident is opened or closed and one alert is sent.
5. The check row, the API's state, the incident and the alert log are saved.

## 2. Database schema

```mermaid
erDiagram
    monitored_apis ||--o{ checks : has
    monitored_apis ||--o{ incidents : has
    monitored_apis ||--o{ alert_logs : has
    incidents ||--o{ alert_logs : triggers

    monitored_apis {
        int id PK
        string name UK
        string url UK "normalised"
        string method
        int expected_status
        float timeout_seconds
        int interval_seconds "default 300"
        int slow_threshold_ms
        bool enabled
        text headers_json "optional"
        string expected_json_field "optional"
        text alert_emails "optional, overrides ALERT_TO"
        string last_result "UP/SLOW/DOWN/UNKNOWN"
        string alert_state "UP/DOWN (declared)"
        int consecutive_failures
        datetime first_failure_at
        int last_status_code
        float last_response_ms
        text last_error
        datetime last_checked_at
    }
    checks {
        int id PK
        int api_id FK
        datetime checked_at "indexed with api_id"
        int status_code "null on timeout/conn error"
        float response_ms
        string result "UP/SLOW/DOWN"
        text error
        bool manual
    }
    incidents {
        int id PK
        int api_id FK
        datetime started_at "first failed check"
        datetime detected_at "Nth failure, alert sent"
        datetime resolved_at "null while down"
        datetime reminder_sent_at "null until reminder sent"
        int status_code
        text error
    }
    alert_logs {
        int id PK
        int api_id FK
        int incident_id FK
        string alert_type "DOWN/RECOVERY/REMINDER/TEST"
        datetime sent_at
        text recipients
        string subject
        text body
        string channel "smtp/file/webhook"
        bool success
        text error
    }
    users {
        int id PK
        string username UK
        string password_hash "PBKDF2-SHA256"
    }
```

All timestamps are stored in UTC and converted to `APP_TIMEZONE` (Asia/Kolkata) for display and for report day boundaries.

## 3. Key decisions

| Decision | Why |
|---|---|
| **Python + FastAPI + SQLite** | One language for the dummy APIs, the monitor and the tests. FastAPI is async, which fits concurrent HTTP checks. SQLite needs no setup, and switching to Postgres only means changing `DATABASE_URL` (SQLAlchemy). |
| **Async checks, one scheduler job per API** | Each API runs on its own interval and its own coroutine, with a timeout plus a hard `asyncio.wait_for` deadline. A hanging Payments API can't delay Login. A test checks this. `max_instances=1` stops jobs piling up. |
| **Alert rules as pure functions** (`status_logic.py`) | The core business logic has no database or network code, so it's easy to unit-test and explain. |
| **Separate `last_result` and `alert_state`** | `last_result` is what the last check saw. `alert_state` is DOWN only once the failure is confirmed. That separation gives the "FAILING 1/3" state and stops duplicate emails. |
| **Fast confirmation retries** | The brief says to declare DOWN after 3 consecutive failures, and allows retries a few seconds apart. When a healthy API fails, the engine retries every `RETRY_DELAY_SECONDS` (5 s), so an outage is confirmed in about 10 s instead of 3 × 5 min = 15 min. Once DOWN, it's checked once per interval. |
| **SLOW is not a failure** | A slow API still answers correctly. It's flagged on the dashboard and in reports but doesn't page the team. A response slower than the *timeout* is a failure. |
| **Incidents table** | Downtime is measured from the *first* failed check to the first success. Reports clip each incident to the day or week, and an open incident counts up to "now". |
| **Email via SMTP, or `.eml` files** | `EMAIL_MODE=file` lets development and the demo run without an email account. Every attempt, including failures (for example a wrong SMTP password), is logged in `alert_logs`. |
| **Blocking SMTP in a thread** | `asyncio.to_thread` keeps a slow mail server from stalling the checks. |
| **Per-API recipients** | An optional `alert_emails` column. Alerts for that API go to its own list; otherwise they go to `ALERT_TO`. Addresses are validated and de-duplicated on save. |
| **One reminder per outage** | `REMINDER_AFTER_MINUTES` (0 = off). `incidents.reminder_sent_at` makes sure each outage gets at most one reminder, so the team isn't spammed. The rule is the pure function `should_send_reminder()`. |
| **Test email button** | Checks the email settings without breaking an API. It's logged in `alert_logs` with type TEST. |
| **Automatic column upgrades** | `create_all()` never changes existing tables, so `add_missing_columns()` adds new nullable columns with `ALTER TABLE`. An existing `monitor.db` keeps its data. |
| **Failure modes in a JSON file** | Behaviour changes at runtime from `/admin`, a CLI or HTTP, with no code change or restart. "Offline" aborts the connection mid-response, so the client sees a real connection error. |
| **Safe requests only** | The form allows GET/HEAD/OPTIONS/POST, defaults to GET, and warns to use health-check endpoints. The dummy endpoints never create orders or payments. |
| **Security** | Secrets live only in the git-ignored `.env`. Passwords are stored as PBKDF2-SHA256 hashes with a salt. Sessions use a signed cookie (SameSite=Lax), every page needs login, and open redirects after login are blocked. |
| **Input validation** (Pydantic) | Rejects non-http(s) URLs, missing hosts, bad ports, spaces, out-of-range status, timeout or interval values, a timeout at or above the interval, and invalid header JSON. URLs are normalised (case, trailing slash) before the duplicate check. |

## 4. Status rules summary

| Check outcome | Result |
|---|---|
| Timeout / connection error / no response | DOWN |
| Status code ≠ expected | DOWN |
| Required JSON field missing (optional) | DOWN |
| Correct status, time > slow limit | SLOW |
| Correct status, time ≤ slow limit | UP |

| Current alert state | Check result | Effect |
|---|---|---|
| UP | DOWN, failures < 3 | count + 1, retry in 5 s, dashboard shows FAILING |
| UP | DOWN, failures = 3 | → **DOWN**, incident opened, **1 failure email** |
| DOWN | DOWN | count + 1, nothing sent (except **one reminder** after `REMINDER_AFTER_MINUTES`, if turned on) |
| DOWN | UP / SLOW | → **UP**, incident closed, **1 recovery email with downtime** |
| UP | UP / SLOW | count reset to 0 |

## 5. Possible next steps

- Postgres plus Alembic migrations for production use.
- Multiple users with roles, and per-API recipient lists.
- Retention job to summarise old checks.
- Repeating reminders (every N hours) for very long outages.
