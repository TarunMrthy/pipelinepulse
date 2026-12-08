# Stage 2 Walkthrough — Ingestion and Run Recording

In Stage 2, we built the API ingestion layer ([`pipeline/ingest.py`](../../pipeline/ingest.py)) and added run/reading persistence helpers to [`pipeline/db.py`](../../pipeline/db.py).

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`pipeline/ingest.py`](../../pipeline/ingest.py) | Calls OpenWeatherMap Current Weather API (`q=<city>,IN`, `units=metric`, `appid`) for each configured city, converts `dt` (Unix UTC) to a timezone-aware UTC `datetime`, isolates per-city errors, and returns an `IngestionResult` without touching the database. | Service/client class using `java.net.http.HttpClient` + Jackson returning a `Result` DTO |
| [`pipeline/db.py`](../../pipeline/db.py) | Added `insert_pipeline_run`, `update_pipeline_run_rows`, and `insert_weather_readings` using parameterized SQL. | DAO repository methods using JDBC `PreparedStatement` |
| [`tests/test_ingest.py`](../../tests/test_ingest.py) | Unit tests for full success, single-city timeout isolation, total HTTP 401 failure, missing API key, and malformed JSON preservation using a mocked `requests.Session`. | JUnit 5 + Mockito tests mocking `HttpClient` |
| [`tests/test_db.py`](../../tests/test_db.py) | Added unit tests for `insert_pipeline_run`, invalid status validation, `update_pipeline_run_rows`, and `insert_weather_readings`. | JUnit 5 + Mockito DAO tests |

---

## 2. Why We Made Each Design Choice

1. **Fetching (`ingest.py`) never touches the database**:
   Keeping HTTP fetching pure in memory separates I/O concerns cleanly: we can unit-test OpenWeatherMap parsing with zero database mocks, and later in Stage 6 (`faults.py`), we can mutate the fetched list in memory before any DB write or check runs.

2. **One `requests.Session()` reused across all 5 cities**:
   In Python `requests`, calling `requests.get(...)` 5 times opens 5 separate TLS connections. Using `with requests.Session()` (passed via `session=`) reuses the underlying TCP/TLS connection pool—just like reusing a single `HttpClient` instance in Java—and also makes dependency injection trivial in unit tests.

3. **Returning raw `dict` records instead of strict typed dataclasses for readings**:
   Notice `_payload_to_record` deliberately avoids casting `main.temp` to `float()` or filling defaults for missing keys. Why? Because Stage 3's Schema, Type, and Null checks need to inspect the *actual* upstream values (including missing keys, `None`, or `"hot"` from fault injection). Casting prematurely would crash `ingest.py` before our quality checks could log `SCHEMA_FAIL` or `TYPE_FAIL`!

4. **Per-city `try / except` inside `fetch_all_cities`**:
   If Delhi times out, we append a `CityFetchError` and continue fetching Chennai and Kolkata. A transient network hiccup on one city should never throw away valid observations for the other four cities.

5. **`insert_pipeline_run` followed by `update_pipeline_run_rows`**:
   In `pipeline_runs`, `run_id` is the primary key referenced by `quality_log.run_id` and `weather_readings.run_id` (foreign keys). Inserting the `pipeline_runs` row first satisfies the FK constraint before Step 3 logs quality checks, and updating `rows_ingested` after Step 4 records the exact count of rows that passed the type check.

---

## 3. How Data Flows (Stage 2)

```text
  AppConfig (cities, api.base_url, openweather_api_key)
     │
     ▼
  pipeline/ingest.py :: fetch_all_cities(config)
     │  For each city:
     │    GET https://api.openweathermap.org/data/2.5/weather?q=<city>,IN&appid=...&units=metric
     │    - success -> record dict + raw JSON payload
     │    - error   -> CityFetchError(city, error)
     ▼
  IngestionResult(records, errors, raw_payloads, duration_ms)
     │
     ▼  (Step 2 & Step 4 in db.py)
  pipeline/db.py
     ├── insert_pipeline_run(...)       -> pipeline_runs row
     ├── insert_weather_readings(...)   -> weather_readings rows (valid typed rows)
     └── update_pipeline_run_rows(...)  -> final rows_ingested count
```

---

## 4. Five Interview Questions & Short Answers

1. **What happens in your pipeline if one of the 5 cities times out on the OpenWeatherMap API?**
   `fetch_all_cities` catches `(requests.RequestException, ValueError)` inside the per-city loop, records a `CityFetchError(city, error)`, and continues fetching the remaining cities. One failing city never crashes the run.

2. **Why does `ingest.py` convert `dt` using `datetime.fromtimestamp(raw_dt, tz=timezone.utc)`?**
   OpenWeatherMap returns `dt` as a Unix timestamp in UTC seconds. Passing `tz=timezone.utc` creates a timezone-aware `datetime` so PostgreSQL `TIMESTAMPTZ` stores the exact UTC instant regardless of whether the script runs on a laptop in IST (`+05:30`) or an EC2 box in UTC.

3. **Why do you use `%s` placeholders in `psycopg2` instead of Python f-strings?**
   Parameterized queries (`cur.execute(sql, (param1, param2))`) send the SQL template and values separately to PostgreSQL, preventing SQL injection and ensuring proper type escaping—identical to JDBC `PreparedStatement` `?` parameters in Java.

4. **How do you unit-test `fetch_all_cities` without burning real OpenWeatherMap API quota?**
   `fetch_all_cities` accepts an optional `session` parameter (`requests.Session`). In `tests/test_ingest.py`, we pass a `unittest.mock.MagicMock()` whose `.get()` returns controlled fake responses or raises `requests.Timeout` / `HTTPError`.

5. **Why doesn't `fetch_all_cities` raise an exception when `OPENWEATHER_API_KEY` is missing or invalid (HTTP 401)?**
   If ingestion threw an unhandled exception, the run would abort before writing `FAILED` to `pipeline_runs`, logging the failure, or triggering alerts/heartbeat. Returning empty `records` and populated `errors` lets the orchestrator record the failure cleanly.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Simulate a partial city failure in Python**:
   Run this one-liner to see `fetch_all_cities` isolate a timeout on one city while keeping the other city:
   ```powershell
   .venv\Scripts\python.exe -c "from unittest.mock import MagicMock; import requests; from pipeline.config import load_config; from pipeline.ingest import fetch_all_cities; cfg = load_config(); s = MagicMock(); r1 = MagicMock(); r1.json.return_value = {'main': {'temp': 28, 'humidity': 60}, 'dt': 1700000000}; s.get.side_effect = [r1, requests.Timeout('slow'), r1, r1, r1]; res = fetch_all_cities(cfg, session=s) if cfg.openweather_api_key else 'set OPENWEATHER_API_KEY first'; print(res)"
   ```
   *(Tip: pass a temporary key via `$env:OPENWEATHER_API_KEY="dummy"` before running, then `Remove-Item Env:OPENWEATHER_API_KEY`.)*

2. **Exercise 2 — Watch `_payload_to_record` preserve bad data**:
   Run:
   ```powershell
   .venv\Scripts\python.exe -c "from pipeline.ingest import _payload_to_record; print(_payload_to_record('Delhi', {'main': {'temp': 'hot', 'humidity': 70}, 'dt': 'bad'}))"
   ```
   **What you should see**: `{'city': 'Delhi', 'temperature': 'hot', 'humidity': 70, 'observed_at': 'bad'}` — untouched so Stage 3's Type check can catch and log both `'hot'` and `'bad'`.
