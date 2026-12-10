from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import pytest

from app.services.artifact_integrity_v2.key_models import (
    SigningKeyRecord,
    SigningKeyRegistryError,
    SigningKeyStatus,
    create_key_event,
    reduce_key_lifecycle,
)


def _record(key_id="ttl-test-key-01", *, not_before=None, not_after=None, public=b"p" * 32):
    return SigningKeyRecord(
        key_id=key_id,
        algorithm="ED25519",
        public_key_bytes=public,
        public_key_sha256=sha256(public).hexdigest(),
        not_before=not_before or datetime.now(timezone.utc) - timedelta(days=1),
        not_after=not_after,
    )


def test_lifecycle_requires_registration_then_activation_and_retirement():
    now = datetime.now(timezone.utc)
    record = _record()
    registered = create_key_event(record.key_id, "REGISTERED", created_at=now - timedelta(minutes=3))
    activated = create_key_event(record.key_id, "ACTIVATED", created_at=now - timedelta(minutes=2))
    retired = create_key_event(record.key_id, "RETIRED", created_at=now - timedelta(minutes=1))
    lifecycle = reduce_key_lifecycle(record, (registered, activated, retired))
    assert lifecycle.status is SigningKeyStatus.RETIRED
    assert lifecycle.activated_at == activated.created_at
    assert lifecycle.retired_at == retired.created_at


def test_revocation_is_terminal_and_can_revoke_retired_key():
    now = datetime.now(timezone.utc)
    record = _record()
    events = (
        create_key_event(record.key_id, "REGISTERED", created_at=now - timedelta(minutes=4)),
        create_key_event(record.key_id, "ACTIVATED", created_at=now - timedelta(minutes=3)),
        create_key_event(record.key_id, "RETIRED", created_at=now - timedelta(minutes=2)),
        create_key_event(record.key_id, "REVOKED", {"reason": "suspected compromise"}, created_at=now - timedelta(minutes=1)),
    )
    assert reduce_key_lifecycle(record, events).status is SigningKeyStatus.REVOKED
    with pytest.raises(SigningKeyRegistryError):
        reduce_key_lifecycle(record, events + (create_key_event(record.key_id, "ACTIVATED", created_at=now),))


def test_invalid_lifecycle_sequences_are_rejected():
    now = datetime.now(timezone.utc)
    record = _record()
    with pytest.raises(SigningKeyRegistryError):
        reduce_key_lifecycle(record, (create_key_event(record.key_id, "ACTIVATED", created_at=now),))
    with pytest.raises(SigningKeyRegistryError):
        reduce_key_lifecycle(record, (
            create_key_event(record.key_id, "REGISTERED", created_at=now - timedelta(minutes=2)),
            create_key_event(record.key_id, "RETIRED", created_at=now - timedelta(minutes=1)),
        ))


def test_key_event_rejects_private_material_and_hash_mismatch():
    now = datetime.now(timezone.utc)
    with pytest.raises(SigningKeyRegistryError):
        create_key_event("ttl-test-key-01", "REGISTERED", {"private_key_pem": "never-store"}, created_at=now)
    event = create_key_event("ttl-test-key-01", "REGISTERED", created_at=now)
    with pytest.raises(SigningKeyRegistryError):
        type(event)(event.key_event_id, event.key_id, event.event_type, event.event_payload, "0" * 64, event.created_at)


def test_key_validity_window_is_enforced_during_activation():
    now = datetime.now(timezone.utc)
    record = _record(not_before=now + timedelta(days=1))
    registered = create_key_event(record.key_id, "REGISTERED", created_at=now)
    activation = create_key_event(record.key_id, "ACTIVATED", created_at=now + timedelta(minutes=1))
    with pytest.raises(SigningKeyRegistryError):
        reduce_key_lifecycle(record, (registered, activation))


def test_explicit_lifecycle_sequence_controls_order_and_rejects_tampered_sequence():
    now = datetime.now(timezone.utc)
    record = _record()
    registered = create_key_event(
        record.key_id, "REGISTERED", created_at=now - timedelta(minutes=2), lifecycle_sequence=1,
    )
    activated = create_key_event(
        record.key_id, "ACTIVATED", created_at=now - timedelta(minutes=1), lifecycle_sequence=2,
    )
    assert reduce_key_lifecycle(record, (activated, registered)).status is SigningKeyStatus.ACTIVE
    duplicated = create_key_event(
        record.key_id, "RETIRED", created_at=now, lifecycle_sequence=2,
    )
    with pytest.raises(SigningKeyRegistryError):
        reduce_key_lifecycle(record, (registered, activated, duplicated))
