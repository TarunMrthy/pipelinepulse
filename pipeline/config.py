"""Configuration loader and validator for Pipeline Pulse.

Reads non-secret settings from config.yaml and secrets/runtime overrides
from environment variables (optionally loaded from a .env file).
"""

from dataclasses import dataclass
import math
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
import yaml

ALLOWED_TOP_LEVEL_KEYS = {"cities", "country_code", "api", "pipeline", "checks", "alerting"}
ALLOWED_API_UNITS = {"metric", "imperial", "standard"}


class ConfigError(ValueError):
    """Raised when config.yaml or environment configuration is invalid."""


@dataclass(frozen=True)
class ApiConfig:
    """OpenWeatherMap API connection settings."""

    base_url: str
    units: str
    timeout_seconds: int


@dataclass(frozen=True)
class AnomalyConfig:
    """Thresholds for SQL window-function anomaly detection."""

    lookback_readings: int
    temp_deviation_c: float
    temp_jump_c: float
    humidity_deviation_pct: float
    humidity_jump_pct: float


@dataclass(frozen=True)
class ChecksConfig:
    """Thresholds for data-quality and pipeline-health checks."""

    temperature_min: float
    temperature_max: float
    humidity_min: int
    humidity_max: int
    data_freshness_hours: int
    pipeline_freshness_hours: int
    consecutive_failures_threshold: int
    anomaly: AnomalyConfig


@dataclass(frozen=True)
class AlertingConfig:
    """Alert delivery and throttling settings."""

    throttle_minutes: int


@dataclass(frozen=True)
class AppConfig:
    """Top-level immutable configuration object passed across pipeline modules."""

    cities: list[str]
    country_code: str
    min_cities_for_success: int
    api: ApiConfig
    checks: ChecksConfig
    alerting: AlertingConfig
    database_url: str
    openweather_api_key: str
    slack_webhook_url: str
    heartbeat_url: str


def _require_dict(parent: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a nested dictionary or raise ConfigError if missing/wrong type."""
    value = parent.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"Missing or invalid config section: '{key}'")
    return value


def _is_real_number(value: Any) -> bool:
    """Return True for finite int/float while rejecting booleans, NaN, and Inf."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _resolve_database_url() -> str:
    """Resolve DATABASE_URL directly or build it from POSTGRES_* env variables."""
    direct_url = os.getenv("DATABASE_URL", "").strip()
    if direct_url:
        return direct_url

    pg_user = os.getenv("POSTGRES_USER", "").strip()
    pg_password = os.getenv("POSTGRES_PASSWORD", "").strip()
    pg_db = os.getenv("POSTGRES_DB", "").strip()
    pg_host = os.getenv("POSTGRES_HOST", "localhost").strip() or "localhost"
    pg_port = os.getenv("POSTGRES_PORT", "5432").strip() or "5432"

    if pg_user and pg_db:
        if pg_password:
            return f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_db}"
        return f"postgresql://{pg_user}@{pg_host}:{pg_port}/{pg_db}"

    return ""


def _resolve_throttle_minutes(yaml_value: Any) -> int:
    """Resolve alert throttle window from ALERT_THROTTLE_MINUTES env var or config.yaml."""
    env_override = os.getenv("ALERT_THROTTLE_MINUTES", "").strip()
    if env_override:
        try:
            minutes = int(env_override)
        except ValueError as exc:
            raise ConfigError("ALERT_THROTTLE_MINUTES must be an integer") from exc
    else:
        if isinstance(yaml_value, bool) or not isinstance(yaml_value, int):
            raise ConfigError("alerting.throttle_minutes must be an integer")
        minutes = yaml_value

    if minutes < 0:
        raise ConfigError("throttle_minutes must be >= 0")
    return minutes


def load_config(
    config_path: str | Path = "config.yaml",
    env_path: Optional[str | Path] = None,
) -> AppConfig:
    """Load, parse, and validate Pipeline Pulse configuration."""
    if env_path is not None:
        load_dotenv(dotenv_path=env_path, override=False)
    else:
        load_dotenv(override=False)

    path = Path(config_path)
    if not path.exists():
        raise ConfigError(f"Configuration file not found: {path}")

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"Configuration file {path} must define a YAML mapping")

    unknown_keys = sorted(set(raw.keys()) - ALLOWED_TOP_LEVEL_KEYS)
    if unknown_keys:
        raise ConfigError(f"Unknown top-level config key(s): {', '.join(unknown_keys)}")

    # Cities and country code
    cities = raw.get("cities")
    if not isinstance(cities, list) or not cities:
        raise ConfigError("'cities' must be a non-empty list of city names")
    cleaned_cities: list[str] = []
    seen_cities: set[str] = set()
    for city in cities:
        if not isinstance(city, str) or not city.strip():
            raise ConfigError("Every entry in 'cities' must be a non-empty string")
        normalized = city.strip()
        if normalized.lower() in seen_cities:
            raise ConfigError(f"Duplicate city in 'cities': '{normalized}'")
        seen_cities.add(normalized.lower())
        cleaned_cities.append(normalized)

    country_code = raw.get("country_code", "")
    if not isinstance(country_code, str) or not country_code.strip():
        raise ConfigError("'country_code' must be a non-empty string")
    country_code = country_code.strip()

    # API settings
    api_raw = _require_dict(raw, "api")
    base_url = api_raw.get("base_url", "")
    if not isinstance(base_url, str) or not base_url.startswith(("http://", "https://")):
        raise ConfigError("api.base_url must be an http:// or https:// URL")
    units = api_raw.get("units", "metric")
    if not isinstance(units, str) or units.strip() not in ALLOWED_API_UNITS:
        raise ConfigError(
            f"api.units must be one of: {', '.join(sorted(ALLOWED_API_UNITS))}"
        )
    timeout_seconds = api_raw.get("timeout_seconds")
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int)
        or timeout_seconds <= 0
    ):
        raise ConfigError("api.timeout_seconds must be a positive integer")

    # Pipeline success threshold
    pipeline_raw = _require_dict(raw, "pipeline")
    min_cities = pipeline_raw.get("min_cities_for_success")
    if isinstance(min_cities, bool) or not isinstance(min_cities, int):
        raise ConfigError("pipeline.min_cities_for_success must be an integer")
    if min_cities < 1 or min_cities > len(cleaned_cities):
        raise ConfigError(
            f"pipeline.min_cities_for_success ({min_cities}) must be between 1 and "
            f"number of cities ({len(cleaned_cities)})"
        )

    # Quality check thresholds
    checks_raw = _require_dict(raw, "checks")
    temp_min = checks_raw.get("temperature_min")
    temp_max = checks_raw.get("temperature_max")
    if not _is_real_number(temp_min) or not _is_real_number(temp_max) or temp_min >= temp_max:
        raise ConfigError("checks.temperature_min must be less than checks.temperature_max")

    hum_min = checks_raw.get("humidity_min")
    hum_max = checks_raw.get("humidity_max")
    if (
        isinstance(hum_min, bool)
        or isinstance(hum_max, bool)
        or not isinstance(hum_min, int)
        or not isinstance(hum_max, int)
        or hum_min < 0
        or hum_max > 100
        or hum_min >= hum_max
    ):
        raise ConfigError("checks.humidity_min/max must satisfy 0 <= min < max <= 100")

    data_freshness = checks_raw.get("data_freshness_hours")
    pipeline_freshness = checks_raw.get("pipeline_freshness_hours")
    consec_failures = checks_raw.get("consecutive_failures_threshold")
    for field_name, val in [
        ("checks.data_freshness_hours", data_freshness),
        ("checks.pipeline_freshness_hours", pipeline_freshness),
        ("checks.consecutive_failures_threshold", consec_failures),
    ]:
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            raise ConfigError(f"{field_name} must be a positive integer")

    anomaly_raw = _require_dict(checks_raw, "anomaly")
    lookback = anomaly_raw.get("lookback_readings")
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback < 1:
        raise ConfigError("checks.anomaly.lookback_readings must be an integer >= 1")

    temp_dev = anomaly_raw.get("temp_deviation_c")
    temp_jump = anomaly_raw.get("temp_jump_c")
    hum_dev = anomaly_raw.get("humidity_deviation_pct")
    hum_jump = anomaly_raw.get("humidity_jump_pct")
    for field_name, val in [
        ("checks.anomaly.temp_deviation_c", temp_dev),
        ("checks.anomaly.temp_jump_c", temp_jump),
        ("checks.anomaly.humidity_deviation_pct", hum_dev),
        ("checks.anomaly.humidity_jump_pct", hum_jump),
    ]:
        if not _is_real_number(val) or val <= 0:
            raise ConfigError(f"{field_name} must be a positive number")

    # Alerting settings
    alerting_raw = _require_dict(raw, "alerting")
    throttle_minutes = _resolve_throttle_minutes(alerting_raw.get("throttle_minutes"))

    return AppConfig(
        cities=cleaned_cities,
        country_code=country_code,
        min_cities_for_success=min_cities,
        api=ApiConfig(
            base_url=base_url,
            units=units.strip(),
            timeout_seconds=timeout_seconds,
        ),
        checks=ChecksConfig(
            temperature_min=float(temp_min),
            temperature_max=float(temp_max),
            humidity_min=hum_min,
            humidity_max=hum_max,
            data_freshness_hours=data_freshness,
            pipeline_freshness_hours=pipeline_freshness,
            consecutive_failures_threshold=consec_failures,
            anomaly=AnomalyConfig(
                lookback_readings=lookback,
                temp_deviation_c=float(temp_dev),
                temp_jump_c=float(temp_jump),
                humidity_deviation_pct=float(hum_dev),
                humidity_jump_pct=float(hum_jump),
            ),
        ),
        alerting=AlertingConfig(throttle_minutes=throttle_minutes),
        database_url=_resolve_database_url(),
        openweather_api_key=os.getenv("OPENWEATHER_API_KEY", "").strip(),
        slack_webhook_url=os.getenv("SLACK_WEBHOOK_URL", "").strip(),
        heartbeat_url=os.getenv("HEARTBEAT_URL", "").strip(),
    )
