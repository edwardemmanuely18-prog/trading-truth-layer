from __future__ import annotations

import pytest

from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.models import (
    ClaimScope, ClaimType, EvidenceOrigin, ScopeBoundary, ScopeBoundaryType, ScopeInclusionMode,
)

ADAPTER_FAMILY = "INSTITUTIONAL_SOURCE_ADAPTER"


def _scope(values: tuple[str, ...], mode: ScopeInclusionMode = ScopeInclusionMode.INCLUDE) -> ClaimScope:
    return ClaimScope(
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.SOURCE_ENVIRONMENT,
                values=values,
                mode=mode,
                source="UCS_CLAIM_SCOPE",
                required=True,
            ),
        ),
    )


def _item(environment: str | None, *, evidence_type: str = "INSTITUTIONAL_SOURCE_RECORD", record_type: str = "RISK_SNAPSHOT") -> dict:
    metadata = {
        "origin": EvidenceOrigin.ACQUISITION.value,
        "source_adapter_family": ADAPTER_FAMILY,
        "dispatch_family": ADAPTER_FAMILY,
        "institutional_profile_id": "institution:test-profile",
        "source_node_id": "iec-source:test-node",
        "psc_id": "psc:test-source",
        "institutional_source_connection_id": "iec-inst-api:test-connection",
        "raw_payload_hash": "a" * 64,
    }
    if environment is not None:
        metadata["institutional_source_environment"] = environment
    if evidence_type == "INSTITUTIONAL_SOURCE_RECORD":
        metadata["institutional_source_record_type"] = record_type
        metadata["institutional_source_fields"] = {"portfolio_id": "P1", "exposure": 125.0}
    elif evidence_type == "SOURCE_METRIC":
        metadata["source_metric_key"] = "var_99_1d"
        metadata["source_metric_id"] = "metric-1"
        metadata["source_metric_value"] = 12.5
        metadata["source_metric_unit"] = "USD"
    return {
        "canonical_evidence_id": f"canonical:{evidence_type}:{environment or 'missing'}:{record_type}",
        "evidence_type": evidence_type,
        "origin": EvidenceOrigin.ACQUISITION.value,
        "workspace_id": 1,
        "metadata": metadata,
    }


def _resolve(item: dict, scope: ClaimScope):
    return ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.RISK,
        scope=scope,
        registry_context={"evidence": {"registry_items": [item]}},
    ).records[0]


def test_production_only_scope_accepts_production_institutional_record():
    # This test isolates the environment boundary. Full claim eligibility still
    # requires an exact approved source-native mapping, tested separately.
    record = _resolve(_item("PRODUCTION"), _scope(("PRODUCTION",)))
    assert "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE" not in record.excluded_reasons


@pytest.mark.parametrize("environment", ["DEMO", "TEST", "SANDBOX", "STAGING"])
def test_production_only_scope_excludes_nonproduction_institutional_records(environment: str):
    record = _resolve(_item(environment), _scope(("PRODUCTION",)))
    assert record.eligible is False
    assert "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE" in record.excluded_reasons


def test_explicitly_mixed_scope_allows_only_enumerated_environments():
    scope = _scope(("PRODUCTION", "DEMO"))
    for environment in ("PRODUCTION", "DEMO"):
        included = _resolve(_item(environment), scope)
        assert "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE" not in included.excluded_reasons
    excluded = _resolve(_item("TEST"), scope)
    assert "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE" in excluded.excluded_reasons


def test_missing_environment_fails_closed_when_environment_scope_is_explicit():
    record = _resolve(_item(None), _scope(("PRODUCTION",)))
    assert record.eligible is False
    assert "SOURCE_ENVIRONMENT_UNRESOLVED" in record.excluded_reasons


def test_source_metric_respects_institutional_source_environment_scope():
    record = _resolve(
        _item("DEMO", evidence_type="SOURCE_METRIC"),
        _scope(("PRODUCTION",)),
    )
    assert record.eligible is False
    assert "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE" in record.excluded_reasons


def test_exclusion_scope_blocks_demo_but_not_production():
    scope = _scope(("DEMO", "TEST"), mode=ScopeInclusionMode.EXCLUDE)
    production = _resolve(_item("PRODUCTION"), scope)
    assert "EXCLUDED_SOURCE_ENVIRONMENT" not in production.excluded_reasons
    record = _resolve(_item("DEMO"), scope)
    assert "EXCLUDED_SOURCE_ENVIRONMENT" in record.excluded_reasons


def test_noninstitutional_account_environment_is_not_misread_as_source_environment():
    item = {
        "canonical_evidence_id": "canonical:trade:legacy-demo",
        "evidence_type": "TRADE",
        "origin": EvidenceOrigin.ACQUISITION.value,
        "workspace_id": 1,
        "account_environment": "DEMO",
        "metadata": {"account_environment": "DEMO", "provider": "broker"},
    }
    # This guard tests only the source-environment boundary behavior. The TRADE
    # record's independent claim mapping/eligibility is handled by the canonical
    # matrix and must not inherit IEC deployment-environment semantics.
    resolver = ClaimEvidenceEligibilityResolver()
    assert resolver._is_institutional_source_object(item) is False
    assert resolver._scope_exclusion_reason(item, _scope(("PRODUCTION",))) is None


def test_scope_validation_accepts_canonical_categories_and_known_aliases():
    from app.services.claim_operations_v2.claim_context import validate_claim_scope

    validate_claim_scope(_scope(("PROD", "DEMO")))


def test_scope_validation_rejects_unknown_arbitrary_filter_values():
    from app.services.claim_operations_v2.claim_context import validate_claim_scope

    with pytest.raises(ValueError, match="Unsupported source-environment scope value"):
        validate_claim_scope(_scope(("RISK_CLUSTER_ALPHA",)))


def test_scope_validation_rejects_duplicate_source_environment_boundaries():
    from app.services.claim_operations_v2.claim_context import validate_claim_scope

    scope = ClaimScope(
        boundaries=(
            ScopeBoundary(ScopeBoundaryType.SOURCE_ENVIRONMENT, ("PRODUCTION",)),
            ScopeBoundary(ScopeBoundaryType.SOURCE_ENVIRONMENT, ("DEMO",)),
        ),
    )
    with pytest.raises(ValueError, match="only one SOURCE_ENVIRONMENT boundary"):
        validate_claim_scope(scope)


def test_source_environment_boundary_survives_canonical_scope_serialization():
    # The uploaded source archive omits Workspace and other ORM model modules,
    # although they exist in the complete repository. Run this round-trip test
    # in the full local checkout; skip only in a filtered source bundle.
    if not __import__("importlib").util.find_spec("app.models.workspace"):
        pytest.skip("Filtered source bundle omitted app.models.workspace")
    from app.services.claim_operations_v2.claim_service import _canonical_to_json, _json_to_type

    original = _scope(("PRODUCTION", "DEMO"))
    restored = _json_to_type(_canonical_to_json(original), ClaimScope)
    assert restored.boundaries[0].boundary_type is ScopeBoundaryType.SOURCE_ENVIRONMENT
    assert restored.boundaries[0].mode is ScopeInclusionMode.INCLUDE
    assert restored.boundaries[0].values == ("PRODUCTION", "DEMO")
