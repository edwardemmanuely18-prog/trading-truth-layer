from __future__ import annotations

import hashlib
import re
from uuid import uuid4

import pytest

from app.services.artifact_integrity_v2.ptl_integration import (
    PTLArtifactIntegrityError,
    build_ptl_registration_request,
    read_ptl_artifact_bytes,
    resolve_ptl_runtime_for_registration,
)
from app.services.artifact_integrity_v2.integration_mode import ArtifactIntegrityConfigurationError


class _Session:
    def __init__(self):
        self.info = {}


class _LegacyStorage:
    def __init__(self, value=b"legacy"):
        self.value = value
        self.calls = []

    def get(self, key):
        self.calls.append(key)
        return self.value


def _source_ref() -> str:
    return "Canonical claim AC-41 — locked version / allocator scope"


def _lineage() -> dict:
    return {
        "snapshot_ref": "PTL_RENDER_INPUT:claim-41:v3",
        "snapshot_sha256": hashlib.sha256(b"canonical PTL render input").hexdigest(),
        "sources": [
            {
                "source_ref": _source_ref(),
                "source_domain": "Claim Operations UCS",
                "object_type": "Locked Public Claim Version",
                "source_version": "Version 3 / 2026 Q4",
                "content_sha256": hashlib.sha256(b"authoritative source bytes").hexdigest(),
                "relationship": "Defines Claim Scope",
            },
            {
                "source_ref": "unhashed display-only source",
                "source_domain": "PTL",
                "object_type": "DISPLAY_REFERENCE",
                "source_version": "n/a",
                "content_sha256": None,
                "relationship": "SUPPORTS",
            },
        ],
    }


def test_ptl_pdf_request_preserves_identity_hashes_and_safe_lineage_tokens():
    artifact_id = uuid4()
    content = b"%PDF-1.7\nPTL final immutable PDF bytes"
    request = build_ptl_registration_request(
        workspace_id=17,
        artifact_id=artifact_id,
        artifact_version=2,
        artifact_type="INSTITUTIONAL_CLAIM_REPORT",
        classification="CONFIDENTIAL",
        actor_user_id=91,
        file_name="ptl_claim_report_v2.pdf",
        media_type="application/pdf",
        content=content,
        lineage=_lineage(),
        renderer_metadata={"renderer_id": "ptl-renderer", "renderer_version": "2.0"},
    )

    assert request.workspace_id == 17
    assert request.artifact_id == artifact_id
    assert request.artifact_version == 2
    assert request.producer_domain == "PUBLIC_TRUST_LAYER"
    assert request.producer_kind == "INSTITUTIONAL_CLAIM_REPORT"
    assert request.producer_artifact_ref == str(artifact_id)
    assert request.actor_user_id == 91
    assert request.classification == "CONFIDENTIAL"
    assert request.content == content
    assert len(request.source_lineage) == 2  # one hash-pinned source + canonical snapshot
    assert all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,255}", item.source_ref) for item in request.source_lineage)
    assert _source_ref() not in str(request.producer_metadata)
    assert request.producer_metadata["ptl_publication_authorized"] is False
    assert request.producer_metadata["ptl_external_access_enabled"] is False
    assert request.producer_metadata["ptl_unhashed_source_reference_count"] == 1
    assert request.producer_metadata["ptl_renderer_id"] == "ptl-renderer"


def test_ptl_zip_request_accepts_evidence_bundle_and_uses_internal_classification():
    request = build_ptl_registration_request(
        workspace_id=3,
        artifact_id=uuid4(),
        artifact_version=1,
        artifact_type="EVIDENCE_BUNDLE",
        classification="INTERNAL",
        actor_user_id=8,
        file_name="ptl_bundle_v1.zip",
        media_type="application/zip",
        content=b"PK\x03\x04" + b"zip payload",
        lineage=_lineage(),
    )
    assert request.media_type == "application/zip"
    assert request.classification == "INTERNAL"
    assert request.producer_kind == "EVIDENCE_BUNDLE"


@pytest.mark.parametrize("artifact_type", ["VERIFICATION_CERTIFICATE", "ALLOCATOR_DUE_DILIGENCE_REPORT", "INVESTIGATION_REPORT_PROJECTION"])
def test_remaining_ptl_producer_families_are_supported(artifact_type: str):
    classification = "RESTRICTED" if artifact_type == "INVESTIGATION_REPORT_PROJECTION" else "CONFIDENTIAL"
    request = build_ptl_registration_request(
        workspace_id=3,
        artifact_id=uuid4(),
        artifact_version=4,
        artifact_type=artifact_type,
        classification=classification,
        actor_user_id=8,
        file_name="ptl_output.pdf",
        media_type="application/pdf",
        content=b"%PDF-1.7\nfinal bytes",
        lineage=_lineage(),
    )
    assert request.producer_kind == artifact_type
    assert request.classification == classification


def test_ptl_public_classification_is_rejected():
    with pytest.raises(ValueError, match="classification"):
        build_ptl_registration_request(
            workspace_id=1,
            artifact_id=uuid4(),
            artifact_version=1,
            artifact_type="VERIFICATION_CERTIFICATE",
            classification="PUBLIC",
            actor_user_id=1,
            file_name="certificate.pdf",
            media_type="application/pdf",
            content=b"%PDF-1.7\nbytes",
            lineage=_lineage(),
        )


def test_ptl_rejects_invalid_final_media_signature_and_source_hash():
    with pytest.raises(ValueError, match="PDF signature"):
        build_ptl_registration_request(
            workspace_id=1, artifact_id=uuid4(), artifact_version=1,
            artifact_type="VERIFICATION_CERTIFICATE", classification="CONFIDENTIAL",
            actor_user_id=1, file_name="bad.pdf", media_type="application/pdf",
            content=b"not a PDF", lineage=_lineage(),
        )
    bad_lineage = _lineage()
    bad_lineage["sources"][0]["content_sha256"] = "not-a-hash"
    with pytest.raises(ValueError, match="malformed SHA-256"):
        build_ptl_registration_request(
            workspace_id=1, artifact_id=uuid4(), artifact_version=1,
            artifact_type="VERIFICATION_CERTIFICATE", classification="CONFIDENTIAL",
            actor_user_id=1, file_name="ok.pdf", media_type="application/pdf",
            content=b"%PDF-1.7\nbytes", lineage=bad_lineage,
        )


def test_shared_ptl_pointer_never_falls_back_to_local_legacy_storage():
    storage = _LegacyStorage()
    with pytest.raises(PTLArtifactIntegrityError, match="bound integrity storage runtime"):
        read_ptl_artifact_bytes(
            "ttlcas1-opaque-reference", workspace_id=12,
            session=_Session(), legacy_storage=storage,
        )
    assert storage.calls == []


def test_historical_local_ptl_pointer_remains_readable():
    storage = _LegacyStorage(b"historic PTL bytes")
    actual = read_ptl_artifact_bytes(
        "reports/legacy/artifact.pdf", workspace_id=12,
        session=_Session(), legacy_storage=storage,
    )
    assert actual == b"historic PTL bytes"
    assert storage.calls == ["reports/legacy/artifact.pdf"]


def test_mode_disabled_preserves_legacy_producer_path(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    assert resolve_ptl_runtime_for_registration(_Session(), 12) is None


def test_enforce_mode_requires_bound_workspace_runtime(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    with pytest.raises(ArtifactIntegrityConfigurationError, match="requires a request-bound"):
        resolve_ptl_runtime_for_registration(_Session(), 12)


def test_ptl_service_registers_both_pdf_and_zip_producers_and_reads_shared_bundle_children():
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[2]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")

    # One integration path covers the four PDF producer kinds; the separate
    # direct ZIP path must also use the same shared registration wrapper.
    assert source.count("register_and_store_ptl_artifact(") == 2
    assert "runtime.register_and_store(" not in source
    assert "read_ptl_artifact_bytes(" in source

    bundle_builder = source.split("def _build_bundle(", 1)[1].split("\ndef create_artifact(", 1)[0]
    assert "read_ptl_artifact_bytes(" in bundle_builder
    assert "_storage().get(row.storage_key)" not in bundle_builder

    create_builder = source.split("def create_artifact(", 1)[1].split("\n\n__all__", 1)[0]
    assert "resolve_ptl_runtime_for_registration(db, workspace_id)" in create_builder
    assert "PTL_EVIDENCE_BUNDLE_GENERATED" in create_builder
    assert "PTL_{artifact_type}_GENERATED" in create_builder
    assert "publication_authorized=False" in create_builder
    assert "external_access_enabled=False" in create_builder


def test_ptl_shared_storage_cleanup_never_deletes_preserved_originals():
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[2]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    cleanup = source.split("def _delete_uncommitted_legacy_artifact", 1)[1].split("\ndef _integrity_link_values", 1)[0]
    assert "is_shared_ptl_pointer" in cleanup
    assert "_storage().delete(storage_key)" in cleanup
    exception_paths = source.split("except IntegrityError as exc:", 1)[1]
    dispatcher = source.split("def _cleanup_artifact_only_before_commit(", 1)[1].split(
        "\ndef _integrity_link_values", 1
    )[0]
    assert "_delete_uncommitted_legacy_artifact(storage_key)" in dispatcher
    assert "if commit_attempted:" in dispatcher
    assert "_cleanup_artifact_only_before_commit(" in exception_paths
    assert 'commit_attempted=commit_state["attempted"]' in exception_paths
    assert "if not storage_key or is_shared_ptl_pointer(str(storage_key))" in cleanup


def test_ptl_model_requires_a_non_null_manifest_hash_and_unique_shared_record_link():
    from app.models.public_trust_layer_v2 import PTLArtifactV2

    checks = {
        item.name: str(item.sqltext)
        for item in PTLArtifactV2.__table__.constraints
        if getattr(item, "name", None)
    }
    link_check = checks["ck_ttl_ptl_artifact_integrity_link_v2"].lower()
    assert "integrity_manifest_sha256 is not null" in link_check
    assert "integrity_artifact_version = artifact_version" in link_check
    unique_link_indexes = [
        item for item in PTLArtifactV2.__table__.indexes
        if item.name == "uq_ttl_ptl_artifact_integrity_record_v2"
    ]
    assert len(unique_link_indexes) == 1
    assert unique_link_indexes[0].unique is True


def test_ptl_pdf_render_path_embeds_exact_claim_qr_before_storage() -> None:
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[2]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    create_builder = source.split("def create_artifact(", 1)[1].split("\n\n__all__", 1)[0]
    assert "proof_eligible_type = artifact_type in {" in create_builder
    assert "\"ALLOCATOR_DUE_DILIGENCE_REPORT\"" in create_builder
    assert 'verification_kind = "TVS_CLAIM"' in create_builder
    assert 'verification_kind = "REPORT_ARTIFACT"' in create_builder
    assert "verification_uri: str | None = None" in create_builder
    assert "verification_ref: str | None = None" in create_builder
    assert "verification_ref = _mapping(lineage.get(\"internal_source_refs\")).get(\"verification_certificate_id\")" in create_builder
    assert "_canonical_claim_verification_url(verification_ref)" in create_builder
    assert "renderer.render_with_verification(" in create_builder
    assert "verification_uri=verification_uri" in create_builder
    assert "verification_ref=verification_ref" in create_builder
    assert "verification_kind=\"TVS_CLAIM\"" in create_builder
    assert "stored, rendered = render_service.render_and_store(" in create_builder
    assert "verification_uri=verification_uri" in create_builder
    assert "verification_ref=verification_ref" in create_builder
    assert "rendered.content" in create_builder
    assert 'render_input_sha256=str(lineage["snapshot_sha256"])' in create_builder



def _allocator_source_fixture(claim_id: int, claim_version: int, snapshot_ref: str):
    import hashlib

    source_ref = (
        f"Canonical claim CLM-{claim_id:03d} · claim ID {claim_id} "
        f"· version {claim_version} · snapshot {snapshot_ref}"
    )
    source_sha256 = hashlib.sha256(
        f"claim:{claim_id}:version:{claim_version}".encode("utf-8")
    ).hexdigest()
    return (
        {
            "source_ref": source_ref,
            "source_domain": "CLAIM_OPERATIONS_UCS",
            "object_type": "LOCKED_PUBLIC_CLAIM_VERSION",
            "source_version": str(claim_version),
            "source_snapshot_ref": snapshot_ref,
            "content_sha256": source_sha256,
        },
        {
            "source_domain": "CLAIM_OPERATIONS_UCS",
            "source_type": "LOCKED_PUBLIC_CLAIM_VERSION",
            "source_ref": "PTLREF-" + hashlib.sha256(source_ref.encode("utf-8")).hexdigest(),
            "source_version": str(claim_version),
            "source_sha256": source_sha256,
        },
    )


def _allocator_internal_refs():
    return {
        "workspace_id": 17,
        "subject_id": "c3db2d69-90cf-4eab-9677-65c4e7d4dd18",
        "subject_version": 4,
        "claims": [
            {
                "claim_id": 61,
                "version_number": 1,
                "ucs_snapshot_ref": "ucs-v2:61:1:canonical",
            },
            {
                "claim_id": 60,
                "version_number": 3,
                "ucs_snapshot_ref": "ucs-v2:60:3:canonical",
            },
        ],
    }


def test_allocator_report_source_identity_accepts_exact_selected_claims_with_additional_tvs_source():
    from app.services.artifact_integrity_v2.public_verification import (
        _validate_allocator_source_identity,
    )

    row_a, signed_a = _allocator_source_fixture(61, 1, "ucs-v2:61:1:canonical")
    row_b, signed_b = _allocator_source_fixture(60, 3, "ucs-v2:60:3:canonical")
    tvs_row = {
        "source_ref": "TVS certificate TVS2-61",
        "source_domain": "TVS",
        "object_type": "CANONICAL_VERIFICATION_RESULT",
        "source_version": "TVS_V2",
        "source_snapshot_ref": "ucs-v2:61:1:canonical",
        "content_sha256": "b" * 64,
    }
    signed_tvs = {
        "source_domain": "TVS",
        "source_type": "CANONICAL_VERIFICATION_RESULT",
        "source_ref": "PTLREF-" + __import__("hashlib").sha256(
            tvs_row["source_ref"].encode("utf-8")
        ).hexdigest(),
        "source_version": "TVS_V2",
        "source_sha256": "b" * 64,
    }

    _validate_allocator_source_identity(
        _allocator_internal_refs(),
        workspace_id=17,
        source_rows=[row_a, tvs_row, row_b],
        signed_source_lineage=[signed_a, signed_tvs, signed_b],
    )


@pytest.mark.parametrize(
    "internal_refs,source_rows,signed_source_lineage,error",
    [
        (
            {**_allocator_internal_refs(), "workspace_id": 18},
            [],
            [],
            "authorized workspace",
        ),
        (
            {
                **_allocator_internal_refs(),
                "claims": [
                    {"claim_id": 61, "version_number": 1, "ucs_snapshot_ref": "ucs-v2:61:1:canonical"},
                    {"claim_id": 61, "version_number": 1, "ucs_snapshot_ref": "ucs-v2:61:1:canonical"},
                ],
            },
            [
                _allocator_source_fixture(61, 1, "ucs-v2:61:1:canonical")[0],
                _allocator_source_fixture(60, 3, "ucs-v2:60:3:canonical")[0],
            ],
            [
                _allocator_source_fixture(61, 1, "ucs-v2:61:1:canonical")[1],
                _allocator_source_fixture(60, 3, "ucs-v2:60:3:canonical")[1],
            ],
            "duplicate canonical claim version",
        ),
        (
            {
                **_allocator_internal_refs(),
                "claims": [
                    {"claim_id": 61, "version_number": 0, "ucs_snapshot_ref": "ucs-v2:61:0:canonical"},
                ],
            },
            [_allocator_source_fixture(61, 0, "ucs-v2:61:0:canonical")[0]],
            [_allocator_source_fixture(61, 0, "ucs-v2:61:0:canonical")[1]],
            "exact canonical claim-version",
        ),
    ],
)
def test_allocator_report_source_identity_fails_closed_for_invalid_selected_refs(
    internal_refs, source_rows, signed_source_lineage, error
):
    from app.services.artifact_integrity_v2.public_verification import (
        PublicArtifactVerificationValidationError,
        _validate_allocator_source_identity,
    )

    with pytest.raises(PublicArtifactVerificationValidationError, match=error):
        _validate_allocator_source_identity(
            internal_refs,
            workspace_id=17,
            source_rows=source_rows,
            signed_source_lineage=signed_source_lineage,
        )


def test_allocator_report_source_identity_rejects_changed_or_missing_signed_claim_lineage():
    from app.services.artifact_integrity_v2.public_verification import (
        PublicArtifactVerificationValidationError,
        _validate_allocator_source_identity,
    )

    row_a, signed_a = _allocator_source_fixture(61, 1, "ucs-v2:61:1:canonical")
    row_b, signed_b = _allocator_source_fixture(60, 3, "ucs-v2:60:3:canonical")
    changed_b = {
        **signed_b,
        "source_ref": "PTLREF-" + "f" * 64,
    }

    with pytest.raises(PublicArtifactVerificationValidationError, match="does not reconcile"):
        _validate_allocator_source_identity(
            _allocator_internal_refs(),
            workspace_id=17,
            source_rows=[row_a, row_b],
            signed_source_lineage=[signed_a, changed_b],
        )


def test_allocator_report_source_identity_rejects_unselected_claim_source_rows():
    from app.services.artifact_integrity_v2.public_verification import (
        PublicArtifactVerificationValidationError,
        _validate_allocator_source_identity,
    )

    row_a, signed_a = _allocator_source_fixture(61, 1, "ucs-v2:61:1:canonical")
    row_b, signed_b = _allocator_source_fixture(60, 3, "ucs-v2:60:3:canonical")
    extra_row, extra_signed = _allocator_source_fixture(99, 1, "ucs-v2:99:1:canonical")
    with pytest.raises(PublicArtifactVerificationValidationError, match="selected-claim index does not match"):
        _validate_allocator_source_identity(
            _allocator_internal_refs(),
            workspace_id=17,
            source_rows=[row_a, row_b, extra_row],
            signed_source_lineage=[signed_a, signed_b, extra_signed],
        )


