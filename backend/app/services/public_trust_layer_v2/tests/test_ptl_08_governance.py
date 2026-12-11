from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.public_trust_layer_v2.services.publication_governance_service import (
    AUDIENCE_PURPOSE_POLICY,
    POLICY_VERSION,
    PTLGovernanceValidationError,
    _verify_event_chain,
    build_disclosure_projection,
    canonical_governance_json,
    normalize_recipient_reference,
    validate_audience_purpose,
)


def _draft_payload(*, status: str = "ACTIVE", sections=None, source_values=None):
    return {
        "schema_version": 1,
        "snapshot_kind": "DRAFT_PREVIEW",
        "identity": {
            "publication_id": str(uuid4()),
            "publication_version": 1,
            "publication_type": "SUBJECT_PROFILE",
            "workspace_id": 11,
            "subject_id": str(uuid4()),
            "subject_type": "INSTITUTION",
            "subject_code": "INTERNAL-SUBJECT-REF",
        },
        "scope": {
            "profile_version": 3,
            "subject_status": status,
            "included_sections": sections if sections is not None else ["institutional_identity"],
            "section_order": sections if sections is not None else ["institutional_identity"],
        },
        "canonical_sources": source_values if source_values is not None else {
            "claim_operations": [],
            "verification": [],
            "evidence_registry": [],
            "trust_intelligence": [],
            "market_environment": [],
            "investigation_centre": [],
        },
        "subject_projection": {
            "display_name": "Aurum Capital",
            "legal_name": "Aurum Capital Limited",
            "jurisdiction": "Tanzania",
            "website_url": "https://example.invalid",
            "description": "Institutional profile description.",
        },
        "subject_relationships": [{"relationship_id": str(uuid4()), "target_subject_id": str(uuid4())}],
        "audit": {"created_by_user_id": 21},
    }


def test_policy_version_and_audience_purpose_matrix_are_explicit():
    assert POLICY_VERSION == "PTL-DISCLOSURE-2026.1"
    assert set(AUDIENCE_PURPOSE_POLICY) == {
        "ALLOCATOR", "REGULATOR", "INDEPENDENT_AUDITOR",
        "MANAGEMENT_REPRESENTATIVE", "INTERNAL_USER",
    }
    assert validate_audience_purpose("allocator", "allocator_due_diligence") == ("ALLOCATOR", "ALLOCATOR_DUE_DILIGENCE")
    for unsupported in ("PUBLIC", "AUTHORIZED_EXTERNAL", "UNKNOWN"):
        with pytest.raises(PTLGovernanceValidationError):
            validate_audience_purpose(unsupported, "LEGAL_PROCESS")


def test_opaque_recipient_reference_rejects_direct_personal_contact_and_urls():
    assert normalize_recipient_reference("PTLR-0123456789ABCDEF01234567", audience_class="ALLOCATOR") == "PTLR-0123456789ABCDEF01234567"
    with pytest.raises(PTLGovernanceValidationError):
        normalize_recipient_reference(None, audience_class="ALLOCATOR")
    for invalid in ("person@example.invalid", "https://example.invalid", "ALLOCATOR-REG-000124", "ALLOCATOR 0001", "../recipient"):
        with pytest.raises(PTLGovernanceValidationError):
            normalize_recipient_reference(invalid, audience_class="ALLOCATOR")


def test_disclosure_projection_contains_only_allowlisted_identity_fields():
    projection = build_disclosure_projection(
        draft_payload=_draft_payload(),
        audience_class="ALLOCATOR",
        purpose_code="ALLOCATOR_DUE_DILIGENCE",
        permitted_fields=["display_name", "jurisdiction"],
    )

    assert projection["subject"] == {
        "subject_type": "INSTITUTION",
        "display_name": "Aurum Capital",
        "jurisdiction": "Tanzania",
    }
    assert projection["disclosure"]["permitted_fields"] == ["display_name", "jurisdiction"]
    assert "legal_name" in projection["disclosure"]["redacted_fields"]
    assert projection["limitations"]

    serialized = canonical_governance_json(projection)
    for internal_name in (
        "workspace_id", "subject_id", "subject_code", "publication_id",
        "relationship_id", "target_subject_id", "created_by_user_id",
        "source_profile_version", "source_snapshot_sha256",
    ):
        assert internal_name not in serialized


def test_disclosure_projection_fails_closed_for_non_identity_sections():
    with pytest.raises(PTLGovernanceValidationError, match="Unsupported profile sections"):
        build_disclosure_projection(
            draft_payload=_draft_payload(sections=["institutional_identity", "claims"]),
            audience_class="ALLOCATOR",
            purpose_code="ALLOCATOR_DUE_DILIGENCE",
            permitted_fields=["display_name"],
        )


def test_disclosure_projection_fails_closed_when_canonical_sources_are_materialized():
    sources = _draft_payload()["canonical_sources"]
    sources["verification"] = [{"claim_id": 1001}]
    with pytest.raises(PTLGovernanceValidationError, match="canonical source projections"):
        build_disclosure_projection(
            draft_payload=_draft_payload(source_values=sources),
            audience_class="ALLOCATOR",
            purpose_code="ALLOCATOR_DUE_DILIGENCE",
            permitted_fields=["display_name"],
        )


def test_disclosure_projection_requires_active_subject_and_display_name():
    with pytest.raises(PTLGovernanceValidationError, match="ACTIVE"):
        build_disclosure_projection(
            draft_payload=_draft_payload(status="DRAFT"),
            audience_class="ALLOCATOR",
            purpose_code="ALLOCATOR_DUE_DILIGENCE",
            permitted_fields=["display_name"],
        )

    payload = _draft_payload()
    payload["subject_projection"]["display_name"] = "   "
    with pytest.raises(PTLGovernanceValidationError, match="display name"):
        build_disclosure_projection(
            draft_payload=payload,
            audience_class="ALLOCATOR",
            purpose_code="ALLOCATOR_DUE_DILIGENCE",
            permitted_fields=["display_name"],
        )


def test_disclosure_projection_rejects_unsupported_or_duplicate_fields():
    with pytest.raises(PTLGovernanceValidationError, match="Unsupported disclosure field"):
        build_disclosure_projection(
            draft_payload=_draft_payload(),
            audience_class="ALLOCATOR",
            purpose_code="ALLOCATOR_DUE_DILIGENCE",
            permitted_fields=["display_name", "subject_code"],
        )
    with pytest.raises(PTLGovernanceValidationError, match="unique list"):
        build_disclosure_projection(
            draft_payload=_draft_payload(),
            audience_class="ALLOCATOR",
            purpose_code="ALLOCATOR_DUE_DILIGENCE",
            permitted_fields=["display_name", "display_name"],
        )


def test_canonical_governance_json_is_order_independent_and_utc_normalized():
    instant = datetime(2026, 11, 26, 10, 0, tzinfo=timezone.utc)
    left = {"z": 2, "a": {"time": instant}}
    right = {"a": {"time": instant}, "z": 2}
    assert canonical_governance_json(left) == canonical_governance_json(right)
    assert "2026-11-26T10:00:00+00:00" in canonical_governance_json(left)


def _event(sequence: int, previous_hash: str | None, *, event_type: str):
    event_id = uuid4()
    publication_id = uuid4()
    # A fixed publication ID is patched by the chain builder below.
    return SimpleNamespace(
        event_id=event_id,
        workspace_id=11,
        publication_id=publication_id,
        event_sequence=sequence,
        event_type=event_type,
        actor_user_id=21,
        disclosure_snapshot_id=None,
        recipient_grant_id=None,
        event_payload={"transition": event_type},
        previous_event_sha256=previous_hash,
        event_sha256="",
        created_at=datetime(2026, 11, 26, 10, sequence, tzinfo=timezone.utc),
    )


def test_governance_event_hash_chain_accepts_valid_order_and_rejects_tampering():
    publication_id = uuid4()
    first = _event(1, None, event_type="DISCLOSURE_SNAPSHOT_CREATED")
    first.publication_id = publication_id
    first.event_sha256 = __import__("hashlib").sha256(canonical_governance_json({
        "event_id": str(first.event_id),
        "workspace_id": first.workspace_id,
        "publication_id": str(first.publication_id),
        "event_sequence": first.event_sequence,
        "event_type": first.event_type,
        "actor_user_id": first.actor_user_id,
        "disclosure_snapshot_id": None,
        "recipient_grant_id": None,
        "event_payload": first.event_payload,
        "previous_event_sha256": None,
        "created_at": first.created_at,
    }).encode("utf-8")).hexdigest()

    second = _event(2, first.event_sha256, event_type="SUBMITTED_FOR_DISCLOSURE_REVIEW")
    second.publication_id = publication_id
    second.event_sha256 = __import__("hashlib").sha256(canonical_governance_json({
        "event_id": str(second.event_id),
        "workspace_id": second.workspace_id,
        "publication_id": str(second.publication_id),
        "event_sequence": second.event_sequence,
        "event_type": second.event_type,
        "actor_user_id": second.actor_user_id,
        "disclosure_snapshot_id": None,
        "recipient_grant_id": None,
        "event_payload": second.event_payload,
        "previous_event_sha256": second.previous_event_sha256,
        "created_at": second.created_at,
    }).encode("utf-8")).hexdigest()

    assert _verify_event_chain([first, second]) is True
    second.event_payload = {"transition": "ALTERED"}
    assert _verify_event_chain([first, second]) is False
    assert _verify_event_chain([second, first]) is False


def test_public_recipient_endpoint_uses_header_only_and_no_store_response():
    from pathlib import Path

    route_path = Path(__file__).resolve().parents[3] / "api" / "routes" / "ptl_recipient_access_v2.py"
    source = route_path.read_text(encoding="utf-8")
    assert 'alias="X-PTL-Recipient-Token"' in source
    assert 'alias="X-PTL-Recipient-Reference"' in source
    assert "resolve_recipient_content(db, recipient_token, recipient_reference)" in source
    assert "Cache-Control" in source and "private, no-store" in source
    assert "X-Robots-Tag" in source
    assert "recipient_token: str | None = Header" in source


def test_orm_contract_preserves_draft_preview_only_source_snapshot():
    from app.models.public_trust_layer_v2 import PTLPublicationSnapshotV2

    from sqlalchemy import CheckConstraint

    checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in PTLPublicationSnapshotV2.__table__.constraints
        if isinstance(constraint, CheckConstraint) and getattr(constraint, "name", None)
    }
    assert checks.get("ck_ttl_ptl_snapshot_kind_v2") == "snapshot_kind = 'DRAFT_PREVIEW'"
    assert "uq_ttl_ptl08_source_snapshot_ref_v2" in {
        index.name for index in PTLPublicationSnapshotV2.__table__.indexes
    }
def test_disclosure_snapshot_serialization_includes_persisted_permitted_fields():
    from types import SimpleNamespace

    from app.services.public_trust_layer_v2.services.publication_governance_service import (
        _serialize_disclosure,
    )

    permitted_fields = ["display_name", "website_url"]
    row = SimpleNamespace(
        snapshot_id="snapshot-ptl08",
        publication_version=1,
        source_snapshot_id="source-snapshot-ptl08",
        source_snapshot_sha256="a" * 64,
        audience_class="ALLOCATOR",
        purpose_code="ALLOCATOR_DUE_DILIGENCE",
        policy_version="ptl-disclosure-policy-v1",
        permitted_fields=permitted_fields,
        disclosure_sha256="b" * 64,
        disclosure_payload={
            "disclosure": {"permitted_fields": permitted_fields}
        },
        created_by_user_id=1,
        created_at=None,
    )

    serialized = _serialize_disclosure(row)

    assert serialized["permitted_fields"] == permitted_fields
