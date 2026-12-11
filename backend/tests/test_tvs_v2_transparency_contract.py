from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService
from app.services.claim_operations_v2.models import ClaimType
from app.services.verification_v2.governance.transparency_engine import (
    TransparencyAssessmentEngine,
)
from app.services.verification_v2.verification_context import (
    build_verification_context,
)
from app.services.verification_v2.verification_models import VerificationScope


SHA256 = "a" * 64


def _claim(claim_type: ClaimType, *, lifecycle: str = "LOCKED", visibility: str = "PUBLIC"):
    return SimpleNamespace(
        specification=SimpleNamespace(
            claim_type=claim_type,
            identity=SimpleNamespace(claim_id=91, workspace_id=7, version_number=3, root_claim_id=91),
            scope=SimpleNamespace(
                period_start="2026-01-01T00:00:00Z",
                period_end="2026-10-31T23:59:59Z",
                symbols=("XAUUSD",),
                resolution_status="DEFINED",
            ),
        ),
        lifecycle=SimpleNamespace(lifecycle=lifecycle, visibility=visibility),
        lineage=SimpleNamespace(
            root_claim_id=91,
            parent_claim_id=None,
            version_number=3,
            claim_hash=SHA256,
        ),
        verified_at="2026-10-30T10:00:00Z",
        verified_by="reviewer-7",
        published_at="2026-10-30T10:05:00Z",
        published_by="publisher-2",
        locked_at="2026-10-30T10:10:00Z",
        locked_by="custodian-1",
    )


def _registry_context(*, include_scan: bool = True):
    scan = {
        "scan_id": "integrity-scan-91-v3",
        "source_engine": "INTEGRITY_MONITOR_V2",
        "claim_id": 91,
        "workspace_id": 7,
        "version_number": 3,
        "completed_at": "2026-10-30T10:11:00Z",
        "status": "WARNING",
        "scanned_record_count": 1,
        "registry_snapshot_id": "registry-snapshot-91-v3",
    }
    value = {
        "evidence": {
            "trading": [{"id": "trade-1", "provider_name": "provider-a"}],
        },
        "source_snapshot_id": "registry-snapshot-91-v3",
        "evidence_profile": {
            "total_objects": 1,
            "providers": ("provider-a",),
            "evidence_types": ("trade",),
            "registry_snapshot_id": "registry-snapshot-91-v3",
        },
        "metadata": {
            "canonical_audit_events_enumerated": True,
            "canonical_audit_event_count": 4,
            "governance_audit_events_enumerated": True,
            "governance_audit_event_count": 2,
            "audit_service_source": "CLAIM_SERVICE",
        },
    }
    if include_scan:
        value["transparency_integrity_scan"] = scan
    return value


def _trust_intelligence_registry_context():
    scan = {
        "scan_id": "integrity-scan-ti-v3",
        "source_engine": "INTEGRITY_MONITOR_V2",
        "claim_id": 91,
        "workspace_id": 7,
        "version_number": 3,
        "completed_at": "2026-10-30T10:11:00Z",
        "status": "WARNING",
        "scanned_record_count": 1,
    }
    dependency = {
        "claim_type": "TRADING",
        "claim_id": 301,
        "version_number": 2,
        "snapshot_id": "trading-snapshot-301-v2",
        "snapshot_state": "CURRENT",
        "snapshot_materialized": True,
    }
    return {
        "evidence": {
            "trading_claim": [{
                "canonical_evidence_id": "cross-pillar-claim:7:301:2",
                "evidence_type": "trading_claim",
                "origin": "CROSS_PILLAR",
                "workspace_id": 7,
                "claim_id": 301,
                "version_number": 2,
                "lineage": {"claim_hash": "b" * 64},
            }],
        },
        "metadata": {
            "cross_pillar_claim_count": 1,
            "cross_pillar_claim_inputs": (dependency,),
            "cross_pillar_dependency_states": {"TRADING": dependency},
            "cross_pillar_dependency_summary": {
                "selected_count": 1,
                "current_count": 1,
                "stale_count": 0,
                "missing_count": 0,
            },
            "canonical_audit_events_enumerated": True,
            "canonical_audit_event_count": 4,
            "governance_audit_events_enumerated": True,
            "governance_audit_event_count": 2,
        },
        "transparency_integrity_scan": scan,
    }


def _assess(claim: object, registry_context: dict):
    claim_type = getattr(getattr(claim, "specification", None), "claim_type", None)
    context = build_verification_context(
        scope=VerificationScope(
            claim_schema_id=91,
            workspace_id=7,
            purpose="CLAIM_VERIFICATION",
            metadata={"claim_type": getattr(claim_type, "value", claim_type)},
        ),
        registry_context=registry_context,
        claim=claim,
    )
    return TransparencyAssessmentEngine().assess(context), context


@pytest.mark.parametrize("claim_type", tuple(ClaimType))
def test_canonical_transparency_contract_is_uniform_for_all_claim_types(claim_type):
    registry = (
        _trust_intelligence_registry_context()
        if claim_type is ClaimType.TRUST_INTELLIGENCE
        else _registry_context()
    )
    result, context = _assess(_claim(claim_type), registry)

    assert result.earned_points == 8.0
    assert result.maximum_points == 8.0
    assert result.status == "Transparent"
    assert context.transparency_context["claim_binding"]["claim_type"] == claim_type.value
    assert context.transparency_context["legacy_metadata_flags_used"] is False
    assert result.details["legacy_metadata_flags_used"] is False
    assert set(result.details["artifact_states"].values()) == {"PRESENT"}


def test_locked_claim_visibility_is_read_from_canonical_nested_lifecycle():
    result, context = _assess(
        _claim(ClaimType.TRADING, lifecycle="LOCKED", visibility="PRIVATE"),
        _registry_context(),
    )

    assert context.transparency_context["artifacts"]["public_disclosure"]["status"] == "INVALID"
    assert result.earned_points == 7.0
    assert result.details["artifact_states"]["public_disclosure"] == "INVALID"
    assert any("LOCKED claim must have PUBLIC visibility" in warning for warning in result.warnings)


def test_claim_lineage_must_match_the_current_claim_and_workspace():
    claim = _claim(ClaimType.TRADING)
    claim.specification.identity = SimpleNamespace(
        claim_id=999, workspace_id=7, version_number=3, root_claim_id=91
    )

    result, context = _assess(claim, _registry_context())

    assert context.transparency_context["artifacts"]["claim_lineage"]["status"] == "INVALID"
    assert result.earned_points == 7.0


def test_legacy_boolean_transparency_metadata_cannot_award_production_points():
    registry = _registry_context(include_scan=False)
    registry["metadata"]["transparency_context"] = {
        "public": True,
        "verification_hash": True,
        "claim_hash": True,
        "pdf": True,
        "evidence_snapshot": True,
        "scope_hash": True,
        "lifecycle_hash": True,
        "integrity_snapshot": True,
    }

    context = build_verification_context(
        scope=VerificationScope(claim_schema_id=91, workspace_id=7),
        registry_context=registry,
        claim=None,
    )
    result = TransparencyAssessmentEngine().assess(context)

    assert result.earned_points == 0.0
    assert result.maximum_points == 8.0
    assert result.details["legacy_metadata_flags_used"] is False


def test_integrity_scan_must_match_claim_workspace_and_version():
    registry = _registry_context()
    registry["transparency_integrity_scan"] = {
        **registry["transparency_integrity_scan"],
        "claim_id": 92,
    }

    result, context = _assess(_claim(ClaimType.RISK), registry)

    assert context.transparency_context["artifacts"]["integrity_assessment"]["status"] == "INVALID"
    assert result.earned_points == 7.0


def test_empty_integrity_scan_is_unknown_and_does_not_earn_an_artifact_point():
    registry = _registry_context()
    registry["transparency_integrity_scan"] = {
        **registry["transparency_integrity_scan"],
        "status": "UNKNOWN",
        "scanned_record_count": 0,
    }

    result, context = _assess(_claim(ClaimType.FINANCIAL), registry)

    assert context.transparency_context["artifacts"]["integrity_assessment"]["status"] == "UNKNOWN"
    assert result.earned_points == 7.0


def test_transparency_does_not_require_pdf_or_in_flight_tvs_certificate():
    result, context = _assess(_claim(ClaimType.FINANCIAL), _registry_context())

    assert result.earned_points == 8.0
    assert "pdf" not in context.transparency_context["artifacts"]
    assert "certificate" not in context.transparency_context["artifacts"]
    assert "source_snapshot_manifest" in context.transparency_context["artifacts"]


def test_registry_backed_non_integrity_claim_gets_separate_transparency_scan(monkeypatch):
    def fake_registry_loader(workspace_id, **kwargs):
        return {
            "evidence": {"trading": ({"id": "trade-1", "provider": "provider-a"},)},
            "records": ({
                "canonical_evidence_id": "registry-record-1",
                "evidence_type": "TRADE",
                "provider": "provider-a",
                "evidence_hash": "b" * 64,
                "provenance_payload": {"source": "provider-a"},
            },),
            "source_snapshot_id": "registry-snapshot-trading-3",
            "metadata": {},
        }

    monkeypatch.setattr(
        "app.services.claim_operations_v2.claim_materialization.get_v2_claim_registry_context",
        fake_registry_loader,
    )

    result = ClaimMaterializationService._load_registry_context(
        workspace_id=7,
        claim_id=91,
        version_number=3,
        claim_type=ClaimType.TRADING,
        scope=SimpleNamespace(period_start=None, period_end=None),
    )

    assert "transparency_integrity_scan" in result
    assert result["transparency_integrity_scan"]["claim_id"] == 91
    assert result["transparency_integrity_scan"]["version_number"] == 3
    assert "integrity_scan" not in result["evidence"]
    assert "records" not in result


def test_trust_intelligence_registry_loader_does_not_create_empty_positive_scan():
    result = ClaimMaterializationService._load_registry_context(
        workspace_id=7,
        claim_id=91,
        version_number=3,
        claim_type=ClaimType.TRUST_INTELLIGENCE,
        scope=SimpleNamespace(period_start=None, period_end=None),
    )

    assert result["metadata"]["registry_query_boundary"] == "CROSS_PILLAR_ONLY"
    assert "transparency_integrity_scan" not in result
