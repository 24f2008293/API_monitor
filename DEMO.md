# Demo script (about 10 minutes)

The goal is to show the brief's demo flow: register the APIs → break Payments → alert email → restore it → recovery email → report.

## Before the demo
1. In `.env`, set `RETRY_DELAY_SECONDS=5`. If you want to show a real inbox, also set `EMAIL_MODE=smtp` with working SMTP details. To show the reminder quickly, set `REMINDER_AFTER_MINUTES=1`.
2. Delete `monitor.db` to start clean, then reset the dummies with `python scripts/simulate.py reset`.
3. Start both servers:
   - `uvicorn dummy_apis.app:app --port 8001`
   - `uvicorn monitor.main:app --port 8000`
4. Open three browser tabs: the monitor (http://127.0.0.1:8000), the simulator (http://127.0.0.1:8001/admin) and your inbox (or the `outbox/` folder).

## Steps
1. **Login.** Show that the dashboard redirects to login. Log in.
2. **Register the APIs.** Add *Payments* by hand with the **Add API** form, using a 30-second interval.
   - Show validation: try `ftp://x`, then try a duplicate URL. Both are rejected.
   - Add the other four, or run `python scripts/seed_dummy_apis.py --interval 30` and restart the monitor.
3. **All green.** The dashboard shows five APIs UP with status code, response time and last-checked time, matching the "Expected Output" table. `/api/status` returns the same as JSON.
4. **Break Payments.** On the simulator page, click `error500` for payments.
   - Within about 10 s the dashboard shows Payments **FAILING 1/3**, then **DOWN** with code 500.
   - The other APIs stay UP.
5. **Alert email.** Open the inbox or `outbox/`. There's exactly one email: *API Failure Alert - Payments API*, with Status DOWN, HTTP 500, Internal Server Error and the detected time.
   - Wait one more interval and show that no second email arrives.
6. **Alert log.** The Alert log page shows the email that was sent. Click **Send test email** to show the email settings work.
   - Optional: with `REMINDER_AFTER_MINUTES=1`, leave Payments broken for about a minute to show the one-time **Reminder: API Still Down** email.
   - Optional: edit Payments and set **Alert emails** to another address to show per-API recipients.
7. **Optional: other failures.** Set Orders to `timeout` or `offline` and show the timeout or connection error. Set Login to `slow` and show SLOW, which sends no alert.
8. **Restore.** Click `normal` for payments. On the next check, Payments is UP, and the **recovery email** arrives with the total downtime.
9. **History.** Click Payments to show the response-time chart (red points during the outage), the incident with its downtime, and the check list.
10. **Report.** Open Reports, set today's date, choose Daily, then Weekly. Show uptime %, average and maximum response time, 1 incident and the downtime. Click **Export CSV** and open the file.
11. **Quality.** Run `pytest -v` (100 passing). Show that `.env` is in `.gitignore`, and show the Git log.
