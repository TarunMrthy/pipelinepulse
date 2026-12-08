"""Unit tests for row-level quality checks (Checks 1 to 5)."""

from datetime import datetime, timedelta, timezone

from pipeline.checks import (
    check_data_freshness,
    check_null,
    check_range,
    check_schema,
    check_type,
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
