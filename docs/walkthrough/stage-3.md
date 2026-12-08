# Stage 3 Walkthrough — Row-Level Quality Checks (Checks 1 to 5)

In Stage 3, we implemented the five in-memory row-level checks in [`pipeline/checks.py`](../../pipeline/checks.py), added `insert_quality_logs` in [`pipeline/db.py`](../../pipeline/db.py), and wrote unit tests covering passing, failing, and edge cases in [`tests/test_checks.py`](../../tests/test_checks.py).

---

## 1. What Each File Does

| File | Purpose | Java Equivalent |
| :--- | :--- | :--- |
| [`pipeline/checks.py`](../../pipeline/checks.py) | Implements Checks 1–5 (`check_schema`, `check_type`, `check_null`, `check_range`, `check_data_freshness`) and `run_row_checks()`, returning `CheckResult` objects + the subset of rows safe to insert into PostgreSQL. | A stateless `Validator` service returning `List<ValidationResult>` records |
| [`pipeline/db.py`](../../pipeline/db.py) | Added `insert_quality_logs()` to persist each `CheckResult` into `quality_log`. | JDBC batch/loop DAO insert into `quality_log` |
| [`tests/test_checks.py`](../../tests/test_checks.py) | Unit tests for each check (1 passing + 1 failing case minimum) plus type-rejection filtering in `run_row_checks()`. | JUnit 5 parameterized / unit tests |
| [`tests/test_db.py`](../../tests/test_db.py) | Added mocked test for `insert_quality_logs()`. | JUnit 5 + Mockito DAO test |

---

## 2. Why We Made Each Design Choice

1. **Order matters — Type check runs before Range check**:
   If `"temperature"` is `"hot"` (a string), running `-10 <= temp <= 55` directly would raise a Python `TypeError` (`'<=' not supported between instances of 'float' and 'str'`). Running `check_type` first produces `failed_type_indices`, which both `check_range` and `check_data_freshness` skip—and which Step 4 excludes from `weather_readings`!

2. **Explicit `isinstance(value, bool)` rejection in `is_number()`**:
   In Python, `bool` inherits from `int` (`isinstance(True, int) == True`, `True == 1`). Rejecting booleans explicitly prevents `True` or `False` from sneaking into numeric columns or range comparisons.

3. **Orthogonal checks (each fault fires its own clean check)**:
   - Missing key (`"humidity"` deleted) triggers **only** `SCHEMA_FAIL` (Checks 2–4 do not fire duplicate errors for an absent key).
   - `None` value (`city: None`) triggers **only** `NULL_FAIL` (not `TYPE_FAIL`), which aligns with `weather_readings` having nullable columns on purpose.
   - Wrong type (`"hot"`, `True`, `"not-a-date"`) triggers `TYPE_FAIL` and excludes that row from `weather_readings` so PostgreSQL never throws an `InvalidTextRepresentation` error.
   - Out-of-bounds number (`humidity: 140`) triggers `RANGE_FAIL`.
   - Old timestamp (`observed_at` 5h ago) triggers `DATA_STALE`.

4. **Injecting `now: Optional[datetime]` into `check_data_freshness()`**:
   Instead of hardcoding `datetime.now(timezone.utc)` inside the check with no override, accepting `now=None` lets unit tests pass a fixed clock (`2026-12-08T12:00:00Z`), making tests deterministic and free of `time.sleep` flakiness (like injecting `java.time.Clock` in Java).

5. **No Great Expectations**:
   Writing 5 focused functions (~15–25 lines each) keeps dependencies tiny, startup fast on an EC2 `t2.micro`, and every validation rule transparent in an interview.

---

## 3. How Data Flows (Stage 3)

```text
  IngestionResult.records (raw dicts in memory)
     │
     ▼
  run_row_checks(records, config, now)
     ├── 1. check_schema         ──► CheckResult("schema", "SCHEMA_FAIL", ...)
     ├── 2. check_type           ──► CheckResult("type", "TYPE_FAIL", ...) + failed_type_indices
     ├── 3. check_null           ──► CheckResult("null", "NULL_FAIL", ...)
     ├── 4. check_range          ──► (skips failed_type_indices) -> CheckResult("range", "RANGE_FAIL", ...)
     └── 5. check_data_freshness ──► (skips failed_type_indices) -> CheckResult("data_freshness", "DATA_STALE", ...)
     │
     ├── All 5 CheckResults ──► db.insert_quality_logs() ──► quality_log table
     └── valid_rows (rows NOT in failed_type_indices) ──► db.insert_weather_readings() ──► weather_readings table
```

---

## 4. Five Interview Questions & Short Answers

1. **Why do you run `check_type` before `check_range`, and why skip type-failed rows during range checking?**
   Comparing a non-numeric value like `"hot"` against `-10.0` would throw a runtime `TypeError` in Python or mask the real root cause. Skipping type-failed rows ensures one bad value triggers a clear `TYPE_FAIL` and gets quarantined before range checks or SQL `INSERT` into `NUMERIC`/`INT` columns.

2. **Why is `isinstance(True, (int, float))` a trap in Python compared to Java?**
   In Java, `boolean` and `int`/`double` are completely separate types. In Python, `bool` subclasses `int` (`True == 1`, `False == 0`), so `isinstance(True, int)` returns `True`. You must explicitly exclude `bool` when validating numbers.

3. **Why does `run_row_checks` filter out only type-failed rows before `weather_readings` insertion, rather than dropping range-failed or stale rows too?**
   A reading with `temperature = 60` (`RANGE_FAIL`) or `observed_at` 5 hours old (`DATA_STALE`) is still a valid SQL `NUMERIC`/`TIMESTAMPTZ` value. Storing it in `weather_readings` (while flagging it in `quality_log`) preserves auditability and lets analysts and Grafana inspect what actually arrived.

4. **How do you make time-based checks like `check_data_freshness` deterministic in tests?**
   `check_data_freshness` takes an optional `now` parameter (defaulting to `datetime.now(timezone.utc)` in production). Unit tests pass a fixed UTC `datetime`, similar to passing a fixed `java.time.Clock` in Java.

5. **What does `math.isfinite()` catch that `isinstance(..., float)` misses?**
   In Python, `float("nan")` and `float("inf")` are valid `float` objects, which would break range comparisons (`NaN <= 55` is `False`) or distort averages in PostgreSQL. `math.isfinite()` rejects `NaN` and `±Inf` as invalid numbers.

---

## 5. Two "Try This" Exercises

1. **Exercise 1 — Test Python's `bool` trap yourself**:
   Run:
   ```powershell
   .venv\Scripts\python.exe -c "from pipeline.checks import is_number; print('isinstance:', isinstance(True, int)); print('is_number:', is_number(True))"
   ```
   **What you should see**: `isinstance: True`, followed by `is_number: False`.

2. **Exercise 2 — Watch `run_row_checks` quarantine `"hot"` while keeping out-of-range rows**:
   Run:
   ```powershell
   .venv\Scripts\python.exe -c "from datetime import datetime, timezone; from pipeline.config import load_config; from pipeline.checks import run_row_checks; now = datetime.now(timezone.utc); rows = [{'city':'Delhi','temperature':'hot','humidity':50,'observed_at':now}, {'city':'Mumbai','temperature':33,'humidity':140,'observed_at':now}]; res, valid = run_row_checks(rows, load_config(), now=now); print([(r.check_name, r.result) for r in res]); print('valid cities:', [r['city'] for r in valid])"
   ```
   **What you should see**: `type` and `range` both `FAIL`, and `valid cities: ['Mumbai']` (Delhi was quarantined because `"hot"` cannot go into a `NUMERIC` column).
