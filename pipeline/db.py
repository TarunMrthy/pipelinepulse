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
