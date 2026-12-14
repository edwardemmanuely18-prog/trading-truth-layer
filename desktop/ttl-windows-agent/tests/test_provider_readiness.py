from __future__ import annotations

import socket
import urllib.error
from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from ttl_windows_agent import provider_readiness as readiness


@pytest.mark.parametrize(
    ("installed", "running", "expected"),
    [
        (False, False, "application_not_detected"),
        (True, False, "application_not_running"),
        (False, True, "native_session_attachment_required"),
    ],
)
def test_mt5_readiness_requires_an_installed_running_terminal(
    installed: bool,
    running: bool,
    expected: str,
):
    result = readiness.assess_provider_readiness(
        "mt5",
        installed=installed,
        running=running,
    )
    assert result.status == expected
    assert result.reason_code
    assert result.checked_at.tzinfo is not None


@pytest.mark.parametrize(
    ("provider_key", "expected"),
    [
        ("mt4", "ttl_bridge_pairing_required"),
        ("mt5", "native_session_attachment_required"),
        ("ctrader", "oauth_authorization_required"),
        ("tradestation", "oauth_authorization_required"),
        ("trading-technologies", "sdk_authorization_required"),
    ],
)
def test_provider_authentication_boundaries_are_not_inferred_from_process_detection(
    provider_key: str,
    expected: str,
):
    result = readiness.assess_provider_readiness(
        provider_key,
        installed=True,
        running=True,
    )
    assert result.status == expected
    assert "account" not in result.to_dict()
    assert "credential" not in result.to_dict()


def test_motivewave_and_sierra_chart_probe_only_fixed_loopback_ports(monkeypatch):
    calls: list[tuple[str, int, float]] = []

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_create_connection(address, timeout):
        calls.append((address[0], address[1], timeout))
        return FakeSocket()

    monkeypatch.setattr(readiness.socket, "create_connection", fake_create_connection)

    motivewave = readiness.assess_provider_readiness("motivewave", installed=True, running=True)
    sierra = readiness.assess_provider_readiness("sierra-chart", installed=True, running=True)

    assert motivewave.status == "local_bridge_listener_available"
    assert sierra.status == "dtc_listener_available"
    assert calls == [
        ("127.0.0.1", 17841, 0.35),
        ("127.0.0.1", 11099, 0.35),
    ]


@pytest.mark.parametrize(
    ("provider_key", "expected_url"),
    [
        ("multicharts", "http://127.0.0.1:17842/v1/health?request_id=ttl-agent-readiness"),
        ("ninjatrader", "http://127.0.0.1:17843/health"),
        ("quantower", "http://127.0.0.1:17855/ttl/v1/health"),
    ],
)
def test_http_bridge_probes_use_only_fixed_loopback_endpoints(
    provider_key: str,
    expected_url: str,
    monkeypatch,
):
    observed: list[str] = []

    def fake_probe(url: str):
        observed.append(url)
        return readiness._checked("local_bridge_healthy", "health_ok")

    monkeypatch.setattr(readiness, "_probe_local_http", fake_probe)
    result = readiness.assess_provider_readiness(
        provider_key,
        installed=True,
        running=True,
    )
    assert result.status == "local_bridge_healthy"
    assert observed == [expected_url]
    assert "127.0.0.1" in observed[0]


def test_local_http_probe_reports_healthy_json_without_exposing_payload(monkeypatch):
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = b'{"ok":true,"account_id":"must-not-be-returned"}'

    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr(readiness.urllib.request, "build_opener", lambda *_args: opener)

    result = readiness._probe_local_http("http://127.0.0.1:17843/health")

    assert result.status == "local_bridge_healthy"
    assert result.reason_code == "health_ok"
    assert "account_id" not in result.to_dict()
    opener.open.assert_called_once()
    args, kwargs = opener.open.call_args
    assert args[0].full_url == "http://127.0.0.1:17843/health"
    assert kwargs["timeout"] <= 1


def test_local_http_probe_rejects_redirects_without_following(monkeypatch):
    opener = Mock()
    opener.open.side_effect = urllib.error.HTTPError(
        "http://127.0.0.1:17843/health",
        302,
        "Found",
        {},
        None,
    )
    monkeypatch.setattr(readiness.urllib.request, "build_opener", lambda *_args: opener)

    result = readiness._probe_local_http("http://127.0.0.1:17843/health")

    assert result.status == "local_bridge_unavailable"
    assert result.reason_code == "health_redirect_rejected"


def test_local_listener_failure_is_not_reported_as_healthy(monkeypatch):
    def fail_connection(address, timeout):
        raise OSError("refused")

    monkeypatch.setattr(readiness.socket, "create_connection", fail_connection)
    result = readiness.assess_provider_readiness(
        "sierra-chart",
        installed=True,
        running=True,
    )
    assert result.status == "dtc_listener_unavailable"


def test_unknown_provider_fails_closed():
    with pytest.raises(ValueError, match="Unknown Desktop provider"):
        readiness.assess_provider_readiness(
            "ibkr",
            installed=True,
            running=True,
        )
