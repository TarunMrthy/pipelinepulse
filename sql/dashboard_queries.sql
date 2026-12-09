-- Pipeline Pulse Grafana Dashboard Queries
-- Each query below corresponds 1-to-1 with a panel in grafana/dashboards/pipeline_pulse.json.

-- Panel 1: Minutes Since Last Successful Run (Stat panel; red threshold >= 120)
-- Returns 9999 if no SUCCESS run has ever been recorded so the panel immediately turns red.
SELECT
    COALESCE(
        ROUND(EXTRACT(EPOCH FROM (NOW() - MAX(run_at))) / 60.0, 1),
        9999
    ) AS "Minutes Since Last Success"
FROM pipeline_runs
WHERE status = 'SUCCESS';

-- Panel 2: Last Alert Sent (non-suppressed)
SELECT
    alert_type AS "Alert Type",
    channel AS "Channel",
    sent_at AS "Sent At (UTC)",
    ROUND(EXTRACT(EPOCH FROM (NOW() - sent_at)) / 60.0, 1) AS "Minutes Ago",
    run_id::text AS "Run ID"
FROM alert_log
WHERE suppressed = FALSE
ORDER BY sent_at DESC
LIMIT 1;

-- Panel 3: 7-Day Check Pass Rate (Bar Chart)
SELECT
    check_name AS "Check",
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE result = 'PASS') / NULLIF(COUNT(*), 0),
        1
    ) AS "Pass Rate (%)"
FROM quality_log
WHERE checked_at >= NOW() - INTERVAL '7 days'
GROUP BY check_name
ORDER BY "Pass Rate (%)" ASC, check_name ASC;

-- Panel 4: Run History Table
SELECT
    run_at AS "Run Time (UTC)",
    status AS "Status",
    rows_ingested AS "Rows Ingested",
    duration_ms AS "Duration (ms)",
    COALESCE(error_message, '-') AS "Error",
    run_id::text AS "Run ID"
FROM pipeline_runs
ORDER BY run_at DESC
LIMIT 50;
