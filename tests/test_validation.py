"""Tests for API registration input validation."""
import pytest
from pydantic import ValidationError

from monitor.schemas import ApiIn, normalize_url


def make(**overrides):
    data = dict(name="Payments", url="http://127.0.0.1:8001/api/payments", method="GET",
                expected_status=200, timeout_seconds=5, interval_seconds=300, slow_threshold_ms=1000)
    data.update(overrides)
    return ApiIn(**data)


def test_valid_input():
    api = make()
    assert api.url == "http://127.0.0.1:8001/api/payments"
    assert api.method == "GET"


def test_defaults_interval_is_five_minutes():
    api = ApiIn(name="X", url="https://example.com/health")
    assert api.interval_seconds == 300


@pytest.mark.parametrize("url", ["ftp://example.com", "example.com/api", "http://", "not a url", "http://host:99999/x", ""])
def test_invalid_urls_rejected(url):
    with pytest.raises(ValidationError):
        make(url=url)


def test_url_normalised_for_duplicate_detection():
    assert normalize_url("HTTP://Example.COM/api/payments/") == "http://example.com/api/payments"
    assert normalize_url("https://example.com/") == "https://example.com"
    assert make(url="HTTP://127.0.0.1:8001/api/payments/").url == "http://127.0.0.1:8001/api/payments"


def test_method_uppercased_and_restricted():
    assert make(method="get").method == "GET"
    with pytest.raises(ValidationError):
        make(method="DELETE")


@pytest.mark.parametrize("field,value", [
    ("expected_status", 99), ("expected_status", 600),
    ("timeout_seconds", 0), ("timeout_seconds", 61),
    ("interval_seconds", 5),
    ("slow_threshold_ms", 0),
    ("name", "   "),
])
def test_out_of_range_values_rejected(field, value):
    with pytest.raises(ValidationError):
        make(**{field: value})


def test_timeout_must_be_below_interval():
    with pytest.raises(ValidationError):
        make(timeout_seconds=30, interval_seconds=20)


def test_headers_must_be_json_object():
    assert make(headers_json='{"Authorization": "Bearer x"}').headers_json == '{"Authorization": "Bearer x"}'
    assert make(headers_json="  ").headers_json is None
    for bad in ["[1,2]", "not json", '{"a": 1}']:
        with pytest.raises(ValidationError):
            make(headers_json=bad)


def test_alert_emails_normalised():
    api = make(alert_emails=" a@x.com;b@y.co.in  A@x.com\nc@z.org ")
    assert api.alert_emails == "a@x.com, b@y.co.in, c@z.org"


def test_alert_emails_optional():
    assert make(alert_emails="").alert_emails is None
    assert make().alert_emails is None


@pytest.mark.parametrize("bad", ["not-an-email", "a@x.com, b@", "a@@x.com", "a@x"])
def test_invalid_alert_emails_rejected(bad):
    with pytest.raises(ValidationError):
        make(alert_emails=bad)


def test_too_many_alert_emails_rejected():
    with pytest.raises(ValidationError):
        make(alert_emails=",".join(f"u{i}@x.com" for i in range(21)))
