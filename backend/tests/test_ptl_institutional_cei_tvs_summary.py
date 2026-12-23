from __future__ import annotations

from types import SimpleNamespace

from app.services.public_trust_layer_v2.services import public_claims_service
from app.services.public_trust_layer_v2.services.claim_evidence_intelligence_projection import (
    summary_from_values,
)


def test_institutional_cei_summary_requires_exact_claim_version_and_current_hash() -> None:
    values = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "701",
        "cei_claim_version": "2",
        "cei_claim_type": "IDENTITY",
        "cei_composite_snapshot_id": "ucs-v2:701:2:registry-snapshot",
        "decision_state": "REVIEW_REQUIRED",
        "decision_title": "Identity evidence requires review",
        "decision_summary": "Two applicable requirements have evidence gaps.",
        "question_alignment_state": "ALIGNED",
        "effective_question_state": "CURRENT",
        "applicable_requirement_count": "5",
        "evaluated_applicable_requirement_count": "5",
        "requirements_with_evidence_gaps": "2",
        "key_findings_state": "MATERIALIZED",
        "key_findings_item_count": "3",
    }
    summary = summary_from_values(
        workspace_id=44,
        claim_id=701,
        version_number=2,
        snapshot_revision_id="revision-701-v2",
        composite_snapshot_id="ucs-v2r:701:2:revision-701-v2",
        source_claim_hash="a" * 64,
        canonical_claim_hash="a" * 64,
        canonical_claim_type="IDENTITY",
        provenance_status="CURRENT_HASH_MATCH",
        values=values,
    )

    assert summary["availability"] == "CURRENT_HASH_MATCH"
    assert summary["authority"] == "CLAIM_OPERATIONS_CEI"
    assert summary["workspace_id"] == 44
    assert summary["claim_id"] == 701
    assert summary["version_number"] == 2
    assert summary["decision_title"] == "Identity evidence requires review"
    assert summary["requirements_with_evidence_gaps"] == 2
    assert summary["sections"]["key_findings"] == {"state": "MATERIALIZED", "item_count": 3}
    assert "items" not in summary["sections"]["key_findings"]
    assert summary["snapshot"]["provenance_status"] == "CURRENT_HASH_MATCH"


def test_institutional_cei_summary_withholds_stale_hash_or_wrong_claim_identity() -> None:
    values = {
        "cei_schema_version": "1.8.0",
        "cei_claim_id": "702",
        "cei_claim_version": "2",
        "cei_claim_type": "IDENTITY",
        "cei_composite_snapshot_id": "ucs-v2:702:2:registry-snapshot",
    }
    summary = summary_from_values(
        workspace_id=44,
        claim_id=701,
        version_number=2,
        snapshot_revision_id="revision-701-v2",
        composite_snapshot_id="ucs-v2r:701:2:revision-701-v2",
        source_claim_hash="a" * 64,
        canonical_claim_hash="b" * 64,
        canonical_claim_type="IDENTITY",
        provenance_status="CURRENT_HASH_MATCH",
        values=values,
    )
    assert summary["availability"] == "NO_CURRENT_HASH_MATCH"
    assert summary["decision_title"] is None
    assert summary["sections"] == {}


def test_institutional_tvs_marks_non_locked_public_claim_out_of_scope_without_query(monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("Non-LOCKED/PUBLIC claims must not query the verification directory.")

    monkeypatch.setattr(public_claims_service, "_snapshot_public_claim_projections", forbidden)
    result = public_claims_service.load_institutional_claim_tvs_availability_summaries(
        object(),
        workspace_id=44,
        claims=(
            {
                "claim_id": 701,
                "version_number": 2,
                "lifecycle": "VERIFIED",
                "visibility": "PRIVATE",
            },
        ),
    )

    summary = result[(701, 2)]
    assert summary["availability"] == "NOT_IN_LOCKED_PUBLIC_SCOPE"
    assert summary["authority"] == "TVS"
    assert summary["verification_path"] is None
    assert "not a negative TVS result" in summary["notice"]


def test_institutional_tvs_requires_exact_current_hash_matched_locator(monkeypatch) -> None:
    identity = (44, 701, 2)
    projection = {
        "snapshot_revision_id": "revision-701-v2",
        "current_snapshot_revision_id": "revision-701-v2",
        "composite_snapshot_id": "ucs-v2r:701:2:revision-701-v2",
        "current_composite_snapshot_id": "ucs-v2r:701:2:revision-701-v2",
        "provenance_status": "CURRENT_HASH_MATCH",
        "current_provenance_status": "CURRENT_HASH_MATCH",
        "is_current": True,
        "source_claim_hash": "a" * 64,
        "current_source_claim_hash": "a" * 64,
        "verification": {"certificate_id": "cert-701"},
        "current_snapshot_generated_at": "2026-12-23T08:00:00+00:00",
    }
    monkeypatch.setattr(
        public_claims_service,
        "_snapshot_public_claim_projections",
        lambda db, **kwargs: {identity[:2]: projection},
    )
    monkeypatch.setattr(
        public_claims_service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        public_claims_service,
        "_locate_public_verification_records",
        lambda db, *, certificate_ids: (
            {"cert-701": identity},
            frozenset(),
        ),
    )
    claim = {
        "claim_id": 701,
        "version_number": 2,
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
        "claim_hash": "a" * 64,
    }

    result = public_claims_service.load_institutional_claim_tvs_availability_summaries(
        object(),
        workspace_id=44,
        claims=(claim,),
    )

    summary = result[(701, 2)]
    assert summary["availability"] == "CANONICAL_VERIFICATION_AVAILABLE"
    assert summary["authority"] == "TVS"
    assert summary["workspace_id"] == 44
    assert summary["claim_id"] == 701
    assert summary["version_number"] == 2
    assert summary["verification_path"] == "/verify/claim/cert-701"
    assert summary["snapshot"]["snapshot_revision_id"] == "revision-701-v2"


def test_institutional_tvs_withholds_cross_claim_or_ambiguous_certificate_locator(monkeypatch) -> None:
    identity = (44, 701, 2)
    projection = {
        "snapshot_revision_id": "revision-701-v2",
        "current_snapshot_revision_id": "revision-701-v2",
        "composite_snapshot_id": "ucs-v2r:701:2:revision-701-v2",
        "current_composite_snapshot_id": "ucs-v2r:701:2:revision-701-v2",
        "provenance_status": "CURRENT_HASH_MATCH",
        "current_provenance_status": "CURRENT_HASH_MATCH",
        "is_current": True,
        "source_claim_hash": "a" * 64,
        "current_source_claim_hash": "a" * 64,
        "verification": {"certificate_id": "cert-701"},
        "current_snapshot_generated_at": "2026-12-23T08:00:00+00:00",
    }
    monkeypatch.setattr(
        public_claims_service,
        "_snapshot_public_claim_projections",
        lambda db, **kwargs: {identity[:2]: projection},
    )
    monkeypatch.setattr(
        public_claims_service,
        "_normalize_verification_projection",
        lambda value: {"certificate_id": value.get("certificate_id")},
    )
    monkeypatch.setattr(
        public_claims_service,
        "_locate_public_verification_records",
        lambda db, *, certificate_ids: (
            {"cert-701": (44, 999, 2)},
            frozenset({"cert-701"}),
        ),
    )
    result = public_claims_service.load_institutional_claim_tvs_availability_summaries(
        object(),
        workspace_id=44,
        claims=(
            {
                "claim_id": 701,
                "version_number": 2,
                "lifecycle": "LOCKED",
                "visibility": "PUBLIC",
                "claim_hash": "a" * 64,
            },
        ),
    )
    summary = result[(701, 2)]
    assert summary["availability"] == "CANONICAL_VERIFICATION_UNAVAILABLE"
    assert summary["verification_path"] is None
    assert "resolved uniquely" in summary["notice"]
