"""Unit tests for pipeline.config."""

from pathlib import Path
import pytest

from pipeline.config import ConfigError, load_config


def test_load_default_config_succeeds(monkeypatch, tmp_path):
    """Valid config.yaml and env vars load into an immutable AppConfig."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
    monkeypatch.setenv("OPENWEATHER_API_KEY", "test-key")
    monkeypatch.setenv("ALERT_THROTTLE_MINUTES", "90")

    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")

    cfg = load_config("config.yaml", env_path=empty_env)

    assert cfg.cities == ["Bengaluru", "Mumbai", "Delhi", "Chennai", "Kolkata"]
    assert cfg.country_code == "IN"
    assert cfg.min_cities_for_success == 4
    assert cfg.checks.temperature_min == -10.0
    assert cfg.checks.temperature_max == 55.0
    assert cfg.alerting.throttle_minutes == 90
    assert cfg.database_url == "postgresql://user:pass@localhost:5432/testdb"


def test_load_config_builds_database_url_from_postgres_env(monkeypatch, tmp_path):
    """Falls back to POSTGRES_* env vars when DATABASE_URL is not set."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("POSTGRES_USER", "pipeline")
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret")
    monkeypatch.setenv("POSTGRES_DB", "pipeline_pulse")
    monkeypatch.setenv("POSTGRES_HOST", "db.internal")
    monkeypatch.setenv("POSTGRES_PORT", "5432")

    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")

    cfg = load_config("config.yaml", env_path=empty_env)
    assert cfg.database_url == "postgresql://pipeline:secret@db.internal:5432/pipeline_pulse"


def test_load_config_missing_file_raises():
    """Missing config file raises ConfigError."""
    with pytest.raises(ConfigError, match="not found"):
        load_config(Path("nonexistent_config.yaml"))


def test_load_config_rejects_empty_cities(tmp_path):
    """An empty cities list fails validation."""
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text(
        Path("config.yaml").read_text(encoding="utf-8").replace(
            "cities:\n  - Bengaluru\n  - Mumbai\n  - Delhi\n  - Chennai\n  - Kolkata",
            "cities: []",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="cities"):
        load_config(bad_yaml)


def test_load_config_rejects_invalid_temperature_bounds(tmp_path):
    """temperature_min >= temperature_max fails validation."""
    bad_yaml = tmp_path / "bad_temp.yaml"
    bad_yaml.write_text(
        Path("config.yaml").read_text(encoding="utf-8").replace(
            "temperature_min: -10.0",
            "temperature_min: 60.0",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="temperature_min"):
        load_config(bad_yaml)


def test_load_config_rejects_duplicate_cities(tmp_path):
    """Duplicate city names (case-insensitive) fail validation."""
    bad_yaml = tmp_path / "dup_city.yaml"
    bad_yaml.write_text(
        Path("config.yaml").read_text(encoding="utf-8").replace(
            "  - Kolkata",
            "  - bengaluru",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Duplicate city"):
        load_config(bad_yaml)


def test_load_config_rejects_unknown_top_level_key(tmp_path):
    """Unknown top-level keys (typos) fail loudly."""
    bad_yaml = tmp_path / "typo.yaml"
    bad_yaml.write_text(
        Path("config.yaml").read_text(encoding="utf-8") + "\nextra_typo_section:\n  foo: 1\n",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Unknown top-level config key"):
        load_config(bad_yaml)


def test_load_config_rejects_invalid_units_and_negative_throttle(monkeypatch, tmp_path):
    """Invalid api.units or negative ALERT_THROTTLE_MINUTES fail validation."""
    bad_yaml = tmp_path / "bad_units.yaml"
    bad_yaml.write_text(
        Path("config.yaml").read_text(encoding="utf-8").replace(
            'units: "metric"',
            'units: "kelvin_typo"',
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="api.units"):
        load_config(bad_yaml)

    monkeypatch.setenv("ALERT_THROTTLE_MINUTES", "-5")
    with pytest.raises(ConfigError, match="throttle_minutes"):
        load_config("config.yaml")


def test_adding_city_in_config_requires_no_code_change(monkeypatch, tmp_path):
    """Adding a 6th city to config.yaml flows directly into ingestion without code changes."""
    from unittest.mock import MagicMock
    from pipeline.ingest import fetch_all_cities

    custom_yaml = tmp_path / "six_cities.yaml"
    custom_yaml.write_text(
        Path("config.yaml").read_text(encoding="utf-8").replace(
            "  - Kolkata",
            "  - Kolkata\n  - Hyderabad",
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("OPENWEATHER_API_KEY", "test-key")
    cfg = load_config(custom_yaml)
    assert len(cfg.cities) == 6
    assert "Hyderabad" in cfg.cities

    mock_session = MagicMock()
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"main": {"temp": 29.0, "humidity": 55}, "dt": 1700000000}
    mock_session.get.return_value = resp

    result = fetch_all_cities(cfg, session=mock_session)
    assert [r["city"] for r in result.records] == cfg.cities
