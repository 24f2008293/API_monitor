"""Pure status and alert rules - no database, no network.

Keeping these as plain functions makes them easy to unit-test (see tests/).

1. classify_check()  turns one HTTP result into UP / SLOW / DOWN.
2. next_state()      applies the alert rules:
     - an API is declared DOWN only after N consecutive failed checks
     - the DOWN alert fires once, on the transition UP -> DOWN
     - the RECOVERED alert fires once, on the transition DOWN -> UP
     - SLOW is not a failure (the API answered correctly, just slowly)
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from http import HTTPStatus


class Result(str, Enum):
    UP = "UP"
    SLOW = "SLOW"
    DOWN = "DOWN"


class Event(str, Enum):
    WENT_DOWN = "DOWN"
    RECOVERED = "RECOVERED"


@dataclass(frozen=True)
class Classification:
    result: Result
    reason: str | None = None


def status_phrase(code: int | None) -> str:
    if code is None:
        return ""
    try:
        return HTTPStatus(code).phrase
    except ValueError:
        return "Unknown Status"


def classify_check(
    status_code: int | None,
    response_ms: float | None,
    error: str | None,
    expected_status: int,
    slow_threshold_ms: int,
    content_error: str | None = None,
) -> Classification:
    """Decide the result of a single check.

    Order matters: a connection error or timeout (error set, no status code)
    is DOWN; then a wrong status code is DOWN; then a failed content check is
    DOWN; only a correct response can be SLOW or UP.
    """
    if error or status_code is None:
        return Classification(Result.DOWN, error or "No response")
    if status_code != expected_status:
        return Classification(
            Result.DOWN,
            f"{status_phrase(status_code)} (expected {expected_status}, got {status_code})",
        )
    if content_error:
        return Classification(Result.DOWN, content_error)
    if response_ms is not None and response_ms > slow_threshold_ms:
        return Classification(
            Result.SLOW, f"Response time {response_ms:.0f} ms exceeds limit {slow_threshold_ms} ms"
        )
    return Classification(Result.UP)


@dataclass(frozen=True)
class Transition:
    alert_state: str  # "UP" or "DOWN"
    consecutive_failures: int
    event: Event | None = None


def next_state(alert_state: str, consecutive_failures: int, result: Result, threshold: int = 3) -> Transition:
    """Apply one check result to the API's alert state."""
    if threshold < 1:
        raise ValueError("threshold must be >= 1")

    if result == Result.DOWN:
        failures = consecutive_failures + 1
        if alert_state == "UP" and failures >= threshold:
            return Transition("DOWN", failures, Event.WENT_DOWN)
        return Transition(alert_state, failures, None)

    # UP or SLOW: the API is answering correctly
    if alert_state == "DOWN":
        return Transition("UP", 0, Event.RECOVERED)
    return Transition("UP", 0, None)


def should_retry(alert_state: str, result: Result, attempt: int, threshold: int) -> bool:
    """After a failed check on a healthy API, retry quickly (a few seconds
    apart) until the failure is confirmed or cleared, instead of waiting a
    full interval between each of the N checks.

    attempt is 1-based.
    """
    return result == Result.DOWN and alert_state == "UP" and attempt < threshold


def should_send_reminder(
    alert_state: str,
    detected_at: datetime | None,
    reminder_sent_at: datetime | None,
    now: datetime,
    reminder_after_minutes: int,
) -> bool:
    """One reminder per outage: the API is still DOWN, reminders are turned on
    (minutes > 0), none has been sent for this incident yet, and at least
    reminder_after_minutes have passed since the DOWN alert."""
    if reminder_after_minutes <= 0 or alert_state != "DOWN":
        return False
    if detected_at is None or reminder_sent_at is not None:
        return False
    return now - detected_at >= timedelta(minutes=reminder_after_minutes)


def check_json_field(body: str, field_path: str | None) -> str | None:
    """Return an error message if the response body is not JSON or does not
    contain field_path (dot notation, e.g. "data.status"). None means OK."""
    if not field_path:
        return None
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return f"Response is not valid JSON (required field '{field_path}')"
    current = data
    for part in field_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return f"Required JSON field '{field_path}' is missing"
    return None
