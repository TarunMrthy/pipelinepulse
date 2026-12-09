"""Unit tests for pipeline.main 8-step orchestrator using mocks."""

from contextlib import contextmanager
from datetime import datetime, timezone
import logging
from unittest.mock import MagicMock

from pipeline import main as pipeline_main
from pipeline.checks import CheckResult
from pipeline.config import (
    AlertingConfig,
    AnomalyConfig,
    ApiConfig,
    AppConfig,
    ChecksConfig,
)
from pipeline.db import DatabaseError
from pipeline.ingest import CityFetchError, IngestionResult


def _make_config(min_cities: int = 4) -> AppConfig:
    return AppConfig(
        cities=["Bengaluru", "Mumbai", "Delhi", "Chennai", "Kolkata"],
        country_code="IN",
        min_cities_for_success=min_cities,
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
        database_url="postgresql://user:pass@localhost:5432/db",
        openweather_api_key="test-key",
        slack_webhook_url="",
        heartbeat_url="https://hc-ping.com/demo",
    )


def _fake_db_session_factory(conn):
    @contextmanager
    def _session(dsn=None):
        yield conn

    return _session


def test_run_pipeline_happy_path_executes_all_8_steps(monkeypatch, caplog):
    cfg = _make_config(min_cities=1)
    mock_conn = MagicMock()
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    ingestion = IngestionResult(
        records=[{"city": "Bengaluru", "temperature": 25.0, "humidity": 60, "observed_at": now}],
        errors=[],
        raw_payloads={"Bengaluru": {"main": {"temp": 25.0, "humidity": 60}, "dt": 1700000000}},
        duration_ms=120,
    )
    monkeypatch.setattr("pipeline.ingest.fetch_all_cities", lambda c: ingestion)
    monkeypatch.setattr("pipeline.db.db_session", _fake_db_session_factory(mock_conn))

    insert_run = MagicMock()
    monkeypatch.setattr("pipeline.db.insert_pipeline_run", insert_run)
    monkeypatch.setattr("pipeline.db.insert_quality_logs", MagicMock())
    monkeypatch.setattr("pipeline.db.insert_weather_readings", MagicMock(return_value=1))
    monkeypatch.setattr("pipeline.db.update_pipeline_run_rows", MagicMock())
    monkeypatch.setattr(
        "pipeline.checks.run_row_checks",
        lambda rows, c, now=None: (
            [CheckResult("schema", "SCHEMA_FAIL", "PASS", "ok")],
            rows,
        ),
    )
    monkeypatch.setattr(
        "pipeline.checks.run_history_checks",
        lambda conn, run_id, raw_payloads, config, now=None: [
            CheckResult("anomaly", "ANOMALY", "PASS", "ok")
        ],
    )
    monkeypatch.setattr("pipeline.alerting.process_alerts", MagicMock(return_value=[]))
    hb_mock = MagicMock(return_value=True)
    monkeypatch.setattr("pipeline.health.ping_heartbeat", hb_mock)

    with caplog.at_level(logging.INFO):
        exit_code = pipeline_main.run_pipeline(cfg)

    assert exit_code == 0
    assert insert_run.call_args.kwargs["status"] == "SUCCESS"
    hb_mock.assert_called_once_with("https://hc-ping.com/demo")
    assert "RUN SUMMARY |" in caplog.text


def test_run_pipeline_total_api_failure_skips_steps_3_and_4_but_runs_5_to_8(monkeypatch):
    cfg = _make_config(min_cities=4)
    mock_conn = MagicMock()

    ingestion = IngestionResult(
        records=[],
        errors=[CityFetchError("Bengaluru", "HTTP 401")],
        raw_payloads={},
        duration_ms=50,
    )
    monkeypatch.setattr("pipeline.ingest.fetch_all_cities", lambda c: ingestion)
    monkeypatch.setattr("pipeline.db.db_session", _fake_db_session_factory(mock_conn))

    insert_run = MagicMock()
    row_checks_mock = MagicMock()
    insert_readings_mock = MagicMock()
    history_checks_mock = MagicMock(
        return_value=[CheckResult("consecutive_failures", "CONSECUTIVE_FAILURES", "FAIL", "3x")]
    )
    alerts_mock = MagicMock(return_value=[])
    hb_mock = MagicMock(return_value=True)

    monkeypatch.setattr("pipeline.db.insert_pipeline_run", insert_run)
    monkeypatch.setattr("pipeline.checks.run_row_checks", row_checks_mock)
    monkeypatch.setattr("pipeline.db.insert_weather_readings", insert_readings_mock)
    monkeypatch.setattr("pipeline.db.insert_quality_logs", MagicMock())
    monkeypatch.setattr("pipeline.checks.run_history_checks", history_checks_mock)
    monkeypatch.setattr("pipeline.alerting.process_alerts", alerts_mock)
    monkeypatch.setattr("pipeline.health.ping_heartbeat", hb_mock)

    exit_code = pipeline_main.run_pipeline(cfg)

    assert exit_code == 0
    assert insert_run.call_args.kwargs["status"] == "FAILED"
    assert "HTTP 401" in insert_run.call_args.kwargs["error_message"]
    row_checks_mock.assert_not_called()
    insert_readings_mock.assert_not_called()
    history_checks_mock.assert_called_once()
    alerts_mock.assert_called_once()
    hb_mock.assert_called_once()


def test_run_pipeline_exits_nonzero_when_db_unreachable(monkeypatch):
    cfg = _make_config()
    ingestion = IngestionResult(records=[], errors=[], raw_payloads={}, duration_ms=10)
    monkeypatch.setattr("pipeline.ingest.fetch_all_cities", lambda c: ingestion)

    @contextmanager
    def failing_session(dsn=None):
        raise DatabaseError("connection refused")
        yield

    monkeypatch.setattr("pipeline.db.db_session", failing_session)
    hb_mock = MagicMock()
    monkeypatch.setattr("pipeline.health.ping_heartbeat", hb_mock)

    exit_code = pipeline_main.run_pipeline(cfg)

    assert exit_code == 1
    hb_mock.assert_not_called()


def test_run_pipeline_inject_fault_dry_run_skips_database(monkeypatch, caplog):
    cfg = _make_config()
    db_session_mock = MagicMock()
    monkeypatch.setattr("pipeline.db.db_session", db_session_mock)
    monkeypatch.setattr("pipeline.health.ping_heartbeat", MagicMock())

    with caplog.at_level(logging.INFO):
        exit_code = pipeline_main.run_pipeline(cfg, inject_fault="out_of_range", write=False)

    assert exit_code == 0
    db_session_mock.assert_not_called()
    assert "alerts_fired=RANGE_FAIL" in caplog.text


def test_run_pipeline_inject_fault_with_write_persists_to_db(monkeypatch):
    cfg = _make_config(min_cities=1)
    mock_conn = MagicMock()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    ingestion = IngestionResult(
        records=[{"city": "Bengaluru", "temperature": 26.0, "humidity": 65, "observed_at": now}],
        errors=[],
        raw_payloads={"Bengaluru": {"main": {"temp": 26.0, "humidity": 65}, "dt": 1700000000}},
        duration_ms=20,
    )
    monkeypatch.setattr("pipeline.ingest.fetch_all_cities", lambda c: ingestion)
    monkeypatch.setattr("pipeline.db.db_session", _fake_db_session_factory(mock_conn))
    insert_run = MagicMock()
    monkeypatch.setattr("pipeline.db.insert_pipeline_run", insert_run)
    monkeypatch.setattr("pipeline.db.insert_quality_logs", MagicMock())
    insert_readings = MagicMock(return_value=0)
    monkeypatch.setattr("pipeline.db.insert_weather_readings", insert_readings)
    monkeypatch.setattr("pipeline.db.update_pipeline_run_rows", MagicMock())
    monkeypatch.setattr(
        "pipeline.checks.run_history_checks",
        lambda conn, run_id, raw_payloads, config, now=None: [],
    )
    monkeypatch.setattr("pipeline.alerting.process_alerts", MagicMock(return_value=[]))
    monkeypatch.setattr("pipeline.health.ping_heartbeat", MagicMock(return_value=True))

    # bad_type rejects the only row from weather_readings insert
    exit_code = pipeline_main.run_pipeline(cfg, inject_fault="bad_type", write=True)

    assert exit_code == 0
    insert_run.assert_called_once()
    assert insert_readings.call_args[0][2] == []
