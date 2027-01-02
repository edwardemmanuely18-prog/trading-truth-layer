"""Read-only typed projection of an existing local Agent control plane.

The Agent remains the authority for device identity, private keys, bearer
credentials, pairing, outbound transport, command claiming and revocation.
This adapter exposes only safe diagnostic metadata to the shared LPC runtime.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol


_ERROR_CODE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")
_ALLOWED_CLOUD_STATES = frozenset({
    "not_paired",
    "connected",
    "reconnecting",
    "disconnected",
    "revoked",
    "reauth_required",
    "identity_error",
})
_ALLOWED_RUNTIME_STATES = frozenset({
    "starting",
    "running",
    "degraded",
    "stopping",
    "stopped",
    "not_running",
})


class AgentControlPlaneError(RuntimeError):
    """The Agent control-plane projection is unavailable or malformed."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Agent control-plane projection failed ({code}).")


@dataclass(frozen=True, slots=True)
class AgentControlPlaneStatus:
    """Safe status projection; it intentionally contains no secret material."""

    agent_id: str
    device_public_key_fingerprint: str
    runtime_state: str
    cloud_connection_state: str
    agent_version: str | None
    heartbeat_at: str | None
    cloud_connected_at: str | None
    last_error_code: str | None
    cloud_last_error_code: str | None
    owner: str = "windows_agent"


class AgentControlPlanePort(Protocol):
    """Read-only contract implemented by platform-owned Agent runtimes."""

    def snapshot(self) -> AgentControlPlaneStatus: ...


def _safe_optional_text(value: Any, *, max_length: int = 96) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > max_length:
        return None
    return text


def _safe_error_code(value: Any) -> str | None:
    text = _safe_optional_text(value)
    if text is None or not _ERROR_CODE_PATTERN.fullmatch(text):
        return None
    return text


def _safe_timestamp(value: Any) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


class AgentTransportControlPlaneAdapter:
    """Project a live AgentTransportClient without taking ownership of it.

    The adapter reads only the public agent_id/public_key_hex projection and
    safe state-store fields. It never reads the access token or private key.
    It does not start, stop, pair or otherwise drive the Agent transport.
    """

    def __init__(self, agent_transport: Any) -> None:
        identity = getattr(agent_transport, "identity", None)
        state_store = getattr(agent_transport, "state_store", None)
        if identity is None or state_store is None or not callable(getattr(state_store, "read", None)):
            raise AgentControlPlaneError("agent_control_plane_unavailable")

        agent_id = _safe_optional_text(getattr(identity, "agent_id", None), max_length=64)
        try:
            normalized_agent_id = str(uuid.UUID(str(agent_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise AgentControlPlaneError("agent_identity_invalid") from exc

        # public_key_hex is a derived public projection; private_key and
        # access_token are deliberately never accessed by this adapter.
        public_key_hex = getattr(identity, "public_key_hex", None)
        if (
            not isinstance(public_key_hex, str)
            or len(public_key_hex) != 64
            or not re.fullmatch(r"[0-9a-fA-F]{64}", public_key_hex)
        ):
            raise AgentControlPlaneError("agent_public_key_projection_invalid")
        public_key = bytes.fromhex(public_key_hex)
        self._agent_id = normalized_agent_id
        self._public_key_fingerprint = hashlib.sha256(public_key).hexdigest()
        self._state_store = state_store

    def snapshot(self) -> AgentControlPlaneStatus:
        try:
            state = self._state_store.read()
        except Exception as exc:
            raise AgentControlPlaneError("agent_state_unavailable") from exc
        if state is None:
            state = {}
        if not isinstance(state, Mapping):
            raise AgentControlPlaneError("agent_state_invalid")

        runtime_state = state.get("status")
        if runtime_state not in _ALLOWED_RUNTIME_STATES:
            runtime_state = "not_running"

        cloud_state = state.get("cloud_connection_state", "not_paired")
        if cloud_state not in _ALLOWED_CLOUD_STATES:
            cloud_state = "unknown"

        return AgentControlPlaneStatus(
            agent_id=self._agent_id,
            device_public_key_fingerprint=self._public_key_fingerprint,
            runtime_state=str(runtime_state),
            cloud_connection_state=str(cloud_state),
            agent_version=_safe_optional_text(state.get("agent_version"), max_length=48),
            heartbeat_at=_safe_timestamp(state.get("heartbeat_at")),
            cloud_connected_at=_safe_timestamp(state.get("cloud_connected_at")),
            last_error_code=_safe_error_code(state.get("last_error_code")),
            cloud_last_error_code=_safe_error_code(state.get("cloud_last_error_code")),
        )
