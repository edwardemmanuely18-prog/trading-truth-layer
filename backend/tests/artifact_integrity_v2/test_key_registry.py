from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256

from app.services.artifact_integrity_v2.key_models import SigningKeyRecord
from app.services.artifact_integrity_v2.key_registry import SqlAlchemySigningKeyAdminRepository


class FakeMappings:
    def first(self):
        return None

    def all(self):
        return []


class FakeResult:
    def mappings(self):
        return FakeMappings()


class FakeAdminSession:
    def __init__(self):
        self.calls = []
        self.committed = False

    def execute(self, statement, parameters=None):
        self.calls.append((str(statement), parameters or {}))
        return FakeResult()

    def commit(self):
        self.committed = True


def test_admin_registration_writes_only_public_key_and_registered_event_without_commit():
    public_key = b"p" * 32
    record = SigningKeyRecord(
        key_id="ttl-admin-key-01", algorithm="ED25519", public_key_bytes=public_key,
        public_key_sha256=sha256(public_key).hexdigest(), not_before=datetime.now(timezone.utc),
    )
    session = FakeAdminSession()
    event_id = SqlAlchemySigningKeyAdminRepository(session).register_key(record, actor_user_id=12)
    assert event_id
    assert len(session.calls) == 5  # lock, key SELECT, key INSERT, event SELECT, event INSERT
    assert "ttl_artifact_integrity_signing_keys_v2" in session.calls[2][0]
    assert session.calls[2][1]["public_key_bytes"] == public_key
    assert "private" not in " ".join(session.calls[2][1].keys()).lower()
    assert "ttl_artifact_integrity_signing_key_events_v2" in session.calls[4][0]
    assert session.calls[4][1]["event_type"] == "REGISTERED"
    assert session.committed is False


class _StoreMappings:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class _StoreResult:
    def __init__(self, rows=()):
        self._rows = list(rows)

    def mappings(self):
        return _StoreMappings(self._rows)


class StatefulAdminSession:
    """Small SQLAlchemy-session test double for key lifecycle transaction behavior."""

    def __init__(self):
        self.keys = {}
        self.events = {}
        self.calls = []
        self.committed = False

    def execute(self, statement, parameters=None):
        sql = str(statement)
        params = parameters or {}
        self.calls.append((sql, params))
        if "pg_advisory_xact_lock" in sql:
            return _StoreResult()
        if "FROM public.ttl_artifact_integrity_signing_keys_v2" in sql and "WHERE key_id" in sql:
            row = self.keys.get(params["key_id"])
            return _StoreResult([] if row is None else [row])
        if "FROM public.ttl_artifact_integrity_signing_keys_v2" in sql:
            return _StoreResult([self.keys[key] for key in sorted(self.keys)])
        if "FROM public.ttl_artifact_integrity_signing_key_events_v2" in sql:
            rows = self.events.get(params["key_id"], [])
            return _StoreResult(sorted(rows, key=lambda row: (row["created_at"], str(row["key_event_id"]))))
        if "INSERT INTO public.ttl_artifact_integrity_signing_keys_v2" in sql:
            self.keys[params["key_id"]] = {
                "key_id": params["key_id"], "algorithm": "ED25519",
                "public_key_bytes": params["public_key_bytes"],
                "public_key_sha256": params["public_key_sha256"],
                "not_before": params["not_before"], "not_after": params["not_after"],
                "registered_by_user_id": params["registered_by_user_id"],
            }
            return _StoreResult()
        if "INSERT INTO public.ttl_artifact_integrity_signing_key_events_v2" in sql:
            import json
            from datetime import datetime, timezone
            event = {
                "key_event_id": params["key_event_id"],
                "key_id": params["key_id"],
                "event_type": params["event_type"],
                "event_payload_json": json.loads(params["event_payload_json"]),
                "event_sha256": params["event_sha256"],
                "created_at": datetime.now(timezone.utc),
            }
            self.events.setdefault(params["key_id"], []).append(event)
            return _StoreResult()
        raise AssertionError(f"Unexpected SQL in key registry test: {sql}")

    def commit(self):
        self.committed = True


def test_admin_repository_register_activate_and_rotate_key_in_one_controlled_transaction():
    from app.services.artifact_integrity_v2.key_registry import (
        SqlAlchemySigningKeyDirectory,
        SqlAlchemySigningKeyAdminRepository,
    )

    session = StatefulAdminSession()
    admin = SqlAlchemySigningKeyAdminRepository(session)
    old_public = b"a" * 32
    old_record = SigningKeyRecord(
        "ttl-old-rotation-key", "ED25519", old_public, sha256(old_public).hexdigest(), datetime.now(timezone.utc),
    )
    admin.register_key(old_record, actor_user_id=1)
    admin.activate_key(old_record.key_id, actor_user_id=1)

    new_public = b"b" * 32
    new_record = SigningKeyRecord(
        "ttl-new-rotation-key", "ED25519", new_public, sha256(new_public).hexdigest(), datetime.now(timezone.utc),
    )
    rotation = admin.rotate_key(new_record, retire_key_id=old_record.key_id, actor_user_id=1)
    assert rotation.old_key_id == old_record.key_id
    assert rotation.new_key_id == new_record.key_id

    directory = SqlAlchemySigningKeyDirectory(session)
    old_state = directory.get_lifecycle(old_record.key_id)
    new_state = directory.get_lifecycle(new_record.key_id)
    assert old_state.status.value == "RETIRED"
    assert new_state.status.value == "ACTIVE"
    assert len([state for state in (old_state, new_state) if state.status.value == "ACTIVE"]) == 1
    assert directory.get_active_key()[0].key_id == new_record.key_id
    assert session.committed is False
