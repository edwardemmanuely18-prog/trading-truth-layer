from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

import pytest

from app.services.artifact_integrity_v2.canonical import canonical_json_bytes
from app.services.artifact_integrity_v2.integration_mode import (
    ArtifactIntegrityConfigurationError,
    ArtifactIntegrityCoordinator,
    ArtifactIntegrityMode,
)
from app.services.artifact_integrity_v2.key_models import (
    SigningKeyRecord,
    create_key_event,
)
from app.services.artifact_integrity_v2.key_provider import InMemoryEd25519KeyProvider
from app.services.artifact_integrity_v2.preservation import ArtifactPreservationService
from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore
from app.services.artifact_integrity_v2.registration import (
    ArtifactIntegrityRegistrationService,
    ProducerArtifactRegistration,
    RegistrationIdempotencyConflict,
    SensitiveProducerMetadataError,
    WorkspaceContextMismatch,
    derive_artifact_identity,
)
from app.services.artifact_integrity_v2.signing import Ed25519ManifestSigner
from app.services.entitlements_v2.contracts import QuotaExceeded


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _MappingResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _Session:
    def __init__(self, workspace_id=17):
        self.workspace_id = workspace_id
        self.existing = None
        self.statements = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append((sql, params or {}))
        if "current_setting('ttl.workspace_id'" in sql:
            return _ScalarResult(self.workspace_id)
        if "pg_advisory_xact_lock" in sql:
            return _ScalarResult(None)
        if "FROM public.ttl_artifact_integrity_records_v2" in sql:
            if self.existing and self.existing["workspace_id"] == (params or {}).get("workspace_id") and self.existing["registration_key"] == (params or {}).get("registration_key"):
                return _MappingResult(self.existing)
            return _MappingResult(None)
        raise AssertionError(f"unexpected SQL: {sql}")


class _Directory:
    def __init__(self, record, events):
        self.record = record
        self.events = events

    def get_key(self, key_id):
        return self.record if self.record.key_id == key_id else None

    def list_keys(self):
        return (self.record,)

    def get_events(self, key_id):
        return self.events if self.record.key_id == key_id else ()


class _Repository:
    def __init__(self, session):
        self.session = session
        self.calls = 0
        self.last_signed = None

    def insert_registration(self, signed_manifest, *, registration_key, actor_user_id):
        self.calls += 1
        self.last_signed = signed_manifest
        manifest = signed_manifest.manifest
        identity = manifest.identity
        self.session.existing = {
            "workspace_id": identity.workspace_id,
            "artifact_id": identity.artifact_id,
            "artifact_version": identity.artifact_version,
            "registration_key": registration_key,
            "producer_domain": identity.producer_domain,
            "producer_kind": identity.producer_kind,
            "producer_artifact_ref": identity.producer_artifact_ref,
            "producer_version": identity.producer_version,
            "artifact_role": manifest.artifact_role,
            "file_name": manifest.file_name,
            "media_type": manifest.media_type,
            "classification": manifest.classification,
            "byte_length": manifest.byte_length,
            "content_sha256": manifest.content_sha256,
            "canonical_content_sha256": manifest.canonical_content_sha256,
            "manifest_sha256": signed_manifest.manifest_sha256,
            "signing_key_id": signed_manifest.signing_key_id,
            "manifest_json": json.loads(canonical_json_bytes(manifest).decode("utf-8")),
            "source_lineage_json": json.loads(canonical_json_bytes(manifest.source_lineage).decode("utf-8")),
            "producer_metadata_json": dict(manifest.producer_metadata),
            "actor_user_id": actor_user_id,
        }
        return uuid4()


def _signer():
    provider = InMemoryEd25519KeyProvider()
    key_id = "ttl-test-key-2026-01"
    public = provider.add_generated_key(key_id)
    now = datetime.now(timezone.utc)
    record = SigningKeyRecord(
        key_id=key_id,
        algorithm="ED25519",
        public_key_bytes=public,
        public_key_sha256=sha256(public).hexdigest(),
        not_before=now - timedelta(minutes=2),
    )
    events = (
        create_key_event(key_id, "REGISTERED", created_at=now - timedelta(minutes=1), lifecycle_sequence=1),
        create_key_event(key_id, "ACTIVATED", created_at=now - timedelta(seconds=30), lifecycle_sequence=2),
    )
    return Ed25519ManifestSigner(provider, _Directory(record, events))


def _request(content=b'{"status":"final"}', **overrides):
    values = {
        "workspace_id": 17,
        "producer_domain": "REPORTING",
        "producer_kind": "INSTITUTIONAL_REPORT",
        "producer_artifact_ref": "report-abc-001",
        "producer_version": "report-contract-2",
        "artifact_version": 1,
        "artifact_role": "FINAL_REPORT",
        "file_name": "report.json",
        "media_type": "application/json",
        "classification": "CONFIDENTIAL",
        "content": content,
        "actor_user_id": 9,
        "producer_metadata": {"report_family": "quarterly", "renderer_id": "reporting-v2"},
    }
    values.update(overrides)
    return ProducerArtifactRegistration(**values)


def _service(tmp_path, session=None, monkeypatch=None, *, commit_replay=False):
    current = session or _Session()
    calls = {"reserve": [], "commit": []}

    def reserve_storage(_db, **kwargs):
        calls["reserve"].append(kwargs)
        return {
            "usage_reservation_id": "00000000-0000-4000-8000-000000000091",
            "reservation_status": "reserved",
            "idempotent_replay": False,
        }

    def commit_storage(_db, **kwargs):
        calls["commit"].append(kwargs)
        return {
            "usage_reservation_id": kwargs["reservation_id"],
            "reservation_status": "committed",
            "idempotent_replay": bool(commit_replay),
        }

    if monkeypatch is not None:
        import app.services.entitlements_v2.storage as storage_quota
        monkeypatch.setattr(storage_quota, "reserve_storage_bytes", reserve_storage)
        monkeypatch.setattr(storage_quota, "commit_storage_bytes", commit_storage)

    store = FileSystemContentAddressedStore(tmp_path / "objects")
    preservation = ArtifactPreservationService(store, allow_application_append_only=True)
    repository = _Repository(current)
    service = ArtifactIntegrityRegistrationService(
        current,
        preservation=preservation,
        signer=_signer(),
        repository=repository,
    )
    current.storage_quota_calls = calls
    return service, current, repository


def test_registration_preserves_signs_and_registers_in_caller_transaction(tmp_path, monkeypatch):
    service, session, repository = _service(tmp_path, monkeypatch=monkeypatch)
    result = service.register(_request())

    assert result.workspace_id == 17
    assert result.artifact_version == 1
    assert result.idempotent_replay is False
    assert repository.calls == 1
    assert repository.last_signed.manifest.classification == "CONFIDENTIAL"
    assert repository.last_signed.manifest.producer_metadata["_integrity_format_family"] == "JSON"
    assert repository.last_signed.manifest.storage_reference.provider == "TTL_CAS_FS_V1"
    assert repository.last_signed.manifest.canonical_snapshot is not None
    assert any("pg_advisory_xact_lock" in statement for statement, _ in session.statements)
    assert not any("COMMIT" in statement.upper() for statement, _ in session.statements)
    assert session.storage_quota_calls["reserve"][0]["byte_length"] == len(_request().content)
    assert session.storage_quota_calls["reserve"][0]["operation_key"] == "artifact_integrity.retained_artifact.register"
    assert session.storage_quota_calls["commit"][0]["byte_length"] == len(_request().content)
    assert session.storage_quota_calls["commit"][0]["reservation_id"] == "00000000-0000-4000-8000-000000000091"


def test_registration_replay_is_idempotent_and_does_not_resign_or_insert(tmp_path, monkeypatch):
    service, session, repository = _service(tmp_path, monkeypatch=monkeypatch)
    first = service.register(_request())
    second = service.register(_request())

    assert first.registration_key == second.registration_key
    assert first.artifact_id == second.artifact_id
    assert second.idempotent_replay is True
    assert second.manifest_sha256 == first.manifest_sha256
    assert repository.calls == 1


def test_same_producer_version_with_different_bytes_is_a_conflict(tmp_path, monkeypatch):
    service, _, repository = _service(tmp_path, monkeypatch=monkeypatch)
    service.register(_request())
    with pytest.raises(RegistrationIdempotencyConflict):
        service.register(_request(b'{"status":"changed"}'))
    assert repository.calls == 1


def test_workspace_context_must_match_request(tmp_path, monkeypatch):
    session = _Session(workspace_id=18)
    service, _, repository = _service(tmp_path, session, monkeypatch=monkeypatch)
    with pytest.raises(WorkspaceContextMismatch):
        service.register(_request())
    assert repository.calls == 0


def test_sensitive_metadata_keys_are_rejected_before_registration(tmp_path, monkeypatch):
    with pytest.raises(SensitiveProducerMetadataError):
        _request(producer_metadata={"connection_id": "abc", "pairing_token": "must-not-leak"})
    service, _, repository = _service(tmp_path, monkeypatch=monkeypatch)
    with pytest.raises(SensitiveProducerMetadataError):
        service.register(_request(producer_metadata={"api_key": "must-not-leak"}))
    assert repository.calls == 0


def test_identity_and_registration_key_are_stable_for_same_producer_version():
    one = derive_artifact_identity(_request())
    two = derive_artifact_identity(_request())
    assert one == two


def test_enforce_mode_rejects_missing_registrar():
    with pytest.raises(ArtifactIntegrityConfigurationError):
        ArtifactIntegrityCoordinator(ArtifactIntegrityMode.ENFORCE)


def test_disabled_mode_is_explicit_and_does_not_call_registrar():
    class _Never:
        def register(self, request):
            raise AssertionError("disabled mode must not invoke registrar")

    coordinator = ArtifactIntegrityCoordinator(ArtifactIntegrityMode.DISABLED, _Never())
    assert coordinator.register(_request()) is None
    assert coordinator.enabled is False



def test_storage_quota_rejection_happens_before_preservation_or_registration(tmp_path, monkeypatch):
    service, session, repository = _service(tmp_path, monkeypatch=monkeypatch)

    import app.services.entitlements_v2.storage as storage_quota

    def reject_storage(_db, **kwargs):
        raise QuotaExceeded("quota_exceeded:quota.storage.bytes")

    monkeypatch.setattr(storage_quota, "reserve_storage_bytes", reject_storage)

    with pytest.raises(QuotaExceeded, match="quota.storage.bytes"):
        service.register(_request())

    assert repository.calls == 0
    assert session.storage_quota_calls["commit"] == []
    assert list((tmp_path / "objects").rglob("*")) == []


def test_storage_quota_commit_replay_fails_closed(tmp_path, monkeypatch):
    service, _, repository = _service(
        tmp_path,
        monkeypatch=monkeypatch,
        commit_replay=True,
    )

    with pytest.raises(Exception, match="artifact_storage_quota_commit_replayed"):
        service.register(_request())

    assert repository.calls == 1


def test_invalid_mode_is_rejected():
    with pytest.raises(ArtifactIntegrityConfigurationError):
        ArtifactIntegrityCoordinator("SHADOW")
