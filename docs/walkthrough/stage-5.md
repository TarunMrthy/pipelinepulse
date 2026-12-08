# Stage 5 Walkthrough — `main.py`, Scripts, and External Heartbeat

In Stage 5, we wired all pipeline modules together into the 8-step orchestrator ([`pipeline/main.py`](../../pipeline/main.py)), added the dead-man's-switch heartbeat ([`pipeline/health.py`](../../pipeline/health.py)), and created the Linux cron/runner shell scripts ([`scripts/run_pipeline.sh`](../../scripts/run_pipeline.sh), [`scripts/setup_cron.sh`](../../scripts/setup_cron.sh)).

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`pipeline/main.py`](../../pipeline/main.py) | Executes the 8-step run flow: fetch → record run → row checks → insert readings → history checks → alerts → heartbeat → 1-line summary. Exits `1` if config is invalid or DB is unreachable. | Spring Boot `CommandLineRunner` / `main(String[] args)` orchestrator |
| [`pipeline/health.py`](../../pipeline/health.py) | Sends an HTTP GET to `HEARTBEAT_URL` at the end of a completed run with a 5s timeout, swallowing network errors so a down monitor never breaks the pipeline. | Non-fatal `HttpClient` health ping wrapped in `try/catch` |
| [`scripts/run_pipeline.sh`](../../scripts/run_pipeline.sh) | Strict bash wrapper (`set -euo pipefail`) invoked by cron to run the one-shot pipeline container and append UTC-timestamped logs to `logs/pipeline.log`. | Cron wrapper shell script |
| [`scripts/setup_cron.sh`](../../scripts/setup_cron.sh) | Idempotently adds the hourly `0 * * * *` cron entry without creating duplicates if run multiple times. | Idempotent infra setup script |
| [`tests/test_health.py`](../../tests/test_health.py) | Unit tests for empty URL skip, HTTP 200 success, and timeout error swallowing. | JUnit 5 + Mockito HTTP ping tests |
| [`tests/test_main.py`](../../tests/test_main.py) | Unit tests for happy path (8 steps), total API failure (skips Steps 3–4, runs 5–8), and DB-unreachable non-zero exit. | JUnit 5 integration-flow unit tests with mocked dependencies |

---

## 2. Why We Made Each Design Choice

1. **Why monitor the monitor (`HEARTBEAT_URL`)?**
   If Slack alerts only fire when `main.py` runs and fails, **what alerts you when the EC2 instance crashes, Docker stops, or cron is accidentally deleted?** Nobody is running `main.py`, so `CONSECUTIVE_FAILURES` and `PIPELINE_STALE` never even execute! An external dead-man's-switch (e.g., Healthchecks.io) expects a ping every hour and alerts you if a ping is *missing*.

2. **Why skip Steps 3 & 4—but still run Steps 5–8—on total API failure?**
   When OpenWeatherMap returns 0 records (e.g. wrong API key or internet outage), there are no rows to validate or insert into `weather_readings`. Still running Steps 5–8 ensures `PIPELINE_STALE` and `CONSECUTIVE_FAILURES` are evaluated, Slack alerts fire, and the heartbeat pings (confirming the scheduler is alive even though the upstream API is down).

3. **Why wrap Steps 2–6 inside a single `db_session` transaction?**
   Running Steps 2–6 inside `with db.db_session(...)` ensures either all audit rows for the run (`pipeline_runs`, `weather_readings`, `quality_log`, `alert_log`, `schema_fingerprints`) commit cleanly together, or an unexpected DB failure rolls back cleanly and exits with code `1`.

4. **Why `set -euo pipefail` and explicit `PATH` in `scripts/run_pipeline.sh`?**
   `cron` runs with a barebones environment (`PATH=/usr/bin:/bin`, working directory `$HOME`). Explicitly exporting `/usr/local/bin` and resolving `REPO_DIR` from `BASH_SOURCE[0]` ensures `docker compose` and relative files work identically from cron and from an interactive terminal. `set -euo pipefail` guarantees bash fails immediately on unset variables or piped command failures instead of silently continuing.

5. **Idempotent `setup_cron.sh` (`grep -Fq` before appending)**:
   Checking existing crontab entries before appending prevents an operator or deploy script from accidentally installing 5 duplicate hourly jobs on the same server.

---

## 3. How Data Flows (Stage 5)

```text
  host cron (0 * * * *) -> scripts/run_pipeline.sh -> docker compose run --rm pipeline
     │
     ▼
  pipeline/main.py :: run_pipeline(config)
     ├── 1. ingest.fetch_all_cities()        [no DB writes]
     ├── 2. db.insert_pipeline_run()         [SUCCESS or FAILED]
     ├── [if records exist]
     │     ├── 3. checks.run_row_checks()    -> quality_log
     │     └── 4. db.insert_weather_readings() -> weather_readings + update rows_ingested
     ├── 5. checks.run_history_checks()      -> quality_log (+ schema_fingerprints)
     ├── 6. alerting.process_alerts()        -> Slack/console + alert_log
     ├── 7. health.ping_heartbeat()          -> HEARTBEAT_URL (non-fatal)
     └── 8. logger.info("RUN SUMMARY | ...") -> logs/pipeline.log
```

---

## 4. Five Interview Questions & Short Answers

1. **How does Pipeline Pulse solve the "who watches the watcher?" problem?**
   Internal SQL checks (`PIPELINE_STALE`, `CONSECUTIVE_FAILURES`) catch data/API problems while the scheduler is running, and an external dead-man's-switch (`HEARTBEAT_URL`) detects when the scheduler, cron daemon, or host itself stops running.

2. **What happens if `HEARTBEAT_URL` itself is down or times out?**
   `ping_heartbeat()` uses a 5-second timeout inside `try / except requests.RequestException` and logs a warning without raising, so a third-party heartbeat outage never fails an otherwise successful data pipeline run.

3. **What happens if PostgreSQL is unreachable when `main.py` starts Step 2?**
   `db.db_session()` raises `DatabaseError`, `main.py` logs the error with `run_id`, skips the heartbeat ping, and returns exit code `1` so `run_pipeline.sh` records a non-zero exit.

4. **Why use `set -euo pipefail` in bash scripts?**
   `-e` exits on any non-zero command, `-u` errors on undefined variables (preventing accidental `rm -rf /$UNSET_VAR`), and `-o pipefail` ensures a failure before a pipe (`|`) isn't masked by `tee` or `grep` succeeding after it.

5. **Why does `run_pipeline.sh` use `cd "$(dirname "${BASH_SOURCE[0]}")/.."` instead of assuming current directory?**
   Because `cron` executes scripts from the user's home directory (`$HOME`), not the git repository root. Resolving the repo root dynamically makes the script location-independent.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Test heartbeat failure resilience directly**:
   ```powershell
   .venv\Scripts\python.exe -c "from pipeline.health import ping_heartbeat; print('returned:', ping_heartbeat('http://127.0.0.1:59999/dead', timeout_seconds=1))"
   ```
   **What you should see**: `returned: False` with no crash or unhandled exception.

2. **Exercise 2 — Test `main.py --help` CLI parsing**:
   ```powershell
   .venv\Scripts\python.exe -m pipeline.main --help
   ```
   **What you should see**: The `--config` option and clean CLI help output.
