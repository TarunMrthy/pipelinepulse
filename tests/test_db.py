"""Unit tests for pipeline.db using mocked psycopg2 connections."""

from datetime import datetime, timezone
from unittest.mock import MagicMock
import psycopg2
import pytest

from pipeline.db import (
    DatabaseError,
    db_session,
    get_connection,
    get_last_success_run_at,
    get_latest_schema_fingerprint,
    get_recent_run_statuses,
    has_recent_unsuppressed_alert,
    init_schema,
    insert_alert_log,
    insert_pipeline_run,
    insert_quality_logs,
    insert_schema_fingerprint,
    insert_weather_readings,
    ping_db,
    query_anomaly_rows,
    update_pipeline_run_rows,
)


def test_get_connection_requires_database_url(monkeypatch):
    """Raises DatabaseError when DATABASE_URL is missing."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(DatabaseError, match="DATABASE_URL"):
        get_connection()


def test_get_connection_wraps_psycopg2_error(monkeypatch):
    """Wraps psycopg2 connection errors in DatabaseError."""
    def fake_connect(*args, **kwargs):
        raise psycopg2.OperationalError("connection refused")

    monkeypatch.setattr("pipeline.db.psycopg2.connect", fake_connect)
    with pytest.raises(DatabaseError, match="Failed to connect"):
        get_connection("postgresql://user:pass@localhost:5432/db")


def test_db_session_commits_and_closes(monkeypatch):
    """db_session commits on success and always closes the connection."""
    mock_conn = MagicMock()
    monkeypatch.setattr("pipeline.db.get_connection", lambda dsn=None: mock_conn)

    with db_session("postgresql://user:pass@localhost:5432/db") as conn:
        assert conn is mock_conn

    mock_conn.commit.assert_called_once()
    mock_conn.rollback.assert_not_called()
    mock_conn.close.assert_called_once()


def test_db_session_rolls_back_on_error(monkeypatch):
    """db_session rolls back and closes if an exception is raised inside the block."""
    mock_conn = MagicMock()
    monkeypatch.setattr("pipeline.db.get_connection", lambda dsn=None: mock_conn)

    with pytest.raises(RuntimeError, match="boom"):
        with db_session("postgresql://user:pass@localhost:5432/db"):
            raise RuntimeError("boom")

    mock_conn.rollback.assert_called_once()
    mock_conn.commit.assert_not_called()
    mock_conn.close.assert_called_once()


def test_ping_db_returns_true_on_select_1():
    """ping_db returns True when SELECT 1 yields (1,)."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = (1,)
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    assert ping_db(mock_conn) is True
    mock_cursor.execute.assert_called_once_with("SELECT 1;")


def test_init_schema_executes_sql_file():
    """init_schema reads sql/schema.sql and executes it in a transaction."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    init_schema(mock_conn, "sql/schema.sql")

    executed_sql = mock_cursor.execute.call_args[0][0]
    assert "CREATE TABLE IF NOT EXISTS pipeline_runs" in executed_sql
    assert "CREATE TABLE IF NOT EXISTS weather_readings" in executed_sql
    mock_conn.commit.assert_called_once()


def test_insert_pipeline_run_executes_parameterized_insert():
    """insert_pipeline_run inserts a pipeline_runs header row."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    run_at = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    insert_pipeline_run(
        mock_conn,
        run_id="11111111-1111-1111-1111-111111111111",
        run_at=run_at,
        status="SUCCESS",
        rows_ingested=5,
        duration_ms=250,
        error_message=None,
    )

    sql, params = mock_cursor.execute.call_args[0]
    assert "INSERT INTO pipeline_runs" in sql
    assert params == (
        "11111111-1111-1111-1111-111111111111",
        run_at,
        "SUCCESS",
        5,
        250,
        None,
    )


def test_insert_pipeline_run_rejects_invalid_status():
    """insert_pipeline_run guards against invalid status values."""
    mock_conn = MagicMock()
    with pytest.raises(ValueError, match="Invalid pipeline run status"):
        insert_pipeline_run(
            mock_conn,
            run_id="11111111-1111-1111-1111-111111111111",
            run_at=datetime.now(timezone.utc),
            status="UNKNOWN",
            rows_ingested=0,
            duration_ms=10,
        )


def test_update_pipeline_run_rows_updates_count():
    """update_pipeline_run_rows updates rows_ingested for the given run_id."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    update_pipeline_run_rows(mock_conn, "run-123", 4)

    sql, params = mock_cursor.execute.call_args[0]
    assert "UPDATE pipeline_runs" in sql
    assert params == (4, "run-123")


def test_insert_weather_readings_inserts_rows_and_handles_empty():
    """insert_weather_readings returns 0 on empty input and inserts non-empty rows."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

    assert insert_weather_readings(mock_conn, "run-123", []) == 0
    mock_cursor.execute.assert_not_called()

    obs = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    count = insert_weather_readings(
        mock_conn,
        "run-123",
        [{"city": "Bengaluru", "temperature": 25.0, "humidity": 65, "observed_at": obs}],
    )
    assert count == 1
    assert mock_cursor.execute.call_count == 1


def test_insert_quality_logs_inserts_each_check_result():
    """insert_quality_logs writes one row per CheckResult."""
    from pipeline.checks import CheckResult

    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    checked_at = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    results = [
        CheckResult(check_name="schema", alert_type="SCHEMA_FAIL", result="PASS", detail="ok"),
        CheckResult(check_name="type", alert_type="TYPE_FAIL", result="FAIL", detail="bad"),
    ]

    assert insert_quality_logs(mock_conn, "run-123", [], checked_at) == 0
    assert insert_quality_logs(mock_conn, "run-123", results, checked_at) == 2
    assert mock_cursor.execute.call_count == 2


def test_schema_fingerprint_and_history_queries():
    """Stage 4 history/alert helpers issue the expected SQL queries."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cursor
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

    insert_schema_fingerprint(mock_conn, "run-1", "dt,main")
    mock_cursor.fetchone.return_value = ("dt,main",)
    assert get_latest_schema_fingerprint(mock_conn, "run-2") == "dt,main"

    mock_cursor.fetchone.return_value = (now,)
    assert get_last_success_run_at(mock_conn) == now

    mock_cursor.fetchall.return_value = [("FAILED",), ("FAILED",)]
    assert get_recent_run_statuses(mock_conn, 2) == ["FAILED", "FAILED"]

    mock_cursor.fetchone.return_value = (1,)
    assert has_recent_unsuppressed_alert(mock_conn, "RANGE_FAIL", now) is True

    insert_alert_log(mock_conn, "run-1", "RANGE_FAIL", "slack", now, suppressed=False)
    mock_cursor.fetchall.return_value = []
    assert query_anomaly_rows(mock_conn, "run-1", 24, 8.0, 6.0, 30.0, 25.0) == []
