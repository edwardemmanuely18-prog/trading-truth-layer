from __future__ import annotations

import base64
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.services.artifact_integrity_v2.canonical import canonical_json_sha256
from app.services.artifact_integrity_v2.contracts import (
    ArtifactIdentity,
    ArtifactIntegrityContractError,
    ArtifactManifest,
    CanonicalContentSnapshotReference,
    ComponentFingerprint,
    SignedArtifactManifest,
    SourceLineageReference,
    StorageReference,
)

HASH = "a" * 64


def identity():
    return ArtifactIdentity(
        workspace_id=7,
        artifact_id=uuid4(),
        artifact_version=1,
        producer_domain="REPORTING_V2",
        producer_kind="INSTITUTIONAL_REPORT",
        producer_artifact_ref="report-123",
        producer_version="1",
    )


def test_storage_reference_requires_immutable_safe_reference():
    assert StorageReference("ptl_local", "reports/a/file.pdf").provider == "PTL_LOCAL"
    with pytest.raises(ArtifactIntegrityContractError):
        StorageReference("PTL_LOCAL", "../private/file.pdf")
    with pytest.raises(ArtifactIntegrityContractError):
        StorageReference("PTL_LOCAL", "reports/a/file.pdf", immutable=False)


def test_source_lineage_requires_valid_hash_and_stable_identity():
    source = SourceLineageReference("IIS", "WORKPAPER", "wp-1", "3", HASH, "DERIVED_FROM")
    assert source.source_domain == "IIS"
    with pytest.raises(ArtifactIntegrityContractError):
        SourceLineageReference("IIS", "WORKPAPER", "wp-1", "3", "bad", "DERIVED_FROM")


def test_component_fingerprints_require_unique_component_ids():
    component = ComponentFingerprint("page-1", "PDF_PAGE_TEXT", "page/1", 0, 12, HASH)
    manifest = ArtifactManifest(
        identity=identity(), artifact_role="REPORT", file_name="report.pdf",
        media_type="application/pdf", classification="CONFIDENTIAL", byte_length=12,
        content_sha256=HASH, canonical_content_sha256=HASH,
        storage_reference=StorageReference("REPORTING_V2", "reports/a/report.pdf"),
        created_at=datetime.now(timezone.utc), components=(component,),
    )
    assert manifest.components[0].component_id == "page-1"
    with pytest.raises(ArtifactIntegrityContractError):
        ArtifactManifest(
            identity=identity(), artifact_role="REPORT", file_name="report.pdf",
            media_type="application/pdf", classification="CONFIDENTIAL", byte_length=12,
            content_sha256=HASH, canonical_content_sha256=HASH,
            storage_reference=StorageReference("REPORTING_V2", "reports/a/report.pdf"),
            created_at=datetime.now(timezone.utc), components=(component, component),
        )


def test_artifact_manifest_rejects_naive_datetime_and_public_classification():
    base = dict(
        identity=identity(), artifact_role="REPORT", file_name="report.pdf",
        media_type="application/pdf", byte_length=12, content_sha256=HASH,
        canonical_content_sha256=HASH,
        storage_reference=StorageReference("REPORTING_V2", "reports/a/report.pdf"),
    )
    with pytest.raises(ArtifactIntegrityContractError):
        ArtifactManifest(**base, classification="CONFIDENTIAL", created_at=datetime.now())
    with pytest.raises(ArtifactIntegrityContractError):
        ArtifactManifest(**base, classification="PUBLIC", created_at=datetime.now(timezone.utc))


def test_signature_contract_accepts_only_64_byte_ed25519_signature():
    signature = base64.b64encode(b"x" * 64).decode("ascii")
    manifest = ArtifactManifest(
        identity=identity(), artifact_role="REPORT", file_name="report.pdf",
        media_type="application/pdf", classification="CONFIDENTIAL", byte_length=12,
        content_sha256=HASH, canonical_content_sha256=HASH,
        storage_reference=StorageReference("REPORTING_V2", "reports/a/report.pdf"),
        created_at=datetime.now(timezone.utc),
    )
    manifest_hash = canonical_json_sha256(manifest)
    signed = SignedArtifactManifest(manifest, manifest_hash, "ed25519", "key-2026-01", signature)
    assert signed.signature_algorithm == "ED25519"
    with pytest.raises(ArtifactIntegrityContractError):
        SignedArtifactManifest(manifest, HASH, "ed25519", "key-2026-01", signature)
    with pytest.raises(ArtifactIntegrityContractError):
        SignedArtifactManifest(manifest, manifest_hash, "RSA", "key-2026-01", signature)


def test_integrity_event_type_matches_database_constraint():
    from app.services.artifact_integrity_v2.contracts import ArtifactIntegrityEvent

    assert ArtifactIntegrityEvent("registered").event_type == "REGISTERED"
    for invalid in ("A", "AB", "REGISTERED-EVENT", "9_REGISTERED", "REGISTERED EVENT"):
        with pytest.raises(ArtifactIntegrityContractError):
            ArtifactIntegrityEvent(invalid)


def test_canonical_content_snapshot_is_hash_pinned_and_immutable():
    canonical_hash = "b" * 64
    snapshot = CanonicalContentSnapshotReference(
        storage_reference=StorageReference("ARTIFACT_INTEGRITY", "snapshots/report-123/v1/content.json"),
        content_sha256=canonical_hash,
        media_type="application/json",
        schema_id="ttl.canonical-content.pdf-v1",
    )
    manifest = ArtifactManifest(
        identity=identity(), artifact_role="REPORT", file_name="report.pdf",
        media_type="application/pdf", classification="CONFIDENTIAL", byte_length=12,
        content_sha256=HASH, canonical_content_sha256=canonical_hash,
        storage_reference=StorageReference("REPORTING_V2", "reports/a/report.pdf"),
        created_at=datetime.now(timezone.utc), canonical_snapshot=snapshot,
    )
    assert manifest.canonical_snapshot.content_sha256 == manifest.canonical_content_sha256
    with pytest.raises(ArtifactIntegrityContractError):
        ArtifactManifest(
            identity=identity(), artifact_role="REPORT", file_name="report.pdf",
            media_type="application/pdf", classification="CONFIDENTIAL", byte_length=12,
            content_sha256=HASH, canonical_content_sha256=HASH,
            storage_reference=StorageReference("REPORTING_V2", "reports/a/report.pdf"),
            created_at=datetime.now(timezone.utc), canonical_snapshot=snapshot,
        )
