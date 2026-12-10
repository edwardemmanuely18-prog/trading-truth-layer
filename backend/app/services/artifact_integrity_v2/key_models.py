"""Validated public-key directory records and append-only lifecycle events.

Private signing material is deliberately absent from every model in this module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4
import re

from .canonical import canonical_json_sha256
from .contracts import ArtifactIntegrityContractError, validate_sha256

_KEY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")
_EVENT_TYPES = {"REGISTERED", "ACTIVATED", "RETIRED", "REVOKED"}
_FORBIDDEN_PAYLOAD_PARTS = ("private", "secret", "passphrase", "password", "pem", "seed", "mnemonic")


class SigningKeyRegistryError(ValueError):
    """Raised when a public signing-key record or lifecycle is inconsistent."""


def validate_key_id(value: str) -> str:
    normalized = str(value or "").strip()
    if not _KEY_ID_RE.fullmatch(normalized):
        raise SigningKeyRegistryError("key_id must be a bounded stable identifier (1-96 safe characters)")
    return normalized


def _require_aware(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SigningKeyRegistryError(f"{label} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _validate_public_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or any(not isinstance(k, str) for k in payload):
        raise SigningKeyRegistryError("key event payload must be an object with string keys")

    def visit(value: Any, path: str = "") -> None:
        if isinstance(value, Mapping):
            for key, nested in value.items():
                key_text = str(key).lower().replace("-", "_")
                if any(part in key_text for part in _FORBIDDEN_PAYLOAD_PARTS):
                    raise SigningKeyRegistryError("private key or secret material is prohibited in key event payloads")
                visit(nested, f"{path}.{key}")
        elif isinstance(value, (list, tuple)):
            for index, nested in enumerate(value):
                visit(nested, f"{path}[{index}]")

    visit(payload)
    return dict(payload)


@dataclass(frozen=True, slots=True)
class SigningKeyRecord:
    """Public-only Ed25519 directory row from ttl_artifact_integrity_signing_keys_v2."""

    key_id: str
    algorithm: str
    public_key_bytes: bytes
    public_key_sha256: str
    not_before: datetime
    not_after: datetime | None = None
    registered_by_user_id: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "key_id", validate_key_id(self.key_id))
        algorithm = str(self.algorithm or "").strip().upper()
        if algorithm != "ED25519":
            raise SigningKeyRegistryError("only ED25519 public keys are supported")
        object.__setattr__(self, "algorithm", algorithm)
        public_bytes = bytes(self.public_key_bytes)
        if len(public_bytes) != 32:
            raise SigningKeyRegistryError("an Ed25519 public key must contain exactly 32 raw bytes")
        object.__setattr__(self, "public_key_bytes", public_bytes)
        digest = validate_sha256(self.public_key_sha256, "public_key_sha256")
        from hashlib import sha256
        if sha256(public_bytes).hexdigest() != digest:
            raise SigningKeyRegistryError("public_key_sha256 does not match public_key_bytes")
        object.__setattr__(self, "public_key_sha256", digest)
        object.__setattr__(self, "not_before", _require_aware(self.not_before, "not_before"))
        if self.not_after is not None:
            normalized_after = _require_aware(self.not_after, "not_after")
            if normalized_after <= self.not_before:
                raise SigningKeyRegistryError("not_after must be later than not_before")
            object.__setattr__(self, "not_after", normalized_after)
        if self.registered_by_user_id is not None:
            if isinstance(self.registered_by_user_id, bool) or not isinstance(self.registered_by_user_id, int) or self.registered_by_user_id <= 0:
                raise SigningKeyRegistryError("registered_by_user_id must be a positive integer or None")


@dataclass(frozen=True, slots=True)
class SigningKeyLifecycleEvent:
    """Hash-committed append-only key lifecycle event read from the directory."""

    key_event_id: UUID
    key_id: str
    event_type: str
    event_payload: Mapping[str, Any]
    event_sha256: str
    created_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.key_event_id, UUID):
            raise SigningKeyRegistryError("key_event_id must be a UUID")
        object.__setattr__(self, "key_id", validate_key_id(self.key_id))
        event_type = str(self.event_type or "").strip().upper()
        if event_type not in _EVENT_TYPES:
            raise SigningKeyRegistryError("unsupported signing-key lifecycle event type")
        object.__setattr__(self, "event_type", event_type)
        payload = _validate_public_payload(self.event_payload)
        object.__setattr__(self, "event_payload", payload)
        digest = validate_sha256(self.event_sha256, "key event_sha256")
        expected = key_event_sha256(self.key_event_id, self.key_id, event_type, payload)
        if digest != expected:
            raise SigningKeyRegistryError("signing-key lifecycle event hash mismatch")
        object.__setattr__(self, "event_sha256", digest)
        object.__setattr__(self, "created_at", _require_aware(self.created_at, "key event created_at"))


class SigningKeyStatus(str, Enum):
    REGISTERED = "REGISTERED"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"
    REVOKED = "REVOKED"


@dataclass(frozen=True, slots=True)
class SigningKeyLifecycle:
    key_id: str
    status: SigningKeyStatus
    registered_at: datetime
    activated_at: datetime | None = None
    retired_at: datetime | None = None
    revoked_at: datetime | None = None
    events: tuple[SigningKeyLifecycleEvent, ...] = field(default_factory=tuple)


def key_event_sha256(
    key_event_id: UUID,
    key_id: str,
    event_type: str,
    event_payload: Mapping[str, Any],
) -> str:
    """Compute the canonical, append-only key-event digest used by B1.1 SQL."""
    payload = _validate_public_payload(event_payload)
    return canonical_json_sha256({
        "key_event_id": str(key_event_id),
        "key_id": validate_key_id(key_id),
        "event_type": str(event_type).strip().upper(),
        "event_payload": payload,
    })


def create_key_event(
    key_id: str,
    event_type: str,
    event_payload: Mapping[str, Any] | None = None,
    *,
    created_at: datetime | None = None,
    key_event_id: UUID | None = None,
    lifecycle_sequence: int | None = None,
) -> SigningKeyLifecycleEvent:
    normalized_key_id = validate_key_id(key_id)
    normalized_type = str(event_type or "").strip().upper()
    if normalized_type not in _EVENT_TYPES:
        raise SigningKeyRegistryError("unsupported signing-key lifecycle event type")
    payload = _validate_public_payload(event_payload or {})
    if lifecycle_sequence is not None:
        if isinstance(lifecycle_sequence, bool) or not isinstance(lifecycle_sequence, int) or lifecycle_sequence <= 0:
            raise SigningKeyRegistryError("lifecycle_sequence must be a positive integer")
        if "lifecycle_sequence" in payload and payload["lifecycle_sequence"] != lifecycle_sequence:
            raise SigningKeyRegistryError("event payload lifecycle_sequence conflicts with supplied sequence")
        payload["lifecycle_sequence"] = lifecycle_sequence
    event_id = key_event_id or uuid4()
    timestamp = created_at or datetime.now(timezone.utc)
    return SigningKeyLifecycleEvent(
        key_event_id=event_id,
        key_id=normalized_key_id,
        event_type=normalized_type,
        event_payload=payload,
        event_sha256=key_event_sha256(event_id, normalized_key_id, normalized_type, payload),
        created_at=timestamp,
    )


def reduce_key_lifecycle(
    key_record: SigningKeyRecord,
    events: Sequence[SigningKeyLifecycleEvent],
) -> SigningKeyLifecycle:
    """Derive the key's current state without mutating historical rows."""
    if not isinstance(key_record, SigningKeyRecord):
        raise TypeError("key_record must be SigningKeyRecord")
    supplied_events = tuple(events)
    if any(not isinstance(event, SigningKeyLifecycleEvent) for event in supplied_events):
        raise TypeError("events must contain SigningKeyLifecycleEvent values")
    if not supplied_events:
        raise SigningKeyRegistryError("a key directory record must have a REGISTERED event")
    sequence_values = [event.event_payload.get("lifecycle_sequence") for event in supplied_events]
    if any(value is not None for value in sequence_values):
        if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in sequence_values):
            raise SigningKeyRegistryError("lifecycle_sequence must be present and positive on every event when sequencing is used")
        if sorted(sequence_values) != list(range(1, len(sequence_values) + 1)):
            raise SigningKeyRegistryError("signing-key lifecycle sequence is missing, duplicated or out of order")
        ordered = tuple(sorted(supplied_events, key=lambda event: event.event_payload["lifecycle_sequence"]))
        timestamps = [event.created_at for event in ordered]
        if any(later < earlier for earlier, later in zip(timestamps, timestamps[1:])):
            raise SigningKeyRegistryError("database key event timestamps contradict lifecycle_sequence")
    else:
        ordered = tuple(sorted(supplied_events, key=lambda event: (event.created_at, str(event.key_event_id))))
    if any(event.key_id != key_record.key_id for event in ordered):
        raise SigningKeyRegistryError("key lifecycle contains an event for a different key_id")

    status: SigningKeyStatus | None = None
    registered_at: datetime | None = None
    activated_at: datetime | None = None
    retired_at: datetime | None = None
    revoked_at: datetime | None = None

    for event in ordered:
        if event.event_type == "REGISTERED":
            if status is not None:
                raise SigningKeyRegistryError("REGISTERED must occur exactly once and first")
            status = SigningKeyStatus.REGISTERED
            registered_at = event.created_at
        elif event.event_type == "ACTIVATED":
            if status is not SigningKeyStatus.REGISTERED:
                raise SigningKeyRegistryError("ACTIVATED is only valid for a registered, never-activated key")
            if event.created_at < key_record.not_before:
                raise SigningKeyRegistryError("key activation precedes not_before")
            if key_record.not_after is not None and event.created_at >= key_record.not_after:
                raise SigningKeyRegistryError("key activation is at or after not_after")
            status = SigningKeyStatus.ACTIVE
            activated_at = event.created_at
        elif event.event_type == "RETIRED":
            if status is not SigningKeyStatus.ACTIVE:
                raise SigningKeyRegistryError("RETIRED is only valid for an active key")
            status = SigningKeyStatus.RETIRED
            retired_at = event.created_at
        elif event.event_type == "REVOKED":
            if status not in {SigningKeyStatus.REGISTERED, SigningKeyStatus.ACTIVE, SigningKeyStatus.RETIRED}:
                raise SigningKeyRegistryError("REVOKED requires a registered, not-yet-revoked key")
            status = SigningKeyStatus.REVOKED
            revoked_at = event.created_at

    assert status is not None and registered_at is not None
    return SigningKeyLifecycle(
        key_id=key_record.key_id,
        status=status,
        registered_at=registered_at,
        activated_at=activated_at,
        retired_at=retired_at,
        revoked_at=revoked_at,
        events=ordered,
    )
