"""Unit tests for row-level quality checks (Checks 1 to 5)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from pipeline.checks import (
    check_anomaly,
    check_consecutive_failures,
    check_data_freshness,
    check_null,
    check_pipeline_freshness,
    check_range,
    check_schema,
    check_schema_drift,
    check_type,
    compute_schema_fingerprint,
    run_history_checks,
    run_row_checks,
)
from pipeline.config import (
    AlertingConfig,
    AnomalyConfig,
    ApiConfig,
    AppConfig,
    ChecksConfig,
)


def _make_config() -> AppConfig:
    """Create a test AppConfig with default threshold values."""
    return AppConfig(
        cities=["Bengaluru", "Mumbai"],
        country_code="IN",
        min_cities_for_success=1,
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


def _valid_row(now: datetime, city: str = "Bengaluru") -> dict:
    return {
        "city": city,
        "temperature": 27.5,
        "humidity": 65,
        "observed_at": now - timedelta(minutes=10),
    }


def test_check_schema_passes():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    res = check_schema([_valid_row(now)])
    assert res.result == "PASS"
    assert res.alert_type == "SCHEMA_FAIL"


def test_check_schema_fails_when_field_missing():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    row = _valid_row(now)
    del row["humidity"]

    res = check_schema([row])
    assert res.result == "FAIL"
    assert res.alert_type == "SCHEMA_FAIL"
    assert "Bengaluru.humidity" in res.detail
    assert res.offenders[0].field == "humidity"


def test_check_type_passes():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    res, failed = check_type([_valid_row(now)])
    assert res.result == "PASS"
    assert failed == set()


def test_check_type_fails_on_string_bool_and_bad_timestamp():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    rows = [
        {"city": "Delhi", "temperature": "hot", "humidity": 50, "observed_at": now},
        {"city": "Mumbai", "temperature": True, "humidity": 70, "observed_at": now},
        {"city": "Chennai", "temperature": 30, "humidity": 60, "observed_at": "not-a-date"},
    ]

    res, failed = check_type(rows)
    assert res.result == "FAIL"
    assert res.alert_type == "TYPE_FAIL"
    assert failed == {0, 1, 2}
    assert "Delhi" in res.detail
    assert "Mumbai" in res.detail
    assert "Chennai" in res.detail


def test_check_null_passes():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    res = check_null([_valid_row(now)])
    assert res.result == "PASS"


def test_check_null_fails_on_null_city_or_temperature():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    rows = [
        {"city": None, "temperature": 25.0, "humidity": 55, "observed_at": now},
        {"city": "Kolkata", "temperature": None, "humidity": 80, "observed_at": now},
    ]

    res = check_null(rows)
    assert res.result == "FAIL"
    assert res.alert_type == "NULL_FAIL"
    assert len(res.offenders) == 2


def test_check_range_passes():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    res = check_range([_valid_row(now)], cfg)
    assert res.result == "PASS"


def test_check_range_fails_and_skips_invalid_type_rows():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    rows = [
        {"city": "Delhi", "temperature": "hot", "humidity": 50, "observed_at": now},
        {"city": "Mumbai", "temperature": 32.0, "humidity": 140, "observed_at": now},
    ]

    # Row 0 failed type check and must be skipped by range check
    res = check_range(rows, cfg, skip_indices={0})
    assert res.result == "FAIL"
    assert res.alert_type == "RANGE_FAIL"
    assert len(res.offenders) == 1
    assert res.offenders[0].city == "Mumbai"
    assert res.offenders[0].value == 140


def test_check_data_freshness_passes():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    res = check_data_freshness([_valid_row(now)], cfg, now=now)
    assert res.result == "PASS"


def test_check_data_freshness_fails_when_older_than_window():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    stale_row = {
        "city": "Chennai",
        "temperature": 31.0,
        "humidity": 72,
        "observed_at": now - timedelta(hours=5),
    }

    res = check_data_freshness([stale_row], cfg, now=now)
    assert res.result == "FAIL"
    assert res.alert_type == "DATA_STALE"
    assert "Chennai" in res.detail
    assert "5.0h old" in res.detail


def test_run_row_checks_filters_out_only_type_failures():
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    rows = [
        _valid_row(now, city="Bengaluru"),
        {"city": "Delhi", "temperature": "hot", "humidity": 50, "observed_at": now},
        {"city": "Mumbai", "temperature": 32.0, "humidity": 140, "observed_at": now},
    ]

    results, valid_rows = run_row_checks(rows, cfg, now=now)

    assert len(results) == 5
    assert [r.check_name for r in results] == [
        "schema",
        "type",
        "null",
        "range",
        "data_freshness",
    ]
    assert [r["city"] for r in valid_rows] == ["Bengaluru", "Mumbai"]


def test_check_anomaly_passes(monkeypatch):
    cfg = _make_config()
    monkeypatch.setattr("pipeline.db.query_anomaly_rows", lambda **kwargs: [])

    res = check_anomaly(MagicMock(), "run-1", cfg)
    assert res.result == "PASS"
    assert res.alert_type == "ANOMALY"


def test_check_anomaly_fails_on_flagged_reading(monkeypatch):
    cfg = _make_config()
    monkeypatch.setattr(
        "pipeline.db.query_anomaly_rows",
        lambda **kwargs: [("Delhi", 47.0, 26.5, 27.0, 45, 50.0, 48)],
    )

    res = check_anomaly(MagicMock(), "run-1", cfg)
    assert res.result == "FAIL"
    assert res.alert_type == "ANOMALY"
    assert "Delhi" in res.detail
    assert len(res.offenders) >= 1


def test_check_schema_drift_passes_on_baseline_and_matching(monkeypatch):
    payloads = {"Bengaluru": {"main": {"temp": 25.0, "humidity": 60}, "dt": 1700000000}}
    expected_fp = compute_schema_fingerprint(payloads)

    inserted = []
    monkeypatch.setattr(
        "pipeline.db.insert_schema_fingerprint",
        lambda c, r, fp: inserted.append(fp),
    )

    # First run ever (no previous fingerprint)
    monkeypatch.setattr("pipeline.db.get_latest_schema_fingerprint", lambda c, exclude_run_id: None)
    res1 = check_schema_drift(MagicMock(), "run-1", payloads)
    assert res1.result == "PASS"

    # Matching second run
    monkeypatch.setattr(
        "pipeline.db.get_latest_schema_fingerprint", lambda c, exclude_run_id: expected_fp
    )
    res2 = check_schema_drift(MagicMock(), "run-2", payloads)
    assert res2.result == "PASS"
    assert inserted == [expected_fp, expected_fp]


def test_check_schema_drift_fails_when_keys_change(monkeypatch):
    payloads = {
        "Bengaluru": {"main": {"temp": 25.0, "humidity": 60, "feels_like": 25.5}, "dt": 1700000000}
    }
    monkeypatch.setattr(
        "pipeline.db.get_latest_schema_fingerprint",
        lambda c, exclude_run_id: "dt,main,main.humidity,main.temp",
    )
    monkeypatch.setattr("pipeline.db.insert_schema_fingerprint", lambda c, r, fp: None)

    res = check_schema_drift(MagicMock(), "run-2", payloads)
    assert res.result == "FAIL"
    assert res.alert_type == "SCHEMA_DRIFT"
    assert "main.feels_like" in res.detail


def test_check_pipeline_freshness_passes(monkeypatch):
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    monkeypatch.setattr(
        "pipeline.db.get_last_success_run_at",
        lambda c: now - timedelta(minutes=30),
    )

    res = check_pipeline_freshness(MagicMock(), cfg, now=now)
    assert res.result == "PASS"


def test_check_pipeline_freshness_fails_when_never_succeeded_or_stale(monkeypatch):
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()

    monkeypatch.setattr("pipeline.db.get_last_success_run_at", lambda c: None)
    res_never = check_pipeline_freshness(MagicMock(), cfg, now=now)
    assert res_never.result == "FAIL"
    assert res_never.alert_type == "PIPELINE_STALE"
    assert "No successful" in res_never.detail

    monkeypatch.setattr("pipeline.db.get_last_success_run_at", lambda c: now - timedelta(hours=3))
    res_stale = check_pipeline_freshness(MagicMock(), cfg, now=now)
    assert res_stale.result == "FAIL"
    assert res_stale.alert_type == "PIPELINE_STALE"
    assert "3.0h ago" in res_stale.detail


def test_check_consecutive_failures_passes(monkeypatch):
    cfg = _make_config()
    monkeypatch.setattr(
        "pipeline.db.get_recent_run_statuses", lambda c, limit: ["FAILED", "SUCCESS", "FAILED"]
    )
    res = check_consecutive_failures(MagicMock(), cfg)
    assert res.result == "PASS"


def test_check_consecutive_failures_fails_on_three_failed_runs(monkeypatch):
    cfg = _make_config()
    monkeypatch.setattr(
        "pipeline.db.get_recent_run_statuses", lambda c, limit: ["FAILED", "FAILED", "FAILED"]
    )
    res = check_consecutive_failures(MagicMock(), cfg)
    assert res.result == "FAIL"
    assert res.alert_type == "CONSECUTIVE_FAILURES"


def test_run_history_checks_returns_all_four(monkeypatch):
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    cfg = _make_config()
    monkeypatch.setattr("pipeline.db.query_anomaly_rows", lambda **kwargs: [])
    monkeypatch.setattr("pipeline.db.get_last_success_run_at", lambda c: now)
    monkeypatch.setattr("pipeline.db.get_recent_run_statuses", lambda c, limit: ["SUCCESS"])

    results = run_history_checks(MagicMock(), "run-1", {}, cfg, now=now)
    assert [r.check_name for r in results] == [
        "anomaly",
        "schema_drift",
        "pipeline_freshness",
        "consecutive_failures",
    ]
