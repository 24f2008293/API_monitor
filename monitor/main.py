"""FastAPI web app: login, API registration, dashboard, history, reports, alert log.

Run:  uvicorn monitor.main:app --port 8000
"""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette.middleware.sessions import SessionMiddleware

from . import scheduler as sched
from .auth import LoginRequired, authenticate, ensure_admin_user, require_login
from .alerts import send_test_email
from .checker import run_check
from .config import settings
from .db import SessionLocal, init_db
from .models import AlertLog, Check, Incident, MonitoredApi
from .reports import build_report, rows_to_csv
from .schemas import ALLOWED_METHODS, ApiIn, friendly_errors
from .timeutil import fmt_local, format_duration, to_local, utcnow

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for noisy in ("httpx", "apscheduler"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["local"] = fmt_local
templates.env.filters["duration"] = format_duration
templates.env.globals["default_recipients"] = ", ".join(settings.alert_to)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as session:
        ensure_admin_user(session)
    if settings.scheduler_enabled:
        sched.start_scheduler()
    yield
    sched.stop_scheduler()


app = FastAPI(title="API Monitoring Tool", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax", max_age=8 * 3600)


@app.exception_handler(LoginRequired)
async def _to_login(request: Request, exc: LoginRequired):
    return RedirectResponse(f"/login?next={request.url.path}", status_code=303)


def get_db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def flash(request: Request, message: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append({"msg": message, "kind": kind})


def render(request: Request, name: str, **context) -> HTMLResponse:
    context["user"] = request.session.get("user")
    context["flashes"] = request.session.pop("flash", [])
    return templates.TemplateResponse(request, name, context)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# ------------------------------------------------------------------ login
@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/"):
    return render(request, "login.html", next=next, error=None)


@app.post("/login")
async def login(request: Request, db=Depends(get_db)):
    form = await request.form()
    next_url = str(form.get("next") or "/")
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/"
    user = authenticate(db, str(form.get("username", "")), str(form.get("password", "")))
    if not user:
        return render(request, "login.html", next=next_url, error="Invalid username or password")
    request.session.clear()
    request.session["user"] = user.username
    return redirect(next_url)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return redirect("/login")


# ------------------------------------------------------------------ dashboard
@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, user=Depends(require_login), db=Depends(get_db)):
    apis = db.scalars(select(MonitoredApi).order_by(MonitoredApi.id)).all()
    counts = {s: sum(1 for a in apis if a.display_status == s) for s in ("UP", "SLOW", "FAILING", "DOWN", "DISABLED")}
    next_runs = {a.id: sched.next_run_time(a.id) for a in apis}
    return render(request, "dashboard.html", apis=apis, counts=counts, next_runs=next_runs,
                  threshold=settings.failure_threshold)


@app.get("/api/status")
def status_json(user=Depends(require_login), db=Depends(get_db)):
    """Machine-readable version of the dashboard (the 'Expected Output' table)."""
    apis = db.scalars(select(MonitoredApi).order_by(MonitoredApi.id)).all()
    return [
        {
            "api": a.name, "url": a.url, "http_status": a.last_status_code,
            "response_time_ms": a.last_response_ms, "availability": a.display_status,
            "last_checked": fmt_local(a.last_checked_at), "error": a.last_error,
        }
        for a in apis
    ]


# ------------------------------------------------------------------ registration
def _form_to_dict(form) -> dict:
    data = {k: (str(v).strip() if v is not None else None) for k, v in form.items()}
    data["enabled"] = "enabled" in form
    for key in ("expected_status", "timeout_seconds", "interval_seconds", "slow_threshold_ms"):
        if data.get(key) == "":
            data.pop(key)
    return data


def _duplicate_errors(db, payload: ApiIn, exclude_id: int | None = None) -> list[str]:
    errors = []
    q_url = select(MonitoredApi).where(MonitoredApi.url == payload.url)
    q_name = select(MonitoredApi).where(func.lower(MonitoredApi.name) == payload.name.lower())
    if exclude_id:
        q_url = q_url.where(MonitoredApi.id != exclude_id)
        q_name = q_name.where(MonitoredApi.id != exclude_id)
    if db.scalars(q_url).first():
        errors.append(f"Url: {payload.url} is already registered")
    if db.scalars(q_name).first():
        errors.append(f"Name: an API called '{payload.name}' already exists")
    return errors


def _form_defaults() -> dict:
    return {
        "name": "", "url": "", "method": "GET", "expected_status": 200,
        "timeout_seconds": settings.default_timeout_seconds,
        "interval_seconds": settings.default_interval_seconds,
        "slow_threshold_ms": settings.default_slow_threshold_ms,
        "enabled": True, "headers_json": "", "expected_json_field": "", "alert_emails": "",
    }


@app.get("/apis/new", response_class=HTMLResponse)
def new_api_form(request: Request, user=Depends(require_login)):
    return render(request, "api_form.html", values=_form_defaults(), errors=[], api=None, methods=ALLOWED_METHODS)


@app.post("/apis/new")
async def create_api(request: Request, user=Depends(require_login), db=Depends(get_db)):
    data = _form_to_dict(await request.form())
    try:
        payload = ApiIn(**data)
    except ValidationError as exc:
        return render(request, "api_form.html", values={**_form_defaults(), **data}, errors=friendly_errors(exc),
                      api=None, methods=ALLOWED_METHODS)
    errors = _duplicate_errors(db, payload)
    if errors:
        return render(request, "api_form.html", values={**_form_defaults(), **data}, errors=errors,
                      api=None, methods=ALLOWED_METHODS)
    api = MonitoredApi(**payload.model_dump())
    db.add(api)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return render(request, "api_form.html", values=data, errors=["Name or URL already exists"],
                      api=None, methods=ALLOWED_METHODS)
    sched.schedule_api(api)
    flash(request, f"Registered {api.name}. First check in a few seconds.")
    return redirect("/")


def _get_api_or_404(db, api_id: int) -> MonitoredApi:
    api = db.get(MonitoredApi, api_id)
    if api is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="API not found")
    return api


@app.get("/apis/{api_id}/edit", response_class=HTMLResponse)
def edit_api_form(api_id: int, request: Request, user=Depends(require_login), db=Depends(get_db)):
    api = _get_api_or_404(db, api_id)
    values = {k: getattr(api, k) for k in _form_defaults()}
    values["headers_json"] = api.headers_json or ""
    values["expected_json_field"] = api.expected_json_field or ""
    values["alert_emails"] = api.alert_emails or ""
    return render(request, "api_form.html", values=values, errors=[], api=api, methods=ALLOWED_METHODS)


@app.post("/apis/{api_id}/edit")
async def update_api(api_id: int, request: Request, user=Depends(require_login), db=Depends(get_db)):
    api = _get_api_or_404(db, api_id)
    data = _form_to_dict(await request.form())
    try:
        payload = ApiIn(**data)
    except ValidationError as exc:
        return render(request, "api_form.html", values={**_form_defaults(), **data}, errors=friendly_errors(exc),
                      api=api, methods=ALLOWED_METHODS)
    errors = _duplicate_errors(db, payload, exclude_id=api.id)
    if errors:
        return render(request, "api_form.html", values={**_form_defaults(), **data}, errors=errors,
                      api=api, methods=ALLOWED_METHODS)
    for key, value in payload.model_dump().items():
        setattr(api, key, value)
    db.commit()
    sched.schedule_api(api)
    flash(request, f"Updated {api.name}.")
    return redirect("/")


@app.post("/apis/{api_id}/delete")
def delete_api(api_id: int, request: Request, user=Depends(require_login), db=Depends(get_db)):
    api = _get_api_or_404(db, api_id)
    sched.unschedule_api(api.id)
    name = api.name
    db.delete(api)
    db.commit()
    flash(request, f"Deleted {name} and its history.")
    return redirect("/")


@app.post("/apis/{api_id}/toggle")
def toggle_api(api_id: int, request: Request, user=Depends(require_login), db=Depends(get_db)):
    api = _get_api_or_404(db, api_id)
    api.enabled = not api.enabled
    db.commit()
    sched.schedule_api(api)
    flash(request, f"{api.name} {'enabled' if api.enabled else 'disabled'}.")
    return redirect("/")


@app.post("/apis/{api_id}/check")
async def check_now(api_id: int, request: Request, user=Depends(require_login), db=Depends(get_db)):
    api = _get_api_or_404(db, api_id)
    check = await run_check(api.id, manual=True)
    if check is None:
        flash(request, f"Could not check {api.name}.", "error")
    else:
        detail = f"{check.status_code or 'no response'}, {check.response_ms:.0f} ms" if check.response_ms else ""
        flash(request, f"{api.name}: {check.result} ({detail}) {check.error or ''}",
              "ok" if check.result == "UP" else "warn" if check.result == "SLOW" else "error")
    back = request.headers.get("referer") or "/"
    return redirect(back if back.startswith(str(request.base_url)) else "/")


# ------------------------------------------------------------------ history
@app.get("/apis/{api_id}", response_class=HTMLResponse)
def api_history(api_id: int, request: Request, hours: int = 24, user=Depends(require_login), db=Depends(get_db)):
    api = _get_api_or_404(db, api_id)
    hours = max(1, min(hours, 24 * 31))
    since = utcnow() - timedelta(hours=hours)
    checks = db.scalars(
        select(Check).where(Check.api_id == api.id, Check.checked_at >= since).order_by(Check.checked_at)
    ).all()
    colors = {"UP": "#1a7f37", "SLOW": "#bf8700", "DOWN": "#cf222e"}
    chart = {
        "labels": [to_local(c.checked_at).strftime("%d-%b %H:%M:%S") for c in checks],
        "values": [c.response_ms if c.status_code is not None else None for c in checks],
        "colors": [colors.get(c.result, "#888") for c in checks],
        "threshold": api.slow_threshold_ms,
    }
    incidents = db.scalars(select(Incident).where(Incident.api_id == api.id).order_by(Incident.id.desc()).limit(20)).all()
    total = len(checks)
    up = sum(1 for c in checks if c.result in ("UP", "SLOW"))
    return render(
        request, "history.html", api=api, checks=list(reversed(checks))[:200], chart=json.dumps(chart),
        incidents=incidents, hours=hours, uptime=(round(up / total * 100, 2) if total else None), total=total,
        now=utcnow(),
    )


# ------------------------------------------------------------------ reports
def _parse_report_args(start: str | None, end: str | None, period: str, api_id: str | None):
    today = to_local(utcnow()).date()
    end_d = date.fromisoformat(end) if end else today
    start_d = date.fromisoformat(start) if start else end_d - timedelta(days=6)
    api = int(api_id) if api_id else None
    period = period if period in ("daily", "weekly", "total") else "daily"
    return start_d, end_d, period, api


@app.get("/reports", response_class=HTMLResponse)
def reports_page(request: Request, start: str | None = None, end: str | None = None, period: str = "daily",
                 api_id: str | None = None, user=Depends(require_login), db=Depends(get_db)):
    apis = db.scalars(select(MonitoredApi).order_by(MonitoredApi.name)).all()
    error, rows, summary = None, [], []
    try:
        start_d, end_d, period, api = _parse_report_args(start, end, period, api_id)
        if (end_d - start_d).days > 366:
            raise ValueError("Please choose a range of at most one year")
        rows = build_report(db, start_d, end_d, period, api)
        summary = build_report(db, start_d, end_d, "total", api)
    except ValueError as exc:
        error = str(exc)
        start_d, end_d, api = date.today() - timedelta(days=6), date.today(), None
    return render(request, "reports.html", apis=apis, rows=rows, summary=summary, error=error,
                  start=start_d.isoformat(), end=end_d.isoformat(), period=period, api_id=api)


@app.get("/reports.csv")
def reports_csv(start: str | None = None, end: str | None = None, period: str = "daily",
                api_id: str | None = None, user=Depends(require_login), db=Depends(get_db)):
    try:
        start_d, end_d, period, api = _parse_report_args(start, end, period, api_id)
        rows = build_report(db, start_d, end_d, period, api)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    filename = f"api-report-{period}-{start_d}-to-{end_d}.csv"
    return Response(rows_to_csv(rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ------------------------------------------------------------------ alerts
@app.get("/alerts", response_class=HTMLResponse)
def alerts_page(request: Request, user=Depends(require_login), db=Depends(get_db)):
    alerts = db.scalars(select(AlertLog).order_by(AlertLog.id.desc()).limit(300)).all()
    return render(request, "alerts.html", alerts=alerts, email_mode=settings.email_mode)


@app.post("/alerts/test")
async def test_email(request: Request, user=Depends(require_login), db=Depends(get_db)):
    entry = await send_test_email(db)
    if entry.success:
        where = "the outbox folder" if entry.channel == "file" else entry.recipients
        flash(request, f"Test email sent via {entry.channel} to {where}.")
    else:
        flash(request, f"Test email FAILED via {entry.channel}: {entry.error}", "error")
    return redirect("/alerts")
