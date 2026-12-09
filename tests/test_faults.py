"""Unit tests for pipeline.faults (all 7 fault modes + dry-run anomaly)."""

from datetime import datetime, timedelta, timezone

import pytest

from pipeline import checks, faults
from pipeline.config import (
    AlertingConfig,
    AnomalyConfig,
    ApiConfig,
    AppConfig,
    ChecksConfig,
)
from pipeline.ingest import IngestionResult


def _make_config() -> AppConfig:
    return AppConfig(
        cities=["Bengaluru", "Mumbai", "Delhi", "Chennai", "Kolkata"],
        country_code="IN",
        min_cities_for_success=4,
        api=ApiConfig(
            base_url="https://api.openweathermap.org/data/2.5/weather",
            units="metric",
            timeout_seconds=5,
        ),
        checks=ChecksConfig(
            temperature_min=-10.0,
            temperature_max=55.0,
            humidity_min=0,
            humidity_max=100,
            data_freshness_hours=2,
            pipeline_freshness_hours=2,
            consecutive_failures_threshold=3,
            anomaly=AnomalyConfig(
                lookback_readings=24,
                temp_deviation_c=8.0,
                temp_jump_c=6.0,
                humidity_deviation_pct=30.0,
                humidity_jump_pct=25.0,
            ),
        ),
        alerting=AlertingConfig(throttle_minutes=180),
        database_url="",
        openweather_api_key="",
        slack_webhook_url="",
        heartbeat_url="",
    )


@pytest.mark.parametrize(
    "fault_name,expected_alert",
    [
        ("bad_type", "TYPE_FAIL"),
        ("null_city", "NULL_FAIL"),
        ("out_of_range", "RANGE_FAIL"),
        ("stale", "DATA_STALE"),
        ("missing_field", "SCHEMA_FAIL"),
    ],
)
def test_row_faults_trigger_expected_alert_only(fault_name, expected_alert):
    cfg = _make_config()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    base = faults.build_sample_ingestion(cfg, now=now)

    mutated, _ = faults.apply_fault(fault_name, base, cfg, now=now)
    results, _ = checks.run_row_checks(mutated.records, cfg, now=now)

    failed_alerts = [r.alert_type for r in results if r.result == "FAIL"]
    assert failed_alerts == [expected_alert]


def test_anomaly_fault_triggers_dry_run_anomaly_without_range_fail():
    cfg = _make_config()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    base = faults.build_sample_ingestion(cfg, now=now)

    mutated, baseline = faults.apply_fault("anomaly", base, cfg, now=now)
    row_results, _ = checks.run_row_checks(mutated.records, cfg, now=now)
    anom_result = faults.evaluate_dry_run_anomaly(mutated.records, baseline, cfg)

    assert all(r.result == "PASS" for r in row_results)
    assert anom_result.result == "FAIL"
    assert anom_result.alert_type == "ANOMALY"


def test_api_down_fault_clears_records_and_populates_errors():
    cfg = _make_config()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    base = faults.build_sample_ingestion(cfg, now=now)

    mutated, baseline = faults.apply_fault("api_down", base, cfg, now=now)

    assert mutated.records == []
    assert baseline == []
    assert len(mutated.errors) == len(cfg.cities)


def test_apply_fault_rejects_unknown_fault_name():
    cfg = _make_config()
    empty = IngestionResult(records=[], errors=[], raw_payloads={}, duration_ms=0)
    with pytest.raises(ValueError, match="Unknown fault"):
        faults.apply_fault("unknown_fault", empty, cfg)


def test_stale_fault_sets_five_hours_old():
    cfg = _make_config()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    base = faults.build_sample_ingestion(cfg, now=now)

    mutated, _ = faults.apply_fault("stale", base, cfg, now=now)
    assert mutated.records[0]["observed_at"] == now - timedelta(hours=5)
