"""Alert emails: building, sending and logging.

EMAIL_MODE=smtp  sends real email through SMTP_HOST (Gmail app password,
                 Mailtrap, company relay...).
EMAIL_MODE=file  writes each email as a .eml file into OUTBOX_DIR - handy for
                 development and for the demo when no SMTP account is set up.

Every attempt, successful or not, is stored in the alert_logs table.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from sqlalchemy.orm import Session

from .config import Settings, settings
from .models import AlertLog, Incident, MonitoredApi
from .status_logic import status_phrase
from .timeutil import fmt_local, format_duration, utcnow

log = logging.getLogger("monitor.alerts")


@dataclass
class EmailContent:
    subject: str
    body: str


def _api_title(api: MonitoredApi) -> str:
    return api.name if api.name.lower().endswith("api") else f"{api.name} API"


def build_down_email(api: MonitoredApi, incident: Incident) -> EmailContent:
    code = incident.status_code
    code_text = str(code) if code is not None else "No response"
    error = incident.error or status_phrase(code) or "Unknown error"
    body = "\n".join([
        f"API: {api.url}",
        f"Name: {api.name}",
        "Status: DOWN",
        f"HTTP Status Code: {code_text}",
        f"Error: {error}",
        f"Detected Time: {fmt_local(incident.detected_at, '%I:%M %p, %d-%b-%Y')}",
        f"First failure: {fmt_local(incident.started_at, '%I:%M:%S %p')}",
        f"Failed checks in a row: {api.consecutive_failures}",
        "",
        "Please investigate the issue.",
    ])
    return EmailContent(f"API Failure Alert - {_api_title(api)}", body)


def build_recovery_email(api: MonitoredApi, incident: Incident) -> EmailContent:
    resolved = incident.resolved_at or utcnow()
    downtime = resolved - incident.started_at
    body = "\n".join([
        f"API: {api.url}",
        f"Name: {api.name}",
        "Status: UP (recovered)",
        f"HTTP Status Code: {api.last_status_code if api.last_status_code is not None else '-'}",
        f"Response Time: {api.last_response_ms:.0f} ms" if api.last_response_ms is not None else "Response Time: -",
        f"Down since: {fmt_local(incident.started_at, '%I:%M:%S %p, %d-%b-%Y')}",
        f"Recovered at: {fmt_local(resolved, '%I:%M:%S %p, %d-%b-%Y')}",
        f"Total downtime: {format_duration(downtime)}",
        "",
        "No action needed - the API is responding normally again.",
    ])
    return EmailContent(f"API Recovered - {_api_title(api)}", body)


# ---------------------------------------------------------------- delivery
def _build_message(content: EmailContent, cfg: Settings) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = content.subject
    msg["From"] = cfg.alert_from
    msg["To"] = ", ".join(cfg.alert_to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="api-monitor.local")
    msg.set_content(content.body)
    return msg


def deliver(content: EmailContent, cfg: Settings = settings) -> tuple[str, bool, str | None]:
    """Send one email. Blocking - call it through asyncio.to_thread.
    Returns (channel, success, error_message)."""
    msg = _build_message(content, cfg)
    if cfg.email_mode == "smtp":
        try:
            with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20) as smtp:
                if cfg.smtp_use_tls:
                    smtp.starttls()
                if cfg.smtp_user:
                    smtp.login(cfg.smtp_user, cfg.smtp_password)
                smtp.send_message(msg)
            return "smtp", True, None
        except Exception as exc:  # network, auth, refused recipients...
            return "smtp", False, f"{type(exc).__name__}: {exc}"

    try:
        outbox = Path(cfg.outbox_dir)
        outbox.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        safe = "".join(ch if ch.isalnum() else "_" for ch in content.subject)[:60]
        (outbox / f"{stamp}_{safe}.eml").write_bytes(bytes(msg))
        return "file", True, None
    except OSError as exc:
        return "file", False, str(exc)


async def send_alert(
    session: Session, api: MonitoredApi, incident: Incident, alert_type: str, cfg: Settings = settings
) -> AlertLog:
    content = build_down_email(api, incident) if alert_type == "DOWN" else build_recovery_email(api, incident)
    channel, ok, error = await asyncio.to_thread(deliver, content, cfg)
    entry = AlertLog(
        api_id=api.id,
        incident_id=incident.id,
        alert_type=alert_type,
        recipients=", ".join(cfg.alert_to),
        subject=content.subject,
        body=content.body,
        channel=channel,
        success=ok,
        error=error,
    )
    session.add(entry)
    session.commit()
    if ok:
        log.info("Alert sent via %s: %s", channel, content.subject)
    else:
        log.error("Alert FAILED via %s: %s (%s)", channel, content.subject, error)
    return entry
