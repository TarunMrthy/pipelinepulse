#!/usr/bin/env bash
set -euo pipefail

# Install an hourly host cron entry for scripts/run_pipeline.sh without duplicates.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_SCRIPT="${REPO_DIR}/scripts/run_pipeline.sh"
CRON_SCHEDULE="0 * * * *"
CRON_ENTRY="${CRON_SCHEDULE} ${RUN_SCRIPT}"

chmod +x "${RUN_SCRIPT}"

existing_crontab="$(crontab -l 2>/dev/null || true)"

if echo "${existing_crontab}" | grep -Fq "${RUN_SCRIPT}"; then
    echo "Cron entry already installed for ${RUN_SCRIPT}; no changes made."
    exit 0
fi

{
    if [[ -n "${existing_crontab}" ]]; then
        printf '%s\n' "${existing_crontab}"
    fi
    printf '%s\n' "${CRON_ENTRY}"
} | crontab -

echo "Installed hourly cron entry: ${CRON_ENTRY}"
