# Stage 6 Walkthrough — Fault Injection (`faults.py`) and `demo_faults.sh`

In Stage 6, we added built-in chaos/fault injection ([`pipeline/faults.py`](../../pipeline/faults.py)), wired `--inject-fault` and `--write` into [`pipeline/main.py`](../../pipeline/main.py), created [`scripts/demo_faults.sh`](../../scripts/demo_faults.sh), and documented all 11 failure drills in [`docs/failure_drills.md`](../failure_drills.md).

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`pipeline/faults.py`](../../pipeline/faults.py) | Implements `apply_fault()` for all 7 faults (`bad_type`, `null_city`, `out_of_range`, `stale`, `missing_field`, `anomaly`, `api_down`), plus offline sample generation and dry-run anomaly evaluation. | Chaos/test-double transformer (`Function<IngestionResult, IngestionResult>`) |
| [`pipeline/main.py`](../../pipeline/main.py) | Added `--inject-fault` and `--write` CLI flags. Without `--write`, fault drills run all checks and alerts in dry-run mode without touching PostgreSQL; with `--write`, they persist to Postgres normally. | CLI `--spring.profiles.active=fault` + `--dry-run` flag |
| [`scripts/demo_faults.sh`](../../scripts/demo_faults.sh) | Executes all 7 fault drills sequentially and prints a table of `Fault | Alert Fired | Detection Time (ms)`. | Integration demo runner script |
| [`docs/failure_drills.md`](../failure_drills.md) | Step-by-step reproduction guide and expected results for all 11 failure scenarios. | Operational GameDay / chaos drill runbook |
| [`tests/test_faults.py`](../../tests/test_faults.py) | Parametrized pytest suite verifying each fault triggers its exact expected alert. | JUnit 5 `@ParameterizedTest` |
| [`tests/test_main.py`](../../tests/test_main.py) | Added unit tests verifying dry-run skips DB writes and `--write` persists while rejecting `bad_type` rows. | JUnit 5 + Mockito CLI integration tests |

---

## 2. Why We Made Each Design Choice

1. **Dry-run by default when `--inject-fault` is passed**:
   You should be able to demo every failure mode in an interview or local terminal **without corrupting your real Grafana metrics or PostgreSQL history**. Requiring an explicit `--write` flag makes fault drills safe by default.

2. **Offline sample baseline when `OPENWEATHER_API_KEY` is absent in dry-run**:
   If a reviewer clones the repo and runs `./scripts/demo_faults.sh` before signing up for an OpenWeatherMap key or starting Postgres, `build_sample_ingestion()` supplies clean synthetic city data (except for `api_down`) so every single check and alert still runs end-to-end! When an API key IS configured, `main.py` fetches real live data first and injects the fault into that real payload.

3. **Keep `anomaly` spike inside physical bounds `[-10, 55]`**:
   If `anomaly` set temperature to `999°C`, Check 4 (`RANGE_FAIL`) would fire too and obscure `ANOMALY`. By capping the spike at `temperature_max - 1.0` (`54.0°C`), `RANGE_FAIL` stays `PASS` and `ANOMALY` fires cleanly on its own.

4. **`detection_ms` measured right from fault application through check + alert completion**:
   Logging `alerts_fired=... detection_ms=...` inside `RUN SUMMARY |` lets `demo_faults.sh` extract accurate sub-second detection timings cleanly without brittle log parsing.

---

## 3. How Data Flows (Stage 6)

```text
  python -m pipeline.main --inject-fault <name> [--write]
     │
     ▼
  Step 1: fetch_all_cities() (or offline baseline if dry-run without API key)
     │
     ▼
  faults.apply_fault(<name>, ingestion, config)
     ├── bad_type      -> temperature = "hot"      -> TYPE_FAIL
     ├── null_city     -> city = None              -> NULL_FAIL
     ├── out_of_range  -> humidity = 140           -> RANGE_FAIL
     ├── stale         -> observed_at = now - 5h   -> DATA_STALE
     ├── missing_field -> pop("temperature")       -> SCHEMA_FAIL
     ├── anomaly       -> temperature spike <= 54C -> ANOMALY
     └── api_down      -> records = []             -> FAILED + skips Steps 3-4
     │
     ├── [--write NOT set] -> in-memory checks + console/Slack alert (NO DB writes)
     └── [--write IS set]  -> full DB transaction (Steps 2-7)
```

---

## 4. Five Interview Questions & Short Answers

1. **Why build fault injection directly into the pipeline CLI instead of only testing failures with unit tests?**
   Unit tests verify code paths in isolation with mocks, whereas `--inject-fault` lets you run live "GameDay" chaos drills against real PostgreSQL, real Slack webhooks, and real Grafana panels in seconds.

2. **Why does `--inject-fault` default to dry-run (no DB writes) unless `--write` is passed?**
   It prevents accidental pollution of production/demo metrics in Grafana while still exercising all check logic, alert formatting, and timing end-to-end.

3. **How do you test `ANOMALY` separately from `RANGE_FAIL`?**
   `apply_fault("anomaly")` computes a sudden jump (`+25°C`) capped inside the valid physical range `[-10, 55]`, so `check_range` passes and only `check_anomaly` triggers.

4. **What happens during `python -m pipeline.main --inject-fault bad_type --write` when inserting into `weather_readings`?**
   The `"hot"` row fails `check_type`, is excluded from `valid_rows`, and only the remaining 4 valid rows are inserted into `weather_readings`—while `quality_log` records the rejected row's details.

5. **How does `demo_faults.sh` prove detection latency?**
   It runs all 7 fault modes sequentially and extracts `alerts_fired` and `detection_ms` from each `RUN SUMMARY |` log line, printing a single summary table.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Run a single fault drill right now (no DB or API key needed)**:
   ```powershell
   .venv\Scripts\python.exe -m pipeline.main --inject-fault bad_type
   ```
   **What you should see**: A `TYPE_FAIL` console alert naming the affected city (`temperature='hot'`), its runbook hint, and `alerts_fired=TYPE_FAIL` in the `RUN SUMMARY` line.

2. **Exercise 2 — Compare `out_of_range` vs `anomaly`**:
   ```powershell
   .venv\Scripts\python.exe -m pipeline.main --inject-fault out_of_range
   .venv\Scripts\python.exe -m pipeline.main --inject-fault anomaly
   ```
   **What you should see**: `out_of_range` fires `RANGE_FAIL` (`humidity=140`), while `anomaly` fires `ANOMALY` without triggering `RANGE_FAIL`.
