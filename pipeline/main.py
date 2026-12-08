"""Main entrypoint and 8-step orchestrator for Pipeline Pulse.

Run flow:
1. Fetch all cities with ingest.py (in memory only).
2. Insert pipeline_runs row (SUCCESS if >= min_cities_for_success, else FAILED).
3. Run row-level checks (Checks 1-5) and write results to quality_log.
4. Insert rows passing type check into weather_readings; update rows_ingested.
5. Run history & pipeline SQL checks (Checks 6-9) and write to quality_log.
6. Send alerts for failed checks with throttling and log to alert_log.
7. Ping HEARTBEAT_URL.
8. Log a one-line run summary.

If the API fails completely (0 records), Steps 3 and 4 are skipped while
Steps 5 to 8 still run. If PostgreSQL is unreachable, log and exit non-zero.
"""

import argparse
from datetime import datetime, timezone
import logging
import sys
import time
from typing import Optional
import uuid

from pipeline import alerting, checks, db, health, ingest
from pipeline.config import AppConfig, ConfigError, load_config

logger = logging.getLogger("pipeline.main")


def _configure_logging() -> None:
    """Configure clean UTC-friendly console logging."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)sZ [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    logging.Formatter.converter = time.gmtime


def _build_error_message(
    ingestion: ingest.IngestionResult,
    min_cities_for_success: int,
) -> Optional[str]:
    """Build a concise error_message when fewer than min_cities_for_success succeeded."""
    if len(ingestion.records) >= min_cities_for_success and not ingestion.errors:
        return None

    parts: list[str] = []
    if len(ingestion.records) < min_cities_for_success:
        parts.append(
            f"Fetched {len(ingestion.records)} city reading(s), "
            f"required >= {min_cities_for_success} for SUCCESS."
        )
    if ingestion.errors:
        err_summary = "; ".join(f"{e.city}: {e.error}" for e in ingestion.errors)
        parts.append(f"Errors: {err_summary}")
    return " ".join(parts) if parts else None


def run_pipeline(config: AppConfig) -> int:
    """Execute the 8-step Pipeline Pulse run flow and return process exit code."""
    run_start = time.monotonic()
    run_id = str(uuid.uuid4())
    run_at = datetime.now(timezone.utc)

    # Step 1: Fetch weather data in memory (never writes to DB).
    ingestion = ingest.fetch_all_cities(config)
    status = (
        "SUCCESS"
        if len(ingestion.records) >= config.min_cities_for_success
        else "FAILED"
    )
    error_message = (
        _build_error_message(ingestion, config.min_cities_for_success)
        if status == "FAILED"
        else None
    )

    row_results: list[checks.CheckResult] = []
    history_results: list[checks.CheckResult] = []
    rows_inserted = 0
    alert_outcomes: list[alerting.AlertOutcome] = []

    try:
        with db.db_session(config.database_url) as conn:
            # Step 2: Record pipeline_runs header row first (needed for FKs).
            db.insert_pipeline_run(
                conn=conn,
                run_id=run_id,
                run_at=run_at,
                status=status,
                rows_ingested=0,
                duration_ms=ingestion.duration_ms,
                error_message=error_message,
            )

            if ingestion.records:
                # Step 3: Row-level checks in memory -> quality_log.
                row_results, valid_rows = checks.run_row_checks(
                    ingestion.records, config, now=run_at
                )
                db.insert_quality_logs(conn, run_id, row_results, checked_at=run_at)

                # Step 4: Insert only type-valid rows into weather_readings.
                rows_inserted = db.insert_weather_readings(conn, run_id, valid_rows)
                db.update_pipeline_run_rows(conn, run_id, rows_inserted)
            else:
                logger.warning(
                    "Total API failure for run_id=%s; skipping row checks and weather insert.",
                    run_id,
                )

            # Step 5: Historical & pipeline-level SQL checks -> quality_log.
            history_results = checks.run_history_checks(
                conn=conn,
                run_id=run_id,
                raw_payloads=ingestion.raw_payloads,
                config=config,
                now=run_at,
            )
            db.insert_quality_logs(conn, run_id, history_results, checked_at=run_at)

            # Step 6: Alert on every FAIL (with throttling) -> alert_log.
            all_results = row_results + history_results
            alert_outcomes = alerting.process_alerts(
                conn=conn,
                run_id=run_id,
                run_at=run_at,
                check_results=all_results,
                config=config,
                now=run_at,
            )
    except db.DatabaseError as exc:
        logger.error("Database unreachable or query failed (run_id=%s): %s", run_id, exc)
        return 1
    except Exception as exc:
        logger.error("Unexpected database error during run_id=%s: %s", run_id, exc)
        return 1

    # Step 7: Ping external heartbeat URL (non-fatal if missing or failing).
    heartbeat_ok = health.ping_heartbeat(config.heartbeat_url)

    # Step 8: One-line run summary.
    total_duration_ms = int((time.monotonic() - run_start) * 1000)
    all_checks = row_results + history_results
    failed_checks = sum(1 for r in all_checks if r.result == "FAIL")
    alerts_sent = sum(1 for a in alert_outcomes if a.sent)
    alerts_suppressed = sum(1 for a in alert_outcomes if a.suppressed)

    logger.info(
        "RUN SUMMARY | run_id=%s status=%s rows_ingested=%d checks=%d "
        "checks_failed=%d alerts_sent=%d alerts_suppressed=%d duration_ms=%d heartbeat=%s",
        run_id,
        status,
        rows_inserted,
        len(all_checks),
        failed_checks,
        alerts_sent,
        alerts_suppressed,
        total_duration_ms,
        "ok" if heartbeat_ok else "skipped_or_failed",
    )
    return 0


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments for Pipeline Pulse."""
    parser = argparse.ArgumentParser(description="Run Pipeline Pulse weather data pipeline.")
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to YAML configuration file (default: config.yaml).",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entrypoint: load config, execute pipeline, and return exit code."""
    _configure_logging()
    args = parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        return 1

    return run_pipeline(config)


if __name__ == "__main__":
    sys.exit(main())
