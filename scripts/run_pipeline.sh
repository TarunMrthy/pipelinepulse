#!/usr/bin/env bash
set -euo pipefail

# Ensure common binary paths are available when invoked by host cron.
export PATH="/usr/local/bin:/usr/bin:/bin:${PATH:-}"

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${REPO_DIR}/logs"
LOG_FILE="${LOG_DIR}/pipeline.log"

mkdir -p "${LOG_DIR}"

timestamp() {
    date -u +"%Y-%m-%dT%H:%M:%SZ"
}

cd "${REPO_DIR}"

echo "$(timestamp) [INFO] Starting scheduled Pipeline Pulse run" >> "${LOG_FILE}"
if docker compose run --rm pipeline >> "${LOG_FILE}" 2>&1; then
    echo "$(timestamp) [INFO] Completed Pipeline Pulse run" >> "${LOG_FILE}"
else
    exit_code=$?
    echo "$(timestamp) [ERROR] Pipeline Pulse run failed with exit code ${exit_code}" >> "${LOG_FILE}"
    exit "${exit_code}"
fi
