# Pipeline Pulse — Automated DataOps Pipeline Health Monitor
DataOps Engineering · Cloud Reliability & Observability
Submitted by Tarun E — MVJ College of Engineering, Bengaluru (2023–2027)

## What is Pipeline Pulse?
Most production data pipelines have a fundamental problem: they fail silently. An upstream API alters its response schema unannounced, a sensor returns `"hot"` instead of a numeric float, or the scheduler silently freezes. Data engineers often discover these breakdowns hours or days later—only after corrupted analytics reach reporting tables and business decisions are made on bad data.

Pipeline Pulse flips this. It acts as an in-memory circuit breaker and automated observability layer between untrusted external data sources and production analytical databases.

Telemetry fetched from upstream weather providers is validated against strict structural and physical invariants in memory before reaching storage. If an anomaly occurs, Pipeline Pulse catches it, logs the assertion to an audit ledger, suppresses notification storms through a 180-minute throttling engine, alerts on-call engineers via Slack, reflects pipeline SLA health on a live Grafana dashboard, and reports to an external dead-man heartbeat to flag scheduler failures.

## Live Demo
https://

## Problem Statement
"Data pipelines in production fail silently: a schema changes upstream, a value goes out of range, or an API goes down, and no one knows until a business decision is made on bad data. Teams need automated, always-on pipeline health monitoring with instant alerting so engineers can fix issues before they become business problems."

Pipeline Pulse addresses this by wrapping the data ingestion lifecycle in automated quality contracts, granular assertion logging, state-aware alerting, and infrastructure heartbeat monitoring—the core responsibilities of a DataOps engineer.

## Solution Overview
Pipeline Pulse uses a six-step pipeline:
Hourly Fetch → In-Memory Validation → Selective Staging → SQL Pipeline Checks → Throttled Alerting → Watchdog Ping

1. Ingest — Fetches hourly weather telemetry across 5 Indian metros (Bengaluru, Mumbai, Delhi, Chennai, Kolkata) via OpenWeatherMap API without writing unverified payloads to storage.
2. Validate — Evaluates pure, hand-crafted validation checks (Schema, Type, Null, Range, Freshness) in memory.
3. Stage — Inserts valid records into `weather_readings`. Rows failing type checks are rejected and isolated in `quality_log`.
4. Audit — Runs SQL queries over historical execution records to verify end-to-end SLA freshness and detect 3 consecutive failures.
5. Alert — Consolidates incident reports by failure type, checks the database for unsuppressed alerts within a 180-minute sliding window, and dispatches Slack notifications.
6. Watchdog — Dispatches an HTTP GET ping to an external watchdog service (Healthchecks.io) to ensure host and scheduler uptime.

## Features
Pipeline Pulse ships 16 features:

| # | Feature | Description |
| :--- | :--- | :--- |
| 01 | In-Memory Circuit Breaker | Raw data is validated in memory before database insertion, preventing dirty data from polluting production tables. |
| 02 | Strict Schema Contract | Asserts the presence of all required columns (`city`, `temperature`, `humidity`, `observed_at`), catching unannounced upstream API changes. |
| 03 | Non-Boolean Type Guard | Handles Python's boolean subclass pitfall (`isinstance(True, int) is True`), ensuring boolean flags are never treated as valid numbers. |
| 04 | Physical Range Checks | Restricts Indian city temperatures between -10°C and 55°C, and humidity between 0% and 100%. Safely skips rows that fail type validation. |
| 05 | Observation Freshness SLA | Verifies that observation timestamps are within the last 2 hours to prevent stale cached data from entering tables. |
| 06 | 2-Hour Pipeline Freshness (SQL) | Runs an analytical query over `pipeline_runs` to ensure the last successful run occurred within 120 minutes. Handles edge cases where no success exists. |
| 07 | 3-Consecutive Failures Rule (SQL) | Automatically flags when the last 3 sequential runs have failed, detecting ongoing provider outages or credential expirations. |
| 08 | Audit-Backed Alert Throttling | Queries `alert_log` before sending notifications to prevent duplicate Slack messages within a 180-minute window for the same failure type. |
| 09 | Consolidated Incident Alerts | Aggregates all affected cities and offending values into a single notification per alert type per run, eliminating notification spam. |
| 10 | Slack Webhook with Console Fallback | Dispatches rich JSON payloads to Slack webhooks, falling back to structured console logs if webhooks are unconfigured. |
| 11 | Dead-Man Heartbeat Watchdog | Sends an external HTTP ping upon successful run completion; flags host crashes or cron scheduler freezes. |
| 12 | Partial Outage Resiliency | Ingestion handles city-level API failures independently; runs succeed if at least 4 of 5 cities return valid data. |
| 13 | Detailed Quality Audit Log | Writes every single test assertion (`PASS` / `FAIL`) to `quality_log` for granular observability and auditing. |
| 14 | Auto-Provisioned Grafana Dashboard | Dashboard is provisioned via code (`.json` and `.yaml`) with auto-refresh every 5 minutes and no manual UI setup required. |
| 15 | SLA Telemetry Panels | Includes Run History, 7-Day Quality Pass Rate, Last Alert Sent, and an SLA Stale-Time gauge that turns red after 120 minutes. |
| 16 | Automated CI/CD Deployment | GitHub Actions pipeline runs `flake8` linting and `pytest` mock suites, then deploys updates to AWS EC2 over SSH on pushes to `main`. |

## Technology Stack

| Layer | Technology | Reason |
| :--- | :--- | :--- |
| Pipeline Engine | Python 3.11 | Clean scripting, robust standard library (`datetime`, `typing`), low runtime overhead |
| HTTP Client | requests | Reliable HTTP communication with strict timeout boundaries |
| Database | PostgreSQL 16 (psycopg2-binary) | ACID compliance, native UUIDs, rich timestamp functions, and index-backed audit tables |
| Validation Layer | Pure Python Functions | Zero framework bloat (no Great Expectations), transparent logic, and easily explainable |
| Orchestration | Linux cron + Bash | Consumes under 80MB RAM vs 2–4GB for Apache Airflow, ideal for an AWS EC2 t2.micro instance |
| Containerization | Docker & Docker Compose | Containerized PostgreSQL and Grafana with volume persistence and automated schema migrations |
| Dashboard | Grafana 10 | Real-time SQL-backed telemetry, declarative JSON provisioning, and auto-refresh capabilities |
| Alert Engine | Slack Webhooks | Instant operational notifications with structured JSON incident payloads |
| SRE Heartbeat | Healthchecks.io | Watches the monitor; catches instances where the EC2 host freezes or cron hangs |
| CI/CD | GitHub Actions | Automated linting (`flake8`), test runner (`pytest`), and automated zero-downtime SSH deployment |
| Cloud Runtime | AWS EC2 (t2.micro) | 24/7 reliable cloud host running inside AWS Free Tier |

## Technical Architecture

┌─────────────────────────────────────────────────────┐
│             Upstream Weather API                    │
│                                                     │
│  OpenWeatherMap API (5 Indian Metros)               │
│  Hourly HTTP GET → In-memory JSON parsing           │
└─────────────────────────────────────────────────────┘
                         ↕
┌─────────────────────────────────────────────────────┐
│          Pipeline Pulse Engine (Python 3.11)        │
│                                                     │
│  Row-Level Checks (Pure Python)                     │
│  → Schema check (city, temp, humidity, observed_at) │
│  → Type check (strictly non-boolean numeric)        │
│  → Null check (no blank critical fields)            │
│  → Range check (-10 to 55°C, 0 to 100%)             │
│  → Data freshness check (< 2 hours)                 │
│                                                     │
│  Pipeline-Level Checks (SQL)                        │
│  → 2-hour pipeline freshness check                  │
│  → 3-consecutive failure detection                  │
│                                                     │
│  Alerting & Watchdog                                │
│  → 180-minute sliding window throttling             │
│  → Consolidated Slack webhook notification          │
│  → Healthchecks.io external dead-man ping           │
└─────────────────────────────────────────────────────┘
                         ↕
┌─────────────────────────────────────────────────────┐
│          Storage & Observability Layer              │
│                                                     │
│  PostgreSQL 16:                                     │
│  • pipeline_runs    (macro execution log)           │
│  • weather_readings (validated business data)       │
│  • quality_log      (granular assertion ledger)     │
│  • alert_log        (notification & throttle state) │
│                                                     │
│  Grafana 10:                                        │
│  • Live 4-panel dashboard with 5-minute auto-refresh│
└─────────────────────────────────────────────────────┘

Alert Throttling Logic:
- Before firing an alert, query alert_log for same alert_type
- If matching unsuppressed alert sent within 180 minutes → record with suppressed = TRUE, skip dispatch
- If no recent alert exists → send consolidated Slack notification, record with suppressed = FALSE

## How to Run

Option 1 — Local Development (Docker Compose + Python)
# Clone the repo
git clone https://github.com/TarunMrthy/pipelinepulse.git
cd pipelinepulse

# Set up virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Configure environment
cp .env.example .env

# Start containers and run pipeline
docker compose up -d
pytest -v
flake8
python pipeline/main.py

Option 2 — Automated Production Run (Linux Cron)
# Install the automated hourly cron job
chmod +x scripts/run_pipeline.sh scripts/setup_cron.sh
./scripts/setup_cron.sh

# Inspect live execution logs
tail -f logs/pipeline.log

## Environment Variables
OPENWEATHER_API_KEY=your_key_here    # Required for OpenWeatherMap API
POSTGRES_USER=postgres               # Database user
POSTGRES_PASSWORD=postgres           # Database password
POSTGRES_DB=pipeline_pulse           # Database name
POSTGRES_HOST=localhost              # Database host
POSTGRES_PORT=5432                   # Database port
SLACK_WEBHOOK_URL=your_webhook_here  # Slack webhook URL for alerts
ALERT_THROTTLE_MINUTES=180           # Alert throttle duration in minutes
HEARTBEAT_URL=your_uuid_here         # Healthchecks.io heartbeat ping URL

## Data & Metric Details

| Component | Details |
| :--- | :--- |
| Data Provider | OpenWeatherMap Current Weather API (`/data/2.5/weather`) |
| Monitored Cities | Bengaluru, Mumbai, Delhi, Chennai, Kolkata |
| Ingestion Frequency | Hourly execution via Linux cron |
| Storage Engine | PostgreSQL 16 with UUID primary keys and timestamp indexing |
| Pass/Fail SLA | 4 of 5 cities must succeed for run-level SUCCESS |
| Freshness SLA | Observation and pipeline timestamps must be <= 2 hours old |

## Security
- All API credentials, database strings, and webhook tokens kept in `.env` and omitted from git
- CI/CD secrets managed via GitHub Actions Secrets and AWS SSM Parameter Store
- All database interactions use parameterized SQL statements to prevent injection
- Defensive bash scripting with `set -euo pipefail` across automation scripts
- Read-only database mounts for Grafana dashboards

## Known Limitations
- OpenWeatherMap free tier allows 60 calls/minute; our hourly cadence of 5 calls stays well within quotas
- Host-level scheduling uses single-node cron rather than distributed orchestrators
- Heartbeat watchdog requires outbound internet access from the host

## Project Structure
pipelinepulse/
├── .github/
│   └── workflows/
│       └── ci.yml
├── docs/
│   ├── failure_drills.md
│   └── walkthrough/
├── grafana/
│   ├── dashboards/
│   └── provisioning/
├── logs/
├── pipeline/
│   ├── __init__.py
│   ├── alerting.py
│   ├── checks.py
│   ├── config.py
│   ├── db.py
│   ├── health.py
│   ├── ingest.py
│   └── main.py
├── scripts/
│   ├── run_pipeline.sh
│   └── setup_cron.sh
├── sql/
│   ├── dashboard_queries.sql
│   └── schema.sql
├── tests/
├── .env.example
├── .flake8
├── .gitignore
├── BUILD_LOG.md
├── docker-compose.yml
├── Dockerfile
└── requirements.txt

## Submission Details

| Field | Value |
| :--- | :--- |
| Project | Pipeline Pulse |
| Track | DataOps / Data Engineering / Observability |
| Submitted by | Tarun E |
| Institution | MVJ College of Engineering, Bengaluru |
| Degree | B.E. Computer Science and Engineering (2023–2027) |
