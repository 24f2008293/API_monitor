# Test results

Command: `pytest -v` · Run on 17-Dec-2026 · Python 3.13.18

**100 passed in 3.47s**

| File | What it covers |
|---|---|
| test_status_logic.py | UP/SLOW/DOWN classification, 3-failure rule, one alert per outage, recovery, SLOW not a failure, retry rule, reminder rule, JSON field check |
| test_validation.py | URL/method/number validation, duplicate-URL normalisation, timeout < interval, header JSON, alert email list |
| test_engine.py | Engine with real DB + fake HTTP: retries, DOWN/RECOVERY emails, downtime, transient failures, manual check, disabled API, outbox email, webhook, slow API not blocking others, test email, per-API recipients, one reminder per outage |
| test_reports.py | Uptime %, avg/max response, incidents, downtime clipping, open incidents, periods, CSV |
| test_migration.py | An old database gets the new columns automatically, keeping its data |
| test_web.py | Login protection, register/edit/toggle/delete, validation errors on form, CSV export, dummy API failure switch, Send test email button, alert emails on the form |

```
tests/test_engine.py::test_healthy_api_records_up_and_no_alert PASSED    [  1%]
tests/test_engine.py::test_failure_is_retried_and_confirmed_after_three_checks PASSED [  2%]
tests/test_engine.py::test_only_one_down_email_while_api_stays_down PASSED [  3%]
tests/test_engine.py::test_recovery_email_includes_downtime PASSED       [  4%]
tests/test_engine.py::test_transient_failure_does_not_alert PASSED       [  5%]
tests/test_engine.py::test_manual_check_makes_one_attempt PASSED         [  6%]
tests/test_engine.py::test_disabled_api_is_skipped_by_scheduler PASSED   [  7%]
tests/test_engine.py::test_required_json_field PASSED                    [  8%]
tests/test_engine.py::test_alert_email_written_to_outbox PASSED          [  9%]
tests/test_engine.py::test_slow_api_does_not_block_others PASSED         [ 10%]
tests/test_engine.py::test_webhook_alert_logged PASSED                   [ 11%]
tests/test_engine.py::test_send_test_email_is_logged PASSED              [ 12%]
tests/test_engine.py::test_failed_test_email_reports_error PASSED        [ 13%]
tests/test_engine.py::test_per_api_recipients_used_for_alerts PASSED     [ 14%]
tests/test_engine.py::test_default_recipients_when_api_has_none PASSED   [ 15%]
tests/test_engine.py::test_one_reminder_for_long_outage PASSED           [ 16%]
tests/test_engine.py::test_no_reminder_when_turned_off PASSED            [ 17%]
tests/test_engine.py::test_second_outage_gets_its_own_reminder PASSED    [ 18%]
tests/test_migration.py::test_old_database_gets_new_columns PASSED       [ 19%]
tests/test_reports.py::test_uptime_avg_max PASSED                        [ 20%]
tests/test_reports.py::test_timeouts_excluded_from_response_times PASSED [ 21%]
tests/test_reports.py::test_no_checks_gives_no_uptime PASSED             [ 22%]
tests/test_reports.py::test_incident_count_and_downtime PASSED           [ 23%]
tests/test_reports.py::test_open_incident_counts_until_now PASSED        [ 24%]
tests/test_reports.py::test_downtime_clipped_to_period PASSED            [ 25%]
tests/test_reports.py::test_make_daily_periods PASSED                    [ 26%]
tests/test_reports.py::test_make_weekly_periods_clipped PASSED           [ 27%]
tests/test_reports.py::test_bad_range_rejected PASSED                    [ 28%]
tests/test_reports.py::test_csv_export PASSED                            [ 29%]
tests/test_status_logic.py::TestClassifyCheck::test_expected_status_fast_is_up PASSED [ 30%]
tests/test_status_logic.py::TestClassifyCheck::test_wrong_status_is_down PASSED [ 31%]
tests/test_status_logic.py::TestClassifyCheck::test_unexpected_success_code_is_down PASSED [ 32%]
tests/test_status_logic.py::TestClassifyCheck::test_custom_expected_status PASSED [ 33%]
tests/test_status_logic.py::TestClassifyCheck::test_timeout_is_down PASSED [ 34%]
tests/test_status_logic.py::TestClassifyCheck::test_connection_error_is_down PASSED [ 35%]
tests/test_status_logic.py::TestClassifyCheck::test_no_status_and_no_error_is_down PASSED [ 36%]
tests/test_status_logic.py::TestClassifyCheck::test_slow_response_is_slow PASSED [ 37%]
tests/test_status_logic.py::TestClassifyCheck::test_exactly_at_limit_is_up PASSED [ 38%]
tests/test_status_logic.py::TestClassifyCheck::test_slow_wrong_status_is_down_not_slow PASSED [ 39%]
tests/test_status_logic.py::TestClassifyCheck::test_content_error_is_down PASSED [ 40%]
tests/test_status_logic.py::TestAlertRules::test_one_or_two_failures_do_not_alert PASSED [ 41%]
tests/test_status_logic.py::TestAlertRules::test_third_consecutive_failure_declares_down_once PASSED [ 42%]
tests/test_status_logic.py::TestAlertRules::test_only_one_down_alert_while_still_down PASSED [ 43%]
tests/test_status_logic.py::TestAlertRules::test_recovery_alert_on_first_success PASSED [ 44%]
tests/test_status_logic.py::TestAlertRules::test_success_resets_counter_so_intermittent_failures_never_alert PASSED [ 45%]
tests/test_status_logic.py::TestAlertRules::test_no_recovery_alert_if_never_down PASSED [ 46%]
tests/test_status_logic.py::TestAlertRules::test_slow_is_not_a_failure PASSED [ 47%]
tests/test_status_logic.py::TestAlertRules::test_slow_counts_as_recovery PASSED [ 48%]
tests/test_status_logic.py::TestAlertRules::test_slow_between_failures_resets_counter PASSED [ 49%]
tests/test_status_logic.py::TestAlertRules::test_second_outage_sends_second_alert PASSED [ 50%]
tests/test_status_logic.py::TestAlertRules::test_custom_threshold PASSED [ 51%]
tests/test_status_logic.py::TestAlertRules::test_invalid_threshold PASSED [ 52%]
tests/test_status_logic.py::TestRetryRule::test_retry_failed_check_on_healthy_api PASSED [ 53%]
tests/test_status_logic.py::TestRetryRule::test_stop_after_threshold_attempts PASSED [ 54%]
tests/test_status_logic.py::TestRetryRule::test_no_retry_on_success_or_slow PASSED [ 55%]
tests/test_status_logic.py::TestRetryRule::test_no_retry_when_already_down PASSED [ 56%]
tests/test_status_logic.py::TestJsonField::test_field_present PASSED     [ 57%]
tests/test_status_logic.py::TestJsonField::test_nested_field PASSED      [ 58%]
tests/test_status_logic.py::TestJsonField::test_field_missing PASSED     [ 59%]
tests/test_status_logic.py::TestJsonField::test_not_json PASSED          [ 60%]
tests/test_status_logic.py::TestJsonField::test_no_field_configured PASSED [ 61%]
tests/test_status_logic.py::TestReminderRule::test_sent_after_the_delay PASSED [ 62%]
tests/test_status_logic.py::TestReminderRule::test_not_before_the_delay PASSED [ 63%]
tests/test_status_logic.py::TestReminderRule::test_only_once_per_outage PASSED [ 64%]
tests/test_status_logic.py::TestReminderRule::test_off_when_minutes_is_zero PASSED [ 65%]
tests/test_status_logic.py::TestReminderRule::test_not_when_api_is_up PASSED [ 66%]
tests/test_validation.py::test_valid_input PASSED                        [ 67%]
tests/test_validation.py::test_defaults_interval_is_five_minutes PASSED  [ 68%]
tests/test_validation.py::test_invalid_urls_rejected[ftp://example.com] PASSED [ 69%]
tests/test_validation.py::test_invalid_urls_rejected[example.com/api] PASSED [ 70%]
tests/test_validation.py::test_invalid_urls_rejected[http://] PASSED     [ 71%]
tests/test_validation.py::test_invalid_urls_rejected[not a url] PASSED   [ 72%]
tests/test_validation.py::test_invalid_urls_rejected[http://host:99999/x] PASSED [ 73%]
tests/test_validation.py::test_invalid_urls_rejected[] PASSED            [ 74%]
tests/test_validation.py::test_url_normalised_for_duplicate_detection PASSED [ 75%]
tests/test_validation.py::test_method_uppercased_and_restricted PASSED   [ 76%]
tests/test_validation.py::test_out_of_range_values_rejected[expected_status-99] PASSED [ 77%]
tests/test_validation.py::test_out_of_range_values_rejected[expected_status-600] PASSED [ 78%]
tests/test_validation.py::test_out_of_range_values_rejected[timeout_seconds-0] PASSED [ 79%]
tests/test_validation.py::test_out_of_range_values_rejected[timeout_seconds-61] PASSED [ 80%]
tests/test_validation.py::test_out_of_range_values_rejected[interval_seconds-5] PASSED [ 81%]
tests/test_validation.py::test_out_of_range_values_rejected[slow_threshold_ms-0] PASSED [ 82%]
tests/test_validation.py::test_out_of_range_values_rejected[name-   ] PASSED [ 83%]
tests/test_validation.py::test_timeout_must_be_below_interval PASSED     [ 84%]
tests/test_validation.py::test_headers_must_be_json_object PASSED        [ 85%]
tests/test_validation.py::test_alert_emails_normalised PASSED            [ 86%]
tests/test_validation.py::test_alert_emails_optional PASSED              [ 87%]
tests/test_validation.py::test_invalid_alert_emails_rejected[not-an-email] PASSED [ 88%]
tests/test_validation.py::test_invalid_alert_emails_rejected[a@x.com, b@] PASSED [ 89%]
tests/test_validation.py::test_invalid_alert_emails_rejected[a@@x.com] PASSED [ 90%]
tests/test_validation.py::test_invalid_alert_emails_rejected[a@x] PASSED [ 91%]
tests/test_validation.py::test_too_many_alert_emails_rejected PASSED     [ 92%]
tests/test_web.py::test_pages_require_login PASSED                       [ 93%]
tests/test_web.py::test_wrong_password_rejected PASSED                   [ 94%]
tests/test_web.py::test_register_edit_toggle_delete PASSED               [ 95%]
tests/test_web.py::test_invalid_registration_shows_errors PASSED         [ 96%]
tests/test_web.py::test_csv_export PASSED                                [ 97%]
tests/test_web.py::test_dummy_api_failure_switch PASSED                  [ 98%]
tests/test_web.py::test_send_test_email_button PASSED                    [ 99%]
tests/test_web.py::test_alert_emails_saved_from_form PASSED              [100%]
```

## End-to-end demo run (manual)

Real servers (dummy APIs on :8001, monitor on :8000), 15 s interval, 2 s retries:

- Payments set to `error500`: three failed checks 2 s apart, declared DOWN, one email *API Failure Alert - Payments API*
- Products set to `slow` with a 2 s timeout: DOWN (timeout); with a 5 s timeout: SLOW, no alert
- Orders set to `offline`: DOWN with *Connection dropped by server*
- Reset to normal: recovery emails with total downtime
- While Products was hanging, Payments' alert went out about 6 s earlier (checks run in parallel)

## End-to-end run of the new features (17-Dec)

Started the new version on a database created by the previous version, with `REMINDER_AFTER_MINUTES=1`:

- The database upgraded automatically and all 5 APIs and their history were kept
- **Send test email:** TEST email logged and delivered
- Payments set to send alerts to `payments-team@example.com, lead@example.com`, then broken with `error500`. The DOWN, REMINDER (about 1 minute later, sent once) and RECOVERY emails all went to that list, not `ALERT_TO`
