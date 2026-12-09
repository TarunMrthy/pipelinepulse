#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_DIR}"

if [[ -x "${REPO_DIR}/.venv/bin/python" ]]; then
    PYTHON_BIN="${REPO_DIR}/.venv/bin/python"
elif [[ -x "${REPO_DIR}/.venv/Scripts/python.exe" ]]; then
    PYTHON_BIN="${REPO_DIR}/.venv/Scripts/python.exe"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
else
    PYTHON_BIN="python"
fi

WRITE_FLAG="${1:-}"
FAULTS=(
    "bad_type"
    "null_city"
    "out_of_range"
    "stale"
    "missing_field"
    "anomaly"
    "api_down"
)

printf "%-16s | %-24s | %s\n" "Fault" "Alert Fired" "Detection Time"
printf "%-16s-+-%-24s-+-%s\n" "----------------" "------------------------" "--------------"

for fault in "${FAULTS[@]}"; do
    if [[ "${WRITE_FLAG}" == "--write" ]]; then
        output="$("${PYTHON_BIN}" -m pipeline.main --inject-fault "${fault}" --write 2>&1)"
    else
        output="$("${PYTHON_BIN}" -m pipeline.main --inject-fault "${fault}" 2>&1)"
    fi

    summary_line="$(printf '%s\n' "${output}" | grep "RUN SUMMARY |" | tail -n 1 || true)"
    alerts_fired="$(printf '%s\n' "${summary_line}" | sed -n 's/.*alerts_fired=\([^ ]*\).*/\1/p')"
    detection_ms="$(printf '%s\n' "${summary_line}" | sed -n 's/.*detection_ms=\([0-9]*\).*/\1/p')"

    alerts_fired="${alerts_fired:-NONE}"
    detection_ms="${detection_ms:-0}"

    printf "%-16s | %-24s | %s ms\n" "${fault}" "${alerts_fired}" "${detection_ms}"
done
