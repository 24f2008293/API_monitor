"""Time helpers. All timestamps are stored in the database as naive UTC and
converted to the configured local time zone only for display and reports."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(settings.tz)


def fmt_local(dt: datetime | None, pattern: str = "%d-%b-%Y %I:%M:%S %p") -> str:
    local = to_local(dt)
    return local.strftime(pattern) if local else "—"


def local_date_start_utc(d: date) -> datetime:
    """Midnight of local date d, expressed as naive UTC."""
    local_midnight = datetime.combine(d, time.min, tzinfo=settings.tz)
    return local_midnight.astimezone(timezone.utc).replace(tzinfo=None)


def format_duration(td: timedelta | float | None) -> str:
    if td is None:
        return "—"
    seconds = int(td.total_seconds() if isinstance(td, timedelta) else td)
    if seconds < 0:
        seconds = 0
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)
