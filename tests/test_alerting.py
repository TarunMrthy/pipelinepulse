"""Unit tests for pipeline.alerting (Slack, console fallback, throttling, hints)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import requests

from pipeline.alerting import RUNBOOK_HINTS, format_alert_message, process_alerts
from pipeline.checks import CheckResult, OffendingItem
from pipeline.config import (
    AlertingConfig,
    AnomalyConfig,
    ApiConfig,
    AppConfig,
    ChecksConfig,
)


def _make_config(slack_url: str = "", throttle_minutes: int = 180) -> AppConfig:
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
        alerting=AlertingConfig(throttle_minutes=throttle_minutes),
        database_url="",
        openweather_api_key="",
        slack_webhook_url=slack_url,
        heartbeat_url="",
    )


def test_runbook_hints_cover_all_nine_alert_types():
    expected_types = {
        "SCHEMA_FAIL",
        "TYPE_FAIL",
        "NULL_FAIL",
        "RANGE_FAIL",
        "DATA_STALE",
        "ANOMALY",
        "SCHEMA_DRIFT",
        "PIPELINE_STALE",
        "CONSECUTIVE_FAILURES",
    }
    assert expected_types.issubset(set(RUNBOOK_HINTS.keys()))
    for hint in RUNBOOK_HINTS.values():
        assert "logs/pipeline.log" in hint
        assert "SQL:" in hint
        assert "Cause:" in hint


def test_format_alert_message_includes_required_fields():
    run_at = datetime(2026, 12, 8, 12, 30, tzinfo=timezone.utc)
    check = CheckResult(
        check_name="range",
        alert_type="RANGE_FAIL",
        result="FAIL",
        detail="Out of range",
        offenders=[
            OffendingItem(city="Delhi", field="temperature", value=70.0),
            OffendingItem(city="Mumbai", field="humidity", value=140),
        ],
    )
    msg = format_alert_message("RANGE_FAIL", "run-abc", run_at, [check])

    assert "RANGE_FAIL" in msg
    assert "run-abc" in msg
    assert "2026-12-08T12:30:00Z" in msg
    assert "Delhi (temperature=70.0)" in msg
    assert "Mumbai (humidity=140)" in msg
    assert "What to check first:" in msg


def test_process_alerts_sends_one_alert_per_type_to_slack(monkeypatch):
    cfg = _make_config(slack_url="https://hooks.slack.com/services/T00/B00/XXX")
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    monkeypatch.setattr("pipeline.db.has_recent_unsuppressed_alert", lambda c, a, cut: False)
    logged = []
    monkeypatch.setattr(
        "pipeline.db.insert_alert_log",
        lambda conn, run_id, alert_type, channel, sent_at, suppressed=False: logged.append(
            (alert_type, channel, suppressed)
        ),
    )

    post_calls = []

    def fake_post(url, json, timeout):
        post_calls.append((url, json, timeout))
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        return resp

    monkeypatch.setattr("pipeline.alerting.requests.post", fake_post)

    checks = [
        CheckResult(
            check_name="range",
            alert_type="RANGE_FAIL",
            result="FAIL",
            detail="bad temp",
            offenders=[OffendingItem("Delhi", "temperature", 70)],
        ),
        CheckResult(
            check_name="range_extra",
            alert_type="RANGE_FAIL",
            result="FAIL",
            detail="bad hum",
            offenders=[OffendingItem("Mumbai", "humidity", 140)],
        ),
        CheckResult(
            check_name="schema",
            alert_type="SCHEMA_FAIL",
            result="PASS",
            detail="ok",
        ),
    ]

    outcomes = process_alerts(MagicMock(), "run-1", now, checks, cfg, now=now)

    assert len(outcomes) == 1
    assert outcomes[0].alert_type == "RANGE_FAIL"
    assert outcomes[0].channel == "slack"
    assert outcomes[0].sent is True
    assert outcomes[0].suppressed is False
    assert len(post_calls) == 1
    assert "Delhi" in post_calls[0][1]["text"]
    assert "Mumbai" in post_calls[0][1]["text"]
    assert logged == [("RANGE_FAIL", "slack", False)]


def test_process_alerts_throttles_repeat_alert_within_window(monkeypatch):
    cfg = _make_config(slack_url="https://hooks.slack.com/services/T00/B00/XXX")
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    monkeypatch.setattr("pipeline.db.has_recent_unsuppressed_alert", lambda c, a, cut: True)
    logged = []
    monkeypatch.setattr(
        "pipeline.db.insert_alert_log",
        lambda conn, run_id, alert_type, channel, sent_at, suppressed=False: logged.append(
            (alert_type, channel, suppressed)
        ),
    )
    post_mock = MagicMock()
    monkeypatch.setattr("pipeline.alerting.requests.post", post_mock)

    checks = [
        CheckResult(
            check_name="type",
            alert_type="TYPE_FAIL",
            result="FAIL",
            detail="bad type",
            offenders=[OffendingItem("Delhi", "temperature", "hot")],
        )
    ]

    outcomes = process_alerts(MagicMock(), "run-2", now, checks, cfg, now=now)

    assert len(outcomes) == 1
    assert outcomes[0].sent is False
    assert outcomes[0].suppressed is True
    post_mock.assert_not_called()
    assert logged == [("TYPE_FAIL", "slack", True)]


def test_process_alerts_falls_back_to_console_when_webhook_missing_or_fails(monkeypatch, capsys):
    cfg = _make_config(slack_url="https://hooks.slack.com/services/broken")
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    monkeypatch.setattr("pipeline.db.has_recent_unsuppressed_alert", lambda c, a, cut: False)
    logged = []
    monkeypatch.setattr(
        "pipeline.db.insert_alert_log",
        lambda conn, run_id, alert_type, channel, sent_at, suppressed=False: logged.append(
            (alert_type, channel, suppressed)
        ),
    )
    monkeypatch.setattr(
        "pipeline.alerting.requests.post",
        MagicMock(side_effect=requests.ConnectionError("slack unreachable")),
    )

    checks = [
        CheckResult(
            check_name="null",
            alert_type="NULL_FAIL",
            result="FAIL",
            detail="null city",
            offenders=[OffendingItem("row[0]", "city", None)],
        )
    ]

    outcomes = process_alerts(MagicMock(), "run-3", now, checks, cfg, now=now)

    assert outcomes[0].channel == "console"
    assert outcomes[0].sent is True
    assert logged == [("NULL_FAIL", "console", False)]
    assert "NULL_FAIL" in capsys.readouterr().out
