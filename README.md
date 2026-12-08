```powershell
@'
# Pipeline Pulse — Automated DataOps Pipeline Health Monitor

**DataOps · Data Engineering · Cloud Infrastructure & Observability**  
**Built by Tarun E — MVJ College of Engineering, Bengaluru (2023–2027)**  

---

## What is Pipeline Pulse?

Most production data pipelines have a single critical point of failure: **they fail silently**. 

An external API changes its response structure unannounced, a sensor returns `"hot"` instead of a numeric float, or a scheduler silently freezes. Data engineers often discover these breakdowns hours or days later—only after corrupted analytics reach reporting tables and business decisions are made on bad data.

**Pipeline Pulse** acts as an in-memory circuit breaker and automated observability layer between untrusted APIs and clean analytics storage.

Telemetry fetched from upstream weather sources is validated against strict structural and physical invariants in memory *before* reaching analytics tables. If an anomaly or outage occurs, Pipeline Pulse catches it, logs the assertion to an audit ledger, suppresses notification storms through a 180-minute throttling engine, alerts on-call engineers via Slack, reflects pipeline SLA health on a live Grafana dashboard, and reports to an external dead-man heartbeat to flag scheduler failures.

---

## Live Telemetry & Repository

* **Monitoring Dashboard:** Grafana live telemetry hosted on AWS EC2 at `http://<ec2-public-ip>:3000`
* **GitHub Repository:** [github.com/TarunMrthy/pipelinepulse](https://github.com/TarunMrthy/pipelinepulse)

---

## The Problem Statement

> *"Data pipelines in production fail silently: a schema changes upstream, a value goes out of range, or an API goes down, and no one knows until a business decision is made on bad data. Teams need automated, always-on pipeline health monitoring with instant alerting so engineers can fix issues before they become business problems."*

Pipeline Pulse solves this by wrapping the data ingestion lifecycle in automated quality contracts, granular assertion logging, state-aware alerting, and infrastructure heartbeat monitoring—the core responsibilities of a DataOps engineer.

---

## Execution Pipeline

Pipeline Pulse runs an automated, deterministic 6-step cycle every hour:

```text
Hourly Ingest → In-Memory Validation → Selective Staging → SQL Pipeline Checks → Throttled Alerting → Watchdog Ping

```

1. **Ingest:** Fetches hourly meteorological telemetry across 5 Indian metros (Bengaluru, Mumbai, Delhi, Chennai, Kolkata) via the OpenWeatherMap API without writing unverified payloads to storage.
2. **Validate (Row-Level):** Evaluates pure, hand-crafted validation checks (Schema, Type, Null, Range, Freshness) in memory.
3. **Stage:** Inserts valid records into `weather_readings`. Rows failing type checks are rejected and isolated in `quality_log`.
4. **Audit (Pipeline-Level):** Executes SQL analytical queries over historical execution records to verify end-to-end SLA freshness and detect persistent failure runs.
5. **Alert & Throttle:** Consolidates incident reports by failure type, checks the database for unsuppressed alerts within a 180-minute sliding window, dispatches Slack notifications, and records suppression state.
6. **Watchdog:** Dispatches an HTTP GET ping to an external watchdog service (Healthchecks.io) to ensure host and scheduler uptime.

---

## Core Features

| # | Feature | Description |
| --- | --- | --- |
| **01** | **In-Memory Circuit Breaker** | Raw data is validated in memory before database insertion, preventing dirty data from polluting production tables. |
| **02** | **Strict Schema Contract** | Asserts the presence of all required columns (`city`, `temperature`, `humidity`, `observed_at`), catching unannounced upstream API changes. |
| **03** | **Non-Boolean Type Guard** | Handles Python's boolean subclass pitfall (`isinstance(True, int) is True`), ensuring boolean flags are never treated as valid numbers. |
| **04** | **Physical Range Checks** | Restricts Indian city temperatures between -10°C and 55°C, and humidity between 0% and 100%. Safely skips rows that fail type validation. |
| **05** | **Observation Freshness SLA** | Verifies that observation timestamps are within the last 2 hours to prevent stale cached data from entering tables. |
| **06** | **2-Hour Pipeline Freshness (SQL)** | Runs an analytical query over `pipeline_runs` to ensure the last successful run occurred within 120 minutes. Handles edge cases where no success exists. |
| **07** | **3-Consecutive Failures Rule (SQL)** | Automatically flags when the last 3 sequential runs have failed, detecting ongoing provider outages or credential expirations. |
| **08** | **Audit-Backed Alert Throttling** | Queries `alert_log` before sending notifications to prevent duplicate Slack messages within a 180-minute window for the same failure type. |
| **09** | **Consolidated Incident Alerts** | Aggregates all affected cities and offending values into a single notification per alert type per run, eliminating notification spam. |
| **10** | **Slack Webhook with Console Fallback** | Dispatches rich JSON payloads to Slack webhooks, falling back to structured console logs if webhooks are unconfigured. |
| **11** | **Dead-Man Heartbeat Watchdog** | Sends an external HTTP ping upon successful run completion; flags host crashes or cron scheduler freezes. |
| **12** | **Partial Outage Resiliency** | Ingestion handles city-level API failures independently; runs succeed if at least 4 of 5 cities return valid data. |
| **13** | **Detailed Quality Audit Log** | Writes every single test assertion (`PASS` / `FAIL`) to `quality_log` for granular observability and auditing. |
| **14** | **Auto-Provisioned Grafana Dashboard** | Dashboard is provisioned via code (`.json` and `.yaml`) with auto-refresh every 5 minutes and no manual UI setup required. |
| **15** | **SLA Telemetry Panels** | Includes Run History, 7-Day Quality Pass Rate, Last Alert Sent, and an SLA Stale-Time gauge that turns red after 120 minutes. |
| **16** | **Automated CI/CD Deployment** | GitHub Actions pipeline runs `flake8` linting and `pytest` mock suites, then deploys updates to AWS EC2 over SSH on pushes to `main`. |

---

## Technology Stack

| Layer | Technology | Reason |
| --- | --- | --- |
| **Pipeline Engine** | Python 3.11 | Clean scripting, robust standard library (`datetime`, `typing`), low runtime overhead. |
| **HTTP Client** | `requests` | Reliable HTTP communication with strict timeout boundaries. |
| **Database** | PostgreSQL 16 (via `psycopg2-binary`) | ACID compliance, native UUIDs, rich timestamp functions, and index-backed audit tables. |
| **Validation Layer** | Pure Hand-Crafted Python | Zero framework bloat (no Great Expectations), transparent logic, and easily explainable code. |
| **Orchestration** | Linux `cron` + Bash (`set -euo pipefail`) | Consumes under 80MB RAM vs 2–4GB for Apache Airflow, ideal for an AWS EC2 `t2.micro` instance. |
| **Containerization** | Docker & Docker Compose | Containerized PostgreSQL and Grafana with volume persistence and automated schema migrations. |
| **Dashboard** | Grafana 10 | Real-time SQL-backed telemetry, declarative JSON provisioning, and auto-refresh capabilities. |
| **Alert Engine** | Slack Webhooks | Instant operational notifications with structured JSON incident payloads. |
| **SRE Heartbeat** | External Ping (Healthchecks.io) | Watches the monitor; catches instances where the EC2 host freezes or cron hangs. |
| **CI/CD** | GitHub Actions | Automated linting (`flake8`), test runner (`pytest`), and automated zero-downtime SSH deployment. |
| **Cloud Runtime** | AWS EC2 (`t2.micro`) | 24/7 reliable cloud host running inside AWS Free Tier. |

---

## Technical Architecture

```text
               [OpenWeatherMap API]
                         │
             (Hourly HTTP GET Request)
                         ▼
┌─────────────────────────────────────────────────────────────┐
│ PIPELINE PULSE ENGINE (AWS EC2 / Python 3.11)               │
│                                                             │
│  [1. Ingest Layer]      ──> Fetch & parse 5 Indian cities   │
│            │                                                │
│  [2. Row-Level Gate]    ──> Pure in-memory check suite:     │
│                             • Schema (Missing keys)         │
│                             • Strict Types (Non-boolean)    │
│                             • Null / Blank Checks           │
│                             • Physical Ranges (-10 to 55°C) │
│                             • Observation Freshness (< 2h)  │
│            │                                                │
│            ├── PASS ──> Staged for weather_readings         │
│            └── FAIL ──> Recorded to quality_log             │
│                                                             │
│  [3. Pipeline-Level]    ──> Analytical SQL checks:          │
│                             • 2-Hour Success Freshness      │
│                             • 3-Consecutive Failure Limit   │
│                                                             │
│  [4. Alert Engine]      ──> Check alert_log (180m throttle) │
│                             Dispatch consolidated Slack msg │
│                                                             │
│  [5. Watchdog Engine]   ──> Ping external heartbeat URL     │
└─────────────────────────────────────────────────────────────┘
             │                                   │
             ▼                                   ▼
   [PostgreSQL 16 DB]                   [Grafana Live Monitor]
   • pipeline_runs                      • Run History Table
   • weather_readings                   • 7-Day Pass Rate Bar
   • quality_log                        • Time Since Last Run
   • alert_log                          • Active Alert Status

```

### Alert Throttling State Machine

```text
Quality / Pipeline Check FAILS
               │
               ▼
Query alert_log for same alert_type
where suppressed = FALSE and sent_at >= NOW() - 180 min
               │
       ┌───────┴───────┐
       ▼               ▼
[Match Found]     [No Match Found]
       │               │
Set suppressed=TRUE    Set suppressed=FALSE
Log to alert_log       Log to alert_log
DO NOT SEND SLACK      SEND SLACK ALERT

```

---

## How to Run

### Local Setup (Docker Compose + Python)

```bash
# 1. Clone the repository
git clone [https://github.com/TarunMrthy/pipelinepulse.git](https://github.com/TarunMrthy/pipelinepulse.git)
cd pipelinepulse

# 2. Configure virtual environment
python -m venv .venv
# On Windows:
.\.venv\Scripts\Activate.ps1
# On Linux/macOS:
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set up environment variables
cp .env.example .env

# 5. Start PostgreSQL and Grafana containers
docker compose up -d

# 6. Run unit tests and style linter
pytest -v
flake8

# 7. Execute pipeline manually
python pipeline/main.py

```

---

## Environment Variables

```bash
# Environment Mode
ENV=development

# OpenWeatherMap API Configuration
OPENWEATHER_API_KEY=your_openweathermap_api_key_here

# PostgreSQL Database Configuration
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_DB=pipeline_pulse
POSTGRES_HOST=localhost
POSTGRES_PORT=5432

# Alerting Engine
SLACK_WEBHOOK_URL=[https://hooks.slack.com/services/YOUR/SLACK/WEBHOOK](https://hooks.slack.com/services/YOUR/SLACK/WEBHOOK)
ALERT_THROTTLE_MINUTES=180

# Heartbeat Monitoring Watchdog (Healthchecks.io or Cronitor)
HEARTBEAT_URL=[https://hc-ping.com/your-uuid-here](https://hc-ping.com/your-uuid-here)

```

---

## Project Structure

```text
pipelinepulse/
├── .github/
│   └── workflows/
│       └── ci.yml                 # GitHub Actions lint, test, and deploy workflow
├── docs/
│   ├── failure_drills.md          # 10 production edge case drills
│   └── walkthrough/
│       ├── stage-1.md             # Foundation & database design walkthrough
│       ├── stage-2.md             # Ingestion & error tolerance walkthrough
│       └── stage-3.md             # Row-level check pure functions walkthrough
├── grafana/
│   ├── dashboards/
│   │   └── pipeline_pulse.json    # Provisioned 4-panel dashboard definition
│   └── provisioning/
│       ├── dashboards/
│       └── datasources/
├── logs/
│   └── pipeline.log               # Append-only execution and telemetry log
├── pipeline/
│   ├── __init__.py
│   ├── alerting.py                # Slack webhook dispatcher with 180-min throttling
│   ├── checks.py                  # Hand-crafted row-level and pipeline-level checks
│   ├── config.py                  # Environment config and threshold constants
│   ├── db.py                      # PostgreSQL connection pool and transaction manager
│   ├── health.py                  # External dead-man heartbeat integration
│   ├── ingest.py                  # Resilient 5-city weather API ingestion
│   └── main.py                    # 8-step pipeline execution flow
├── scripts/
│   ├── run_pipeline.sh            # Production bash execution wrapper
│   └── setup_cron.sh              # Idempotent crontab installer
├── sql/
│   ├── dashboard_queries.sql      # Analytical SQL queries powering Grafana panels
│   └── schema.sql                 # DDL definitions for the 4 core relational tables
├── tests/
│   ├── __init__.py
│   ├── test_alerting.py           # Unit tests for alert dispatcher and throttling
│   ├── test_checks.py             # Unit tests for all 7 quality checks
│   └── test_ingest.py             # Unit tests for API error and partial failure modes
├── .env.example
├── .flake8
├── .gitignore
├── BUILD_LOG.md                   # Real-world engineering log template
├── docker-compose.yml             # PostgreSQL 16 and Grafana orchestration
├── Dockerfile
└── requirements.txt

```

---

## Project Metadata

* **Project Name:** Pipeline Pulse
* **Author:** Tarun E
* **Education:** B.E. Computer Science and Engineering, MVJ College of Engineering, Bengaluru (2023–2027)
* **Domain Focus:** DataOps, Cloud Engineering, Data Analytics
* **Core Stack:** Python 3.11, PostgreSQL 16, Grafana, Docker, Linux Cron, AWS EC2
'@ | Set-Content -Path README.md -Encoding utf8
git add README.md
git commit -m "update README with project overview and setup"
git push origin main

```

```
