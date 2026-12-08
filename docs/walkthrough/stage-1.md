# Stage 1 Walkthrough — Repo Layout, Schema, Docker Compose, Config, and DB

Welcome to Stage 1 of **Pipeline Pulse**. Because you are strongest in Java and newer to Python, this guide maps Python concepts directly to their Java equivalents so everything feels familiar.

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`sql/schema.sql`](../../sql/schema.sql) | Creates all 5 PostgreSQL tables (`pipeline_runs`, `weather_readings`, `quality_log`, `alert_log`, `schema_fingerprints`) plus indexes. | Flyway/Liquibase initial `V1__schema.sql` migration |
| [`docker-compose.yml`](../../docker-compose.yml) | Runs PostgreSQL 16 and Grafana locally (and on EC2) as containers with healthchecks and persistent volumes. | Local Docker Compose infrastructure for Postgres + monitoring |
| [`config.yaml`](../../config.yaml) | Stores non-secret pipeline settings: cities, API endpoint, quality thresholds, anomaly thresholds, and alert throttle window. | `application.yml` in Spring Boot (without secrets) |
| [`.env.example`](../../.env.example) | Template showing all required/optional environment variables (`DATABASE_URL`, `OPENWEATHER_API_KEY`, etc.) without real keys. | `.env.example` / `application-secrets.properties` template |
| [`pipeline/config.py`](../../pipeline/config.py) | Loads `.env` + `config.yaml`, validates types/ranges, and returns an immutable `AppConfig` dataclass. | `@ConfigurationProperties` + Bean Validation (`@Valid`) |
| [`pipeline/db.py`](../../pipeline/db.py) | Opens PostgreSQL connections via `DATABASE_URL`, provides a transaction context manager (`db_session`), and runs `ping_db` / `init_schema`. | JDBC `DataSource` + `try (Connection conn = ...)` + DAO helper |
| [`requirements.txt`](../../requirements.txt) | Pins Python library versions for reproducible builds. | `pom.xml` `<dependencies>` / `build.gradle` |
| [`.flake8`](../../.flake8) | Configures the `flake8` style/lint checker (max line length 100). | Checkstyle XML config |
| [`.gitignore`](../../.gitignore) | Prevents `.env`, `.venv/`, `__pycache__/`, and `logs/` from ever being committed to git. | `.gitignore` for `.env`, `target/`, `.idea/` |
| [`LICENSE`](../../LICENSE) | Standard MIT open-source license. | `LICENSE` |
| [`BUILD_LOG.md`](../../BUILD_LOG.md) | Empty template for you to track your own debugging notes as you build and operate the project. | Engineering run/dev diary |
| [`tests/test_config.py`](../../tests/test_config.py) | Unit tests for config loading, env fallback, and validation errors. | JUnit 5 tests for config binding |
| [`tests/test_db.py`](../../tests/test_db.py) | Unit tests for DB connection, commit/rollback, ping, and schema init using mocks. | JUnit 5 + Mockito tests for JDBC/DAO layer |

---

## 2. Why We Made Each Design Choice

1. **Nullable columns in `weather_readings`**:
   In a normal app database, you might put `NOT NULL` everywhere. In a **data quality monitoring** pipeline, we deliberately make `city`, `temperature`, `humidity`, and `observed_at` nullable so that rows with unexpected nulls (after passing numeric type checks, or for inspection) do not crash an entire batch with a Postgres constraint error before `quality_log` can record what happened.

2. **Immutable `@dataclass(frozen=True)` in `pipeline/config.py` (like Java `record`)**:
   Instead of passing a raw Python `dict` around (`cfg["checks"]["anomaly"]["temp_deviation_c"]`), `load_config()` validates everything once at startup and returns strongly structured objects (`cfg.checks.anomaly.temp_deviation_c`). `frozen=True` prevents accidental mutation mid-run, just like a Java `record`.

3. **Explicit `not isinstance(value, bool)` check in `_is_real_number`**:
   In Python, `bool` is a subclass of `int` (`isinstance(True, int)` is `True`!). If an upstream JSON bug sends `true` for temperature, naive `isinstance(val, (int, float))` would accept `True` as `1`. Guarding against `bool` avoids a classic Python gotcha.

4. **Plain `psycopg2` instead of an ORM (like SQLAlchemy)**:
   For a small DataOps service with 5 tables and SQL window functions (`AVG() OVER`, `LAG()`), raw parameterized SQL is faster to read, easier to copy-paste directly into `psql` or Grafana, and avoids ORM magic when debugging in an interview.

5. **`DATABASE_URL` with `POSTGRES_*` fallback**:
   Using `DATABASE_URL` follows the 12-Factor App pattern: switching from local Docker Postgres to AWS RDS or Neon requires changing one environment variable and zero Python code.

6. **Postgres bound to `127.0.0.1:5432` in `docker-compose.yml`**:
   Binding `127.0.0.1:5432:5432` instead of `5432:5432` means containers on the Docker network (like Grafana) can still reach `postgres:5432`, and your local machine can connect via `localhost:5432`, but the public internet cannot hit port 5432 on an EC2 host.

7. **Context manager `db_session` (`@contextmanager`)**:
   Python's `with db_session() as conn:` works like Java's `try-with-resources`: it guarantees `conn.commit()` on success, `conn.rollback()` on any exception, and `conn.close()` in `finally`.

---

## 3. How Data Flows (Stage 1 Foundation)

```text
  .env (secrets: DATABASE_URL, API keys)
     +
  config.yaml (cities, thresholds)
     │
     ▼
  pipeline/config.py :: load_config()
     │  validates schema & bounds -> returns frozen AppConfig
     ▼
  pipeline/db.py :: db_session(cfg.database_url)
     │  connects via psycopg2 -> commits or rolls back -> closes
     ▼
  PostgreSQL 16 (initialized by sql/schema.sql)
     ├── pipeline_runs       (run header: status, duration, error)
     ├── weather_readings    (ingested city weather rows)
     ├── quality_log         (PASS/FAIL per check per run)
     ├── alert_log           (Slack/console alerts + suppressed flag)
     └── schema_fingerprints (sorted JSON keys per run)
```

---

## 4. Five Interview Questions & Short Answers

1. **Why did you separate `config.yaml` from `.env` instead of putting everything in one file?**
   Non-secret operational thresholds (`cities`, `temperature_min`, `throttle_minutes`) belong in version control so changes are peer-reviewed and reproducible. Secrets (`OPENWEATHER_API_KEY`, `DATABASE_URL`, `SLACK_WEBHOOK_URL`) stay in `.env` (gitignored) so credentials are never leaked in git history.

2. **Why does `sql/schema.sql` use `TIMESTAMPTZ` instead of `TIMESTAMP`?**
   `TIMESTAMPTZ` (timestamp with time zone) stores instants in UTC internally and preserves timezone semantics across containers, local dev machines in IST (`+05:30`), and OpenWeatherMap Unix UTC timestamps (`dt`). Plain `TIMESTAMP` drops timezone awareness and causes subtle freshness bugs.

3. **Why use `UUID` for `run_id` instead of an auto-incrementing integer?**
   Generating a UUID in Python at the start of a run lets logs, quality checks, alerts, and database rows share the exact same correlation ID immediately—and stays collision-free if you ever migrate databases or run workers concurrently.

4. **Why avoid an ORM like SQLAlchemy here?**
   This project relies on analytical SQL (`AVG() OVER`, `LAG()`, time-window aggregations) and Grafana SQL queries. Keeping plain parameterized SQL in `db.py` and `sql/` makes queries identical across Python, `psql`, and Grafana, with minimal abstraction overhead.

5. **How does `db_session` prevent leaked connections or half-written transactions?**
   It uses Python's `@contextmanager` with `try / except / finally`. If the body finishes normally, it calls `conn.commit()`; if any exception occurs, it calls `conn.rollback()` and re-raises; in all cases `finally` closes the connection—identical in spirit to Java `try-with-resources` plus transaction management.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Break config validation on purpose**:
   - Temporarily edit `config.yaml` and set `humidity_max: 120` (above 100).
   - Run:
     ```powershell
     .venv\Scripts\python.exe -c "from pipeline.config import load_config; load_config()"
     ```
   - **What you should see**: `ConfigError: checks.humidity_min/max must satisfy 0 <= min < max <= 100`.
   - Change `humidity_max` back to `100` afterwards and re-run `pytest` so tests pass.

2. **Exercise 2 — Override alert throttling via environment variable**:
   - Run:
     ```powershell
     $env:ALERT_THROTTLE_MINUTES="45"; .venv\Scripts\python.exe -c "from pipeline.config import load_config; print(load_config().alerting.throttle_minutes)"
     ```
   - **What you should see**: `45` printed instead of `180`, showing how environment variables override `config.yaml` without editing code. Clear it with `Remove-Item Env:ALERT_THROTTLE_MINUTES`.
