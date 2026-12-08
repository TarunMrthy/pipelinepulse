# Stage 4 Walkthrough — History Checks (6 to 9), Alerting, Throttling, and Runbook Hints

In Stage 4, we added the four historical/SQL checks to [`pipeline/checks.py`](../../pipeline/checks.py), added their SQL queries to [`pipeline/db.py`](../../pipeline/db.py), and built Slack/console alerting with throttling and runbook hints in [`pipeline/alerting.py`](../../pipeline/alerting.py).

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`pipeline/checks.py`](../../pipeline/checks.py) | Added Checks 6–9 (`check_anomaly`, `check_schema_drift`, `check_pipeline_freshness`, `check_consecutive_failures`) + `compute_schema_fingerprint` and `run_history_checks`. | Analytical service calling repository queries and returning `CheckResult` objects |
| [`pipeline/db.py`](../../pipeline/db.py) | Added SQL queries for `AVG() OVER` / `LAG()` anomalies, schema fingerprints, last `SUCCESS` timestamp, recent run statuses, and `alert_log` throttle lookups/inserts. | Spring Data / JDBC DAO methods with window-function SQL |
| [`pipeline/alerting.py`](../../pipeline/alerting.py) | Groups failed checks by `alert_type` (max 1 alert per type per run), checks `alert_log` throttling, sends to Slack (or logs to console), attaches a 1-line `RUNBOOK_HINTS` entry, and records `sent`/`suppressed` in `alert_log`. | Alert dispatcher service + `Map<AlertType, String>` runbook lookup |
| [`tests/test_checks.py`](../../tests/test_checks.py) | Added unit tests (pass + fail) for Checks 6–9 and `run_history_checks`. | JUnit 5 + Mockito service tests |
| [`tests/test_alerting.py`](../../tests/test_alerting.py) | Tests grouping (1 alert per type), Slack POST, throttling suppression, console fallback, and runbook hint coverage for all 9 alert types. | JUnit 5 + Mockito alert tests |
| [`tests/test_db.py`](../../tests/test_db.py) | Added mocked unit tests for the new Stage 4 SQL helpers. | JUnit 5 + Mockito DAO tests |

---

## 2. Why We Made Each Design Choice

1. **`ROWS BETWEEN 24 PRECEDING AND 1 PRECEDING` in `query_anomaly_rows`**:
   Notice we exclude the current row (`1 PRECEDING`) from the `AVG()` window! If Delhi suddenly jumps to `95°C`, including `95°C` inside the average would pull the mean upward and hide smaller anomalies—and filtering `WHERE run_id = %s` in the *outer* `SELECT` (outside the `WITH ranked` CTE) ensures PostgreSQL computes window functions over full city history first, then inspects only the current run's rows.

2. **Both `AVG() OVER` and `LAG()`**:
   `AVG() OVER` catches gradual drift or outliers against the city's 24-reading baseline, while `LAG()` catches sudden single-hour jumps (even if the 24-reading average hasn't built up many rows yet, e.g., on day 1 after 2–3 runs).

3. **Sorted recursive key-path fingerprint for `SCHEMA_DRIFT`**:
   `compute_schema_fingerprint` collects sorted JSON key paths like `dt,main,main.humidity,main.temp,...` across the API payloads and compares against the most recent `SUCCESS` run's fingerprint. Comparing against the previous `SUCCESS` run (instead of a failed run) avoids noisy false alerts after a partial error.

4. **One alert per `alert_type` per run**:
   If 3 cities fail the range check in the same hour, sending 3 separate Slack messages creates alert fatigue. Grouping by `alert_type` emits **one** Slack message listing all affected cities and values, the `run_id`, the UTC timestamp, and the "what to check first" hint.

5. **Recording `suppressed = TRUE` rows in `alert_log`**:
   When an alert is throttled within `ALERT_THROTTLE_MINUTES` (default 180), we don't send it to Slack, *but we still write a row to `alert_log` with `suppressed = TRUE`*. That way, you can audit how noisy a failing check was without spamming on-call engineers, and Grafana/SQL queries can distinguish sent alerts (`suppressed = FALSE`) from suppressed ones.

6. **Console fallback if Slack is unconfigured or unreachable**:
   Missing `SLACK_WEBHOOK_URL` (common in local dev) or a Slack HTTP outage logs the full formatted alert to stdout/logger and never crashes the pipeline.

---

## 3. How Data Flows (Stage 4)

```text
  weather_readings + pipeline_runs + schema_fingerprints (PostgreSQL)
     │
     ▼
  run_history_checks(conn, run_id, raw_payloads, config)
     ├── 6. check_anomaly              (SQL AVG OVER + LAG)   -> ANOMALY
     ├── 7. check_schema_drift         (sorted API key paths) -> SCHEMA_DRIFT
     ├── 8. check_pipeline_freshness   (MAX(run_at) SUCCESS)  -> PIPELINE_STALE
     └── 9. check_consecutive_failures (last N run statuses)  -> CONSECUTIVE_FAILURES
     │
     ▼  (combined with Checks 1-5 results)
  pipeline/alerting.py :: process_alerts(...)
     ├── Group FAILs by alert_type (1 alert per type)
     ├── Query alert_log: unsuppressed within throttle_minutes?
     │     ├── YES -> write alert_log (suppressed=TRUE), skip send
     │     └── NO  -> send Slack POST (or console), attach RUNBOOK_HINTS,
     │                write alert_log (suppressed=FALSE)
```

---

## 4. Five Interview Questions & Short Answers

1. **In your anomaly SQL query, why did you put `WHERE run_id = %s` in the outer query instead of inside the CTE?**
   SQL evaluates `WHERE` *before* window functions (`AVG() OVER`, `LAG()`). If `WHERE run_id = %s` were inside the CTE, PostgreSQL would discard all historical readings before computing the 24-reading average and `LAG`, making every reading have `NULL` history!

2. **Why use `ROWS BETWEEN 24 PRECEDING AND 1 PRECEDING` instead of `24 PRECEDING AND CURRENT ROW`?**
   Excluding the current row (`1 PRECEDING`) prevents an extreme spike in the current reading from inflating its own baseline average.

3. **How do you handle the edge case where the pipeline has never had a `SUCCESS` run yet?**
   `check_pipeline_freshness` checks `SELECT MAX(run_at) FROM pipeline_runs WHERE status = 'SUCCESS'`. When it returns `NULL`, we explicitly fail with `PIPELINE_STALE` ("No successful pipeline run has ever been recorded.") instead of crashing on `None - datetime`.

4. **Why log suppressed alerts to `alert_log` instead of simply returning early?**
   Writing `suppressed = TRUE` gives operators an audit trail of every failure occurrence while keeping Slack clean—and ensures Grafana's "Last Alert Sent" panel can filter `WHERE suppressed = FALSE` to show actual notifications.

5. **How does `RUNBOOK_HINTS` reduce Mean Time to Resolution (MTTR)?**
   Every alert arrives with a concrete log file path (`logs/pipeline.log`), a copy-pasteable PostgreSQL diagnostic query, and the most likely root cause—so whoever sees the Slack message knows what to inspect in seconds instead of guessing.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Inspect the sorted schema fingerprint generated from sample JSON**:
   ```powershell
   .venv\Scripts\python.exe -c "from pipeline.checks import compute_schema_fingerprint; print(compute_schema_fingerprint({'Bengaluru': {'dt': 1700000000, 'main': {'temp': 26, 'humidity': 60}, 'weather': [{'id': 800, 'main': 'Clear'}]}}))"
   ```
   **What you should see**: `dt,main,main.humidity,main.temp,weather,weather[].id,weather[].main`.

2. **Exercise 2 — Preview a formatted Slack alert with its runbook hint**:
   ```powershell
   .venv\Scripts\python.exe -c "from datetime import datetime, timezone; from pipeline.checks import CheckResult, OffendingItem; from pipeline.alerting import format_alert_message; r = CheckResult('range', 'RANGE_FAIL', 'FAIL', 'Out of bounds', [OffendingItem('Mumbai', 'humidity', 140)]); print(format_alert_message('RANGE_FAIL', 'demo-run-1', datetime.now(timezone.utc), [r]))"
   ```
   **What you should see**: The exact Slack/console alert format with `Run ID`, `Run Time (UTC)`, `Affected: Mumbai (humidity=140)`, and `What to check first: ...`.
