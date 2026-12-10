"""Read-only key directory and controlled admin lifecycle persistence.

The application runtime role has SELECT-only access to key directory tables.
Writes in SqlAlchemySigningKeyAdminRepository therefore require a separate,
short-lived privileged admin session. The repository never commits or changes
role/session state; the caller owns the transaction and its audit context.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from .canonical import canonical_json_bytes
from .key_models import (
    SigningKeyLifecycle,
    SigningKeyLifecycleEvent,
    SigningKeyRecord,
    SigningKeyRegistryError,
    SigningKeyStatus,
    create_key_event,
    reduce_key_lifecycle,
    validate_key_id,
)

_LOCK_KEY_LIFECYCLE = text("SELECT pg_advisory_xact_lock(hashtextextended('ttl.artifact-integrity.signing-key-lifecycle.v2', 0))")
_SELECT_KEY = text("""
SELECT key_id, algorithm, public_key_bytes, public_key_sha256,
       not_before, not_after, registered_by_user_id
FROM public.ttl_artifact_integrity_signing_keys_v2
WHERE key_id = :key_id
""")
_SELECT_KEYS = text("""
SELECT key_id, algorithm, public_key_bytes, public_key_sha256,
       not_before, not_after, registered_by_user_id
FROM public.ttl_artifact_integrity_signing_keys_v2
ORDER BY key_id
""")
_SELECT_EVENTS = text("""
SELECT key_event_id, key_id, event_type, event_payload_json,
       event_sha256, created_at
FROM public.ttl_artifact_integrity_signing_key_events_v2
WHERE key_id = :key_id
ORDER BY created_at, key_event_id
""")
_INSERT_KEY = text("""
INSERT INTO public.ttl_artifact_integrity_signing_keys_v2 (
    key_id, algorithm, public_key_bytes, public_key_sha256,
    not_before, not_after, registered_by_user_id
) VALUES (
    :key_id, 'ED25519', :public_key_bytes, :public_key_sha256,
    :not_before, :not_after, :registered_by_user_id
)
""")
_INSERT_KEY_EVENT = text("""
INSERT INTO public.ttl_artifact_integrity_signing_key_events_v2 (
    key_event_id, key_id, event_type, event_payload_json, event_sha256
) VALUES (
    :key_event_id, :key_id, :event_type, CAST(:event_payload_json AS jsonb), :event_sha256
)
""")


@dataclass(frozen=True, slots=True)
class KeyRotationResult:
    old_key_id: str
    new_key_id: str
    registered_event_id: UUID
    activated_event_id: UUID
    retired_event_id: UUID


class SigningKeyDirectoryStateError(RuntimeError):
    """Raised when the key directory has zero or multiple active keys."""


def _as_mapping_rows(result: Any) -> list[Mapping[str, Any]]:
    mappings = result.mappings() if callable(getattr(result, "mappings", None)) else result
    if callable(getattr(mappings, "all", None)):
        return list(mappings.all())
    return list(mappings)


def _row_get(row: Mapping[str, Any], key: str) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError):
        return getattr(row, key)


def _record_from_row(row: Mapping[str, Any]) -> SigningKeyRecord:
    return SigningKeyRecord(
        key_id=str(_row_get(row, "key_id")),
        algorithm=str(_row_get(row, "algorithm")),
        public_key_bytes=bytes(_row_get(row, "public_key_bytes")),
        public_key_sha256=str(_row_get(row, "public_key_sha256")).strip(),
        not_before=_row_get(row, "not_before"),
        not_after=_row_get(row, "not_after"),
        registered_by_user_id=_row_get(row, "registered_by_user_id"),
    )


def _event_from_row(row: Mapping[str, Any]) -> SigningKeyLifecycleEvent:
    payload = _row_get(row, "event_payload_json")
    if isinstance(payload, str):
        payload = json.loads(payload)
    return SigningKeyLifecycleEvent(
        key_event_id=_row_get(row, "key_event_id"),
        key_id=str(_row_get(row, "key_id")),
        event_type=str(_row_get(row, "event_type")),
        event_payload=payload,
        event_sha256=str(_row_get(row, "event_sha256")).strip(),
        created_at=_row_get(row, "created_at"),
    )


class SqlAlchemySigningKeyDirectory:
    """Read public key rows and lifecycle events using the caller's SQLAlchemy session."""

    def __init__(self, session: Session) -> None:
        if not callable(getattr(session, "execute", None)):
            raise TypeError("session must provide the SQLAlchemy execute interface")
        self._session = session

    def get_key(self, key_id: str) -> SigningKeyRecord | None:
        result = self._session.execute(_SELECT_KEY, {"key_id": validate_key_id(key_id)})
        mappings = result.mappings()
        row = mappings.first()
        return None if row is None else _record_from_row(row)

    def list_keys(self) -> Sequence[SigningKeyRecord]:
        result = self._session.execute(_SELECT_KEYS)
        return tuple(_record_from_row(row) for row in _as_mapping_rows(result))

    def get_events(self, key_id: str) -> Sequence[SigningKeyLifecycleEvent]:
        result = self._session.execute(_SELECT_EVENTS, {"key_id": validate_key_id(key_id)})
        return tuple(_event_from_row(row) for row in _as_mapping_rows(result))

    def get_lifecycle(self, key_id: str) -> SigningKeyLifecycle | None:
        record = self.get_key(key_id)
        if record is None:
            return None
        return reduce_key_lifecycle(record, self.get_events(record.key_id))

    def get_active_key(self) -> tuple[SigningKeyRecord, SigningKeyLifecycle]:
        active: list[tuple[SigningKeyRecord, SigningKeyLifecycle]] = []
        for record in self.list_keys():
            lifecycle = reduce_key_lifecycle(record, self.get_events(record.key_id))
            if lifecycle.status is SigningKeyStatus.ACTIVE:
                active.append((record, lifecycle))
        if len(active) != 1:
            raise SigningKeyDirectoryStateError(
                f"exactly one active Ed25519 signing key is required; found {len(active)}"
            )
        return active[0]


class SqlAlchemySigningKeyAdminRepository:
    """Privileged, caller-transaction-owned key registration and rotation writer.

    Do not construct this with the ttl_app_runtime session. That role is
    intentionally SELECT-only for the two signing-key directory tables. Use a
    dedicated, tightly controlled administrative session for key operations.
    """

    def __init__(self, admin_session: Session) -> None:
        if not callable(getattr(admin_session, "execute", None)):
            raise TypeError("admin_session must provide the SQLAlchemy execute interface")
        self._session = admin_session
        self._reader = SqlAlchemySigningKeyDirectory(admin_session)

    def _lock(self) -> None:
        self._session.execute(_LOCK_KEY_LIFECYCLE)

    @staticmethod
    def _actor(actor_user_id: int | None) -> int | None:
        if actor_user_id is not None and (isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0):
            raise ValueError("actor_user_id must be a positive integer or None")
        return actor_user_id

    def _insert_key(self, record: SigningKeyRecord, actor_user_id: int | None) -> None:
        if record.registered_by_user_id is not None and actor_user_id is not None and record.registered_by_user_id != actor_user_id:
            raise ValueError("registered_by_user_id must match actor_user_id")
        self._session.execute(_INSERT_KEY, {
            "key_id": record.key_id,
            "public_key_bytes": record.public_key_bytes,
            "public_key_sha256": record.public_key_sha256,
            "not_before": record.not_before,
            "not_after": record.not_after,
            "registered_by_user_id": actor_user_id if actor_user_id is not None else record.registered_by_user_id,
        })

    def _append_event(
        self,
        key_id: str,
        event_type: str,
        *,
        actor_user_id: int | None,
        reason: str | None = None,
    ) -> SigningKeyLifecycleEvent:
        payload: dict[str, Any] = {"actor_user_id": actor_user_id, "recorded_by": "TTL_ARTIFACT_INTEGRITY_KEY_ADMIN"}
        if reason is not None:
            normalized_reason = str(reason).strip()
            if not normalized_reason or len(normalized_reason) > 500:
                raise ValueError("reason must contain 1-500 characters")
            payload["reason"] = normalized_reason
        previous_events = tuple(self._reader.get_events(key_id))
        if previous_events and any("lifecycle_sequence" not in item.event_payload for item in previous_events):
            raise SigningKeyRegistryError(
                "existing key lifecycle events lack B1.2 sequence metadata; manual reconciliation is required"
            )
        next_sequence = 1 + max(
            (int(item.event_payload["lifecycle_sequence"]) for item in previous_events),
            default=0,
        )
        event = create_key_event(
            key_id, event_type, payload, created_at=datetime.now(timezone.utc),
            key_event_id=uuid4(), lifecycle_sequence=next_sequence,
        )
        self._session.execute(_INSERT_KEY_EVENT, {
            "key_event_id": event.key_event_id,
            "key_id": event.key_id,
            "event_type": event.event_type,
            "event_payload_json": canonical_json_bytes(dict(event.event_payload)).decode("utf-8"),
            "event_sha256": event.event_sha256,
        })
        return event

    def register_key(self, record: SigningKeyRecord, *, actor_user_id: int | None = None) -> UUID:
        if not isinstance(record, SigningKeyRecord):
            raise TypeError("record must be SigningKeyRecord")
        actor = self._actor(actor_user_id)
        self._lock()
        if self._reader.get_key(record.key_id) is not None:
            raise SigningKeyRegistryError("key_id is already registered")
        self._insert_key(record, actor)
        return self._append_event(record.key_id, "REGISTERED", actor_user_id=actor).key_event_id

    def activate_key(self, key_id: str, *, actor_user_id: int | None = None) -> UUID:
        normalized = validate_key_id(key_id)
        actor = self._actor(actor_user_id)
        self._lock()
        record = self._reader.get_key(normalized)
        if record is None:
            raise SigningKeyRegistryError("cannot activate an unregistered key")
        lifecycle = reduce_key_lifecycle(record, self._reader.get_events(normalized))
        if lifecycle.status is not SigningKeyStatus.REGISTERED:
            raise SigningKeyRegistryError("only a registered, never-activated key can be activated")
        now = datetime.now(timezone.utc)
        if record.not_before > now or (record.not_after is not None and record.not_after <= now):
            raise SigningKeyRegistryError("key is outside its validity window and cannot be activated")
        active_keys = []
        for existing in self._reader.list_keys():
            if existing.key_id == normalized:
                continue
            state = reduce_key_lifecycle(existing, self._reader.get_events(existing.key_id))
            if state.status is SigningKeyStatus.ACTIVE:
                active_keys.append(existing.key_id)
        if active_keys:
            raise SigningKeyRegistryError("another signing key is already active; use rotate_key for an atomic rotation")
        event = self._append_event(normalized, "ACTIVATED", actor_user_id=actor)
        return event.key_event_id

    def retire_key(self, key_id: str, *, actor_user_id: int | None = None, reason: str | None = None) -> UUID:
        normalized = validate_key_id(key_id)
        actor = self._actor(actor_user_id)
        self._lock()
        record = self._reader.get_key(normalized)
        if record is None:
            raise SigningKeyRegistryError("cannot retire an unknown key")
        lifecycle = reduce_key_lifecycle(record, self._reader.get_events(normalized))
        if lifecycle.status is not SigningKeyStatus.ACTIVE:
            raise SigningKeyRegistryError("only an active key can be retired")
        return self._append_event(normalized, "RETIRED", actor_user_id=actor, reason=reason).key_event_id

    def revoke_key(self, key_id: str, *, actor_user_id: int | None = None, reason: str) -> UUID:
        normalized = validate_key_id(key_id)
        actor = self._actor(actor_user_id)
        normalized_reason = str(reason or "").strip()
        if not normalized_reason:
            raise ValueError("revocation requires a reason")
        self._lock()
        record = self._reader.get_key(normalized)
        if record is None:
            raise SigningKeyRegistryError("cannot revoke an unknown key")
        lifecycle = reduce_key_lifecycle(record, self._reader.get_events(normalized))
        if lifecycle.status is SigningKeyStatus.REVOKED:
            raise SigningKeyRegistryError("key is already revoked")
        return self._append_event(normalized, "REVOKED", actor_user_id=actor, reason=normalized_reason).key_event_id

    def rotate_key(
        self,
        new_record: SigningKeyRecord,
        *,
        retire_key_id: str,
        actor_user_id: int | None = None,
        reason: str = "Controlled Ed25519 key rotation",
    ) -> KeyRotationResult:
        """Register+activate the new key and retire the current key atomically.

        The external private-key provider must already contain the new key.
        The caller must commit this SQLAlchemy transaction only after all three
        event writes succeed. The runtime observes the single active key after
        commit. No key bytes other than the new public key enter this method.
        """
        if not isinstance(new_record, SigningKeyRecord):
            raise TypeError("new_record must be SigningKeyRecord")
        old_id = validate_key_id(retire_key_id)
        actor = self._actor(actor_user_id)
        self._lock()
        old_record = self._reader.get_key(old_id)
        if old_record is None:
            raise SigningKeyRegistryError("rotation source key is not registered")
        old_lifecycle = reduce_key_lifecycle(old_record, self._reader.get_events(old_id))
        if old_lifecycle.status is not SigningKeyStatus.ACTIVE:
            raise SigningKeyRegistryError("rotation source key must be the active key")
        if self._reader.get_key(new_record.key_id) is not None:
            raise SigningKeyRegistryError("new rotation key_id is already registered")
        active_keys = []
        for existing in self._reader.list_keys():
            state = reduce_key_lifecycle(existing, self._reader.get_events(existing.key_id))
            if state.status is SigningKeyStatus.ACTIVE:
                active_keys.append(existing.key_id)
        if set(active_keys) != {old_id}:
            raise SigningKeyRegistryError("key directory must have exactly the rotation source as its active key")
        now = datetime.now(timezone.utc)
        if new_record.not_before > now or (new_record.not_after is not None and new_record.not_after <= now):
            raise SigningKeyRegistryError("new rotation key must be within its validity window at activation")

        self._insert_key(new_record, actor)
        registered = self._append_event(new_record.key_id, "REGISTERED", actor_user_id=actor)
        activated = self._append_event(new_record.key_id, "ACTIVATED", actor_user_id=actor)
        retired = self._append_event(old_id, "RETIRED", actor_user_id=actor, reason=reason)
        return KeyRotationResult(
            old_key_id=old_id,
            new_key_id=new_record.key_id,
            registered_event_id=registered.key_event_id,
            activated_event_id=activated.key_event_id,
            retired_event_id=retired.key_event_id,
        )
