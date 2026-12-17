"""Smoke tests for the web app: login protection, registration, CSV export,
and the dummy API failure switch."""
import json

import pytest
from fastapi.testclient import TestClient

import monitor.db as db_module
from monitor.db import init_db, make_engine


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'web.db'}")
    init_db(bind=engine)
    monkeypatch.setattr(db_module.SessionLocal, "kw", {**db_module.SessionLocal.kw, "bind": engine})
    from monitor import main
    monkeypatch.setattr(main.sched, "schedule_api", lambda api, **kw: None)
    from monitor.config import settings
    monkeypatch.setattr(settings, "email_mode", "file")
    monkeypatch.setattr(settings, "outbox_dir", str(tmp_path / "outbox"))
    with TestClient(main.app) as c:
        yield c


def login(client):
    r = client.post("/login", data={"username": "admin", "password": "admin123", "next": "/"})
    assert r.status_code == 200


def form(**overrides):
    data = dict(name="Payments", url="http://127.0.0.1:8001/api/payments", method="GET", expected_status="200",
                timeout_seconds="5", interval_seconds="300", slow_threshold_ms="1000", enabled="on")
    data.update(overrides)
    return data


def test_pages_require_login(client):
    for path in ["/", "/reports", "/alerts", "/apis/new", "/reports.csv"]:
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_wrong_password_rejected(client):
    r = client.post("/login", data={"username": "admin", "password": "nope"})
    assert "Invalid username or password" in r.text


def test_register_edit_toggle_delete(client):
    login(client)
    r = client.post("/apis/new", data=form())
    assert "Registered Payments" in r.text
    r = client.post("/apis/new", data=form(name="Other"))
    assert "already registered" in r.text
    r = client.post("/apis/1/edit", data=form(interval_seconds="60"))
    assert "Updated Payments" in r.text
    assert "Payments disabled" in client.post("/apis/1/toggle").text
    assert "Payments enabled" in client.post("/apis/1/toggle").text
    assert "Deleted Payments" in client.post("/apis/1/delete").text


def test_invalid_registration_shows_errors(client):
    login(client)
    r = client.post("/apis/new", data=form(url="ftp://bad", expected_status="900"))
    assert "URL must start with http" in r.text
    assert "less than or equal to 599" in r.text


def test_csv_export(client):
    login(client)
    client.post("/apis/new", data=form())
    r = client.get("/reports.csv?start=2026-12-14&end=2026-12-15&period=daily")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.splitlines()[0].startswith("API,Period")
    assert len(r.text.strip().splitlines()) == 1 + 2  # header + 2 days for one API


def test_dummy_api_failure_switch(tmp_path, monkeypatch):
    import dummy_apis.app as dummy
    monkeypatch.setattr(dummy, "STATE_FILE", tmp_path / "state.json")
    with TestClient(dummy.app) as c:
        assert c.get("/api/payments").status_code == 200
        c.post("/admin/mode", json={"api": "payments", "mode": "error500"})
        assert c.get("/api/payments").status_code == 500
        assert c.get("/api/orders").status_code == 200  # others unaffected
        assert json.loads((tmp_path / "state.json").read_text())["payments"] == "error500"
        assert c.post("/admin/mode", json={"api": "payments", "mode": "bogus"}).status_code == 400
        c.post("/admin/reset")
        assert c.get("/api/payments").status_code == 200


def test_send_test_email_button(client, tmp_path):
    login(client)
    r = client.post("/alerts/test")
    assert "Test email sent via file" in r.text
    assert ">TEST<" in r.text  # shows up in the alert log
    assert len(list((tmp_path / "outbox").glob("*.eml"))) == 1


def test_alert_emails_saved_from_form(client):
    login(client)
    client.post("/apis/new", data=form(alert_emails="team@example.com; lead@example.com"))
    page = client.get("/apis/1/edit").text
    assert 'value="team@example.com, lead@example.com"' in page
    assert "Alerts go to: team@example.com, lead@example.com" in client.get("/apis/1").text
    r = client.post("/apis/1/edit", data=form(alert_emails="oops"))
    assert "&#39;oops&#39; is not a valid email address" in r.text or "'oops' is not a valid email address" in r.text
