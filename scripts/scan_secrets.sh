#!/usr/bin/env bash
set -euo pipefail

# Scan git history and tracked files for accidentally committed secrets
# before making the repository public.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_DIR}"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "Not inside a git repository yet. Initialize git first (git init)."
    exit 1
fi

echo "1. Checking if .env is tracked by git..."
if git ls-files --error-unmatch .env >/dev/null 2>&1; then
    echo "FAIL: .env is tracked in git! Run: git rm --cached .env"
    exit 1
fi

echo "2. Scanning git history for secret patterns..."
PATTERN='(hooks\.slack\.com/services/[A-Za-z0-9/_-]+|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|appid=[A-Za-z0-9]{20,})'

if git rev-parse --verify HEAD >/dev/null 2>&1; then
    if git log --all -p | grep -E "${PATTERN}"; then
        echo "FAIL: Potential secret found in git history. Scrub history before pushing!"
        exit 1
    fi
else
    echo "No git commits yet; skipping commit history scan."
fi

echo "PASS: No tracked .env or matched secret patterns found."
