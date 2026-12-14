"""Read-only, provider-specific local readiness probes for the Windows Agent.

These probes are deliberately narrower than provider authentication. They use
fixed loopback endpoints only, never accept an endpoint from the cloud, never
send credentials, and never enumerate accounts or trading data.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

ReadinessStatus = Literal[
    "application_not_detected",
    "application_not_running",
    "native_session_attachment_required",
    "ttl_bridge_pairing_required",
    "oauth_authorization_required",
    "sdk_authorization_required",
    "local_bridge_healthy",
    "local_bridge_auth_required",
    "local_bridge_unavailable",
    "local_bridge_listener_available",
    "dtc_listener_available",
    "dtc_listener_unavailable",
]


@dataclass(frozen=True, slots=True)
class ProviderReadiness:
    status: ReadinessStatus
    reason_code: str
    checked_at: datetime

    def to_dict(self) -> dict[str, str]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "checked_at": self.checked_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        }


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not let a local health endpoint redirect the Agent to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _checked(status: ReadinessStatus, reason_code: str) -> ProviderReadiness:
    return ProviderReadiness(
        status=status,
        reason_code=reason_code,
        checked_at=datetime.now(timezone.utc),
    )


def _probe_local_http(url: str) -> ProviderReadiness:
    # Callers pass only fixed 127.0.0.1 URLs declared in this module.
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "TTL-Windows-Agent/Provider-Readiness",
        },
        method="GET",
    )
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(request, timeout=0.4) as response:
            raw = response.read(16_384)
            if len(raw) >= 16_384:
                return _checked("local_bridge_unavailable", "health_response_too_large")
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                return _checked("local_bridge_unavailable", "health_response_invalid")
            healthy = payload.get("ok") is True or payload.get("runtime_ready") is True
            return _checked(
                "local_bridge_healthy" if healthy else "local_bridge_unavailable",
                "health_ok" if healthy else "health_not_ready",
            )
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return _checked("local_bridge_auth_required", "bridge_authentication_required")
        if exc.code in {301, 302, 303, 307, 308}:
            return _checked("local_bridge_unavailable", "health_redirect_rejected")
        return _checked("local_bridge_unavailable", f"health_http_{exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError):
        return _checked("local_bridge_unavailable", "health_endpoint_unreachable")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _checked("local_bridge_unavailable", "health_response_invalid")


def _probe_loopback_listener(port: int, *, status: ReadinessStatus) -> ProviderReadiness:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.35):
            return _checked(status, "loopback_listener_reachable")
    except OSError:
        unavailable: ReadinessStatus = (
            "dtc_listener_unavailable"
            if status == "dtc_listener_available"
            else "local_bridge_unavailable"
        )
        return _checked(unavailable, "loopback_listener_unreachable")


def assess_provider_readiness(
    provider_key: str,
    *,
    installed: bool,
    running: bool,
) -> ProviderReadiness:
    """Run one allowlisted readiness probe; do not perform provider login.

    The running flag is based on the conservative provider-specific process
    matcher in the discovery catalogue, not on an inferred trading session.
    """
    key = str(provider_key or "").strip().casefold()
    if not installed and not running:
        return _checked("application_not_detected", "provider_application_not_detected")
    if not running:
        return _checked("application_not_running", "provider_application_not_running")

    if key == "mt4":
        return _checked("ttl_bridge_pairing_required", "mt4_connection_scoped_bridge_required")
    if key == "mt5":
        return _checked("native_session_attachment_required", "mt5_native_session_attachment_required")
    if key == "ctrader":
        return _checked("oauth_authorization_required", "ctrader_spotware_oauth_required")
    if key == "motivewave":
        return _probe_loopback_listener(
            17841,
            status="local_bridge_listener_available",
        )
    if key == "multicharts":
        return _probe_local_http("http://127.0.0.1:17842/v1/health?request_id=ttl-agent-readiness")
    if key == "ninjatrader":
        return _probe_local_http("http://127.0.0.1:17843/health")
    if key == "quantower":
        return _probe_local_http("http://127.0.0.1:17855/ttl/v1/health")
    if key == "sierra-chart":
        return _probe_loopback_listener(11099, status="dtc_listener_available")
    if key == "tradestation":
        return _checked("oauth_authorization_required", "tradestation_backend_oauth_required")
    if key == "trading-technologies":
        return _checked("sdk_authorization_required", "trading_technologies_sdk_credentials_required")
    raise ValueError(f"Unknown Desktop provider readiness key: {provider_key}")
