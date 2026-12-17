"""Unit tests for the status rules and alert rules (pure functions)."""
from datetime import datetime, timedelta

import pytest

from monitor.status_logic import (
    Event, Result, check_json_field, classify_check, next_state, should_retry, should_send_reminder,
)


# ---------------------------------------------------------------- classify_check
class TestClassifyCheck:
    def test_expected_status_fast_is_up(self):
        c = classify_check(200, 120, None, expected_status=200, slow_threshold_ms=1000)
        assert c.result == Result.UP and c.reason is None

    def test_wrong_status_is_down(self):
        c = classify_check(500, 350, None, expected_status=200, slow_threshold_ms=1000)
        assert c.result == Result.DOWN
        assert "Internal Server Error" in c.reason and "500" in c.reason

    def test_unexpected_success_code_is_down(self):
        # 201 is "success" but not what we told the monitor to expect
        assert classify_check(201, 50, None, 200, 1000).result == Result.DOWN

    def test_custom_expected_status(self):
        assert classify_check(204, 50, None, 204, 1000).result == Result.UP

    def test_timeout_is_down(self):
        c = classify_check(None, 10000, "Timeout after 10s", 200, 1000)
        assert c.result == Result.DOWN and "Timeout" in c.reason

    def test_connection_error_is_down(self):
        assert classify_check(None, 3, "Connection error: refused", 200, 1000).result == Result.DOWN

    def test_no_status_and_no_error_is_down(self):
        assert classify_check(None, None, None, 200, 1000).result == Result.DOWN

    def test_slow_response_is_slow(self):
        c = classify_check(200, 2500, None, 200, slow_threshold_ms=1000)
        assert c.result == Result.SLOW and "2500" in c.reason

    def test_exactly_at_limit_is_up(self):
        assert classify_check(200, 1000, None, 200, 1000).result == Result.UP

    def test_slow_wrong_status_is_down_not_slow(self):
        assert classify_check(500, 5000, None, 200, 1000).result == Result.DOWN

    def test_content_error_is_down(self):
        c = classify_check(200, 50, None, 200, 1000, content_error="Required JSON field 'status' is missing")
        assert c.result == Result.DOWN and "status" in c.reason


# ---------------------------------------------------------------- alert rules
def run_sequence(results, threshold=3):
    """Feed a list of results through next_state and collect the events."""
    state, failures, events = "UP", 0, []
    for r in results:
        t = next_state(state, failures, r, threshold)
        state, failures = t.alert_state, t.consecutive_failures
        if t.event:
            events.append(t.event)
    return state, failures, events


D, U, S = Result.DOWN, Result.UP, Result.SLOW


class TestAlertRules:
    def test_one_or_two_failures_do_not_alert(self):
        assert run_sequence([D]) == ("UP", 1, [])
        assert run_sequence([D, D]) == ("UP", 2, [])

    def test_third_consecutive_failure_declares_down_once(self):
        state, failures, events = run_sequence([D, D, D])
        assert state == "DOWN" and failures == 3 and events == [Event.WENT_DOWN]

    def test_only_one_down_alert_while_still_down(self):
        _, failures, events = run_sequence([D] * 10)
        assert events == [Event.WENT_DOWN]
        assert failures == 10

    def test_recovery_alert_on_first_success(self):
        state, failures, events = run_sequence([D, D, D, D, U])
        assert state == "UP" and failures == 0
        assert events == [Event.WENT_DOWN, Event.RECOVERED]

    def test_success_resets_counter_so_intermittent_failures_never_alert(self):
        _, _, events = run_sequence([D, D, U, D, D, U, D, D])
        assert events == []

    def test_no_recovery_alert_if_never_down(self):
        _, _, events = run_sequence([D, D, U])
        assert events == []

    def test_slow_is_not_a_failure(self):
        state, failures, events = run_sequence([S, S, S, S])
        assert state == "UP" and failures == 0 and events == []

    def test_slow_counts_as_recovery(self):
        _, _, events = run_sequence([D, D, D, S])
        assert events == [Event.WENT_DOWN, Event.RECOVERED]

    def test_slow_between_failures_resets_counter(self):
        _, _, events = run_sequence([D, D, S, D, D])
        assert events == []

    def test_second_outage_sends_second_alert(self):
        _, _, events = run_sequence([D, D, D, U, D, D, D, U])
        assert events == [Event.WENT_DOWN, Event.RECOVERED, Event.WENT_DOWN, Event.RECOVERED]

    def test_custom_threshold(self):
        assert run_sequence([D], threshold=1)[2] == [Event.WENT_DOWN]
        assert run_sequence([D, D, D, D], threshold=5)[2] == []

    def test_invalid_threshold(self):
        with pytest.raises(ValueError):
            next_state("UP", 0, D, threshold=0)


class TestRetryRule:
    def test_retry_failed_check_on_healthy_api(self):
        assert should_retry("UP", D, attempt=1, threshold=3)
        assert should_retry("UP", D, attempt=2, threshold=3)

    def test_stop_after_threshold_attempts(self):
        assert not should_retry("UP", D, attempt=3, threshold=3)

    def test_no_retry_on_success_or_slow(self):
        assert not should_retry("UP", U, 1, 3)
        assert not should_retry("UP", S, 1, 3)

    def test_no_retry_when_already_down(self):
        assert not should_retry("DOWN", D, 1, 3)


class TestJsonField:
    def test_field_present(self):
        assert check_json_field('{"status": "ok"}', "status") is None

    def test_nested_field(self):
        assert check_json_field('{"data": {"items": [{"id": 1}]}}', "data.items.0.id") is None

    def test_field_missing(self):
        assert "missing" in check_json_field('{"other": 1}', "status")

    def test_not_json(self):
        assert "not valid JSON" in check_json_field("<html>", "status")

    def test_no_field_configured(self):
        assert check_json_field("anything", None) is None


T0 = datetime(2026, 12, 17, 10, 0)


class TestReminderRule:
    def test_sent_after_the_delay(self):
        assert should_send_reminder("DOWN", T0, None, T0 + timedelta(minutes=60), 60)

    def test_not_before_the_delay(self):
        assert not should_send_reminder("DOWN", T0, None, T0 + timedelta(minutes=59), 60)

    def test_only_once_per_outage(self):
        assert not should_send_reminder("DOWN", T0, T0 + timedelta(hours=1), T0 + timedelta(hours=3), 60)

    def test_off_when_minutes_is_zero(self):
        assert not should_send_reminder("DOWN", T0, None, T0 + timedelta(days=1), 0)

    def test_not_when_api_is_up(self):
        assert not should_send_reminder("UP", T0, None, T0 + timedelta(hours=2), 60)
