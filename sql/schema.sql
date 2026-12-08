-- Pipeline Pulse PostgreSQL Schema
-- Executed automatically on first Postgres container startup via
-- /docker-entrypoint-initdb.d/01_schema.sql, or manually via pipeline.db.init_schema().

-- 1. One row per pipeline execution (like an audit log header)
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id UUID PRIMARY KEY,
    run_at TIMESTAMPTZ NOT NULL,
    status VARCHAR(10) NOT NULL CHECK (status IN ('SUCCESS', 'FAILED')),
    rows_ingested INT,
    duration_ms INT,
    error_message TEXT
);

-- 2. Raw weather readings that passed type checks.
-- Columns are nullable on purpose so rows with missing/null values can still be
-- inspected or recorded if needed while keeping type safety.
CREATE TABLE IF NOT EXISTS weather_readings (
    id SERIAL PRIMARY KEY,
    run_id UUID REFERENCES pipeline_runs(run_id),
    city VARCHAR(100),
    temperature NUMERIC,
    humidity INT,
    observed_at TIMESTAMPTZ,
    ingested_at TIMESTAMPTZ DEFAULT now()
);

-- 3. Results of every automated data-quality and pipeline-health check
CREATE TABLE IF NOT EXISTS quality_log (
    id SERIAL PRIMARY KEY,
    run_id UUID REFERENCES pipeline_runs(run_id),
    check_name VARCHAR(64) NOT NULL,
    result VARCHAR(10) NOT NULL CHECK (result IN ('PASS', 'FAIL')),
    detail TEXT,
    checked_at TIMESTAMPTZ NOT NULL
);

-- 4. History of all alerts triggered (both sent and throttled/suppressed)
CREATE TABLE IF NOT EXISTS alert_log (
    id SERIAL PRIMARY KEY,
    run_id UUID REFERENCES pipeline_runs(run_id),
    alert_type VARCHAR(64) NOT NULL,
    channel VARCHAR(32) NOT NULL,
    sent_at TIMESTAMPTZ,
    suppressed BOOLEAN DEFAULT FALSE
);

-- 5. Sorted top-level + nested key fingerprint of the API JSON response per run
CREATE TABLE IF NOT EXISTS schema_fingerprints (
    id SERIAL PRIMARY KEY,
    run_id UUID REFERENCES pipeline_runs(run_id),
    fingerprint TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- Helpful indexes for Grafana panels, anomaly window queries, and throttling lookups
CREATE INDEX IF NOT EXISTS idx_pipeline_runs_run_at
    ON pipeline_runs (run_at DESC);

CREATE INDEX IF NOT EXISTS idx_weather_readings_city_observed
    ON weather_readings (city, observed_at DESC);

CREATE INDEX IF NOT EXISTS idx_quality_log_checked_at
    ON quality_log (checked_at DESC);

CREATE INDEX IF NOT EXISTS idx_alert_log_type_sent_at
    ON alert_log (alert_type, sent_at DESC);
