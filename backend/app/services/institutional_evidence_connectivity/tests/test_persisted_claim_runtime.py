from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest

from institutional_evidence_connectivity.contracts.common import MetricPolicy, Pillar
from institutional_evidence_connectivity.integrations.persisted_runtime import (
    PersistedClaimAcquisitionError,
    PersistentScopedMT5IECFacade,
)
from institutional_evidence_connectivity.services.ucs_claim_request_bridge import UCSClaimRequestBridgeError
from institutional_evidence_connectivity.services.ucs_requirement_mapping import (
    DEFAULT_MAPPING_REGISTRY_VERSION,
    UCSRequirementMapping,
    UCSRequirementMappingError,
    UCSRequirementMappingRegistry,
)

UCS_METHODOLOGY_VERSION = "TEST-UCS-METHODOLOGY-1"
PROFILE_ID = "profile-test"
WORKSPACE_ID = 71
CLAIM_ID = 410
CLAIM_VERSION = 2
MAPPING_ID = "synthetic-trading-deal-test-only"


@dataclass(frozen=True)
class CanonicalDealRequirement:
    evidence_type: str = "deal"
    level: str = "SUPPORTING"
    role: str = "SUPPORTING"
    origin: str = "ACQUISITION"
    source_engines: tuple[str, ...] = ()
    source_adapter_families: tuple[str, ...] = ("INSTITUTIONAL_SOURCE_ADAPTER",)
    source_metric_keys: tuple[str, ...] = ()
    conditional_required: bool = False
    min_independent_sources: int = 1
    coverage_required: bool = True


@dataclass(frozen=True)
class CanonicalRequirementProfile:
    claim_type: str = "TRADING"
    requirements: tuple[CanonicalDealRequirement, ...] = (CanonicalDealRequirement(),)
    methodology_version: str = UCS_METHODOLOGY_VERSION


class FakeClaimOperationsService:
    def __init__(self, claim=None, *, found=True):
        self.claim = claim
        self.found = found
        self.calls = []

    def load_claim_state(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(found=self.found, claim=self.claim if self.found else None)


class MutableGrantRepository:
    def __init__(self, grants=()):
        self.grants = tuple(grants)
        self.calls = []

    def list(self, workspace_id, profile_id):
        self.calls.append((workspace_id, profile_id))
        return self.grants


class FakeTopologyRepository:
    def __init__(self, profile=None):
        self.profile = profile
        self.calls = []

    def get_profile(self, workspace_id, profile_id):
        self.calls.append((workspace_id, profile_id))
        if self.profile and (
            self.profile.workspace_id == workspace_id
            and self.profile.institutional_profile_id == profile_id
        ):
            return self.profile
        return None


class FakeIECService:
    def __init__(self, profile):
        self.topology = SimpleNamespace(repository=FakeTopologyRepository(profile))
        self.plan_inputs = None
        self.route_plan = SimpleNamespace(plan_id="plan-test-only")

    def plan_claim_acquisition(self, *, request, canonical_claim_scope, capabilities, grants):
        self.plan_inputs = {
            "request": request,
            "canonical_claim_scope": canonical_claim_scope,
            "capabilities": tuple(capabilities),
            "grants": tuple(grants),
        }
        prepared = replace(request, canonical_claim_scope_resolved=True)
        return prepared, self.route_plan


def make_claim(*, version=CLAIM_VERSION, workspace=WORKSPACE_ID, claim_id=CLAIM_ID, scope=None):
    if scope is None:
        scope = SimpleNamespace(
            resolution_status="DEFINED",
            period_start=None,
            period_end=None,
            entity_ids=(),
            account_ids=("account-synthetic-1",),
            member_ids=(),
            asset_classes=(),
            symbols=(),
            strategies=(),
            currencies=(),
            jurisdictions=(),
            aggregation_level=None,
            source_ids=(),
            boundaries=(),
            scope_notes="Synthetic fixture test only",
        )
    specification = SimpleNamespace(
        identity=SimpleNamespace(workspace_id=workspace, claim_id=claim_id, version_number=version),
        claim_type="TRADING",
        scope=scope,
        evidence_requirements=CanonicalRequirementProfile(),
    )
    return SimpleNamespace(specification=specification)


def make_registry():
    # Synthetic test-only mapping. Never install this entry in a production registry.
    mapping = UCSRequirementMapping(
        mapping_id=MAPPING_ID,
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        ucs_methodology_version=UCS_METHODOLOGY_VERSION,
        approval_status="APPROVED",
        approval_reference="TEST_FIXTURE_ONLY_NOT_A_PRODUCTION_APPROVAL",
        claim_type="TRADING",
        semantic_evidence_type="deal",
        requirement_level="SUPPORTING",
        requirement_role="SUPPORTING",
        source_engines=(),
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
        source_metric_keys=(),
        conditional_required=False,
        pillar_refs=(Pillar.TRADING,),
        claim_family="TRADING_ACTIVITY",
        evidence_family="TRADING",
        record_types=("DEAL",),
        required_fields=("deal_id", "account_id", "deal_time", "symbol", "realized_pnl"),
        optional_fields=("commission",),
        granularity="DEAL_RECORD",
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
        accepted_source_metric_keys=(),
    )
    return UCSRequirementMappingRegistry(
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        mappings=(mapping,),
    )


def make_facade(*, claim=None, found=True, mapping_registry=None, mapping_ids=(MAPPING_ID,), profile=None, source_id_resolver=None):
    if profile is None:
        profile = SimpleNamespace(workspace_id=WORKSPACE_ID, institutional_profile_id=PROFILE_ID)
    service = FakeIECService(profile)
    ucs = FakeClaimOperationsService(claim or make_claim(), found=found)
    grants = MutableGrantRepository()
    facade = PersistentScopedMT5IECFacade(
        service=service,
        grant_repository=grants,
        claim_operations_service=ucs,
        requirement_mapping_registry=mapping_registry if mapping_registry is not None else make_registry(),
        selected_requirement_mapping_ids=mapping_ids,
        source_id_resolver=source_id_resolver,
    )
    return facade, service, ucs, grants


def plan(facade, **overrides):
    values = {
        "workspace_id": WORKSPACE_ID,
        "claim_id": CLAIM_ID,
        "claim_version_number": CLAIM_VERSION,
        "institutional_profile_id": PROFILE_ID,
        "capabilities": (),
        "idempotency_key": "fixture-idempotency-key",
        "correlation_id": "fixture-correlation-id",
    }
    values.update(overrides)
    return facade.plan_claim_acquisition(**values)


def test_persisted_claim_plan_uses_loaded_claim_scope_and_selected_mapping_only():
    claim = make_claim()
    facade, service, ucs, grants = make_facade(claim=claim)
    result = plan(facade)

    assert ucs.calls == [{
        "workspace_id": WORKSPACE_ID,
        "claim_id": CLAIM_ID,
        "version_number": CLAIM_VERSION,
        "load_snapshot": False,
    }]
    assert service.plan_inputs["canonical_claim_scope"] is claim.specification.scope
    assert result.request.canonical_claim_scope_resolved is True
    assert result.request.claim_ref == f"ucs:{WORKSPACE_ID}:{CLAIM_ID}:v{CLAIM_VERSION}"
    assert len(result.request.requirements) == 1
    assert result.request.requirements[0].record_types == ("DEAL",)
    assert result.selected_mapping_ids == (MAPPING_ID,)
    assert result.selected_requirement_count == 1
    assert result.request.metadata["ucs_mapping_subset_complete_for_claim_profile"] is False
    assert result.request.metadata["ucs_mapping_subset_does_not_establish_claim_sufficiency"] is True
    assert result.route_plan is service.route_plan
    assert grants.calls == [(WORKSPACE_ID, PROFILE_ID)]


def test_claim_plan_fails_when_persisted_claim_is_missing():
    facade, service, _ucs, _grants = make_facade(found=False)
    with pytest.raises(KeyError, match="canonical UCS claim not found"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_rejects_returned_claim_version_mismatch():
    facade, service, _ucs, _grants = make_facade(claim=make_claim(version=CLAIM_VERSION + 1))
    with pytest.raises(PersistedClaimAcquisitionError, match="identity/version does not match"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_rejects_cross_workspace_claim():
    facade, service, _ucs, _grants = make_facade(claim=make_claim(workspace=WORKSPACE_ID + 1))
    with pytest.raises(PersistedClaimAcquisitionError, match="identity/version does not match"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_requires_server_side_mapping_selection():
    facade, service, _ucs, _grants = make_facade(mapping_ids=())
    with pytest.raises(PersistedClaimAcquisitionError, match="no server-side requirement mapping selection"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_rejects_mapping_not_in_the_configured_registry():
    facade, service, _ucs, _grants = make_facade(mapping_ids=("not-approved-here",))
    with pytest.raises(UCSRequirementMappingError, match="not present in the active approved registry"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_rejects_missing_institutional_profile_in_workspace():
    profile = SimpleNamespace(workspace_id=WORKSPACE_ID + 1, institutional_profile_id=PROFILE_ID)
    facade, service, _ucs, _grants = make_facade(profile=profile)
    with pytest.raises(KeyError, match="institutional profile not found"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_fails_closed_for_unsupported_symbol_scope():
    scope = SimpleNamespace(
        resolution_status="DEFINED", period_start=None, period_end=None,
        entity_ids=(), account_ids=("account-synthetic-1",), member_ids=(), asset_classes=(),
        symbols=("EURUSD",), strategies=(), currencies=(), jurisdictions=(), aggregation_level=None,
        source_ids=(), boundaries=(), scope_notes=None,
    )
    facade, service, _ucs, _grants = make_facade(claim=make_claim(scope=scope))
    with pytest.raises(UCSClaimRequestBridgeError, match="symbols must not be relabelled as instrument IDs"):
        plan(facade)
    assert service.plan_inputs is None


def test_claim_plan_requires_a_source_resolver_for_persisted_source_boundaries():
    scope = SimpleNamespace(
        resolution_status="DEFINED", period_start=None, period_end=None,
        entity_ids=(), account_ids=("account-synthetic-1",), member_ids=(), asset_classes=(), symbols=(),
        strategies=(), currencies=(), jurisdictions=(), aggregation_level=None,
        source_ids=("provider-source-canonical-id",), boundaries=(), scope_notes=None,
    )
    facade, service, _ucs, _grants = make_facade(claim=make_claim(scope=scope))
    with pytest.raises(UCSClaimRequestBridgeError, match="workspace/profile-scoped canonical source ID resolver"):
        plan(facade)
    assert service.plan_inputs is None
