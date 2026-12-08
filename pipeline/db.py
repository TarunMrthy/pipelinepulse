"""PostgreSQL connection helpers and schema utilities for Pipeline Pulse.

Uses plain psycopg2 parameterized SQL instead of an ORM so every query is
transparent, easy to debug, and straightforward to explain in interviews.
"""

from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
from typing import Any, Iterator, Optional

import psycopg2


class DatabaseError(RuntimeError):
    """Raised when the database cannot be reached or initialized."""


def get_connection(database_url: Optional[str] = None):
    """Open and return a psycopg2 connection using DATABASE_URL."""
    dsn = (database_url if database_url is not None else os.getenv("DATABASE_URL", "")).strip()
    if not dsn:
        raise DatabaseError(
            "DATABASE_URL is not configured. Set DATABASE_URL in your environment or .env file."
        )

    try:
        return psycopg2.connect(dsn, connect_timeout=5)
    except psycopg2.Error as exc:
        raise DatabaseError(f"Failed to connect to PostgreSQL: {exc}") from exc


@contextmanager
def db_session(database_url: Optional[str] = None) -> Iterator:
    """Context manager that commits on success, rolls back on error, and closes."""
    conn = get_connection(database_url)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ping_db(conn) -> bool:
    """Return True if the database responds to a simple SELECT 1 query."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1;")
        row = cur.fetchone()
    return row is not None and row[0] == 1


def init_schema(conn, schema_path: str | Path = "sql/schema.sql") -> None:
    """Execute sql/schema.sql against the connected database (idempotent)."""
    path = Path(schema_path)
    if not path.exists():
        raise FileNotFoundError(f"Schema file not found: {path}")

    sql_text = path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql_text)
    conn.commit()


def insert_pipeline_run(
    conn,
    run_id: str,
    run_at: datetime,
    status: str,
    rows_ingested: int,
    duration_ms: int,
    error_message: Optional[str] = None,
) -> None:
    """Insert one execution header row into pipeline_runs."""
    if status not in ("SUCCESS", "FAILED"):
        raise ValueError(f"Invalid pipeline run status: {status}")

    query = """
        INSERT INTO pipeline_runs (
            run_id, run_at, status, rows_ingested, duration_ms, error_message
        )
        VALUES (%s, %s, %s, %s, %s, %s);
    """
    with conn.cursor() as cur:
        cur.execute(
            query,
            (run_id, run_at, status, rows_ingested, duration_ms, error_message),
        )


def update_pipeline_run_rows(conn, run_id: str, rows_ingested: int) -> None:
    """Update rows_ingested on an existing pipeline_runs row after row filtering."""
    query = """
        UPDATE pipeline_runs
        SET rows_ingested = %s
        WHERE run_id = %s;
    """
    with conn.cursor() as cur:
        cur.execute(query, (rows_ingested, run_id))


def insert_weather_readings(conn, run_id: str, rows: list[dict[str, Any]]) -> int:
    """Insert validated weather reading rows and return the number of inserted rows."""
    if not rows:
        return 0

    query = """
        INSERT INTO weather_readings (
            run_id, city, temperature, humidity, observed_at
        )
        VALUES (%s, %s, %s, %s, %s);
    """
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                query,
                (
                    run_id,
                    row.get("city"),
                    row.get("temperature"),
                    row.get("humidity"),
                    row.get("observed_at"),
                ),
            )
    return len(rows)


def insert_quality_logs(
    conn,
    run_id: str,
    check_results: list[Any],
    checked_at: datetime,
) -> int:
    """Persist a list of CheckResult records into quality_log."""
    if not check_results:
        return 0

    query = """
        INSERT INTO quality_log (
            run_id, check_name, result, detail, checked_at
        )
        VALUES (%s, %s, %s, %s, %s);
    """
    with conn.cursor() as cur:
        for item in check_results:
            cur.execute(
                query,
                (run_id, item.check_name, item.result, item.detail, checked_at),
            )
    return len(check_results)


def get_latest_schema_fingerprint(conn, exclude_run_id: str) -> Optional[str]:
    """Return the fingerprint from the most recent prior SUCCESS run, or None."""
    query = """
        SELECT sf.fingerprint
        FROM schema_fingerprints sf
        JOIN pipeline_runs pr ON pr.run_id = sf.run_id
        WHERE pr.status = 'SUCCESS'
          AND sf.run_id <> %s
        ORDER BY pr.run_at DESC
        LIMIT 1;
    """
    with conn.cursor() as cur:
        cur.execute(query, (exclude_run_id,))
        row = cur.fetchone()
    return row[0] if row else None


def insert_schema_fingerprint(conn, run_id: str, fingerprint: str) -> None:
    """Persist the sorted API key fingerprint for a pipeline run."""
    query = """
        INSERT INTO schema_fingerprints (run_id, fingerprint)
        VALUES (%s, %s);
    """
    with conn.cursor() as cur:
        cur.execute(query, (run_id, fingerprint))


def get_last_success_run_at(conn) -> Optional[datetime]:
    """Return the timestamp of the most recent SUCCESS run, or None if never succeeded."""
    query = """
        SELECT MAX(run_at)
        FROM pipeline_runs
        WHERE status = 'SUCCESS';
    """
    with conn.cursor() as cur:
        cur.execute(query)
        row = cur.fetchone()
    return row[0] if row and row[0] is not None else None


def get_recent_run_statuses(conn, limit: int) -> list[str]:
    """Return the statuses of the most recent N pipeline runs (newest first)."""
    query = """
        SELECT status
        FROM pipeline_runs
        ORDER BY run_at DESC
        LIMIT %s;
    """
    with conn.cursor() as cur:
        cur.execute(query, (limit,))
        rows = cur.fetchall()
    return [row[0] for row in rows]


def query_anomaly_rows(
    conn,
    run_id: str,
    lookback_readings: int,
    temp_deviation_c: float,
    temp_jump_c: float,
    humidity_deviation_pct: float,
    humidity_jump_pct: float,
) -> list[tuple]:
    """Run SQL window-function query (AVG OVER and LAG) to detect anomalous readings."""
    query = """
        WITH ranked AS (
            SELECT
                run_id,
                city,
                temperature,
                humidity,
                observed_at,
                AVG(temperature) OVER (
                    PARTITION BY city
                    ORDER BY observed_at, id
                    ROWS BETWEEN %s PRECEDING AND 1 PRECEDING
                ) AS avg_prev_temp,
                LAG(temperature) OVER (
                    PARTITION BY city
                    ORDER BY observed_at, id
                ) AS prev_temp,
                AVG(humidity) OVER (
                    PARTITION BY city
                    ORDER BY observed_at, id
                    ROWS BETWEEN %s PRECEDING AND 1 PRECEDING
                ) AS avg_prev_humidity,
                LAG(humidity) OVER (
                    PARTITION BY city
                    ORDER BY observed_at, id
                ) AS prev_humidity
            FROM weather_readings
            WHERE city IS NOT NULL
              AND temperature IS NOT NULL
              AND humidity IS NOT NULL
        )
        SELECT
            city,
            temperature,
            avg_prev_temp,
            prev_temp,
            humidity,
            avg_prev_humidity,
            prev_humidity
        FROM ranked
        WHERE run_id = %s
          AND (
              (avg_prev_temp IS NOT NULL AND ABS(temperature - avg_prev_temp) > %s)
              OR (prev_temp IS NOT NULL AND ABS(temperature - prev_temp) > %s)
              OR (avg_prev_humidity IS NOT NULL AND ABS(humidity - avg_prev_humidity) > %s)
              OR (prev_humidity IS NOT NULL AND ABS(humidity - prev_humidity) > %s)
          );
    """
    with conn.cursor() as cur:
        cur.execute(
            query,
            (
                lookback_readings,
                lookback_readings,
                run_id,
                temp_deviation_c,
                temp_jump_c,
                humidity_deviation_pct,
                humidity_jump_pct,
            ),
        )
        return cur.fetchall()


def has_recent_unsuppressed_alert(
    conn,
    alert_type: str,
    cutoff_utc: datetime,
) -> bool:
    """Return True if an unsuppressed alert of the same type was sent since cutoff_utc."""
    query = """
        SELECT 1
        FROM alert_log
        WHERE alert_type = %s
          AND suppressed = FALSE
          AND sent_at >= %s
        LIMIT 1;
    """
    with conn.cursor() as cur:
        cur.execute(query, (alert_type, cutoff_utc))
        return cur.fetchone() is not None


def insert_alert_log(
    conn,
    run_id: str,
    alert_type: str,
    channel: str,
    sent_at: datetime,
    suppressed: bool = False,
) -> None:
    """Insert an alert record (sent or suppressed) into alert_log."""
    query = """
        INSERT INTO alert_log (
            run_id, alert_type, channel, sent_at, suppressed
        )
        VALUES (%s, %s, %s, %s, %s);
    """
    with conn.cursor() as cur:
        cur.execute(query, (run_id, alert_type, channel, sent_at, suppressed))
