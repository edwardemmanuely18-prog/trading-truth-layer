from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2 import claim_materialization as materialization_module
from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService
from app.services.claim_operations_v2.models import ClaimType


class _AuthoringContractService:
    def __init__(self, contract):
        self.contract = contract
        self.calls = []

    def get_claim_authoring_contract(self, *, workspace_id, claim_id, version_number):
        self.calls.append((workspace_id, claim_id, version_number))
        return self.contract


class _TemporalAwareResolver:
    def __init__(self):
        self.kwargs = None

    def resolve(self, *, claim_type, scope, registry_context, requirement_profile=None, temporal_scope=None):
        self.kwargs = {
            "claim_type": claim_type,
            "scope": scope,
            "registry_context": registry_context,
            "requirement_profile": requirement_profile,
            "temporal_scope": temporal_scope,
        }
        return self.kwargs


class _LegacyResolver:
    def __init__(self):
        self.kwargs = None

    def resolve(self, *, claim_type, scope, registry_context, requirement_profile=None):
        self.kwargs = {
            "claim_type": claim_type,
            "scope": scope,
            "registry_context": registry_context,
            "requirement_profile": requirement_profile,
        }
        return self.kwargs


def _claim():
    return SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(workspace_id=1, claim_id=56, version_number=1)
        )
    )


@pytest.mark.parametrize("claim_type", tuple(ClaimType))
def test_materializer_forwards_saved_temporal_contract_for_every_claim_type(monkeypatch, claim_type):
    temporal_scope = {
        "mode": "AS_OF",
        "as_of_date": "2026-11-01",
        "freshness_requirement": "CURRENT",
    }
    claim_service = _AuthoringContractService({"temporal_scope": temporal_scope})
    resolver = _TemporalAwareResolver()
    service = object.__new__(ClaimMaterializationService)
    service.claim_service = claim_service
    service.eligibility_resolver = resolver
    profile = object()
    monkeypatch.setattr(
        materialization_module.ClaimContextBuilder,
        "from_existing_claim",
        lambda _claim: SimpleNamespace(evidence_requirements=profile),
    )

    result = service._resolve_evidence_eligibility_for_claim(
        claim=_claim(),
        claim_type=claim_type,
        scope=object(),
        registry_context={"evidence": {}},
    )

    assert result["claim_type"] is claim_type
    assert result["temporal_scope"] == temporal_scope
    assert result["requirement_profile"] is profile
    assert claim_service.calls == [(1, 56, 1)]


def test_materializer_preserves_legacy_resolver_compatibility(monkeypatch):
    claim_service = _AuthoringContractService({"temporal_scope": {"mode": "AS_OF", "as_of_date": "2026-11-01"}})
    resolver = _LegacyResolver()
    service = object.__new__(ClaimMaterializationService)
    service.claim_service = claim_service
    service.eligibility_resolver = resolver
    monkeypatch.setattr(
        materialization_module.ClaimContextBuilder,
        "from_existing_claim",
        lambda _claim: SimpleNamespace(evidence_requirements=None),
    )

    service._resolve_evidence_eligibility_for_claim(
        claim=_claim(),
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=object(),
        registry_context={"evidence": {}},
    )

    assert "temporal_scope" not in resolver.kwargs
    assert claim_service.calls == [(1, 56, 1)]


def test_materializer_does_not_infer_as_of_from_collapsed_scope_without_contract(monkeypatch):
    claim_service = _AuthoringContractService(None)
    resolver = _TemporalAwareResolver()
    service = object.__new__(ClaimMaterializationService)
    service.claim_service = claim_service
    service.eligibility_resolver = resolver
    monkeypatch.setattr(
        materialization_module.ClaimContextBuilder,
        "from_existing_claim",
        lambda _claim: SimpleNamespace(evidence_requirements=None),
    )

    service._resolve_evidence_eligibility_for_claim(
        claim=_claim(),
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=SimpleNamespace(period_start="2026-11-01", period_end="2026-11-01"),
        registry_context={"evidence": {}},
    )

    assert resolver.kwargs["temporal_scope"] is None
    assert claim_service.calls == [(1, 56, 1)]
