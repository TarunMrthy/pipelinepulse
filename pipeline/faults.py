"""Fault injection helpers for Pipeline Pulse drills and demos.

Supported fault names:
- bad_type:      sets temperature to "hot" (triggers TYPE_FAIL)
- null_city:     sets city to None (triggers NULL_FAIL)
- out_of_range:  sets humidity to 140 (triggers RANGE_FAIL)
- stale:         sets observed_at to 5 hours ago (triggers DATA_STALE)
- missing_field: removes temperature key from record (triggers SCHEMA_FAIL)
- anomaly:       sets temperature to an in-range spike (triggers ANOMALY)
- api_down:      clears fetched records to simulate total API outage
"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pipeline.checks import CheckResult, OffendingItem
from pipeline.config import AppConfig
from pipeline.ingest import CityFetchError, IngestionResult

VALID_FAULTS = (
    "bad_type",
    "null_city",
    "out_of_range",
    "stale",
    "missing_field",
    "anomaly",
    "api_down",
)


def build_sample_ingestion(
    config: AppConfig,
    now: Optional[datetime] = None,
) -> IngestionResult:
    """Create realistic baseline records when running offline fault demos."""
    reference_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    observed_at = reference_now - timedelta(minutes=5)

    records: list[dict[str, Any]] = []
    raw_payloads: dict[str, dict[str, Any]] = {}
    for idx, city in enumerate(config.cities):
        temp = 26.0 + idx * 1.5
        humidity = 60 + idx * 2
        records.append(
            {
                "city": city,
                "temperature": temp,
                "humidity": humidity,
                "observed_at": observed_at,
            }
        )
        raw_payloads[city] = {
            "name": city,
            "dt": int(observed_at.timestamp()),
            "main": {"temp": temp, "humidity": humidity},
            "weather": [{"id": 800, "main": "Clear"}],
        }

    return IngestionResult(
        records=records,
        errors=[],
        raw_payloads=raw_payloads,
        duration_ms=25,
    )


def apply_fault(
    fault_name: str,
    ingestion: IngestionResult,
    config: AppConfig,
    now: Optional[datetime] = None,
) -> tuple[IngestionResult, list[dict[str, Any]]]:
    """Return a modified IngestionResult for fault_name plus baseline records.

    Raises ValueError if fault_name is not recognized.
    """
    if fault_name not in VALID_FAULTS:
        raise ValueError(
            f"Unknown fault '{fault_name}'. Expected one of: {', '.join(VALID_FAULTS)}"
        )

    reference_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)

    if fault_name == "api_down":
        simulated = IngestionResult(
            records=[],
            errors=[
                CityFetchError(
                    city=city,
                    error="Simulated API outage (--inject-fault api_down)",
                )
                for city in config.cities
            ],
            raw_payloads={},
            duration_ms=ingestion.duration_ms,
        )
        return simulated, []

    base_ingestion = (
        ingestion if ingestion.records else build_sample_ingestion(config, now=reference_now)
    )
    baseline_records = deepcopy(base_ingestion.records)
    mutated = IngestionResult(
        records=deepcopy(base_ingestion.records),
        errors=list(base_ingestion.errors),
        raw_payloads=deepcopy(base_ingestion.raw_payloads),
        duration_ms=base_ingestion.duration_ms,
    )

    target = mutated.records[0]
    if fault_name == "bad_type":
        target["temperature"] = "hot"
    elif fault_name == "null_city":
        target["city"] = None
    elif fault_name == "out_of_range":
        target["humidity"] = 140
    elif fault_name == "stale":
        target["observed_at"] = reference_now - timedelta(hours=5)
    elif fault_name == "missing_field":
        target.pop("temperature", None)
    elif fault_name == "anomaly":
        current_temp = target.get("temperature")
        if isinstance(current_temp, (int, float)) and not isinstance(current_temp, bool):
            # Stay inside physical bounds [-10, 55] while jumping far past anomaly threshold.
            spike = min(config.checks.temperature_max - 1.0, float(current_temp) + 25.0)
            if abs(spike - float(current_temp)) <= config.checks.anomaly.temp_jump_c:
                spike = max(config.checks.temperature_min + 1.0, float(current_temp) - 25.0)
            target["temperature"] = round(spike, 1)
        else:
            target["temperature"] = 52.0

    return mutated, baseline_records


def evaluate_dry_run_anomaly(
    records: list[dict[str, Any]],
    baseline_records: list[dict[str, Any]],
    config: AppConfig,
) -> CheckResult:
    """Evaluate anomaly thresholds in memory when --inject-fault runs without --write."""
    baseline_by_city = {
        rec.get("city"): rec
        for rec in baseline_records
        if rec.get("city") is not None
    }
    anom = config.checks.anomaly
    offenders: list[OffendingItem] = []
    details: list[str] = []

    for rec in records:
        city = rec.get("city")
        base = baseline_by_city.get(city)
        if not city or not base:
            continue

        temp = rec.get("temperature")
        base_temp = base.get("temperature")
        if (
            isinstance(temp, (int, float))
            and not isinstance(temp, bool)
            and isinstance(base_temp, (int, float))
            and not isinstance(base_temp, bool)
            and abs(float(temp) - float(base_temp)) > anom.temp_jump_c
        ):
            offenders.append(OffendingItem(city=city, field="temperature", value=temp))
            details.append(f"{city} (temp={temp} vs baseline={base_temp})")

        hum = rec.get("humidity")
        base_hum = base.get("humidity")
        if (
            isinstance(hum, (int, float))
            and not isinstance(hum, bool)
            and isinstance(base_hum, (int, float))
            and not isinstance(base_hum, bool)
            and config.checks.humidity_min <= float(hum) <= config.checks.humidity_max
            and abs(float(hum) - float(base_hum)) > anom.humidity_jump_pct
        ):
            offenders.append(OffendingItem(city=city, field="humidity", value=hum))
            details.append(f"{city} (humidity={hum} vs baseline={base_hum})")

    if offenders:
        return CheckResult(
            check_name="anomaly",
            alert_type="ANOMALY",
            result="FAIL",
            detail=f"Dry-run anomaly detected: {', '.join(details)}",
            offenders=offenders,
        )

    return CheckResult(
        check_name="anomaly",
        alert_type="ANOMALY",
        result="PASS",
        detail="No dry-run anomalies detected.",
    )
