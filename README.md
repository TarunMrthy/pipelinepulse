# Pipeline Pulse

![CI](https://github.com/TarunMrthy/pipelinepulse/actions/workflows/ci.yml/badge.svg)

**An hourly, self-monitoring weather data pipeline that validates its own data with 9 automated checks, alerts via Slack with throttling, visualizes SLA health in Grafana, and is watched by an external heartbeat.**

*Submitted by Tarun E — MVJ College of Engineering, Bengaluru (B.E. CSE, 2023–2027)*

---

## The Problem

Data pipelines rarely fail loudly—they fail **silently**. An upstream API returns `"hot"` instead of `28.5`, timestamps go stale for hours, an API response drops or renames a key, or host `cron` stops running altogether while downstream dashboards keep displaying yesterday's numbers.

**Pipeline Pulse** addresses this with defense in depth: **the pipeline monitors itself, and the monitor is monitored too.**

---

## Architecture

```mermaid
flowchart LR
    Cron["Host Cron (hourly)<br/>scripts/run_pipeline.sh"] -->|runs one-shot container| Main["pipeline/main.py<br/>(8-step orchestrator)"]
    OWM["OpenWeatherMap API v2.5<br/>(5 Indian cities)"] -->|JSON: main.temp, main.humidity, dt| Ingest["pipeline/ingest.py"]
    Ingest --> Main
    Main -->|Steps 3-4: checks 1-5 + type-valid rows| PG[("PostgreSQL 16<br/>pipeline_runs, weather_readings,<br/>quality_log, alert_log,<br/>schema_fingerprints")]
    Main -->|Step 5: SQL checks 6-9| PG
    Main -->|Step 6: throttled FAIL alerts| Slack["Slack Webhook<br/>(or console fallback)"]
    Main -->|Step 7: completion ping| HB["External Heartbeat<br/>(HEARTBEAT_URL)"]
    PG -->|5m auto-refresh SQL| Grafana["Grafana 11.4 (Anonymous Viewer)<br/>4 health panels"]
```

---

## Quick Start

1. **Clone the repository and create `.env`:**
   ```bash
   git clone https://github.com/TarunMrthy/pipelinepulse.git
   cd pipelinepulse
   cp .env.example .env
   ```
   Add your `OPENWEATHER_API_KEY` (and optionally `SLACK_WEBHOOK_URL` and `HEARTBEAT_URL`) in `.env`. Never commit `.env`.

2. **Start PostgreSQL 16 and Grafana:**
   ```bash
   make up
   ```
   - PostgreSQL initializes all 5 tables automatically from [`sql/schema.sql`](sql/schema.sql) and binds only to `127.0.0.1:5432`.
   - Grafana starts at `http://localhost:3000` with anonymous read-only Viewer access enabled.

3. **Run tests, linter, and dry-run fault drills:**
   ```bash
   make test
   make lint
   make demo-faults
   ```

4. **Run the pipeline once inside Docker (or locally with Python 3.11):**
   ```bash
   docker compose --profile pipeline build pipeline
   docker compose run --rm pipeline
   ```

---

## Screenshots (Placeholders)

- **Grafana Health Dashboard** (`http://localhost:3000` — auto-refresh 5m; 4 panels: Minutes Since Last Successful Run, Last Alert Sent, 7-Day Check Pass Rate, Run History):
  `![Grafana Dashboard](docs/screenshots/grafana-dashboard.png)` *(capture after running `make up` and pipeline runs)*
- **Slack Alert with Runbook Hint** (includes `alert_type`, `run_id`, UTC timestamp, affected cities/values, and 1-line "what to check first" hint):
  `![Slack Alert](docs/screenshots/slack-alert.png)` *(capture after running `--inject-fault out_of_range --write` with `SLACK_WEBHOOK_URL`)*

---

## Key Design Decisions

1. **Hand-written checks instead of Great Expectations**: 9 focused, pure-Python and SQL checks in [`pipeline/checks.py`](pipeline/checks.py) keep dependencies small, startup fast on an EC2 `t2.micro`, and every rule easy to explain in an interview.
2. **Host `cron` + one-shot container instead of Airflow**: On a 1 GB RAM `t2.micro`, Airflow's scheduler and webserver exceed memory quickly; a one-shot `docker compose run --rm pipeline` frees all RAM between hourly runs.
3. **Nullable columns in `weather_readings` + Type check before Range check**: `check_type` rejects strings/booleans (explicitly guarding against Python's `bool` subclassing `int`) before `check_range` runs and excludes unparseable rows from `weather_readings` so one bad row never crashes a batch.
4. **SQL `AVG() OVER (ROWS BETWEEN 24 PRECEDING AND 1 PRECEDING)` + `LAG()`**: Excludes the current reading from its own 24-reading baseline so an extreme spike cannot dilute its own average, while `LAG()` catches sudden single-hour jumps.
5. **Throttling logged with `suppressed = TRUE`**: Suppresses duplicate Slack alerts within `ALERT_THROTTLE_MINUTES` (default `180`) while still recording `suppressed = TRUE` in `alert_log` for auditability.
6. **External heartbeat (`HEARTBEAT_URL`)**: Internal SQL checks cannot fire if `cron` stops or the host dies—pinging an external dead-man's-switch detects silent scheduler failure.

---

## Failure Drill Results

All 7 built-in fault modes (`python -m pipeline.main --inject-fault <name>`) and 11 operational drills are documented in [`docs/failure_drills.md`](docs/failure_drills.md). Run `make demo-faults` to verify every fault locally and measure detection latency.

| Fault / Drill | Expected Alert / Outcome | DB Behavior (`--write` vs dry-run) |
| :--- | :--- | :--- |
| `bad_type` (`temperature="hot"`) | `TYPE_FAIL` | Row rejected from `weather_readings`; logged in `quality_log` |
| `null_city` (`city=None`) | `NULL_FAIL` | Allowed into nullable `weather_readings`; logged in `quality_log` |
| `out_of_range` (`humidity=140`) | `RANGE_FAIL` | Logged in `quality_log` and alerted |
| `stale` (`observed_at` 5h old) | `DATA_STALE` | Logged in `quality_log` and alerted |
| `missing_field` (no `temperature`) | `SCHEMA_FAIL` | Logged in `quality_log` without spurious type/null duplicates |
| `anomaly` (+25°C in-range jump) | `ANOMALY` | `RANGE_FAIL` passes; SQL `AVG OVER` / `LAG` flags spike |
| `api_down` / wrong API key | `FAILED` run (`CONSECUTIVE_FAILURES` after 3 runs) | Steps 3–4 skipped; Steps 5–8 still execute |
| Repeat same alert < 180 min | Throttled (no Slack send) | Written to `alert_log` with `suppressed = TRUE` |
| Host cron stopped | External `HEARTBEAT_URL` alert | Detected by external monitor after grace period |

---

## Limitations

- Single-node PostgreSQL container on `t2.micro` has no automated off-instance backups or Multi-AZ failover unless `DATABASE_URL` points to a managed database (e.g., RDS).
- Free-tier OpenWeatherMap API polling runs sequentially per city (ideal for 5–20 cities; larger scale would need async requests and rate-limit backoff).
- Anonymous Grafana `Viewer` is enabled intentionally for public portfolio demos; production deployments with sensitive metrics should disable anonymous access.

---

## What I Would Do Differently

- Point `DATABASE_URL` to managed Amazon RDS PostgreSQL with automated snapshots and use Alembic for versioned schema migrations.
- Add a dead-letter table (`rejected_readings`) storing raw JSON payloads for rows rejected by `TYPE_FAIL`.
- Provision the EC2 instance, Security Group, 2 GB swap, and AWS billing alarm with Terraform instead of manual bootstrap steps.
- Ship container logs to CloudWatch or Grafana Loki for searchable log retention beyond local `logs/pipeline.log`.

---

## Project Structure & Docs

- [`pipeline/`](pipeline/) — `config.py`, `db.py`, `ingest.py`, `checks.py`, `alerting.py`, `health.py`, `faults.py`, `main.py`
- [`sql/`](sql/) — `schema.sql`, `dashboard_queries.sql`
- [`grafana/`](grafana/) — provisioned PostgreSQL datasource and 4-panel dashboard JSON
- [`scripts/`](scripts/) — `run_pipeline.sh`, `setup_cron.sh`, `demo_faults.sh`, `scan_secrets.sh`
- [`docs/`](docs/) — [`DEMO.md`](docs/DEMO.md), [`SECURITY.md`](docs/SECURITY.md), [`failure_drills.md`](docs/failure_drills.md), [`ec2_deploy.md`](docs/ec2_deploy.md), and stage-by-stage [`walkthrough/`](docs/walkthrough/) guides
- [`LICENSE`](LICENSE) — MIT
