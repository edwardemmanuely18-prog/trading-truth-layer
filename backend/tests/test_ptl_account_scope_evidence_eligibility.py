from __future__ import annotations

import pytest

from app.services.claim_operations_v2.claim_context import validate_claim_scope
from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.models import (
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
)


def _account_scope(values: tuple[str, ...], mode: ScopeInclusionMode = ScopeInclusionMode.INCLUDE) -> ClaimScope:
    return ClaimScope(
        account_ids=("native-100",),
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                values=values,
                mode=mode,
                source="UCS_CLAIM_SCOPE",
                required=True,
            ),
        ),
    )


def _account_evidence(workspace_account_id: str | None) -> dict:
    metadata = {
        "origin": EvidenceOrigin.ACQUISITION.value,
        "account_id": "native-100",
        "provider_account_id": "native-100",
        "provider": "provider-a",
    }
    if workspace_account_id is not None:
        metadata["workspace_account_id"] = workspace_account_id
    return {
        "canonical_evidence_id": "canonical:account:identity-1",
        "evidence_type": "TRADE",
        "origin": EvidenceOrigin.ACQUISITION.value,
        "workspace_id": 41,
        "metadata": metadata,
    }


def _resolve(item: dict, scope: ClaimScope):
    return ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.IDENTITY,
        scope=scope,
        registry_context={"evidence": {"registry_items": [item]}},
    ).records[0]


def test_canonical_account_scope_accepts_exact_workspace_account_identity():
    record = _resolve(
        _account_evidence("workspace-account-1"),
        _account_scope(("workspace-account-1",)),
    )
    assert "CANONICAL_ACCOUNT_IDENTITY_UNRESOLVED" not in record.excluded_reasons
    assert "OUTSIDE_CANONICAL_ACCOUNT_SCOPE" not in record.excluded_reasons


def test_canonical_account_scope_rejects_same_native_id_for_another_canonical_account():
    record = _resolve(
        _account_evidence("workspace-account-2"),
        _account_scope(("workspace-account-1",)),
    )
    assert record.eligible is False
    assert "OUTSIDE_CANONICAL_ACCOUNT_SCOPE" in record.excluded_reasons


def test_canonical_account_scope_fails_closed_when_evidence_has_only_native_id():
    record = _resolve(
        _account_evidence(None),
        _account_scope(("workspace-account-1",)),
    )
    assert record.eligible is False
    assert "CANONICAL_ACCOUNT_IDENTITY_UNRESOLVED" in record.excluded_reasons


def test_canonical_account_exclusion_boundary_blocks_exact_identity():
    record = _resolve(
        _account_evidence("workspace-account-1"),
        _account_scope(("workspace-account-1",), mode=ScopeInclusionMode.EXCLUDE),
    )
    assert record.eligible is False
    assert "EXCLUDED_CANONICAL_ACCOUNT_SCOPE" in record.excluded_reasons


def test_claim_scope_validation_accepts_one_canonical_account_boundary():
    validate_claim_scope(_account_scope(("workspace-account-1",)))


def test_claim_scope_validation_rejects_duplicate_canonical_account_boundaries():
    scope = ClaimScope(
        boundaries=(
            ScopeBoundary(ScopeBoundaryType.ACCOUNT, ("workspace-account-1",)),
            ScopeBoundary(ScopeBoundaryType.ACCOUNT, ("workspace-account-2",)),
        ),
    )
    with pytest.raises(ValueError, match="only one ACCOUNT canonical-identity boundary"):
        validate_claim_scope(scope)
