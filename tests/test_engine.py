"""Integration tests for the monitoring engine: real database, fake HTTP.

httpx.MockTransport stands in for the network, so the tests are fast and
need no running server.
"""
import asyncio
from pathlib import Path

import httpx

from monitor.checker import run_check
from monitor.models import AlertLog, Check, Incident, MonitoredApi


class FakeApi:
    """A switchable fake endpoint: mode = ok | error500 | timeout | refused."""

    def __init__(self):
        self.mode = "ok"
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.mode == "error500":
            return httpx.Response(500, json={"error": "boom"})
        if self.mode == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if self.mode == "refused":
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json={"status": "ok"})

    @property
    def transport(self):
        return httpx.MockTransport(self.handler)


def add_api(session_factory, **overrides) -> int:
    with session_factory() as s:
        api = MonitoredApi(name="Payments", url="http://test/api/payments", timeout_seconds=2,
                           interval_seconds=60, slow_threshold_ms=1000, **overrides)
        s.add(api)
        s.commit()
        return api.id


def check(api_id, fake, cfg, session_factory, manual=False):
    return asyncio.run(run_check(api_id, manual=manual, cfg=cfg, session_factory=session_factory,
                                 transport=fake.transport))


def alerts(session_factory):
    with session_factory() as s:
        return [(a.alert_type, a.subject) for a in s.query(AlertLog).order_by(AlertLog.id)]


def test_healthy_api_records_up_and_no_alert(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    result = check(api_id, fake, cfg, session_factory)
    assert result.result == "UP" and result.status_code == 200
    with session_factory() as s:
        api = s.get(MonitoredApi, api_id)
        assert api.last_result == "UP" and api.last_checked_at is not None
        assert s.query(Check).count() == 1
    assert alerts(session_factory) == []


def test_failure_is_retried_and_confirmed_after_three_checks(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory)
    assert fake.calls == 3  # first check + 2 quick retries
    with session_factory() as s:
        api = s.get(MonitoredApi, api_id)
        assert api.alert_state == "DOWN" and api.display_status == "DOWN"
        assert api.last_status_code == 500
        assert s.query(Incident).count() == 1
    assert alerts(session_factory) == [("DOWN", "API Failure Alert - Payments API")]


def test_only_one_down_email_while_api_stays_down(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "timeout"
    for _ in range(4):
        check(api_id, fake, cfg, session_factory)
    assert [a[0] for a in alerts(session_factory)] == ["DOWN"]
    # once DOWN, each scheduled run makes a single attempt (no retries)
    assert fake.calls == 3 + 3


def test_recovery_email_includes_downtime(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "refused"
    check(api_id, fake, cfg, session_factory)
    fake.mode = "ok"
    check(api_id, fake, cfg, session_factory)
    assert [a[0] for a in alerts(session_factory)] == ["DOWN", "RECOVERY"]
    with session_factory() as s:
        recovery = s.query(AlertLog).filter_by(alert_type="RECOVERY").one()
        assert "Total downtime:" in recovery.body
        incident = s.query(Incident).one()
        assert incident.resolved_at is not None and incident.resolved_at >= incident.started_at
        assert s.get(MonitoredApi, api_id).alert_state == "UP"


def test_transient_failure_does_not_alert(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    original = fake.handler
    sequence = iter(["error500", "ok"])

    def flaky(request):
        fake.mode = next(sequence, "ok")
        return original(request)

    asyncio.run(run_check(api_id, cfg=cfg, session_factory=session_factory, transport=httpx.MockTransport(flaky)))
    assert alerts(session_factory) == []
    with session_factory() as s:
        assert s.get(MonitoredApi, api_id).consecutive_failures == 0


def test_manual_check_makes_one_attempt(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory, manual=True)
    assert fake.calls == 1
    with session_factory() as s:
        api = s.get(MonitoredApi, api_id)
        assert api.display_status == "FAILING" and api.consecutive_failures == 1
    assert alerts(session_factory) == []


def test_disabled_api_is_skipped_by_scheduler(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory, enabled=False)
    assert check(api_id, fake, cfg, session_factory) is None
    assert fake.calls == 0


def test_required_json_field(session_factory, cfg):
    fake = FakeApi()
    ok_id = add_api(session_factory, expected_json_field="status")
    assert check(ok_id, fake, cfg, session_factory, manual=True).result == "UP"
    with session_factory() as s:
        s.add(MonitoredApi(name="Orders", url="http://test/api/orders", expected_json_field="missing.field",
                           timeout_seconds=2, interval_seconds=60))
        s.commit()
        bad_id = s.query(MonitoredApi).filter_by(name="Orders").one().id
    result = check(bad_id, fake, cfg, session_factory, manual=True)
    assert result.result == "DOWN" and "missing" in result.error


def test_alert_email_written_to_outbox(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory)
    files = list(Path(cfg.outbox_dir).glob("*.eml"))
    assert len(files) == 1
    text = files[0].read_text()
    assert "Subject: API Failure Alert - Payments API" in text
    assert "HTTP Status Code: 500" in text and "Please investigate the issue." in text


def test_slow_api_does_not_block_others(session_factory, cfg):
    """A hanging API must not delay checks of other APIs."""
    async def scenario():
        async def slow_handler(request):
            await asyncio.sleep(1.5)
            return httpx.Response(200)

        async def fast_handler(request):
            return httpx.Response(200)

        slow_id = add_api(session_factory)
        with session_factory() as s:
            s.add(MonitoredApi(name="Login", url="http://test/api/login", timeout_seconds=2, interval_seconds=60))
            s.commit()
            fast_id = s.query(MonitoredApi).filter_by(name="Login").one().id

        loop = asyncio.get_running_loop()
        slow_task = asyncio.create_task(run_check(slow_id, cfg=cfg, session_factory=session_factory,
                                                  transport=httpx.MockTransport(slow_handler)))
        start = loop.time()
        await run_check(fast_id, cfg=cfg, session_factory=session_factory,
                        transport=httpx.MockTransport(fast_handler))
        fast_elapsed = loop.time() - start
        slow_result = await slow_task
        return fast_elapsed, slow_result

    fast_elapsed, slow_result = asyncio.run(scenario())
    assert fast_elapsed < 1.0
    assert slow_result.result == "SLOW"


def test_webhook_alert_logged(session_factory, cfg, monkeypatch):
    import monitor.alerts as alerts_module
    sent = []

    async def fake_webhook(content, url):
        sent.append((url, content.subject))
        return True, None

    monkeypatch.setattr(alerts_module, "deliver_webhook", fake_webhook)
    cfg.webhook_url = "https://hooks.example.com/abc"
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory)
    assert sent == [("https://hooks.example.com/abc", "API Failure Alert - Payments API")]
    with session_factory() as s:
        assert sorted(a.channel for a in s.query(AlertLog)) == ["file", "webhook"]


def test_send_test_email_is_logged(session_factory, cfg):
    from monitor.alerts import send_test_email

    with session_factory() as s:
        entry = asyncio.run(send_test_email(s, cfg))
        assert entry.success and entry.alert_type == "TEST" and entry.api_id is None
        assert entry.recipients == "dev@example.com"
    files = list(Path(cfg.outbox_dir).glob("*.eml"))
    assert len(files) == 1 and "Subject: Test email from API Monitor" in files[0].read_text()


def test_failed_test_email_reports_error(session_factory, cfg):
    from monitor.alerts import send_test_email

    cfg.email_mode, cfg.smtp_host, cfg.smtp_port = "smtp", "127.0.0.1", 1  # nothing listens on port 1
    with session_factory() as s:
        entry = asyncio.run(send_test_email(s, cfg))
    assert not entry.success and entry.channel == "smtp" and entry.error


def test_per_api_recipients_used_for_alerts(session_factory, cfg):
    fake = FakeApi()
    api_id = add_api(session_factory, alert_emails="payments-team@example.com, lead@example.com")
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory)
    with session_factory() as s:
        assert s.query(AlertLog).one().recipients == "payments-team@example.com, lead@example.com"
    eml = next(Path(cfg.outbox_dir).glob("*.eml")).read_text()
    assert "To: payments-team@example.com, lead@example.com" in eml


def test_default_recipients_when_api_has_none(session_factory, cfg):
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory)
    with session_factory() as s:
        assert s.query(AlertLog).one().recipients == "dev@example.com"


def _age_incident(session_factory, minutes):
    """Pretend the DOWN alert was sent `minutes` ago."""
    from datetime import timedelta
    with session_factory() as s:
        inc = s.query(Incident).one()
        inc.detected_at -= timedelta(minutes=minutes)
        inc.started_at -= timedelta(minutes=minutes)
        s.commit()


def test_one_reminder_for_long_outage(session_factory, cfg):
    cfg.reminder_after_minutes = 60
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "error500"
    check(api_id, fake, cfg, session_factory)          # DOWN alert
    check(api_id, fake, cfg, session_factory)          # still down, too early for a reminder
    assert [a[0] for a in alerts(session_factory)] == ["DOWN"]

    _age_incident(session_factory, 61)
    check(api_id, fake, cfg, session_factory)          # reminder
    check(api_id, fake, cfg, session_factory)          # no second reminder
    fake.mode = "ok"
    check(api_id, fake, cfg, session_factory)          # recovery
    assert [a[0] for a in alerts(session_factory)] == ["DOWN", "REMINDER", "RECOVERY"]
    with session_factory() as s:
        reminder = s.query(AlertLog).filter_by(alert_type="REMINDER").one()
        assert reminder.subject == "Reminder: API Still Down - Payments API"
        assert "STILL DOWN" in reminder.body and "so far" in reminder.body
        assert s.query(Incident).one().reminder_sent_at is not None


def test_no_reminder_when_turned_off(session_factory, cfg):
    cfg.reminder_after_minutes = 0
    fake, api_id = FakeApi(), add_api(session_factory)
    fake.mode = "timeout"
    check(api_id, fake, cfg, session_factory)
    _age_incident(session_factory, 500)
    check(api_id, fake, cfg, session_factory)
    assert [a[0] for a in alerts(session_factory)] == ["DOWN"]


def test_second_outage_gets_its_own_reminder(session_factory, cfg):
    cfg.reminder_after_minutes = 30
    fake, api_id = FakeApi(), add_api(session_factory)
    for _ in range(2):
        fake.mode = "error500"
        check(api_id, fake, cfg, session_factory)
        with session_factory() as s:  # age only the open incident
            from datetime import timedelta
            inc = s.query(Incident).filter(Incident.resolved_at.is_(None)).one()
            inc.detected_at -= timedelta(minutes=31)
            s.commit()
        check(api_id, fake, cfg, session_factory)
        fake.mode = "ok"
        check(api_id, fake, cfg, session_factory)
    assert [a[0] for a in alerts(session_factory)] == ["DOWN", "REMINDER", "RECOVERY"] * 2
