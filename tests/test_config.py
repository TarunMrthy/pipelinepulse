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
