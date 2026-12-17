"""Monitoring engine: performs HTTP checks and applies the alert rules.

Every API is checked by its own scheduled job, and every check is an async
HTTP request with its own timeout, so a slow or hanging API never delays the
checks of the other APIs.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .alerts import send_alert
from .config import Settings, settings
from .db import SessionLocal
from .models import Check, Incident, MonitoredApi
from .status_logic import (
    Event, Result, check_json_field, classify_check, next_state, should_retry, should_send_reminder,
)
from .timeutil import utcnow

log = logging.getLogger("monitor.checker")

# one lock per API so a manual "Check now" and a scheduled check never overlap
_locks: dict[int, asyncio.Lock] = {}


@dataclass
class HttpOutcome:
    status_code: int | None
    response_ms: float | None
    error: str | None
    body: str = ""


async def perform_http_check(
    method: str,
    url: str,
    timeout_seconds: float,
    headers: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HttpOutcome:
    """Send one request and measure it. Never raises for network problems -
    they are returned as an error string."""
    start = time.perf_counter()

    def elapsed() -> float:
        return round((time.perf_counter() - start) * 1000, 1)

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds), follow_redirects=False, transport=transport
        ) as client:
            # wait_for is a hard deadline on top of httpx's per-phase timeouts
            response = await asyncio.wait_for(
                client.request(method, url, headers=headers or {}), timeout=timeout_seconds + 0.5
            )
        return HttpOutcome(response.status_code, elapsed(), None, response.text)
    except (httpx.TimeoutException, asyncio.TimeoutError):
        return HttpOutcome(None, elapsed(), f"Timeout after {timeout_seconds:g}s")
    except httpx.ConnectError as exc:
        return HttpOutcome(None, elapsed(), f"Connection error: {exc or 'could not connect'}")
    except httpx.RemoteProtocolError as exc:
        return HttpOutcome(None, elapsed(), f"Connection dropped by server: {exc}")
    except httpx.HTTPError as exc:
        return HttpOutcome(None, elapsed(), f"{type(exc).__name__}: {exc}")


def _open_incident(session: Session, api_id: int) -> Incident | None:
    return session.scalars(
        select(Incident).where(Incident.api_id == api_id, Incident.resolved_at.is_(None))
        .order_by(Incident.id.desc())
    ).first()


async def run_check(
    api_id: int,
    manual: bool = False,
    cfg: Settings = settings,
    session_factory: sessionmaker = SessionLocal,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Check | None:
    """Check one API, save the result, update its state and send alerts.

    A scheduled check that fails on a healthy API is retried a few seconds
    apart until it either succeeds or reaches FAILURE_THRESHOLD failures in a
    row (then the API is declared DOWN and one alert is sent). A manual
    "Check now" makes exactly one attempt.
    """
    lock = _locks.setdefault(api_id, asyncio.Lock())
    if lock.locked() and not manual:
        log.debug("Check for api %s already running, skipping", api_id)
        return None

    async with lock:
        session = session_factory()
        try:
            api = session.get(MonitoredApi, api_id)
            if api is None or (not api.enabled and not manual):
                return None
            headers = json.loads(api.headers_json) if api.headers_json else None

            attempt = 0
            last_check: Check | None = None
            while True:
                attempt += 1
                outcome = await perform_http_check(api.method, api.url, api.timeout_seconds, headers, transport)
                content_error = None
                if outcome.error is None and outcome.status_code == api.expected_status:
                    content_error = check_json_field(outcome.body, api.expected_json_field)
                verdict = classify_check(
                    outcome.status_code, outcome.response_ms, outcome.error,
                    api.expected_status, api.slow_threshold_ms, content_error,
                )
                now = utcnow()
                last_check = Check(
                    api_id=api.id, checked_at=now, status_code=outcome.status_code,
                    response_ms=outcome.response_ms, result=verdict.result.value,
                    error=verdict.reason, manual=manual,
                )
                session.add(last_check)

                previous_failures = api.consecutive_failures
                transition = next_state(api.alert_state, previous_failures, verdict.result, cfg.failure_threshold)

                if verdict.result == Result.DOWN and previous_failures == 0:
                    api.first_failure_at = now
                api.last_result = verdict.result.value
                api.last_status_code = outcome.status_code
                api.last_response_ms = outcome.response_ms
                api.last_error = verdict.reason
                api.last_checked_at = now
                api.alert_state = transition.alert_state
                api.consecutive_failures = transition.consecutive_failures

                log.info("[%s] attempt %d: %s %s %s ms %s", api.name, attempt, verdict.result.value,
                         outcome.status_code, outcome.response_ms, verdict.reason or "")

                if transition.event == Event.WENT_DOWN:
                    incident = Incident(
                        api_id=api.id, started_at=api.first_failure_at or now, detected_at=now,
                        status_code=outcome.status_code, error=verdict.reason,
                    )
                    session.add(incident)
                    session.commit()
                    await send_alert(session, api, incident, "DOWN", cfg)
                elif transition.event == Event.RECOVERED:
                    api.first_failure_at = None
                    incident = _open_incident(session, api.id)
                    if incident is not None:
                        incident.resolved_at = now
                        session.commit()
                        await send_alert(session, api, incident, "RECOVERY", cfg)
                    else:
                        session.commit()
                else:
                    if verdict.result != Result.DOWN:
                        api.first_failure_at = None
                    session.commit()
                    if api.alert_state == "DOWN" and cfg.reminder_after_minutes > 0:
                        incident = _open_incident(session, api.id)
                        if incident is not None and should_send_reminder(
                            api.alert_state, incident.detected_at, incident.reminder_sent_at, now,
                            cfg.reminder_after_minutes,
                        ):
                            incident.reminder_sent_at = now
                            session.commit()
                            await send_alert(session, api, incident, "REMINDER", cfg)

                if manual or not should_retry(api.alert_state, verdict.result, attempt, cfg.failure_threshold):
                    break
                await asyncio.sleep(cfg.retry_delay_seconds)
            return last_check
        except Exception:
            session.rollback()
            log.exception("Check for api %s crashed", api_id)
            raise
        finally:
            session.close()
