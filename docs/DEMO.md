# Pipeline Pulse — 2-Minute Live Demo Script

Use this script for live interviews, project showcases, or recording a 2-minute walkthrough video.

---

### 0:00 – 0:25 | The Pitch & Architecture
> *"Data pipelines fail silently—an API sends `'hot'` instead of a number, timestamps go stale, or cron quietly dies. I built **Pipeline Pulse**, an hourly weather DataOps pipeline for 5 Indian cities where **the pipeline monitors itself with 9 automated checks, and an external heartbeat monitors the pipeline**."*

Show the Mermaid diagram in [`README.md`](../README.md) and point to `config.yaml`:
- Adding a 6th city (e.g., `Hyderabad`) is a 1-line YAML change with zero Python edits.

---

### 0:25 – 0:55 | Show the Code Simplicity & Tests
Run:
```bash
make test
make lint
```
> *"No Airflow or heavy frameworks—just clean Python 3.11 modules, plain parameterized SQL in `psycopg2`, and 70+ fast unit tests using mocks so CI runs in under 2 seconds."*

---

### 0:55 – 1:30 | Run Live Fault Injection (`make demo-faults`)
Run:
```bash
make demo-faults
```
> *"I built fault injection directly into the CLI (`--inject-fault`) in dry-run mode so I can test detection without polluting production tables. Here all 7 fault modes—`bad_type`, `null_city`, `out_of_range`, `stale`, `missing_field`, `anomaly`, and `api_down`—fire their exact alert types in milliseconds, complete with a one-line 'what to check first' SQL runbook hint."*

*(Optional if Docker is running)*: run one persisted fault and show throttling:
```bash
python -m pipeline.main --inject-fault out_of_range --write
python -m pipeline.main --inject-fault out_of_range --write
```
> *"Notice the first run sends the alert (`suppressed = FALSE`), and the second run within 180 minutes suppresses it (`suppressed = TRUE`) in `alert_log` so on-call engineers don't get spammed."*

---

### 1:30 – 2:00 | Grafana Dashboard & Dead-Man's-Switch Heartbeat
Open `http://localhost:3000` (anonymous Viewer, auto-refreshes every 5 minutes):
- Point out the 4 provisioned panels: **Minutes Since Last Successful Run** (turns red above 120m), **Last Alert Sent**, **7-Day Check Pass Rate**, and **Run History**.
- End with:
  > *"Finally, `health.py` pings `HEARTBEAT_URL` after every completed run—so if the EC2 host or cron ever stops, the external heartbeat catches the silent failure that internal checks can't."*
