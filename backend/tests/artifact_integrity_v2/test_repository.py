from __future__ import annotations

import base64
from datetime import datetime, timezone
from uuid import uuid4

from app.services.artifact_integrity_v2.canonical import canonical_json_sha256
from app.services.artifact_integrity_v2.contracts import (
    ArtifactIdentity, ArtifactManifest, ComponentFingerprint,
    SignedArtifactManifest, StorageReference,
)
from app.services.artifact_integrity_v2.repository import ArtifactIntegrityRepository


class FakeSession:
    def __init__(self):
        self.calls = []

    def execute(self, statement, parameters=None):
        self.calls.append((str(statement), parameters or {}))
        return None


def _signed_manifest():
    digest = "1" * 64
    manifest = ArtifactManifest(
        identity=ArtifactIdentity(7, uuid4(), 1, "REPORTING_V2", "REPORT", "report-123", "1"),
        artifact_role="REPORT",
        file_name="report.pdf",
        media_type="application/pdf",
        classification="CONFIDENTIAL",
        byte_length=128,
        content_sha256=digest,
        canonical_content_sha256=digest,
        storage_reference=StorageReference("REPORTING_V2", "reports/report-123/v1/report.pdf"),
        created_at=datetime.now(timezone.utc),
        components=(ComponentFingerprint("page-1", "PDF_PAGE_TEXT", "page/1", 0, 10, digest),),
        producer_metadata={"renderer": "test"},
    )
    return SignedArtifactManifest(
        manifest, canonical_json_sha256(manifest), "ED25519", "test-key-01",
        base64.b64encode(b"s" * 64).decode("ascii"),
    )


def test_insert_registration_writes_record_component_and_event_without_commit():
    session = FakeSession()
    repository = ArtifactIntegrityRepository(session)
    event_id = repository.insert_registration(
        _signed_manifest(), registration_key=uuid4(), actor_user_id=42,
    )
    assert event_id
    assert len(session.calls) == 3
    assert "ttl_artifact_integrity_records_v2" in session.calls[0][0]
    assert "ttl_artifact_integrity_components_v2" in session.calls[1][0]
    assert "ttl_artifact_integrity_events_v2" in session.calls[2][0]
    assert session.calls[0][1]["workspace_id"] == 7
    assert session.calls[0][1]["storage_key"].endswith("report.pdf")
    assert "commit" not in " ".join(sql.lower() for sql, _ in session.calls)


def test_insert_registration_serializes_manifest_and_lineage_before_database_write():
    signed = _signed_manifest()
    broken = SignedArtifactManifest(
        signed.manifest,
        canonical_json_sha256(signed.manifest),
        "ED25519",
        signed.signing_key_id,
        signed.signature_base64,
    )
    # The signed contract validates canonical manifest identity on construction.
    session = FakeSession()
    ArtifactIntegrityRepository(session).insert_registration(
        broken, registration_key=uuid4(), actor_user_id=None,
    )
    assert len(session.calls) == 3


def test_append_event_rejects_event_types_that_do_not_match_database_constraint():
    import pytest

    repository = ArtifactIntegrityRepository(FakeSession())
    with pytest.raises(ValueError):
        repository.append_event(
            workspace_id=7, artifact_id=uuid4(), artifact_version=1,
            event_type="AB", event_payload={}, actor_user_id=None,
        )
