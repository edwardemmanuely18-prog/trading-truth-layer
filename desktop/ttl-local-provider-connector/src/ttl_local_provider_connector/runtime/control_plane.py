"""Secret-free, read-only projection of an Agent-owned control plane.

The Windows Agent remains authoritative for device identity, private keys,
bearer credentials, enrollment-specific connector keys, pairing, outbound
transport, command claiming and revocation. LPC receives only a public
identity fingerprint and sanitized status fields.
"""
from __future__ import annotations

import hashlib
import re
import uuid
import weakref
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol

_ERROR_CODE_PATTERN = re.compile(r"^[A-Z0-9_.-]{1,96}$")
_PUBLIC_KEY_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
_ALLOWED_CLOUD_STATES = frozenset({
    "not_paired", "connected", "reconnecting", "disconnected",
    "revoked", "reauth_required", "identity_error", "unknown",
})
_ALLOWED_RUNTIME_STATES = frozenset({
    "starting", "running", "degraded", "stopping", "stopped",
    "not_running", "unknown", "stale",
})


class AgentControlPlaneError(RuntimeError):
    """The Agent control-plane projection is unavailable or malformed."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Agent control-plane projection failed ({code}).")


@dataclass(frozen=True, slots=True)
class AgentIdentityProjection:
    """Public identity metadata only; no DeviceIdentity object or secret is retained."""

    agent_id: str | None
    public_key_fingerprint: str | None
    identity_state: str

    def __post_init__(self) -> None:
        if self.identity_state not in {"paired", "not_paired"}:
            raise AgentControlPlaneError("agent_identity_projection_state_invalid")
        if self.identity_state == "paired":
            try:
                normalized = str(uuid.UUID(str(self.agent_id)))
            except (ValueError, TypeError, AttributeError) as exc:
                raise AgentControlPlaneError("agent_identity_projection_invalid") from exc
            if not isinstance(self.public_key_fingerprint, str) or not re.fullmatch(
                r"[a-f0-9]{64}", self.public_key_fingerprint
            ):
                raise AgentControlPlaneError("agent_identity_projection_invalid")
            object.__setattr__(self, "agent_id", normalized)
        elif self.agent_id is not None or self.public_key_fingerprint is not None:
            raise AgentControlPlaneError("agent_identity_projection_invalid")

    @classmethod
    def from_device_identity(cls, identity: Any | None) -> "AgentIdentityProjection":
        if identity is None:
            return cls(None, None, "not_paired")
        try:
            agent_id = str(uuid.UUID(str(getattr(identity, "agent_id"))))
            public_key_hex = getattr(identity, "public_key_hex")
            if not isinstance(public_key_hex, str) or not _PUBLIC_KEY_PATTERN.fullmatch(public_key_hex):
                raise ValueError("public key projection")
            fingerprint = hashlib.sha256(bytes.fromhex(public_key_hex)).hexdigest()
            return cls(agent_id, fingerprint, "paired")
        except Exception as exc:
            raise AgentControlPlaneError("agent_identity_projection_invalid") from exc


@dataclass(frozen=True, slots=True)
class AgentControlPlaneSnapshot:
    """Safe status projection; it intentionally contains no secret material."""

    agent_id: str | None
    public_key_fingerprint: str | None
    identity_state: str
    runtime_state: str
    cloud_connection_state: str
    agent_version: str | None
    heartbeat_age_seconds: float | None
    heartbeat_at: str | None
    cloud_connected_at: str | None
    cloud_disconnected_at: str | None
    last_error_code: str | None
    cloud_last_error_code: str | None
    owner: str = "windows_agent"
    heartbeat_state: str = "missing"
    state_available: bool = True


class AgentControlPlanePort(Protocol):
    """Read-only contract implemented by platform-owned Agent runtimes."""

    def snapshot(self, *, now: datetime | None = None) -> AgentControlPlaneSnapshot: ...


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
    except (ValueError, TypeError, OverflowError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat()


class AgentControlPlaneAdapter:
    """Read-only adapter over a projected identity and Agent state-store port."""

    def __init__(
        self,
        identity: AgentIdentityProjection,
        state_store: Any,
        *,
        heartbeat_stale_after_seconds: float = 45.0,
    ) -> None:
        if not isinstance(identity, AgentIdentityProjection):
            raise AgentControlPlaneError("agent_identity_projection_required")
        if not callable(getattr(state_store, "read", None)):
            raise AgentControlPlaneError("agent_state_read_port_unavailable")
        if (
            isinstance(heartbeat_stale_after_seconds, bool)
            or not isinstance(heartbeat_stale_after_seconds, (int, float))
            or not 5.0 <= float(heartbeat_stale_after_seconds) <= 600.0
        ):
            raise AgentControlPlaneError("agent_heartbeat_stale_threshold_invalid")
        self._identity = identity
        self._state_store = state_store
        self._stale_after = float(heartbeat_stale_after_seconds)

    @classmethod
    def from_device_identity(
        cls,
        identity: Any | None,
        state_store: Any,
        *,
        heartbeat_stale_after_seconds: float = 45.0,
    ) -> "AgentControlPlaneAdapter":
        return cls(
            AgentIdentityProjection.from_device_identity(identity),
            state_store,
            heartbeat_stale_after_seconds=heartbeat_stale_after_seconds,
        )

    @classmethod
    def from_agent_transport(
        cls,
        agent_transport: Any,
        *,
        heartbeat_stale_after_seconds: float = 45.0,
    ) -> "AgentControlPlaneAdapter":
        """Bind to the existing Agent's public identity and read-only state port."""
        identity = getattr(agent_transport, "identity", None)
        state_store = getattr(agent_transport, "state_store", None)
        if not callable(getattr(state_store, "read", None)):
            raise AgentControlPlaneError("agent_control_plane_unavailable")
        return cls.from_device_identity(
            identity,
            state_store,
            heartbeat_stale_after_seconds=heartbeat_stale_after_seconds,
        )

    def snapshot(self, *, now: datetime | None = None) -> AgentControlPlaneSnapshot:
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise AgentControlPlaneError("agent_snapshot_time_must_be_timezone_aware")
        try:
            state = self._state_store.read()
        except Exception as exc:
            raise AgentControlPlaneError("agent_state_unavailable") from exc
        state_available = state is not None
        if state is None:
            state = {}
        if not isinstance(state, Mapping):
            raise AgentControlPlaneError("agent_state_invalid")

        raw_runtime = state.get("status", "unknown")
        runtime_state = (
            raw_runtime
            if isinstance(raw_runtime, str) and raw_runtime in _ALLOWED_RUNTIME_STATES
            else "unknown"
        )
        raw_cloud = state.get("cloud_connection_state", "unknown")
        cloud_state = (
            raw_cloud
            if isinstance(raw_cloud, str) and raw_cloud in _ALLOWED_CLOUD_STATES
            else "unknown"
        )
        if self._identity.identity_state == "not_paired" and cloud_state == "unknown":
            cloud_state = "not_paired"

        raw_heartbeat_at = state.get("heartbeat_at")
        heartbeat_at = _safe_timestamp(raw_heartbeat_at)
        heartbeat_age: float | None = None
        if raw_heartbeat_at is None:
            heartbeat_state = "missing"
        elif heartbeat_at is None:
            heartbeat_state = "invalid"
        else:
            parsed = datetime.fromisoformat(heartbeat_at)
            delta = (
                current_time.astimezone(timezone.utc) - parsed
            ).total_seconds()
            if delta < -60.0:
                heartbeat_state = "future"
            else:
                heartbeat_age = max(0.0, delta)
                heartbeat_state = (
                    "stale" if heartbeat_age > self._stale_after else "fresh"
                )
            if heartbeat_state == "stale" and runtime_state not in {"stopped", "stopping"}:
                runtime_state = "stale"

        version = _safe_optional_text(state.get("agent_version"), max_length=48)
        return AgentControlPlaneSnapshot(
            agent_id=self._identity.agent_id,
            public_key_fingerprint=self._identity.public_key_fingerprint,
            identity_state=self._identity.identity_state,
            runtime_state=runtime_state,
            cloud_connection_state=cloud_state,
            agent_version=version,
            heartbeat_age_seconds=heartbeat_age,
            heartbeat_at=heartbeat_at,
            cloud_connected_at=_safe_timestamp(state.get("cloud_connected_at")),
            cloud_disconnected_at=_safe_timestamp(state.get("cloud_disconnected_at")),
            last_error_code=_safe_error_code(state.get("last_error_code")),
            cloud_last_error_code=_safe_error_code(state.get("cloud_last_error_code")),
            heartbeat_state=heartbeat_state,
            state_available=state_available,
        )


class AgentTransportControlPlaneAdapter(AgentControlPlaneAdapter):
    """Live, read-only projection of an existing AgentTransportClient.

    A weak reference lets each snapshot observe identity replacement/rotation
    without retaining the transport object, bearer token or private key.
    The state-store reference remains read-only.
    """

    def __init__(
        self,
        agent_transport: Any,
        *,
        heartbeat_stale_after_seconds: float = 45.0,
    ) -> None:
        try:
            self._agent_transport_ref = weakref.ref(agent_transport)
        except TypeError as exc:
            raise AgentControlPlaneError("agent_transport_reference_unavailable") from exc
        identity = AgentIdentityProjection.from_device_identity(
            getattr(agent_transport, "identity", None)
        )
        state_store = getattr(agent_transport, "state_store", None)
        super().__init__(
            identity,
            state_store,
            heartbeat_stale_after_seconds=heartbeat_stale_after_seconds,
        )

    def is_bound_to(self, agent_transport: Any) -> bool:
        return self._agent_transport_ref() is agent_transport

    def snapshot(self, *, now: datetime | None = None) -> AgentControlPlaneSnapshot:
        agent_transport = self._agent_transport_ref()
        if agent_transport is None:
            raise AgentControlPlaneError("agent_transport_unavailable")
        # Re-project public identity metadata for every read. The projection
        # holds only UUID/fingerprint, never the mutable DeviceIdentity object.
        self._identity = AgentIdentityProjection.from_device_identity(
            getattr(agent_transport, "identity", None)
        )
        return super().snapshot(now=now)
