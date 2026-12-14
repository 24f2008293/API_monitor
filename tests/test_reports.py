"""Tests for report calculations (uptime, response times, incidents, downtime)."""
from datetime import date, datetime, timedelta

import pytest

from monitor.models import Check, Incident, MonitoredApi
from monitor.reports import Period, make_periods, rows_to_csv, summarize

API = MonitoredApi(id=1, name="Payments", url="http://x")
P = Period("day", datetime(2026, 12, 15, 0, 0), datetime(2026, 12, 16, 0, 0))
T = datetime(2026, 12, 15, 10, 0)


def chk(minutes, result, code=200, ms=100.0):
    return Check(api_id=1, checked_at=T + timedelta(minutes=minutes), result=result, status_code=code, response_ms=ms)


def test_uptime_avg_max():
    checks = [chk(0, "UP", ms=100), chk(5, "SLOW", ms=1500), chk(10, "DOWN", code=500, ms=50), chk(15, "UP", ms=200)]
    row = summarize(API, checks, [], P, now=T + timedelta(hours=1))
    assert row.total_checks == 4 and row.up_checks == 3
    assert row.uptime_pct == 75.0
    assert row.avg_ms == pytest.approx((100 + 1500 + 50 + 200) / 4, abs=0.1)
    assert row.max_ms == 1500


def test_timeouts_excluded_from_response_times():
    checks = [chk(0, "UP", ms=100), chk(5, "DOWN", code=None, ms=10000)]
    row = summarize(API, checks, [], P, now=T)
    assert row.avg_ms == 100 and row.max_ms == 100 and row.uptime_pct == 50.0


def test_no_checks_gives_no_uptime():
    row = summarize(API, [], [], P, now=T)
    assert row.uptime_pct is None and row.avg_ms is None and row.incidents == 0


def test_incident_count_and_downtime():
    incidents = [
        Incident(api_id=1, started_at=T, detected_at=T, resolved_at=T + timedelta(minutes=12)),
        Incident(api_id=1, started_at=T + timedelta(hours=2), detected_at=T, resolved_at=T + timedelta(hours=2, minutes=3)),
    ]
    row = summarize(API, [], incidents, P, now=T + timedelta(hours=5))
    assert row.incidents == 2
    assert row.downtime_seconds == 15 * 60


def test_open_incident_counts_until_now():
    inc = Incident(api_id=1, started_at=T, detected_at=T, resolved_at=None)
    row = summarize(API, [], [inc], P, now=T + timedelta(minutes=30))
    assert row.downtime_seconds == 30 * 60


def test_downtime_clipped_to_period():
    # started the previous evening, resolved at 01:00 -> only 1 hour falls in this day
    inc = Incident(api_id=1, started_at=P.start - timedelta(hours=3), detected_at=P.start,
                   resolved_at=P.start + timedelta(hours=1))
    row = summarize(API, [], [inc], P, now=T)
    assert row.downtime_seconds == 3600
    assert row.incidents == 0  # it started in the previous period


def test_make_daily_periods():
    periods = make_periods(date(2026, 12, 14), date(2026, 12, 20), "daily")
    assert len(periods) == 7
    assert all((p.end - p.start) == timedelta(days=1) for p in periods)


def test_make_weekly_periods_clipped():
    periods = make_periods(date(2026, 12, 10), date(2026, 12, 20), "weekly")  # Thu .. Sun next week
    assert len(periods) == 2
    assert periods[0].end - periods[0].start == timedelta(days=4)  # Thu-Sun
    assert periods[1].end - periods[1].start == timedelta(days=7)


def test_bad_range_rejected():
    with pytest.raises(ValueError):
        make_periods(date(2026, 12, 20), date(2026, 12, 1), "daily")
    with pytest.raises(ValueError):
        make_periods(date(2026, 12, 1), date(2026, 12, 2), "monthly")


def test_csv_export():
    row = summarize(API, [chk(0, "UP")], [], P, now=T)
    text = rows_to_csv([row])
    lines = text.strip().splitlines()
    assert lines[0].startswith("API,Period,Total checks")
    assert lines[1].startswith("Payments,day,1,1,100.0")
