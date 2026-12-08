"""Alert delivery, throttling, and runbook hints for Pipeline Pulse.

Sends at most ONE alert per alert_type per run to Slack (or console fallback),
respecting the configurable ALERT_THROTTLE_MINUTES suppression window, and
logs every alert attempt (sent or suppressed) to alert_log.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from typing import Optional

import requests

from pipeline import db
from pipeline.checks import CheckResult, OffendingItem
from pipeline.config import AppConfig

logger = logging.getLogger(__name__)

# One-line "what to check first" hints for every alert type (log path, SQL, likely cause).
RUNBOOK_HINTS: dict[str, str] = {
    "SCHEMA_FAIL": (
        "Check logs/pipeline.log | SQL: SELECT * FROM quality_log WHERE check_name='schema' "
        "ORDER BY checked_at DESC LIMIT 5; | Cause: API payload missing expected field."
    ),
    "TYPE_FAIL": (
        "Check logs/pipeline.log | SQL: SELECT * FROM quality_log WHERE check_name='type' "
        "ORDER BY checked_at DESC LIMIT 5; | Cause: Non-numeric temp/humidity or invalid dt."
    ),
    "NULL_FAIL": (
        "Check logs/pipeline.log | SQL: SELECT * FROM weather_readings WHERE city IS NULL "
        "OR temperature IS NULL OR humidity IS NULL ORDER BY ingested_at DESC LIMIT 10; "
        "| Cause: Upstream sensor/API returned null fields."
    ),
    "RANGE_FAIL": (
        "Check logs/pipeline.log | SQL: SELECT city, temperature, humidity, observed_at "
        "FROM weather_readings ORDER BY ingested_at DESC LIMIT 10; "
        "| Cause: Sensor spike or wrong units (e.g., Kelvin instead of Celsius)."
    ),
    "DATA_STALE": (
        "Check logs/pipeline.log | SQL: SELECT city, observed_at, NOW()-observed_at AS age "
        "FROM weather_readings ORDER BY observed_at DESC LIMIT 10; "
        "| Cause: OpenWeatherMap serving cached/stale station reading."
    ),
    "ANOMALY": (
        "Check logs/pipeline.log | SQL: SELECT city, temperature, humidity, observed_at "
        "FROM weather_readings ORDER BY observed_at DESC LIMIT 25; "
        "| Cause: Sudden extreme jump vs 24-reading baseline or previous hour."
    ),
    "SCHEMA_DRIFT": (
        "Check logs/pipeline.log | SQL: SELECT run_id, fingerprint, created_at FROM "
        "schema_fingerprints ORDER BY created_at DESC LIMIT 5; "
        "| Cause: OpenWeatherMap added or removed JSON keys."
    ),
    "PIPELINE_STALE": (
        "Check logs/pipeline.log | SQL: SELECT run_id, run_at, status, error_message "
        "FROM pipeline_runs ORDER BY run_at DESC LIMIT 10; "
        "| Cause: Host cron stopped or repeated ingestion failures."
    ),
    "CONSECUTIVE_FAILURES": (
        "Check logs/pipeline.log | SQL: SELECT run_id, run_at, status, error_message "
        "FROM pipeline_runs ORDER BY run_at DESC LIMIT 5; "
        "| Cause: Invalid OPENWEATHER_API_KEY, DNS/network outage, or API downtime."
    ),
}


@dataclass(frozen=True)
class AlertOutcome:
    """Summary of one processed alert_type for logging and CLI output."""

    alert_type: str
    channel: str
    sent: bool
    suppressed: bool
    message: str


def format_alert_message(
    alert_type: str,
    run_id: str,
    run_at: datetime,
    failed_checks: list[CheckResult],
) -> str:
    """Build a human-readable alert containing offenders, UTC time, run_id, and hint."""
    run_at_utc = run_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    offender_parts: list[str] = []
    details: list[str] = []
    for check in failed_checks:
        details.append(check.detail)
        for item in check.offenders:
            if isinstance(item, OffendingItem):
                offender_parts.append(f"{item.city} ({item.field}={item.value})")

    affected_str = ", ".join(offender_parts) if offender_parts else "; ".join(details)
    hint = RUNBOOK_HINTS.get(
        alert_type,
        "Check logs/pipeline.log | SQL: SELECT * FROM quality_log ORDER BY checked_at DESC "
        "LIMIT 10; | Cause: Inspect latest failed check.",
    )

    return (
        f"[Pipeline Pulse] ALERT: {alert_type}\n"
        f"Run ID: {run_id}\n"
        f"Run Time (UTC): {run_at_utc}\n"
        f"Affected: {affected_str}\n"
        f"Detail: {' | '.join(details)}\n"
        f"What to check first: {hint}"
    )


def _send_to_slack(webhook_url: str, message: str) -> None:
    """POST alert text to a Slack Incoming Webhook."""
    response = requests.post(webhook_url, json={"text": message}, timeout=10)
    response.raise_for_status()


def process_alerts(
    conn,
    run_id: str,
    run_at: datetime,
    check_results: list[CheckResult],
    config: AppConfig,
    now: Optional[datetime] = None,
    record_in_db: bool = True,
) -> list[AlertOutcome]:
    """Send one alert per failed alert_type with throttling and alert_log persistence."""
    failed = [res for res in check_results if res.result == "FAIL"]
    if not failed:
        return []

    grouped: dict[str, list[CheckResult]] = {}
    for res in failed:
        grouped.setdefault(res.alert_type, []).append(res)

    reference_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    throttle_minutes = config.alerting.throttle_minutes
    cutoff = reference_now - timedelta(minutes=throttle_minutes)
    webhook_url = config.slack_webhook_url.strip()
    channel = "slack" if webhook_url else "console"

    outcomes: list[AlertOutcome] = []
    for alert_type, items in grouped.items():
        message = format_alert_message(alert_type, run_id, run_at, items)

        is_throttled = False
        if record_in_db and throttle_minutes > 0:
            is_throttled = db.has_recent_unsuppressed_alert(conn, alert_type, cutoff)

        if is_throttled:
            logger.info("Alert suppressed by %sm throttle window: %s", throttle_minutes, alert_type)
            if record_in_db:
                db.insert_alert_log(
                    conn,
                    run_id=run_id,
                    alert_type=alert_type,
                    channel=channel,
                    sent_at=reference_now,
                    suppressed=True,
                )
            outcomes.append(
                AlertOutcome(
                    alert_type=alert_type,
                    channel=channel,
                    sent=False,
                    suppressed=True,
                    message=message,
                )
            )
            continue

        actual_channel = channel
        if webhook_url:
            try:
                _send_to_slack(webhook_url, message)
            except requests.RequestException as exc:
                logger.error("Slack webhook failed (%s); logging alert to console instead", exc)
                print(message)
                actual_channel = "console"
        else:
            logger.warning("SLACK_WEBHOOK_URL not set; logging alert to console:\n%s", message)
            print(message)

        if record_in_db:
            db.insert_alert_log(
                conn,
                run_id=run_id,
                alert_type=alert_type,
                channel=actual_channel,
                sent_at=reference_now,
                suppressed=False,
            )

        outcomes.append(
            AlertOutcome(
                alert_type=alert_type,
                channel=actual_channel,
                sent=True,
                suppressed=False,
                message=message,
            )
        )

    return outcomes
