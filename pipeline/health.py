"""External heartbeat (dead-man's-switch) helper for Pipeline Pulse.

Pings HEARTBEAT_URL at the end of every completed pipeline run so an external
monitor (e.g., Healthchecks.io) alerts when host cron or the container stops
running altogether. A failing ping is logged and never breaks the pipeline.
"""

import logging

import requests

logger = logging.getLogger(__name__)


def ping_heartbeat(heartbeat_url: str, timeout_seconds: int = 5) -> bool:
    """Send an HTTP GET to HEARTBEAT_URL; return True on success, False otherwise."""
    url = heartbeat_url.strip()
    if not url:
        logger.debug("HEARTBEAT_URL is not configured; skipping heartbeat ping.")
        return False

    try:
        response = requests.get(url, timeout=timeout_seconds)
        response.raise_for_status()
        logger.info("Heartbeat ping succeeded (%s)", response.status_code)
        return True
    except requests.RequestException as exc:
        logger.warning("Heartbeat ping failed (non-fatal): %s", exc)
        return False
