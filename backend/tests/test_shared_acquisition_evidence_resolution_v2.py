from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.models import (
    AuthorityRequirement,
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
    ScopeBoundary,
    ScopeBoundaryType,
)
from app.services.evidence_acquisition.desktop_trading_engine.models import (
    AccountEvidence as DesktopAccountEvidence,
    DesktopEvidencePackage,
    UserEvidence,
)
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import (
    DesktopPackageRawEvidenceAdapter,
)
from app.services.evidence_acquisition.desktop_trading_engine.translators import DesktopTranslator
from app.services.evidence_acquisition.gateway_engine.models import (
    AuthenticationEvidence,
    GatewayEvidencePackage,
)
from app.services.evidence_acquisition.gateway_engine.raw_evidence_adapter import (
    GatewayPackageRawEvidenceAdapter,
)
from app.services.institutional_source_topology.models import (
    AccountBindingState,
    AccountIdentityState,
    AccountSourceType,
    WorkspaceAccount,
)
from app.services.source_native_contract_v2 import MappingRule, SourceNativeMappingCatalog


OBSERVED = datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)
PERIOD_START = "2026-10-01T00:00:00Z"
PERIOD_END = "2026-10-31T23:59:59Z"


def _scope(*, account_id: str | None = None, start: str = PERIOD_START, end: str = PERIOD_END):
    boundaries = ()
    if account_id:
        boundaries = (
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                values=(account_id,),
                source="UCS_ACCOUNT_SCOPE",
                required=True,
            ),
        )
    return ClaimScope(period_start=start, period_end=end, boundaries=boundaries)


def _requirement(
    evidence_type: str,
    *,
    source_engines: tuple[str, ...] = (),
    source_adapter_families: tuple[str, ...] = (),
):
    return EvidenceRequirement(
        evidence_type=evidence_type,
        level=EvidenceRequirementLevel.REQUIRED,
        role=EvidenceRole.PRIMARY,
        origin=EvidenceOrigin.ACQUISITION,
        source_engines=source_engines,
        source_adapter_families=source_adapter_families,
        authority=AuthorityRequirement.NOT_REQUIRED,
        lifecycle_enforcement="REQUIRED",
    )


def _provider_account_record(*, account_id: str = "workspace-account-1"):
    return {
        "canonical_evidence_id": "evidence:account-provider-1",
        "evidence_type": "ACCOUNT",
        "origin": "ACQUISITION",
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "workspace_id": 41,
        "workspace_account_id": account_id,
        "timestamp": OBSERVED.isoformat(),
        "provider": {
            "provider_name": "Provider",
            "broker_account_id": "native-account-1",
        },
    }


def _iec_record(claim_type: ClaimType):
    return {
        "canonical_evidence_id": f"evidence:iec-{claim_type.value.lower()}",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "origin": "ACQUISITION",
        "workspace_id": 41,
        "timestamp": OBSERVED.isoformat(),
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "identity-fixture-v1",
        "source_system_id": "identity-fixture-system",
        "institutional_source_record_type": "account_identity",
        "metadata": {},
    }


def _iec_catalog(claim_type: ClaimType):
    return SourceNativeMappingCatalog(
        rules=(
            MappingRule(
                source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
                source_schema_version="identity-fixture-v1",
                native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
                native_key="account_identity",
                target_semantic_type="ACCOUNT",
                mapping_version="IDENTITY-ACCOUNT-FIXTURE-V1",
                approved=True,
                source_system_id="identity-fixture-system",
                claim_types=(claim_type.value,),
                evidence_role="REQUIRED",
            ),
        )
    )


@pytest.mark.parametrize("claim_type", tuple(ClaimType), ids=lambda item: item.value)
def test_shared_provider_only_acquisition_route_for_all_claim_types(claim_type):
    requirement = _requirement(
        "ACCOUNT",
        source_engines=("DESKTOP_TRADING_ENGINE",),
    )
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
    )
    result = resolver.resolve(
        claim_type=claim_type,
        scope=_scope(account_id="workspace-account-1"),
        temporal_scope={"mode": "PERIOD", "period_start": PERIOD_START, "period_end": PERIOD_END},
        registry_context={"evidence": {"accounts": (_provider_account_record(),)}},
    )
    assert result.records[0].eligible is True
    assert result.records[0].excluded_reasons == ()


@pytest.mark.parametrize("claim_type", tuple(ClaimType), ids=lambda item: item.value)
def test_shared_exact_iec_acquisition_route_for_all_claim_types(claim_type):
    requirement = _requirement(
        "ACCOUNT",
        source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
    )
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
        source_native_mapping_catalog=_iec_catalog(claim_type),
    )
    result = resolver.resolve(
        claim_type=claim_type,
        scope=_scope(),
        temporal_scope={"mode": "PERIOD", "period_start": PERIOD_START, "period_end": PERIOD_END},
        registry_context={"evidence": {"institutional_source_record": (_iec_record(claim_type),)}},
    )
    assert result.records[0].eligible is True
    assert result.records[0].excluded_reasons == ()


class _TopologyRepository:
    def __init__(self, accounts, bindings):
        self.accounts = accounts
        self.bindings = bindings

    def list_workspace_accounts(self, workspace_id: int):
        return [row for row in self.accounts if row.workspace_id == workspace_id]

    def list_bindings(self, workspace_id: int):
        return [row for row in self.bindings if row.workspace_id == workspace_id]


def _workspace_account(account_id: str, native_id: str, *, provider_id="provider", environment="live"):
    return WorkspaceAccount(
        workspace_account_id=account_id,
        workspace_id=41,
        account_key=f"41|{provider_id}|{environment}|{native_id}",
        provider_id=provider_id,
        provider_name="Provider",
        platform="desktop",
        environment=environment,
        provider_account_id=native_id,
        identity_state=AccountIdentityState.DISCOVERED,
    )


def _binding(binding_id: str, psc_id: str, account_id: str, *, state=AccountBindingState.ACTIVE):
    return SimpleNamespace(
        binding_id=binding_id,
        workspace_id=41,
        workspace_account_id=account_id,
        source_type=AccountSourceType.PROVIDER_SOURCE_CONTEXT,
        source_id=psc_id,
        psc_id=psc_id,
        state=state,
    )


def _enrich(registry_context, accounts, bindings, *, topology_db=None, repository=None):
    from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService

    return ClaimMaterializationService._enrich_registry_context_with_canonical_account_identity(
        registry_context=registry_context,
        workspace_id=41,
        topology_service=SimpleNamespace(
            repository=repository or _TopologyRepository(accounts, bindings)
        ),
        topology_db=topology_db,
    )


def test_psc_binding_enrichment_disambiguates_multiple_accounts_by_native_identity():
    accounts = [
        _workspace_account("workspace-account-a", "native-account-a"),
        _workspace_account("workspace-account-b", "native-account-b"),
    ]
    bindings = [
        _binding("binding-a", "shared-psc", "workspace-account-a"),
        _binding("binding-b", "shared-psc", "workspace-account-b"),
    ]
    registry_context = {
        "evidence": {
            "accounts": [
                {
                    "canonical_evidence_id": "evidence-a",
                    "provider": {"broker_account_id": "native-account-a"},
                    "metadata": {},
                    "canonical_payload": {"metadata": {"provider_source_context_id": "shared-psc"}},
                },
                {
                    "canonical_evidence_id": "evidence-b",
                    "provider": {"broker_account_id": "native-account-b"},
                    "metadata": {},
                    "canonical_payload": {"metadata": {"provider_source_context_id": "shared-psc"}},
                },
            ]
        }
    }

    enriched = _enrich(registry_context, accounts, bindings)
    records = enriched["evidence"]["accounts"]
    assert records[0]["workspace_account_id"] == "workspace-account-a"
    assert records[1]["workspace_account_id"] == "workspace-account-b"
    assert records[0]["metadata"]["workspace_account_id"] == "workspace-account-a"
    assert records[1]["canonical_payload"]["metadata"]["workspace_account_id"] == "workspace-account-b"
    assert enriched["metadata"]["canonical_account_identity_enrichment"]["status"] == "RESOLVED"


def test_psc_binding_enrichment_fails_closed_for_ambiguous_inactive_and_conflicting_bindings():
    accounts = [
        _workspace_account("workspace-account-a", "native-a"),
        _workspace_account("workspace-account-b", "native-b"),
        _workspace_account("workspace-account-c", "native-c"),
    ]
    bindings = [
        _binding("binding-a", "ambiguous-psc", "workspace-account-a"),
        _binding("binding-b", "ambiguous-psc", "workspace-account-b"),
        _binding("binding-inactive", "inactive-psc", "workspace-account-c", state=AccountBindingState.INACTIVE),
        _binding("binding-c", "conflict-psc", "workspace-account-a"),
    ]
    registry_context = {
        "evidence": {
            "accounts": [
                {
                    "canonical_evidence_id": "ambiguous",
                    "workspace_account_id": "workspace-account-a",
                    "metadata": {"provider_source_context_id": "ambiguous-psc"},
                },
                {
                    "canonical_evidence_id": "inactive",
                    "workspace_account_id": "workspace-account-c",
                    "metadata": {"provider_source_context_id": "inactive-psc"},
                },
                {
                    "canonical_evidence_id": "conflict",
                    "provider": {"broker_account_id": "native-a"},
                    "workspace_account_id": "workspace-account-b",
                    "metadata": {"provider_source_context_id": "conflict-psc"},
                },
            ]
        }
    }

    enriched = _enrich(registry_context, accounts, bindings)
    records = enriched["evidence"]["accounts"]
    assert all("workspace_account_id" not in item for item in records)
    assert records[0]["metadata"]["canonical_account_identity_resolution"] == "AMBIGUOUS_ACTIVE_SOURCE_BINDING"
    assert records[1]["metadata"]["canonical_account_identity_resolution"] == "NO_ACTIVE_SOURCE_BINDING"
    assert records[2]["metadata"]["canonical_account_identity_resolution"] == "EXISTING_CANONICAL_ID_CONFLICTS_WITH_ACTIVE_BINDING"


def test_psc_enrichment_removes_untrusted_identity_when_topology_is_unavailable():
    from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService

    enriched = ClaimMaterializationService._enrich_registry_context_with_canonical_account_identity(
        registry_context={
            "evidence": {
                "accounts": [{
                    "workspace_account_id": "caller-supplied-account",
                    "metadata": {"provider_source_context_id": "psc-unknown"},
                }]
            }
        },
        workspace_id=41,
        topology_service=SimpleNamespace(
            repository=SimpleNamespace(
                list_workspace_accounts=lambda _workspace_id: (_ for _ in ()).throw(RuntimeError("offline"))
            )
        ),
    )
    record = enriched["evidence"]["accounts"][0]
    assert "workspace_account_id" not in record
    assert enriched["metadata"]["canonical_account_identity_enrichment"]["status"] == "UNAVAILABLE"



def test_active_provider_connection_binding_can_resolve_canonical_account_without_verified_state():
    account = _workspace_account("workspace-account-connection", "native-account-connection")
    binding = SimpleNamespace(
        binding_id="binding-provider-connection",
        workspace_id=41,
        workspace_account_id=account.workspace_account_id,
        source_type=AccountSourceType.PROVIDER_CONNECTION,
        source_id="provider-connection-41",
        provider_connection_id="provider-connection-41",
        psc_id=None,
        state=AccountBindingState.ACTIVE,
    )
    registry_context = {
        "evidence": {
            "accounts": [{
                "canonical_evidence_id": "connection-bound-evidence",
                "provider": {
                    "provider_name": "Provider",
                    "broker_account_id": "native-account-connection",
                },
                "metadata": {"provider_connection_id": "provider-connection-41"},
            }]
        }
    }
    enriched = _enrich(registry_context, [account], [binding])
    record = enriched["evidence"]["accounts"][0]
    assert record["workspace_account_id"] == "workspace-account-connection"
    assert record["metadata"]["canonical_account_identity_resolution"] == (
        "RESOLVED_FROM_ACTIVE_PROVIDER_ACCOUNT_SOURCE_BINDING"
    )
    assert account.identity_state == AccountIdentityState.DISCOVERED


def test_single_active_binding_with_conflicting_native_account_id_is_unresolved():
    account = _workspace_account("workspace-account-a", "native-account-a")
    enriched = _enrich(
        {
            "evidence": {
                "accounts": [{
                    "canonical_evidence_id": "conflicting-native-id",
                    "provider": {
                        "provider_name": "Provider",
                        "broker_account_id": "native-account-other",
                    },
                    "metadata": {"provider_source_context_id": "psc-a"},
                }]
            }
        },
        [account],
        [_binding("binding-a", "psc-a", "workspace-account-a")],
    )
    record = enriched["evidence"]["accounts"][0]
    assert "workspace_account_id" not in record
    assert record["metadata"]["canonical_account_identity_resolution"] == (
        "NO_ACTIVE_BINDING_MATCH_FOR_PROVIDER_ACCOUNT_ID"
    )


def test_desktop_user_never_substitutes_for_gateway_authentication_requirement():
    requirement = _requirement(
        "AUTHENTICATION",
        source_engines=("GATEWAY_ENGINE",),
    )
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={ClaimType.IDENTITY: (requirement,)},
    )
    desktop_user = {
        "canonical_evidence_id": "desktop-user-1",
        "evidence_type": "USER",
        "origin": "ACQUISITION",
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "workspace_id": 41,
        "authenticated": True,
        "timestamp": OBSERVED.isoformat(),
    }
    rejected = resolver.resolve(
        claim_type=ClaimType.IDENTITY,
        scope=_scope(),
        registry_context={"evidence": {"users": (desktop_user,)}},
    )
    assert rejected.records[0].eligible is False

    gateway_authentication = {
        "canonical_evidence_id": "gateway-auth-1",
        "evidence_type": "AUTHENTICATION",
        "origin": "ACQUISITION",
        "source_engine": "GATEWAY_ENGINE",
        "workspace_id": 41,
        "authenticated": True,
        "timestamp": OBSERVED.isoformat(),
    }
    accepted = resolver.resolve(
        claim_type=ClaimType.IDENTITY,
        scope=_scope(),
        registry_context={"evidence": {"authentications": (gateway_authentication,)}},
    )
    assert accepted.records[0].eligible is True


def test_desktop_user_and_account_raw_records_preserve_only_observation_time():
    package = DesktopEvidencePackage(
        user=UserEvidence(
            user_id="provider-user",
            login_time=datetime(2026, 10, 1, tzinfo=timezone.utc),
            observed_at=OBSERVED,
            authenticated=True,
        ),
        account=DesktopAccountEvidence(
            broker_account_id="native-1",
            observed_at=OBSERVED,
        ),
    )
    raw_records = DesktopPackageRawEvidenceAdapter().adapt(package, workspace_id=41)
    by_type = {record.evidence_type.value: record for record in raw_records}
    assert by_type["USER"].timing.observed_at == OBSERVED
    assert by_type["ACCOUNT"].timing.observed_at == OBSERVED

    no_observation = DesktopEvidencePackage(
        user=UserEvidence(
            user_id="provider-user",
            login_time=datetime(2026, 10, 1, tzinfo=timezone.utc),
            last_activity=datetime(2026, 10, 2, tzinfo=timezone.utc),
        )
    )
    no_observation_raw = DesktopPackageRawEvidenceAdapter().adapt(no_observation, workspace_id=41)
    user_record = next(record for record in no_observation_raw if record.evidence_type.value == "USER")
    assert user_record.timing.observed_at is None


def test_gateway_authentication_is_independent_and_not_given_sync_time_as_observation():
    package = GatewayEvidencePackage(
        authentication=AuthenticationEvidence(
            authentication_id="gateway-auth-1",
            authenticated=True,
            observed_at=OBSERVED,
        )
    )
    package.summary.completed_at = datetime(2026, 10, 20, tzinfo=timezone.utc)
    raw_records = GatewayPackageRawEvidenceAdapter().adapt(package, workspace_id=41)
    authentication = next(record for record in raw_records if record.evidence_type.value == "AUTHENTICATION")
    assert authentication.timing.observed_at == OBSERVED

    package_without_observation = GatewayEvidencePackage(
        authentication=AuthenticationEvidence(
            authentication_id="gateway-auth-2",
            authenticated=True,
        )
    )
    package_without_observation.summary.completed_at = datetime(2026, 10, 20, tzinfo=timezone.utc)
    raw_without_observation = GatewayPackageRawEvidenceAdapter().adapt(
        package_without_observation, workspace_id=41
    )
    authentication_without_observation = next(
        record for record in raw_without_observation if record.evidence_type.value == "AUTHENTICATION"
    )
    assert authentication_without_observation.timing.observed_at is None


def test_history_translator_preserves_explicit_coverage_period_not_sync_time():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 10, 15, tzinfo=timezone.utc)
    translated = DesktopTranslator()._translate_history({
        "records": [{"order_id": "order-1"}],
        "coverage_period_start": start,
        "coverage_period_end": end,
        "period_basis": "PROVIDER_DECLARED_COVERAGE",
    })
    assert translated is not None
    assert translated.from_time == start
    assert translated.to_time == end
    assert translated.period_basis == "PROVIDER_DECLARED_COVERAGE"


@pytest.mark.parametrize(
    "mode, temporal_scope, expected",
    [
        (
            "PERIOD",
            {"mode": "PERIOD", "period_start": PERIOD_START, "period_end": PERIOD_END},
            None,
        ),
        (
            "PERIOD",
            {"mode": "PERIOD", "period_start": PERIOD_START, "period_end": PERIOD_END},
            "OUTSIDE_TEMPORAL_SCOPE",
        ),
        (
            "AS_OF",
            {"mode": "AS_OF", "as_of_date": "2026-10-15"},
            None,
        ),
        (
            "AS_OF",
            {"mode": "AS_OF", "as_of_date": "2026-10-15"},
            "AFTER_AS_OF_DATE",
        ),
    ],
)
def test_provider_temporal_scope_cases(mode, temporal_scope, expected):
    resolver = ClaimEvidenceEligibilityResolver.__new__(ClaimEvidenceEligibilityResolver)
    inside = {
        "evidence_type": "ACCOUNT",
        "observed_at": OBSERVED.isoformat(),
    }
    outside = {
        "evidence_type": "ACCOUNT",
        "observed_at": "2026-11-02T09:30:00Z",
    }
    record = inside if expected is None else outside
    actual = resolver._scope_exclusion_reason(
        record,
        _scope(start=PERIOD_START, end=PERIOD_END),
        temporal_scope=temporal_scope,
    )
    assert actual == expected


def test_historical_reporting_interval_is_not_replaced_by_source_observed_at():
    resolver = ClaimEvidenceEligibilityResolver.__new__(ClaimEvidenceEligibilityResolver)
    record = {
        "evidence_type": "ACCOUNT",
        "evidence_period_start": "2026-10-01",
        "evidence_period_end": "2026-10-10",
        "observed_at": "2026-11-01T12:00:00Z",
    }
    reason = resolver._scope_exclusion_reason(
        record,
        _scope(start="2026-11-01", end="2026-11-01"),
        temporal_scope={"mode": "AS_OF", "as_of_date": "2026-11-01"},
    )
    assert reason is None


def test_registry_lifecycle_timestamps_never_substitute_for_source_time():
    resolver = ClaimEvidenceEligibilityResolver.__new__(ClaimEvidenceEligibilityResolver)
    lifecycle_only = {
        "evidence_type": "ACCOUNT",
        "synchronized_at": "2026-10-15T12:00:00Z",
        "captured_at": "2026-10-15T12:00:00Z",
        "registered_at": "2026-10-15T12:00:00Z",
        "created_at": "2026-10-15T12:00:00Z",
        "updated_at": "2026-10-15T12:00:00Z",
    }
    assert resolver._timestamp(lifecycle_only) is None



def test_history_query_interval_is_not_misclassified_as_confirmed_coverage():
    query_start = datetime(1970, 1, 1, tzinfo=timezone.utc)
    query_end = OBSERVED
    translated = DesktopTranslator()._translate_history({
        "records": [{"order_id": "order-1"}],
        "query_from_time": query_start,
        "query_to_time": query_end,
        "query_interval_basis": "PROVIDER_QUERY_INTERVAL",
    })
    assert translated is not None
    assert translated.from_time is None
    assert translated.to_time is None
    assert translated.query_start == query_start
    assert translated.query_end == query_end
    assert translated.query_interval_basis == "PROVIDER_QUERY_INTERVAL"


def test_canonical_binding_identity_is_classified_before_account_scope_eligibility():
    registry_context = {
        "evidence": {
            "accounts": [{
                "canonical_evidence_id": "evidence-selected-account",
                "evidence_type": "ACCOUNT",
                "origin": "ACQUISITION",
                "source_engine": "DESKTOP_TRADING_ENGINE",
                "workspace_id": 41,
                "provider": {"provider_name": "Provider", "broker_account_id": "native-account-a"},
                "metadata": {},
                "canonical_payload": {"metadata": {"provider_source_context_id": "shared-psc"}},
                "timestamp": OBSERVED.isoformat(),
            }]
        }
    }
    enriched = _enrich(
        registry_context,
        [
            _workspace_account("workspace-account-a", "native-account-a"),
            _workspace_account("workspace-account-b", "native-account-b"),
        ],
        [
            _binding("binding-a", "shared-psc", "workspace-account-a"),
            _binding("binding-b", "shared-psc", "workspace-account-b"),
        ],
    )
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={
            ClaimType.IDENTITY: (
                _requirement("ACCOUNT", source_engines=("DESKTOP_TRADING_ENGINE",)),
            )
        },
    )
    selected = resolver.resolve(
        claim_type=ClaimType.IDENTITY,
        scope=_scope(account_id="workspace-account-a"),
        temporal_scope={"mode": "PERIOD", "period_start": PERIOD_START, "period_end": PERIOD_END},
        registry_context=enriched,
    )
    assert selected.records[0].eligible is True
    assert selected.records[0].excluded_reasons == ()


def test_identity_contract_keeps_account_and_authentication_required_and_user_supporting():
    requirements = {
        item.evidence_type.lower(): item
        for item in CLAIM_EVIDENCE_MATRIX[ClaimType.IDENTITY]
    }
    assert requirements["account"].level == EvidenceRequirementLevel.REQUIRED
    assert requirements["authentication"].level == EvidenceRequirementLevel.REQUIRED
    assert requirements["authentication"].source_engines == ("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE")
    assert requirements["user"].level == EvidenceRequirementLevel.SUPPORTING
    assert "DESKTOP_TRADING_ENGINE" in requirements["account"].source_engines


def test_desktop_connector_observation_is_captured_at_the_translation_boundary():
    package = DesktopTranslator().translate({
        "connector_name": "Test Desktop Connector",
        "user": {"user_id": "desktop-user", "authenticated": True},
        "account": {
            "broker_account_id": "native-account-1",
            "account_state": "live",
            "currency": "USD",
        },
    })
    assert package.user is not None
    assert package.account is not None
    assert package.user.observed_at is not None
    assert package.account.observed_at is not None
    assert package.user.source_observation_basis == "CONNECTOR_ACQUISITION_RESULT_CAPTURE"
    assert package.account.source_observation_basis == "CONNECTOR_ACQUISITION_RESULT_CAPTURE"


def test_gateway_authentication_and_account_observation_survive_normalization_and_translation():
    from app.services.evidence_acquisition.gateway_engine.models import GatewayType
    from app.services.evidence_acquisition.gateway_engine.normalizer import create_normalization_manager
    from app.services.evidence_acquisition.gateway_engine.synchronizer import GatewaySynchronizer
    from app.services.evidence_acquisition.gateway_engine.translators import create_translation_manager

    provider = SimpleNamespace(
        provider_name="test-gateway",
        provider_version="1.0",
        gateway_type=GatewayType.IBKR_GATEWAY,
        acquire=lambda: {
            "authentications": [{
                "authentication_id": "auth-1",
                "authenticated": True,
                "observed_at": OBSERVED,
            }],
            "accounts": [{
                "account_id": "native-account-1",
                "observed_at": OBSERVED,
            }],
        },
    )
    package = GatewaySynchronizer().synchronize(
        adapter=provider,
        normalization_manager=create_normalization_manager(),
        translator_manager=create_translation_manager(),
    )
    assert package.authentication is not None
    assert package.authentication.authenticated is True
    assert package.authentication.observed_at == OBSERVED
    assert package.account is not None
    assert package.account.observed_at == OBSERVED



def test_canonical_account_enrichment_reuses_authorized_workspace_session():
    selected_account = _workspace_account(
        "acct:ctrader-selected",
        "48298956",
        provider_id="ctrader",
        environment="demo",
    )
    selected_binding = SimpleNamespace(
        binding_id="binding-ctrader-psc",
        workspace_id=41,
        workspace_account_id=selected_account.workspace_account_id,
        source_type=AccountSourceType.PROVIDER_SOURCE_CONTEXT,
        source_id="psc:ctrader-selected",
        provider_connection_id="workspace-connection:ctrader",
        psc_id="psc:ctrader-selected",
        state=AccountBindingState.ACTIVE,
    )

    class SessionAwareRepository:
        def __init__(self):
            self.account_db = None
            self.binding_db = None

        def list_workspace_accounts(self, workspace_id, *, db=None):
            assert workspace_id == 41
            self.account_db = db
            return [selected_account]

        def list_bindings(self, workspace_id, *, db=None):
            assert workspace_id == 41
            self.binding_db = db
            return [selected_binding]

    authorized_db = object()
    repository = SessionAwareRepository()
    registry_context = {
        "evidence": {
            "accounts": [{
                "canonical_evidence_id": "ctrader-account",
                "evidence_type": "ACCOUNT",
                "workspace_id": 41,
                "provider": {
                    "provider_name": "cTrader",
                    "broker_account_id": "48298956",
                },
                "metadata": {
                    "environment": "demo",
                    "provider_source_context_id": "psc:ctrader-selected",
                },
                "canonical_payload": {
                    "metadata": {
                        "provider_source_context_id": "psc:ctrader-selected",
                    }
                },
            }]
        }
    }

    enriched = _enrich(
        registry_context,
        [selected_account],
        [selected_binding],
        topology_db=authorized_db,
        repository=repository,
    )

    record = enriched["evidence"]["accounts"][0]
    assert repository.account_db is authorized_db
    assert repository.binding_db is authorized_db
    assert record["workspace_account_id"] == selected_account.workspace_account_id
    assert record["metadata"]["workspace_account_id"] == selected_account.workspace_account_id
    assert record["canonical_payload"]["metadata"]["workspace_account_id"] == selected_account.workspace_account_id
    assert record["metadata"]["canonical_account_identity_resolution"] == (
        "RESOLVED_FROM_ACTIVE_PROVIDER_ACCOUNT_SOURCE_BINDING"
    )
    assert registry_context["evidence"]["accounts"][0].get("workspace_account_id") is None


@pytest.mark.parametrize("claim_type", tuple(ClaimType), ids=lambda item: item.value)
def test_shared_account_enrichment_preserves_ctrader_mt4_separation_for_all_claim_types(claim_type):
    ctrader = WorkspaceAccount(
        workspace_account_id="acct:ctrader",
        workspace_id=41,
        account_key="41|ctrader|demo|48298956",
        provider_id="ctrader",
        provider_name="cTrader",
        platform="cTrader Demo",
        environment="demo",
        provider_account_id="48298956",
        identity_state=AccountIdentityState.VERIFIED,
    )
    mt4 = WorkspaceAccount(
        workspace_account_id="acct:mt4",
        workspace_id=41,
        account_key="41|metatrader_4|demo|177361979",
        provider_id="metatrader_4",
        provider_name="MetaTrader 4",
        platform="MT4 Demo P",
        environment="demo",
        provider_account_id="177361979",
        identity_state=AccountIdentityState.VERIFIED,
    )
    bindings = [
        SimpleNamespace(
            binding_id="ctrader-binding",
            workspace_id=41,
            workspace_account_id=ctrader.workspace_account_id,
            source_type=AccountSourceType.PROVIDER_SOURCE_CONTEXT,
            source_id="psc:ctrader",
            provider_connection_id="2:cTrader:CTrader Demo",
            psc_id="psc:ctrader",
            state=AccountBindingState.ACTIVE,
        ),
        SimpleNamespace(
            binding_id="mt4-binding",
            workspace_id=41,
            workspace_account_id=mt4.workspace_account_id,
            source_type=AccountSourceType.PROVIDER_SOURCE_CONTEXT,
            source_id="psc:mt4",
            provider_connection_id="2:MetaTrader 4:MT4 Demo P",
            psc_id="psc:mt4",
            state=AccountBindingState.ACTIVE,
        ),
    ]
    source_records = [
        {
            "canonical_evidence_id": "ctrader-account",
            "evidence_type": "ACCOUNT",
            "origin": "ACQUISITION",
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "workspace_id": 41,
            "provider": {"provider_name": "cTrader", "broker_account_id": "48298956"},
            "metadata": {"environment": "demo", "provider_source_context_id": "psc:ctrader"},
            "canonical_payload": {"metadata": {"provider_source_context_id": "psc:ctrader"}},
            "observed_at": OBSERVED.isoformat(),
        },
        {
            "canonical_evidence_id": "mt4-account",
            "evidence_type": "ACCOUNT",
            "origin": "ACQUISITION",
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "workspace_id": 41,
            "provider": {"provider_name": "MetaTrader 4", "broker_account_id": "177361979"},
            "metadata": {"environment": "demo", "provider_source_context_id": "psc:mt4"},
            "canonical_payload": {"metadata": {"provider_source_context_id": "psc:mt4"}},
            "observed_at": OBSERVED.isoformat(),
        },
    ]
    enriched = _enrich(
        {"evidence": {"accounts": source_records}},
        [ctrader, mt4],
        bindings,
    )
    resolved = {
        item["canonical_evidence_id"]: item["workspace_account_id"]
        for item in enriched["evidence"]["accounts"]
    }
    assert resolved == {
        "ctrader-account": "acct:ctrader",
        "mt4-account": "acct:mt4",
    }

    requirement = _requirement(
        "ACCOUNT",
        source_engines=("DESKTOP_TRADING_ENGINE",),
    )
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={claim_type: (requirement,)},
    )
    for native_record, selected_account in (
        (enriched["evidence"]["accounts"][0], ctrader),
        (enriched["evidence"]["accounts"][1], mt4),
    ):
        result = resolver.resolve(
            claim_type=claim_type,
            scope=_scope(account_id=selected_account.workspace_account_id),
            temporal_scope={
                "mode": "AS_OF",
                "as_of_date": OBSERVED.date().isoformat(),
            },
            registry_context={"evidence": {"accounts": (native_record,)}},
        )
        assert result.records[0].eligible is True
        assert result.records[0].excluded_reasons == ()



def test_workspace_topology_repository_reuses_caller_session_without_closing_it():
    from app.services.institutional_source_topology.persistence import (
        WorkspaceAccountRepository,
    )

    class QuerySpy:
        def __init__(self):
            self.calls = []

        def filter(self, *args):
            self.calls.append(("filter", args))
            return self

        def order_by(self, *args):
            self.calls.append(("order_by", args))
            return self

        def offset(self, value):
            self.calls.append(("offset", value))
            return self

        def limit(self, value):
            self.calls.append(("limit", value))
            return self

        def all(self):
            return []

    class SessionSpy:
        def __init__(self):
            self.queries = []
            self.close_calls = 0

        def query(self, model):
            query = QuerySpy()
            self.queries.append((model, query))
            return query

        def close(self):
            self.close_calls += 1

    session = SessionSpy()

    def unexpected_new_session():
        raise AssertionError("A caller-owned topology Session must be reused.")

    repository = WorkspaceAccountRepository(session_factory=unexpected_new_session)
    assert repository.list_workspace_accounts(41, db=session) == []
    assert repository.list_bindings(41, db=session) == []
    assert len(session.queries) == 2
    assert session.close_calls == 0


def test_workspace_topology_repository_closes_only_sessions_it_owns():
    from app.services.institutional_source_topology.persistence import (
        WorkspaceAccountRepository,
    )

    class QuerySpy:
        def filter(self, *args):
            return self

        def order_by(self, *args):
            return self

        def offset(self, value):
            return self

        def limit(self, value):
            return self

        def all(self):
            return []

    class SessionSpy:
        def __init__(self):
            self.close_calls = 0

        def query(self, model):
            return QuerySpy()

        def close(self):
            self.close_calls += 1

    sessions = []

    def make_session():
        session = SessionSpy()
        sessions.append(session)
        return session

    repository = WorkspaceAccountRepository(session_factory=make_session)
    assert repository.list_workspace_accounts(41) == []
    assert repository.list_bindings(41) == []
    assert len(sessions) == 2
    assert all(session.close_calls == 1 for session in sessions)
