# Failure Drills & Verification Runbook

This document lists exact reproduction steps and expected outcomes for all 11 failure drills in **Pipeline Pulse**.

> **Safety Note:** Fault-injection commands (`--inject-fault`) default to **dry-run mode** (no database writes). Add `--write` only when you intentionally want to record the fault in PostgreSQL and view it in Grafana.

---

## 1. Wrong API Key (`HTTP 401`)
- **Steps:**
  1. Temporarily set `OPENWEATHER_API_KEY=invalid_key` in `.env` (or environment).
  2. Run `python -m pipeline.main`.
- **Expected Results:**
  - `ingest.py` catches HTTP 401 for all 5 cities without crashing.
  - `pipeline_runs` records `status = 'FAILED'`, `rows_ingested = 0`, and `error_message` containing `401`.
  - Steps 3 & 4 (`run_row_checks`, `weather_readings` insert) are skipped.
  - Steps 5–8 still run (`PIPELINE_STALE` if no recent `SUCCESS`, `CONSECUTIVE_FAILURES` on 3rd failure, heartbeat pinged, one-line summary logged).
  - Process exits `0` (run completed and recorded).

## 2. No Internet / DNS Unreachable
- **Steps:**
  1. Disconnect network (or override `api.base_url` to an unreachable address in a temporary test config).
  2. Run `python -m pipeline.main`.
- **Expected Results:**
  - `ingest.py` catches `requests.RequestException` per city within `api.timeout_seconds` (10s).
  - `pipeline_runs` records `status = 'FAILED'`, `rows_ingested = 0`, and `error_message` describing the connection/timeout error.
  - Steps 3 & 4 skipped; Steps 5–8 run normally.

## 3. Temperature `"hot"` (`bad_type`)
- **Steps:**
  - Dry-run: `python -m pipeline.main --inject-fault bad_type`
  - With DB write: `python -m pipeline.main --inject-fault bad_type --write`
- **Expected Results:**
  - Check 2 (`type`) returns `FAIL` with `alert_type = TYPE_FAIL` naming the offending city and `temperature='hot'`.
  - Check 4 (`range`) **skips** the failed-type row instead of crashing with a Python `TypeError`.
  - When `--write` is passed, the `"hot"` row is **excluded** from `weather_readings` (`rows_ingested = 4` instead of `5`) and described in `quality_log.detail`.
  - One `TYPE_FAIL` alert fires (or logs to console if no Slack webhook).

## 4. Humidity `140` (`out_of_range`)
- **Steps:**
  - `python -m pipeline.main --inject-fault out_of_range` (or add `--write`)
- **Expected Results:**
  - Checks 1–3 (`schema`, `type`, `null`) all `PASS`.
  - Check 4 (`range`) returns `FAIL` with `alert_type = RANGE_FAIL` citing `humidity=140`.
  - `RANGE_FAIL` alert fires with UTC timestamp, `run_id`, city/value, and runbook hint.

## 5. Null City (`null_city`)
- **Steps:**
  - `python -m pipeline.main --inject-fault null_city` (or add `--write`)
- **Expected Results:**
  - Checks 1–2 (`schema`, `type`) `PASS`.
  - Check 3 (`null`) returns `FAIL` with `alert_type = NULL_FAIL`.
  - With `--write`, the row is still insertable into `weather_readings` because `city` is nullable on purpose.
  - `NULL_FAIL` alert fires.

## 6. Missing Column (`missing_field`)
- **Steps:**
  - `python -m pipeline.main --inject-fault missing_field` (removes `temperature` key)
- **Expected Results:**
  - Check 1 (`schema`) returns `FAIL` with `alert_type = SCHEMA_FAIL` citing `<city>.temperature`.
  - Checks 2–4 do not emit duplicate false failures for the missing key.
  - `SCHEMA_FAIL` alert fires.

## 7. `observed_at` 5 Hours Old (`stale`)
- **Steps:**
  - `python -m pipeline.main --inject-fault stale`
- **Expected Results:**
  - Checks 1–4 `PASS`.
  - Check 5 (`data_freshness`) returns `FAIL` with `alert_type = DATA_STALE` citing `5.0h old` (threshold: `2h`).
  - `DATA_STALE` alert fires.

## 8. Anomalous Temperature Spike (`anomaly`)
- **Steps:**
  - Dry-run: `python -m pipeline.main --inject-fault anomaly`
  - With DB (after at least 1 prior reading exists for the city): `python -m pipeline.main --inject-fault anomaly --write`
- **Expected Results:**
  - Injected temperature stays within physical range `[-10, 55]` (e.g., `+25°C` spike capped at `54.0°C`), so `range` returns `PASS`.
  - Check 6 (`anomaly`, SQL `AVG() OVER` + `LAG()` in DB mode or baseline delta in dry-run) returns `FAIL` with `alert_type = ANOMALY`.
  - `ANOMALY` alert fires.

## 9. API Failing 3 Runs in a Row (`CONSECUTIVE_FAILURES`)
- **Steps:**
  1. Ensure the DB is running (`make up`) and simulate 3 consecutive API outages:
     ```bash
     python -m pipeline.main --inject-fault api_down --write
     python -m pipeline.main --inject-fault api_down --write
     python -m pipeline.main --inject-fault api_down --write
     ```
- **Expected Results:**
  - All 3 runs insert `status = 'FAILED'` into `pipeline_runs`.
  - On the **3rd run**, Check 9 (`consecutive_failures`) queries the last 3 runs, sees `['FAILED', 'FAILED', 'FAILED']`, and returns `FAIL`.
  - `CONSECUTIVE_FAILURES` alert fires with the SQL runbook hint.

## 10. Cron Stopped (External Heartbeat Alert)
- **Steps:**
  1. Configure `HEARTBEAT_URL` in `.env` (e.g. Healthchecks.io check with a 1-hour period + 10-minute grace).
  2. Verify at least one healthy run pings `HEARTBEAT_URL`.
  3. Stop cron (`sudo systemctl stop cron` on EC2 or remove the cron entry temporarily) and wait past the grace period.
- **Expected Results:**
  - `main.py` never executes, so internal checks (`PIPELINE_STALE`) cannot run.
  - Because no HTTP GET arrives at `HEARTBEAT_URL` within the grace window, the external monitor alerts you that the scheduler is dead.

## 11. Same Alert Twice Within 180 Minutes (Throttling)
- **Steps:**
  1. Run two consecutive failing runs with `--write` within `ALERT_THROTTLE_MINUTES` (default `180`):
     ```bash
     python -m pipeline.main --inject-fault out_of_range --write
     python -m pipeline.main --inject-fault out_of_range --write
     ```
  2. Inspect `alert_log` in Postgres:
     ```sql
     SELECT run_id, alert_type, channel, sent_at, suppressed
     FROM alert_log
     ORDER BY sent_at DESC
     LIMIT 5;
     ```
- **Expected Results:**
  - **1st run**: Slack/console alert **sent**; `alert_log` row has `suppressed = FALSE`.
  - **2nd run**: `has_recent_unsuppressed_alert` returns `True`; Slack/console send is skipped; `alert_log` records a row with `suppressed = TRUE`.
