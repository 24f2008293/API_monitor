"""Daily / weekly reports: uptime %, average & max response time,
number of incidents and total downtime, per API and per period.

Definitions
- uptime %          = checks that were UP or SLOW / all checks in the period
- avg / max time    = over checks that got an HTTP response (timeouts and
                      connection errors have no real response time)
- incidents         = DOWN incidents that started in the period
- downtime          = time each incident overlaps the period (an incident
                      that is still open counts until "now")
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Check, Incident, MonitoredApi
from .timeutil import format_duration, local_date_start_utc, utcnow


@dataclass
class Period:
    label: str
    start: datetime  # naive UTC, inclusive
    end: datetime  # naive UTC, exclusive


@dataclass
class ReportRow:
    api_id: int
    api_name: str
    period: str
    total_checks: int
    up_checks: int
    uptime_pct: float | None
    avg_ms: float | None
    max_ms: float | None
    incidents: int
    downtime_seconds: float

    @property
    def downtime_text(self) -> str:
        return format_duration(self.downtime_seconds)


def make_periods(start_date: date, end_date: date, period: str) -> list[Period]:
    """Split [start_date, end_date] (local dates, inclusive) into days or
    Monday-based weeks, clipped to the range."""
    if end_date < start_date:
        raise ValueError("End date must be on or after start date")
    periods: list[Period] = []
    if period == "daily":
        d = start_date
        while d <= end_date:
            periods.append(Period(d.strftime("%d-%b-%Y"), local_date_start_utc(d), local_date_start_utc(d + timedelta(days=1))))
            d += timedelta(days=1)
    elif period == "weekly":
        week_start = start_date - timedelta(days=start_date.weekday())
        while week_start <= end_date:
            week_end = week_start + timedelta(days=6)
            lo, hi = max(week_start, start_date), min(week_end, end_date)
            label = f"Week {week_start.isocalendar()[1]} ({lo.strftime('%d-%b')} to {hi.strftime('%d-%b-%Y')})"
            periods.append(Period(label, local_date_start_utc(lo), local_date_start_utc(hi + timedelta(days=1))))
            week_start += timedelta(days=7)
    elif period == "total":
        periods.append(Period(
            f"{start_date.strftime('%d-%b-%Y')} to {end_date.strftime('%d-%b-%Y')}",
            local_date_start_utc(start_date), local_date_start_utc(end_date + timedelta(days=1)),
        ))
    else:
        raise ValueError("Period must be daily, weekly or total")
    return periods


def summarize(
    api: MonitoredApi, checks: list[Check], incidents: list[Incident], period: Period, now: datetime
) -> ReportRow:
    in_period = [c for c in checks if period.start <= c.checked_at < period.end]
    total = len(in_period)
    up = sum(1 for c in in_period if c.result in ("UP", "SLOW"))
    times = [c.response_ms for c in in_period if c.status_code is not None and c.response_ms is not None]

    incident_count = 0
    downtime = 0.0
    for inc in incidents:
        if period.start <= inc.started_at < period.end:
            incident_count += 1
        inc_end = inc.resolved_at or now
        overlap_start = max(inc.started_at, period.start)
        overlap_end = min(inc_end, period.end)
        if overlap_end > overlap_start:
            downtime += (overlap_end - overlap_start).total_seconds()

    return ReportRow(
        api_id=api.id,
        api_name=api.name,
        period=period.label,
        total_checks=total,
        up_checks=up,
        uptime_pct=round(up / total * 100, 2) if total else None,
        avg_ms=round(sum(times) / len(times), 1) if times else None,
        max_ms=round(max(times), 1) if times else None,
        incidents=incident_count,
        downtime_seconds=round(downtime, 1),
    )


def build_report(
    session: Session, start_date: date, end_date: date, period: str = "daily",
    api_id: int | None = None, now: datetime | None = None,
) -> list[ReportRow]:
    now = now or utcnow()
    periods = make_periods(start_date, end_date, period)
    range_start, range_end = periods[0].start, periods[-1].end

    api_query = select(MonitoredApi).order_by(MonitoredApi.name)
    if api_id:
        api_query = api_query.where(MonitoredApi.id == api_id)
    rows: list[ReportRow] = []
    for api in session.scalars(api_query):
        checks = session.scalars(
            select(Check).where(Check.api_id == api.id, Check.checked_at >= range_start, Check.checked_at < range_end)
        ).all()
        incidents = session.scalars(
            select(Incident).where(
                Incident.api_id == api.id,
                Incident.started_at < range_end,
                (Incident.resolved_at.is_(None)) | (Incident.resolved_at > range_start),
            )
        ).all()
        rows.extend(summarize(api, checks, incidents, p, now) for p in periods)
    return rows


CSV_HEADER = ["API", "Period", "Total checks", "Successful checks", "Uptime %",
              "Avg response (ms)", "Max response (ms)", "Incidents", "Downtime (s)", "Downtime"]


def rows_to_csv(rows: list[ReportRow]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    for r in rows:
        writer.writerow([
            r.api_name, r.period, r.total_checks, r.up_checks,
            "" if r.uptime_pct is None else r.uptime_pct,
            "" if r.avg_ms is None else r.avg_ms,
            "" if r.max_ms is None else r.max_ms,
            r.incidents, r.downtime_seconds, r.downtime_text,
        ])
    return buffer.getvalue()
