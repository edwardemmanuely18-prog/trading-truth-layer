from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.services.claim_operations_v2.requirement_policy import (
    REQUIREMENT_POLICY_VERSION,
    requirement_profile_summary,
    requirement_profile_summary_matches,
)


def _profile(*requirements):
    return SimpleNamespace(authority_applicability=None, requirements=tuple(requirements))


def _requirement(*, evidence_type="GATEWAY", level="REQUIRED", lifecycle_enforcement="ELIGIBILITY_ONLY", origin="ACQUISITION", conditional_required=False):
    return SimpleNamespace(
        evidence_type=evidence_type,
        level=level,
        lifecycle_enforcement=lifecycle_enforcement,
        origin=origin,
        conditional_required=conditional_required,
    )


def test_exact_requirement_profile_summary_is_current():
    profile = _profile(_requirement())
    stored = requirement_profile_summary(profile, activations={})
    assert stored["policy_version"] == REQUIREMENT_POLICY_VERSION
    assert requirement_profile_summary_matches(stored, profile, activations={}) is True


def test_matching_policy_version_does_not_hide_requirement_content_mismatch():
    profile = _profile(_requirement())
    stored = requirement_profile_summary(profile, activations={})
    # Reproduces the preflight false positive: version matches but evaluated content differs.
    stale = {**stored, "required_count": stored["required_count"] + 1}
    assert stale["policy_version"] == REQUIREMENT_POLICY_VERSION
    assert requirement_profile_summary_matches(stale, profile, activations={}) is False


def test_conditional_activation_is_part_of_the_canonical_requirement_summary():
    profile = _profile(
        _requirement(
            evidence_type="SESSION",
            lifecycle_enforcement="REQUIRED",
            conditional_required=True,
        )
    )
    active = requirement_profile_summary(profile, activations={"SESSION": True})
    assert requirement_profile_summary_matches(active, profile, activations={"SESSION": True}) is True
    assert requirement_profile_summary_matches(active, profile, activations={"SESSION": False}) is False


def test_missing_or_wrong_policy_summary_is_never_current():
    profile = _profile(_requirement())
    assert requirement_profile_summary_matches(None, profile, activations={}) is False
    stored = requirement_profile_summary(profile, activations={})
    stale_version = {**stored, "policy_version": "TTL-REQUIREMENT-POLICY-V2"}
    assert requirement_profile_summary_matches(stale_version, profile, activations={}) is False


def test_legacy_empty_persisted_profile_is_not_current_for_normalized_claim_type_profile():
    # A legacy claim may persist no explicit Plane-A evidence requirements.
    # Materialization and lifecycle authorization must instead use the same
    # normalized claim-type profile supplied by ClaimContextBuilder.
    raw_persisted_profile = _profile()
    normalized_gate_profile = _profile(
        _requirement(evidence_type="GATEWAY", level="SUPPORTING")
    )
    raw_summary = requirement_profile_summary(raw_persisted_profile, activations={})

    assert requirement_profile_summary_matches(
        raw_summary, normalized_gate_profile, activations={}
    ) is False

    normalized_summary = requirement_profile_summary(
        normalized_gate_profile, activations={}
    )
    assert requirement_profile_summary_matches(
        normalized_summary, normalized_gate_profile, activations={}
    ) is True



def test_materialization_preflight_and_gate_use_one_normalized_profile_and_snapshot_boundary():
    backend_root = Path(__file__).resolve().parents[1]
    materialization_source = (backend_root / "app/services/claim_operations_v2/claim_materialization.py").read_text(encoding="utf-8")
    route_source = (backend_root / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    service_source = (backend_root / "app/services/claim_operations_v2/claim_service.py").read_text(encoding="utf-8")

    assert "ClaimContextBuilder.from_existing_claim(claim)" in materialization_source
    assert "requirement_context.evidence_requirements" in materialization_source
    assert "requirement_profile = ClaimContextBuilder.from_existing_claim(claim).evidence_requirements" in materialization_source
    # Preserve local source-native compatibility and profile-coverage behavior.
    assert "def _resolve_evidence_eligibility_for_claim(" in materialization_source
    assert "requirement_mapping_coverage_ratio" in materialization_source
    assert "preflight_context.evidence_requirements," in route_source
    assert "materialized_requirement_context.evidence_requirements," in route_source
    assert "metric_alternative_policy_ready = _metric_alternative_policy_ready_for_missing_requirements(\n            getattr(preflight_state, \"evidence\", None),\n            preflight_context.evidence_requirements,\n        )" in route_source
    assert 'gate_snapshot_source = "PERSISTED_BUNDLE_REASSEMBLY"' in service_source
    assert service_source.index("if result.snapshot_bundle is not None:") < service_source.index("elif result.metadata:")
