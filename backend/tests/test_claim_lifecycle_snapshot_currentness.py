from __future__ import annotations

import pytest
from types import SimpleNamespace

try:
    from app.services.claim_operations_v2.claim_context import CanonicalClaimInputs, _derive_claim_state
    from app.services.claim_operations_v2.models import (
        ClaimLifecycle,
        ClaimType,
        ClaimVisibility,
        EvidenceStateSummary,
    )
    from app.api.routes.claim_operations_v2 import _metric_alternative_policy_ready_for_missing_requirements
except ModuleNotFoundError as exc:  # the isolated source-review ZIP omits production dependencies
    pytest.skip(f"full Claim Operations dependency not present in source-review bundle: {exc}", allow_module_level=True)


def _state(*, missing=(), freshness="CURRENT", conflicts=()):
    return _derive_claim_state(
        claim_type=ClaimType.INFRASTRUCTURE,
        lifecycle=ClaimLifecycle.DRAFT,
        visibility=ClaimVisibility.PRIVATE,
        canonical_inputs=CanonicalClaimInputs(
            evidence=EvidenceStateSummary(
                missing_required=tuple(missing),
                freshness_status=freshness,
                conflicts=tuple(conflicts),
            )
        ),
        snapshot_id="snapshot-test-1",
        generated_at="2026-10-29T00:00:00+00:00",
    )


def test_missing_required_evidence_blocks_assessment_but_does_not_mark_snapshot_stale() -> None:
    state = _state(missing=("AUTHENTICATION", "CONNECTION"))

    assert state.status.value == "BLOCKED"
    assert state.blockers == ("missing_required_evidence",)
    assert state.stale is False
    assert state.revalidation_required is False


def test_stale_source_freshness_still_requires_revalidation() -> None:
    state = _state(missing=("CONNECTION",), freshness="STALE")

    assert state.status.value == "STALE"
    assert state.stale is True
    assert state.revalidation_required is True


def test_unresolved_evidence_conflict_still_requires_revalidation() -> None:
    state = _state(conflicts=("CONNECTION_RECORD_CONFLICT",))

    assert state.status.value == "BLOCKED"
    assert state.revalidation_required is True
    assert "evidence_conflict" in state.blockers


def test_preflight_refreshes_when_missing_required_target_has_no_current_alternative_resolution() -> None:
    profile = SimpleNamespace(
        requirements=(SimpleNamespace(evidence_type="CONNECTION", level="REQUIRED"),)
    )
    stale_policy = EvidenceStateSummary(
        missing_required=("CONNECTION",),
        requirement_status={"CONNECTION": {"required_missing": True}},
    )
    current_policy = EvidenceStateSummary(
        missing_required=("CONNECTION",),
        requirement_status={
            "CONNECTION": {
                "required_missing": True,
                "source_metric_alternative_resolution": {
                    "policy_version": "TTL-REQUIREMENT-ALTERNATIVES-V3",
                    "state": "NO_EFFECTIVE_METRIC_ALTERNATIVE_PERMISSION:VERSIONED_CATALOG_DEFAULT",
                },
            }
        },
    )
    assert _metric_alternative_policy_ready_for_missing_requirements(stale_policy, profile) is False
    assert _metric_alternative_policy_ready_for_missing_requirements(current_policy, profile) is True
