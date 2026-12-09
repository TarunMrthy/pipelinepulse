"""Unit tests validating Grafana provisioning, dashboard JSON, and SQL queries."""

import json
from pathlib import Path
import yaml


def test_grafana_datasource_provisioning_valid():
    ds_path = Path("grafana/provisioning/datasources/postgres.yml")
    data = yaml.safe_load(ds_path.read_text(encoding="utf-8"))

    assert data["apiVersion"] == 1
    ds = data["datasources"][0]
    assert ds["type"] == "postgres"
    assert ds["uid"] == "pipeline-pulse-postgres"
    assert ds["isDefault"] is True


def test_grafana_dashboard_provisioning_valid():
    dash_prov = Path("grafana/provisioning/dashboards/dashboards.yml")
    data = yaml.safe_load(dash_prov.read_text(encoding="utf-8"))

    assert data["apiVersion"] == 1
    provider = data["providers"][0]
    assert provider["type"] == "file"
    assert provider["options"]["path"] == "/var/lib/grafana/dashboards"


def test_grafana_dashboard_has_4_panels_and_matches_sql_file():
    dashboard = json.loads(
        Path("grafana/dashboards/pipeline_pulse.json").read_text(encoding="utf-8")
    )
    sql_file_text = Path("sql/dashboard_queries.sql").read_text(encoding="utf-8")

    assert dashboard["refresh"] == "5m"
    assert dashboard["editable"] is False
    panels = dashboard["panels"]
    assert len(panels) == 4

    titles = [p["title"] for p in panels]
    assert titles == [
        "Minutes Since Last Successful Run",
        "Last Alert Sent",
        "7-Day Check Pass Rate",
        "Run History",
    ]

    # Panel 1: Stat red above 120
    stat_panel = panels[0]
    assert stat_panel["type"] == "stat"
    steps = stat_panel["fieldConfig"]["defaults"]["thresholds"]["steps"]
    assert {"color": "red", "value": 120} in steps

    # Panel 3: Bar chart
    assert panels[2]["type"] == "barchart"

    # Every panel binds to the provisioned Postgres UID and matches sql/dashboard_queries.sql
    for panel in panels:
        target = panel["targets"][0]
        assert target["datasource"]["uid"] == "pipeline-pulse-postgres"
        assert target["rawQuery"] is True
        assert target["rawSql"].strip() in sql_file_text


def test_docker_compose_provisions_grafana_securely():
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    grafana_env = compose["services"]["grafana"]["environment"]
    grafana_vols = compose["services"]["grafana"]["volumes"]

    assert grafana_env["GF_AUTH_ANONYMOUS_ENABLED"] == "true"
    assert grafana_env["GF_AUTH_ANONYMOUS_ORG_ROLE"] == "Viewer"
    assert grafana_env["GF_USERS_ALLOW_SIGN_UP"] == "false"
    assert "GF_SECURITY_ADMIN_PASSWORD" in grafana_env
    assert "./grafana/provisioning:/etc/grafana/provisioning:ro" in grafana_vols
    assert "./grafana/dashboards:/var/lib/grafana/dashboards:ro" in grafana_vols
