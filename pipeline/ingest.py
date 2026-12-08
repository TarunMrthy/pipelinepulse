"""OpenWeatherMap Current Weather ingestion module.

Fetches current weather for configured cities without touching the database.
A failure on one city is recorded in errors and never crashes the whole run.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import time
from typing import Any, Optional

import requests

from pipeline.config import AppConfig


@dataclass(frozen=True)
class CityFetchError:
    """Represents a fetch or parse failure for a single city."""

    city: str
    error: str


@dataclass
class IngestionResult:
    """Container returned by fetch_all_cities()."""

    records: list[dict[str, Any]]
    errors: list[CityFetchError]
    raw_payloads: dict[str, dict[str, Any]]
    duration_ms: int


def _parse_observed_at(raw_dt: Any) -> Any:
    """Convert numeric Unix UTC seconds to UTC datetime; preserve invalid values for checks."""
    if isinstance(raw_dt, (int, float)) and not isinstance(raw_dt, bool):
        return datetime.fromtimestamp(raw_dt, tz=timezone.utc)
    return raw_dt


def _payload_to_record(city: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Extract fields used by Pipeline Pulse while keeping missing/bad values visible to checks."""
    record: dict[str, Any] = {"city": city}

    main = payload.get("main")
    if isinstance(main, dict):
        if "temp" in main:
            record["temperature"] = main["temp"]
        if "humidity" in main:
            record["humidity"] = main["humidity"]

    if "dt" in payload:
        record["observed_at"] = _parse_observed_at(payload["dt"])

    return record


def fetch_city_weather(
    city: str,
    config: AppConfig,
    session: Optional[requests.Session] = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fetch current weather JSON for one city and map it to a reading dict.

    Returns (record_dict, raw_json_payload).
    Raises requests.RequestException or ValueError on HTTP/JSON failures.
    """
    client = session or requests
    params = {
        "q": f"{city},{config.country_code}",
        "appid": config.openweather_api_key,
        "units": config.api.units,
    }
    response = client.get(
        config.api.base_url,
        params=params,
        timeout=config.api.timeout_seconds,
    )
    response.raise_for_status()

    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object for {city}, got {type(payload).__name__}")

    return _payload_to_record(city, payload), payload


def fetch_all_cities(
    config: AppConfig,
    session: Optional[requests.Session] = None,
) -> IngestionResult:
    """Fetch weather for all configured cities, isolating failures per city."""
    start = time.monotonic()
    records: list[dict[str, Any]] = []
    errors: list[CityFetchError] = []
    raw_payloads: dict[str, dict[str, Any]] = {}

    if not config.openweather_api_key:
        for city in config.cities:
            errors.append(CityFetchError(city=city, error="OPENWEATHER_API_KEY is not configured"))
        elapsed_ms = int((time.monotonic() - start) * 1000)
        return IngestionResult(
            records=records,
            errors=errors,
            raw_payloads=raw_payloads,
            duration_ms=elapsed_ms,
        )

    own_session = session is None
    active_session = session if session is not None else requests.Session()
    try:
        for city in config.cities:
            try:
                record, payload = fetch_city_weather(city, config, session=active_session)
                records.append(record)
                raw_payloads[city] = payload
            except (requests.RequestException, ValueError) as exc:
                errors.append(CityFetchError(city=city, error=str(exc)))
    finally:
        if own_session:
            active_session.close()

    elapsed_ms = int((time.monotonic() - start) * 1000)
    return IngestionResult(
        records=records,
        errors=errors,
        raw_payloads=raw_payloads,
        duration_ms=elapsed_ms,
    )
