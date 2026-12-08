"""Row-level data quality checks (Checks 1 to 5) for Pipeline Pulse.

Each check is a small, pure function that inspects in-memory weather records
and returns a CheckResult describing PASS/FAIL, a human-readable detail message,
and any offending city/field/value entries.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Optional

from pipeline.config import AppConfig

REQUIRED_FIELDS = ("city", "temperature", "humidity", "observed_at")
NON_NULL_FIELDS = ("city", "temperature", "humidity")


@dataclass(frozen=True)
class OffendingItem:
    """Identifies one failing field value for a specific city."""

    city: str
    field: str
    value: Any


@dataclass(frozen=True)
class CheckResult:
    """Standardized output produced by every check in Pipeline Pulse."""

    check_name: str
    alert_type: str
    result: str  # "PASS" or "FAIL"
    detail: str
    offenders: list[OffendingItem] = field(default_factory=list)


def is_number(value: Any) -> bool:
    """Return True if value is a finite int/float, explicitly rejecting booleans."""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def parse_timestamp(value: Any) -> Optional[datetime]:
    """Parse datetime, Unix timestamp, or ISO-8601 string into UTC datetime."""
    if isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def _city_label(row: dict[str, Any], index: int) -> str:
    """Return a readable city label even if city is missing or null."""
    city = row.get("city")
    if isinstance(city, str) and city.strip():
        return city.strip()
    return f"row[{index}]"


def check_schema(rows: list[dict[str, Any]]) -> CheckResult:
    """Check 1: verify city, temperature, humidity, and observed_at keys are present."""
    offenders: list[OffendingItem] = []
    for idx, row in enumerate(rows):
        city = _city_label(row, idx)
        for field_name in REQUIRED_FIELDS:
            if field_name not in row:
                offenders.append(OffendingItem(city=city, field=field_name, value="MISSING"))

    if offenders:
        summary = ", ".join(f"{o.city}.{o.field}" for o in offenders)
        return CheckResult(
            check_name="schema",
            alert_type="SCHEMA_FAIL",
            result="FAIL",
            detail=f"Missing required field(s): {summary}",
            offenders=offenders,
        )

    return CheckResult(
        check_name="schema",
        alert_type="SCHEMA_FAIL",
        result="PASS",
        detail=f"All {len(rows)} row(s) contain required fields.",
    )


def check_type(rows: list[dict[str, Any]]) -> tuple[CheckResult, set[int]]:
    """Check 2: verify numeric temp/humidity (no bools) and parseable observed_at.

    Returns (CheckResult, set_of_failed_row_indices) so downstream checks and
    database insertion can skip/reject rows that failed type validation.
    """
    offenders: list[OffendingItem] = []
    failed_indices: set[int] = set()

    for idx, row in enumerate(rows):
        city = _city_label(row, idx)

        if "temperature" in row and row["temperature"] is not None:
            if not is_number(row["temperature"]):
                failed_indices.add(idx)
                offenders.append(
                    OffendingItem(city=city, field="temperature", value=row["temperature"])
                )

        if "humidity" in row and row["humidity"] is not None:
            if not is_number(row["humidity"]):
                failed_indices.add(idx)
                offenders.append(
                    OffendingItem(city=city, field="humidity", value=row["humidity"])
                )

        if "observed_at" in row:
            if parse_timestamp(row["observed_at"]) is None:
                failed_indices.add(idx)
                offenders.append(
                    OffendingItem(city=city, field="observed_at", value=row["observed_at"])
                )

    if offenders:
        rejected_desc = ", ".join(
            f"{o.city} ({o.field}={o.value!r})" for o in offenders
        )
        return (
            CheckResult(
                check_name="type",
                alert_type="TYPE_FAIL",
                result="FAIL",
                detail=f"Rejected {len(failed_indices)} row(s) with invalid types: {rejected_desc}",
                offenders=offenders,
            ),
            failed_indices,
        )

    return (
        CheckResult(
            check_name="type",
            alert_type="TYPE_FAIL",
            result="PASS",
            detail=f"All {len(rows)} row(s) passed type validation.",
        ),
        failed_indices,
    )


def check_null(rows: list[dict[str, Any]]) -> CheckResult:
    """Check 3: verify city, temperature, and humidity are not null/empty."""
    offenders: list[OffendingItem] = []
    for idx, row in enumerate(rows):
        city = _city_label(row, idx)
        for field_name in NON_NULL_FIELDS:
            if field_name not in row:
                continue
            val = row[field_name]
            is_empty_str = isinstance(val, str) and not val.strip()
            if val is None or is_empty_str:
                offenders.append(OffendingItem(city=city, field=field_name, value=val))

    if offenders:
        summary = ", ".join(f"{o.city}.{o.field}={o.value!r}" for o in offenders)
        return CheckResult(
            check_name="null",
            alert_type="NULL_FAIL",
            result="FAIL",
            detail=f"Null or empty value(s) detected: {summary}",
            offenders=offenders,
        )

    return CheckResult(
        check_name="null",
        alert_type="NULL_FAIL",
        result="PASS",
        detail=f"No null values in {len(rows)} row(s).",
    )


def check_range(
    rows: list[dict[str, Any]],
    config: AppConfig,
    skip_indices: Optional[set[int]] = None,
) -> CheckResult:
    """Check 4: verify temperature and humidity fall within configured bounds.

    Rows in skip_indices (those that failed the type check) are skipped.
    """
    skipped = skip_indices or set()
    offenders: list[OffendingItem] = []
    temp_min = config.checks.temperature_min
    temp_max = config.checks.temperature_max
    hum_min = config.checks.humidity_min
    hum_max = config.checks.humidity_max

    for idx, row in enumerate(rows):
        if idx in skipped:
            continue
        city = _city_label(row, idx)

        temp = row.get("temperature")
        if is_number(temp) and not (temp_min <= float(temp) <= temp_max):
            offenders.append(OffendingItem(city=city, field="temperature", value=temp))

        hum = row.get("humidity")
        if is_number(hum) and not (hum_min <= float(hum) <= hum_max):
            offenders.append(OffendingItem(city=city, field="humidity", value=hum))

    if offenders:
        summary = ", ".join(f"{o.city}.{o.field}={o.value}" for o in offenders)
        return CheckResult(
            check_name="range",
            alert_type="RANGE_FAIL",
            result="FAIL",
            detail=(
                f"Out-of-range value(s) [temp {temp_min}..{temp_max}C, "
                f"humidity {hum_min}..{hum_max}%]: {summary}"
            ),
            offenders=offenders,
        )

    return CheckResult(
        check_name="range",
        alert_type="RANGE_FAIL",
        result="PASS",
        detail=f"All checked rows within range (skipped {len(skipped)} invalid-type row(s)).",
    )


def check_data_freshness(
    rows: list[dict[str, Any]],
    config: AppConfig,
    now: Optional[datetime] = None,
    skip_indices: Optional[set[int]] = None,
) -> CheckResult:
    """Check 5: verify observed_at is within data_freshness_hours of now (UTC)."""
    reference_now = now or datetime.now(timezone.utc)
    max_age = timedelta(hours=config.checks.data_freshness_hours)
    skipped = skip_indices or set()
    offenders: list[OffendingItem] = []

    for idx, row in enumerate(rows):
        if idx in skipped or "observed_at" not in row:
            continue
        observed_dt = parse_timestamp(row["observed_at"])
        if observed_dt is None:
            continue

        age = reference_now - observed_dt
        if age > max_age:
            city = _city_label(row, idx)
            hours_old = round(age.total_seconds() / 3600, 2)
            offenders.append(
                OffendingItem(city=city, field="observed_at", value=f"{hours_old}h old")
            )

    if offenders:
        summary = ", ".join(f"{o.city} ({o.value})" for o in offenders)
        return CheckResult(
            check_name="data_freshness",
            alert_type="DATA_STALE",
            result="FAIL",
            detail=(
                f"Stale observations older than {config.checks.data_freshness_hours}h: {summary}"
            ),
            offenders=offenders,
        )

    return CheckResult(
        check_name="data_freshness",
        alert_type="DATA_STALE",
        result="PASS",
        detail=f"All observations are within {config.checks.data_freshness_hours}h.",
    )


def run_row_checks(
    rows: list[dict[str, Any]],
    config: AppConfig,
    now: Optional[datetime] = None,
) -> tuple[list[CheckResult], list[dict[str, Any]]]:
    """Execute row-level Checks 1 to 5 in order and filter valid typed rows.

    Returns (check_results, rows_passing_type_check).
    """
    schema_res = check_schema(rows)
    type_res, failed_type_indices = check_type(rows)
    null_res = check_null(rows)
    range_res = check_range(rows, config, skip_indices=failed_type_indices)
    freshness_res = check_data_freshness(
        rows, config, now=now, skip_indices=failed_type_indices
    )

    valid_rows = [row for idx, row in enumerate(rows) if idx not in failed_type_indices]
    return [schema_res, type_res, null_res, range_res, freshness_res], valid_rows
