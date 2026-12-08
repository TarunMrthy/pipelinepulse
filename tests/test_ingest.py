"""Unit tests for pipeline.ingest using mocked HTTP sessions."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import requests

from pipeline.config import (
    AlertingConfig,
    AnomalyConfig,
    ApiConfig,
    AppConfig,
    ChecksConfig,
)
from pipeline.ingest import fetch_all_cities


def _make_config(
    cities: list[str] | None = None,
    api_key: str = "test-api-key",
) -> AppConfig:
    """Build a minimal AppConfig for ingestion tests without touching disk."""
    return AppConfig(
        cities=cities or ["Bengaluru", "Mumbai"],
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
        openweather_api_key=api_key,
        slack_webhook_url="",
        heartbeat_url="",
    )


def _mock_response(payload: dict, status_code: int = 200) -> MagicMock:
    """Create a fake requests.Response object."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_fetch_all_cities_success():
    """Fetches every city and maps main.temp, main.humidity, and Unix dt to UTC."""
    cfg = _make_config(cities=["Bengaluru", "Mumbai"])
    session = MagicMock()
    session.get.side_effect = [
        _mock_response({"main": {"temp": 26.4, "humidity": 68}, "dt": 1700000000}),
        _mock_response({"main": {"temp": 31.2, "humidity": 74}, "dt": 1700000100}),
    ]

    result = fetch_all_cities(cfg, session=session)

    assert len(result.records) == 2
    assert result.errors == []
    assert result.records[0] == {
        "city": "Bengaluru",
        "temperature": 26.4,
        "humidity": 68,
        "observed_at": datetime.fromtimestamp(1700000000, tz=timezone.utc),
    }
    assert "Bengaluru" in result.raw_payloads
    assert session.get.call_args_list[0].kwargs["params"] == {
        "q": "Bengaluru,IN",
        "appid": "test-api-key",
        "units": "metric",
    }


def test_fetch_all_cities_isolates_single_city_failure():
    """One city timing out does not crash the remaining cities."""
    cfg = _make_config(cities=["Bengaluru", "Delhi", "Chennai"])
    session = MagicMock()
    session.get.side_effect = [
        _mock_response({"main": {"temp": 25.0, "humidity": 60}, "dt": 1700000000}),
        requests.Timeout("read timed out"),
        _mock_response({"main": {"temp": 33.0, "humidity": 70}, "dt": 1700000000}),
    ]

    result = fetch_all_cities(cfg, session=session)

    assert [r["city"] for r in result.records] == ["Bengaluru", "Chennai"]
    assert len(result.errors) == 1
    assert result.errors[0].city == "Delhi"
    assert "timed out" in result.errors[0].error


def test_fetch_all_cities_handles_total_api_failure():
    """HTTP 401 or connection error for every city yields empty records and populated errors."""
    cfg = _make_config(cities=["Bengaluru", "Mumbai"])
    session = MagicMock()
    session.get.side_effect = [
        _mock_response({}, status_code=401),
        _mock_response({}, status_code=401),
    ]

    result = fetch_all_cities(cfg, session=session)

    assert result.records == []
    assert len(result.errors) == 2
    assert all("401" in err.error for err in result.errors)


def test_fetch_all_cities_handles_missing_api_key():
    """Missing OPENWEATHER_API_KEY reports errors cleanly without calling HTTP."""
    cfg = _make_config(cities=["Bengaluru"], api_key="")
    session = MagicMock()

    result = fetch_all_cities(cfg, session=session)

    assert result.records == []
    assert len(result.errors) == 1
    assert "OPENWEATHER_API_KEY" in result.errors[0].error
    session.get.assert_not_called()


def test_fetch_all_cities_preserves_missing_and_bad_fields_for_checks():
    """Missing fields stay omitted and bad dt values stay raw for Stage 3 checks."""
    cfg = _make_config(cities=["Kolkata"])
    session = MagicMock()
    session.get.return_value = _mock_response(
        {"main": {"humidity": 80}, "dt": "not-a-timestamp"}
    )

    result = fetch_all_cities(cfg, session=session)

    assert len(result.records) == 1
    rec = result.records[0]
    assert "temperature" not in rec
    assert rec["humidity"] == 80
    assert rec["observed_at"] == "not-a-timestamp"
