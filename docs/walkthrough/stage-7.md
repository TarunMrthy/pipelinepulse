# Stage 7 Walkthrough — `config.yaml` Wiring and Validation

In Stage 7, we audited every module to ensure **zero hardcoded city lists or thresholds**, strengthened validation in [`pipeline/config.py`](../../pipeline/config.py), wired humidity jump detection into dry-run anomaly checks in [`pipeline/faults.py`](../../pipeline/faults.py), and added tests proving that adding a new city in `config.yaml` requires zero Python code changes.

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`config.yaml`](../../config.yaml) | Single source of truth for cities, API endpoint/units, range limits, freshness hours, anomaly thresholds, consecutive failure limit, and throttle window. | `application.yml` |
| [`pipeline/config.py`](../../pipeline/config.py) | Enforces strict schema validation: rejects unknown top-level keys (typos), duplicate cities (case-insensitive), invalid `api.units`, non-finite floats (`NaN`/`Inf`), boolean values masquerading as numbers, out-of-range humidity bounds, and negative `ALERT_THROTTLE_MINUTES`. | Spring Boot `@ConfigurationProperties` + `@Validated` + custom `Validator` |
| [`pipeline/faults.py`](../../pipeline/faults.py) | Wired `humidity_jump_pct` alongside `temp_jump_c` in `evaluate_dry_run_anomaly()` while ignoring out-of-range humidity (`140`) so `out_of_range` and `anomaly` stay distinct. | Configurable fault validator |
| [`tests/test_config.py`](../../tests/test_config.py) | Added tests for duplicate cities, unknown keys, invalid units, negative throttle, and 6-city end-to-end wiring into `fetch_all_cities`. | JUnit 5 `@SpringBootTest` config binding tests |

---

## 2. How Every `config.yaml` Setting Maps to Code

| `config.yaml` Key | Consumed By | Behavior |
| :--- | :--- | :--- |
| `cities`, `country_code` | [`pipeline/ingest.py`](../../pipeline/ingest.py), [`pipeline/faults.py`](../../pipeline/faults.py) | Loops dynamically over `config.cities` (`q=<city>,<country_code>`) |
| `api.base_url`, `api.units`, `api.timeout_seconds` | [`pipeline/ingest.py`](../../pipeline/ingest.py) | Controls HTTP endpoint, metric/imperial units, and timeout |
| `pipeline.min_cities_for_success` | [`pipeline/main.py`](../../pipeline/main.py) | Marks run `SUCCESS` if `>= min_cities_for_success` (default 4 of 5) |
| `checks.temperature_min/max`, `humidity_min/max` | [`pipeline/checks.py`](../../pipeline/checks.py) (`check_range`) | Bounds for `RANGE_FAIL` |
| `checks.data_freshness_hours` | [`pipeline/checks.py`](../../pipeline/checks.py) (`check_data_freshness`) | Threshold for `DATA_STALE` |
| `checks.pipeline_freshness_hours` | [`pipeline/checks.py`](../../pipeline/checks.py) (`check_pipeline_freshness`) | Threshold for `PIPELINE_STALE` |
| `checks.consecutive_failures_threshold` | [`pipeline/checks.py`](../../pipeline/checks.py) (`check_consecutive_failures`) | Threshold for `CONSECUTIVE_FAILURES` |
| `checks.anomaly.*` | [`pipeline/checks.py`](../../pipeline/checks.py) (`check_anomaly`), [`pipeline/db.py`](../../pipeline/db.py), [`pipeline/faults.py`](../../pipeline/faults.py) | Lookback count + temp/humidity deviation & jump thresholds |
| `alerting.throttle_minutes` | [`pipeline/alerting.py`](../../pipeline/alerting.py) | Default throttle window (overridden by `ALERT_THROTTLE_MINUTES` env var) |

---

## 3. Why We Made Each Design Choice

1. **Reject unknown top-level YAML keys (`ALLOWED_TOP_LEVEL_KEYS`)**:
   A silent typo like `check:` instead of `checks:` or `city:` instead of `cities:` is caught immediately at startup instead of falling back to unexpected defaults.

2. **Case-insensitive duplicate city detection**:
   Listing both `"Bengaluru"` and `"bengaluru"` would query OpenWeatherMap twice and skew rolling averages in `weather_readings`. Rejecting case-insensitive duplicates prevents bad config from corrupting analytics.

3. **Keep secrets strictly in `.env`, never in `config.yaml`**:
   `config.yaml` is committed to git and safe to share publicly; `.env` is gitignored and injected at runtime.

---

## 4. Five Interview Questions & Short Answers

1. **How would you add Pune or Hyderabad to Pipeline Pulse?**
   Add `- Hyderabad` under `cities:` in `config.yaml` (and optionally adjust `min_cities_for_success`). No Python or SQL code changes are required.

2. **Why validate `config.yaml` eagerly at startup instead of letting modules read keys lazily?**
   Fail-fast validation surfaces typos, inverted bounds (`temperature_min > temperature_max`), or bad env overrides immediately before opening DB connections or making API calls.

3. **Why reject `NaN` and `Inf` in `_is_real_number`?**
   PyYAML parses `.nan` and `.inf` into Python `float` values, which would break numeric comparisons silently. `math.isfinite()` blocks them.

4. **How does `ALERT_THROTTLE_MINUTES` interact with `config.yaml`?**
   `config.yaml` supplies the default (`180`), while setting the `ALERT_THROTTLE_MINUTES` environment variable overrides it without modifying tracked git files—useful when deploying or testing.

5. **How do you keep secrets out of `config.yaml` while still supporting both local Docker and AWS RDS?**
   `config.yaml` holds only non-secret thresholds; `DATABASE_URL`, `OPENWEATHER_API_KEY`, `SLACK_WEBHOOK_URL`, and `HEARTBEAT_URL` come exclusively from environment variables loaded via `python-dotenv`.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Add a 6th city temporarily and run a dry-run fault check**:
   Temporarily add `  - Hyderabad` to `config.yaml` under `cities:` and run:
   ```powershell
   .venv\Scripts\python.exe -m pipeline.main --inject-fault stale
   ```
   **What you should see**: `checks=6` (or all 6 cities processed automatically), then remove `  - Hyderabad` afterwards if you want the default 5 cities.

2. **Exercise 2 — Trigger the typo guard**:
   ```powershell
   .venv\Scripts\python.exe -c "import tempfile, pathlib; p = pathlib.Path(tempfile.mktemp(suffix='.yaml')); p.write_text(pathlib.Path('config.yaml').read_text() + '\nunknown_key: 1\n'); from pipeline.config import load_config; load_config(p)"
   ```
   **What you should see**: `ConfigError: Unknown top-level config key(s): unknown_key`.
