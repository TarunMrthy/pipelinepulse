"""Unit tests for pipeline.health heartbeat pinger."""

from unittest.mock import MagicMock

import requests

from pipeline.health import ping_heartbeat


def test_ping_heartbeat_skips_when_url_empty(monkeypatch):
    get_mock = MagicMock()
    monkeypatch.setattr("pipeline.health.requests.get", get_mock)

    assert ping_heartbeat("") is False
    assert ping_heartbeat("   ") is False
    get_mock.assert_not_called()


def test_ping_heartbeat_returns_true_on_200(monkeypatch):
    resp = MagicMock()
    resp.status_code = 200
    resp.raise_for_status.return_value = None
    get_mock = MagicMock(return_value=resp)
    monkeypatch.setattr("pipeline.health.requests.get", get_mock)

    assert ping_heartbeat("https://hc-ping.com/example-uuid") is True
    get_mock.assert_called_once_with("https://hc-ping.com/example-uuid", timeout=5)


def test_ping_heartbeat_swallows_network_errors(monkeypatch):
    monkeypatch.setattr(
        "pipeline.health.requests.get",
        MagicMock(side_effect=requests.Timeout("heartbeat timed out")),
    )

    assert ping_heartbeat("https://hc-ping.com/example-uuid") is False
