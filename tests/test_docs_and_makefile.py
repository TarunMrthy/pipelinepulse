"""Unit tests verifying Stage 10 Makefile, README, DEMO, SECURITY, and BUILD_LOG."""

from pathlib import Path


def test_makefile_has_required_targets_with_tab_indentation():
    makefile = Path("Makefile").read_text(encoding="utf-8")
    for target in ("up:", "down:", "test:", "lint:", "demo-faults:"):
        assert target in makefile

    lines = makefile.splitlines()
    for target in ("up:", "down:", "test:", "lint:", "demo-faults:"):
        idx = lines.index(target)
        assert lines[idx + 1].startswith("\t"), f"Recipe for {target} must start with a TAB"


def test_readme_contains_required_showcase_sections():
    readme = Path("README.md").read_text(encoding="utf-8")
    for required in (
        "actions/workflows/ci.yml/badge.svg",
        "```mermaid",
        "## Quick Start",
        "make up",
        "## Key Design Decisions",
        "## Failure Drill Results",
        "## Limitations",
        "## What I Would Do Differently",
    ):
        assert required in readme


def test_security_and_demo_docs_cover_required_topics():
    demo = Path("docs/DEMO.md").read_text(encoding="utf-8")
    assert "make demo-faults" in demo
    assert "HEARTBEAT_URL" in demo

    security = Path("docs/SECURITY.md").read_text(encoding="utf-8")
    for topic in (
        "127.0.0.1",
        "Viewer",
        "My IP only",
        "billing alarm",
        "scan_secrets.sh",
    ):
        assert topic in security


def test_build_log_remains_empty_template():
    build_log = Path("BUILD_LOG.md").read_text(encoding="utf-8")
    assert "| YYYY-MM-DD | | | |" in build_log
