# Stage 8 Walkthrough — Grafana Provisioning, Dashboard, and SQL Panels

In Stage 8, we provisioned Grafana entirely from version-controlled files so the dashboard boots automatically with **zero manual UI setup**, backed by the 4 SQL queries in [`sql/dashboard_queries.sql`](../../sql/dashboard_queries.sql).

---

## 1. What Each File Does

| File | Purpose | Java / Ops Equivalent |
| :--- | :--- | :--- |
| [`sql/dashboard_queries.sql`](../../sql/dashboard_queries.sql) | Canonical PostgreSQL queries for all 4 Grafana panels (freshness stat, last alert, 7-day check pass rate, and run history table). | Named reporting SQL queries |
| [`grafana/provisioning/datasources/postgres.yml`](../../grafana/provisioning/datasources/postgres.yml) | Automatically registers the PostgreSQL 16 datasource (`uid: pipeline-pulse-postgres`) on Grafana startup using env vars. | Spring Boot `DataSource` auto-configuration |
| [`grafana/provisioning/dashboards/dashboards.yml`](../../grafana/provisioning/dashboards/dashboards.yml) | Tells Grafana to load dashboard JSON files from `/var/lib/grafana/dashboards`. | Dashboard provider descriptor |
| [`grafana/dashboards/pipeline_pulse.json`](../../grafana/dashboards/pipeline_pulse.json) | Defines the 4-panel dashboard with 5-minute auto-refresh, read-only mode (`editable: false`), and red threshold `>= 120` minutes on pipeline freshness. | Exported dashboard-as-code artifact |
| [`docker-compose.yml`](../../docker-compose.yml) | Mounts provisioning & dashboard files read-only (`:ro`), sets anonymous `Viewer` access, disables sign-up, and sets the default home dashboard. | Infrastructure-as-code container wiring |
| [`tests/test_grafana.py`](../../tests/test_grafana.py) | Validates YAML/JSON syntax, datasource UID matching, 5m refresh, red threshold `120`, and 1-to-1 sync with `sql/dashboard_queries.sql`. | Config/contract verification test |

---

## 2. Why We Made Each Design Choice

1. **Provisioning from files (`editable: false`) instead of clicking in the Grafana UI**:
   If you destroy the Docker volume or redeploy on a fresh EC2 instance, manually clicked dashboards vanish. Provisioning from files guarantees reproducible "Observability as Code" on every `docker compose up -d`.

2. **Explicit `uid: pipeline-pulse-postgres` in datasource + dashboard JSON**:
   Grafana auto-generates random datasource UIDs unless you set one explicitly. Pinning `uid: pipeline-pulse-postgres` ensures every panel binds reliably on first boot.

3. **Anonymous `Viewer` + `GF_USERS_ALLOW_SIGN_UP=false` + `GF_SECURITY_ADMIN_PASSWORD` from env**:
   Recruiters and teammates can view the public dashboard immediately without logging in, while cannot edit panels, run arbitrary SQL editors, or create accounts—and admin access stays protected by `.env`.

4. **`COALESCE(..., 9999)` on "Minutes Since Last Successful Run"**:
   On a brand-new database with zero `SUCCESS` rows, `NOW() - MAX(run_at)` returns `NULL`. Replacing `NULL` with `9999` ensures the panel immediately displays **RED** (`>= 120`) instead of looking misleadingly empty.

5. **`COUNT(*) FILTER (WHERE result = 'PASS')` in the 7-day check pass rate query**:
   PostgreSQL's `FILTER (WHERE ...)` clause is cleaner and easier to read in interviews than `SUM(CASE WHEN result = 'PASS' THEN 1 ELSE 0 END)`.

---

## 3. How Data Flows (Stage 8)

```text
  PostgreSQL 16 (pipeline_runs, quality_log, alert_log)
     ▲
     │  SQL queries every 5m (refresh: "5m")
  Grafana 11.4.0 (port 3000)
     ├── Datasource: grafana/provisioning/datasources/postgres.yml
     ├── Provider:   grafana/provisioning/dashboards/dashboards.yml
     └── Dashboard:  grafana/dashboards/pipeline_pulse.json
            ├── Panel 1: Minutes Since Last Successful Run (Stat, red >= 120)
            ├── Panel 2: Last Alert Sent (Table, suppressed = FALSE)
            ├── Panel 3: 7-Day Check Pass Rate (Bar Chart)
            └── Panel 4: Run History (Table, latest 50 runs)
```

---

## 4. Five Interview Questions & Short Answers

1. **Why provision Grafana from YAML/JSON files instead of configuring it in the web UI?**
   File provisioning makes dashboards version-controlled, code-reviewed, and reproducible across laptops, CI, and fresh EC2 deployments.

2. **How do you make the Grafana dashboard safe to expose publicly for a portfolio demo?**
   Set `GF_AUTH_ANONYMOUS_ENABLED=true` with `GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer`, disable sign-up (`GF_USERS_ALLOW_SIGN_UP=false`), set `editable: false`, and require an env-configured `GF_SECURITY_ADMIN_PASSWORD`.

3. **Why filter `WHERE suppressed = FALSE` in the "Last Alert Sent" panel?**
   Throttled runs write `suppressed = TRUE` rows to `alert_log`. Filtering `suppressed = FALSE` shows when an operator was actually notified on Slack/console.

4. **What happens in Panel 1 ("Minutes Since Last Successful Run") if no `SUCCESS` run exists yet?**
   `COALESCE(..., 9999)` returns `9999`, which exceeds the `120`-minute threshold and turns the panel red immediately.

5. **How can Grafana connect to a managed RDS Postgres later without editing `postgres.yml`?**
   `postgres.yml` interpolates `${POSTGRES_HOST}`, `${POSTGRES_PORT}`, `${POSTGRES_DB}`, `${POSTGRES_USER}`, `${POSTGRES_PASSWORD}`, and `${POSTGRES_SSLMODE}` from `.env` (with `sslmode=require` for RDS).

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Verify Grafana dashboard JSON stays synced with `sql/dashboard_queries.sql`**:
   Run:
   ```powershell
   .venv\Scripts\python.exe -m pytest tests/test_grafana.py -v
   ```
   **What you should see**: All 4 Grafana provisioning/contract tests pass.

2. **Exercise 2 — Inspect the 4 panel SQL queries side by side**:
   Open [sql/dashboard_queries.sql](../../sql/dashboard_queries.sql) and notice how `Panel 1` uses `COALESCE` + `EXTRACT(EPOCH FROM ...)`, `Panel 2` filters `suppressed = FALSE`, `Panel 3` uses `COUNT(*) FILTER (WHERE result = 'PASS')`, and `Panel 4` orders `pipeline_runs` newest-first.
