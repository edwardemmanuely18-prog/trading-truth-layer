from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.models.evidence_registry import EvidenceRegistryModel
from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationService,
)
from app.services.claim_operations_v2.models import (
    ClaimScope,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
)
from app.services.evidence_registry_v2.persistence.database import (
    _apply_claim_account_scope_filter,
)
from app.services.evidence_registry_v2.persistence.memory import (
    MemoryEvidenceRegistryPersistence,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
    EvidenceRegistryRecord,
    ProviderIdentity,
)


WORKSPACE_ID = 2
ACCOUNT_A = "acct:account-a"
ACCOUNT_B = "acct:account-b"


def _account(account_id: str, native_id: str, provider: str = "ctrader"):
    return SimpleNamespace(
        workspace_id=WORKSPACE_ID,
        workspace_account_id=account_id,
        provider_account_id=native_id,
        provider_id=provider,
    )


def _binding(
    account_id: str,
    source_type: str,
    source_id: str,
    *,
    state: str = "ACTIVE",
):
    return SimpleNamespace(
        workspace_id=WORKSPACE_ID,
        workspace_account_id=account_id,
        source_type=source_type,
        source_id=source_id,
        psc_id=source_id if source_type == "PROVIDER_SOURCE_CONTEXT" else None,
        provider_connection_id=source_id if source_type == "PROVIDER_CONNECTION" else None,
        state=state,
    )


class FakeTopologyRepository:
    def __init__(self, accounts, bindings):
        self.accounts = accounts
        self.bindings = bindings
        self.calls = []

    def list_workspace_accounts(self, workspace_id, *, workspace_account_ids=None, db=None):
        self.calls.append(("accounts", workspace_id, tuple(workspace_account_ids or ()), db))
        return [
            account for account in self.accounts
            if account.workspace_id == workspace_id
            and (workspace_account_ids is None or account.workspace_account_id in workspace_account_ids)
        ]

    def list_bindings(self, workspace_id, *, workspace_account_ids=None, db=None):
        self.calls.append(("bindings", workspace_id, tuple(workspace_account_ids or ()), db))
        return [
            binding for binding in self.bindings
            if binding.workspace_id == workspace_id
            and (workspace_account_ids is None or binding.workspace_account_id in workspace_account_ids)
        ]


def _scope(account_ids, native_ids):
    return ClaimScope(
        account_ids=tuple(native_ids),
        boundaries=tuple(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                mode=ScopeInclusionMode.INCLUDE,
                values=(account_id,),
                source="UCS_CLAIM_SCOPE",
                required=True,
            )
            for account_id in account_ids
        ),
    )


def _resolve_filter(scope, accounts, bindings, *, workspace_id=WORKSPACE_ID):
    repository = FakeTopologyRepository(accounts, bindings)
    service = SimpleNamespace(repository=repository)
    result = ClaimMaterializationService._registry_account_source_filters(
        workspace_id=workspace_id,
        scope=scope,
        topology_service=service,
    )
    return result, repository


def test_account_filter_resolves_one_canonical_account_to_active_source_binding():
    result, repository = _resolve_filter(
        _scope((ACCOUNT_A,), ("48298956",)),
        [_account(ACCOUNT_A, "48298956")],
        [
            _binding(ACCOUNT_A, "PROVIDER_SOURCE_CONTEXT", "psc:ctrader-a"),
            _binding(ACCOUNT_A, "PROVIDER_CONNECTION", "2:cTrader:cTrader Demo"),
            _binding(ACCOUNT_A, "PROVIDER_SOURCE_CONTEXT", "psc:stale", state="INACTIVE"),
        ],
    )

    assert result["status"] == "RESOLVED"
    assert result["workspace_account_ids"] == (ACCOUNT_A,)
    assert result["broker_account_ids"] == ("48298956",)
    assert result["account_source_filters"] == (
        {
            "workspace_account_id": ACCOUNT_A,
            "broker_account_id": "48298956",
            "provider_source_context_ids": ("psc:ctrader-a",),
            "provider_connection_ids": ("2:cTrader:cTrader Demo",),
        },
    )
    # The repository lookup is restricted to the explicitly selected account.
    assert repository.calls[0][2] == (ACCOUNT_A,)
    assert repository.calls[1][2] == (ACCOUNT_A,)


def test_multiple_accounts_keep_native_ids_paired_with_their_own_sources():
    result, _ = _resolve_filter(
        _scope((ACCOUNT_A, ACCOUNT_B), ("48298956", "117070167")),
        [
            _account(ACCOUNT_A, "48298956", "ctrader"),
            _account(ACCOUNT_B, "117070167", "metatrader_5"),
        ],
        [
            _binding(ACCOUNT_A, "PROVIDER_SOURCE_CONTEXT", "psc:ctrader"),
            _binding(ACCOUNT_B, "PROVIDER_SOURCE_CONTEXT", "psc:mt5"),
        ],
    )

    assert result["status"] == "RESOLVED"
    assert result["account_source_filters"] == (
        {
            "workspace_account_id": ACCOUNT_A,
            "broker_account_id": "48298956",
            "provider_source_context_ids": ("psc:ctrader",),
            "provider_connection_ids": (),
        },
        {
            "workspace_account_id": ACCOUNT_B,
            "broker_account_id": "117070167",
            "provider_source_context_ids": ("psc:mt5",),
            "provider_connection_ids": (),
        },
    )


def test_conflicting_account_include_and_exclude_boundaries_fail_closed():
    scope = ClaimScope(
        account_ids=("48298956",),
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                mode=ScopeInclusionMode.INCLUDE,
                values=(ACCOUNT_A,),
            ),
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                mode=ScopeInclusionMode.EXCLUDE,
                values=(ACCOUNT_B,),
            ),
        ),
    )
    result = ClaimMaterializationService._registry_account_source_filters(
        workspace_id=WORKSPACE_ID,
        scope=scope,
    )

    assert result["status"] == "UNRESOLVED"
    assert result["reason"] == "CONFLICTING_ACCOUNT_INCLUDE_AND_EXCLUDE_BOUNDARIES"
    assert result["account_source_filters"] == ()


def test_missing_canonical_account_fails_closed():
    result, _ = _resolve_filter(
        _scope((ACCOUNT_A,), ("48298956",)),
        [],
        [_binding(ACCOUNT_A, "PROVIDER_SOURCE_CONTEXT", "psc:ctrader")],
    )

    assert result["status"] == "UNRESOLVED"
    assert result["reason"] == "CANONICAL_WORKSPACE_ACCOUNT_NOT_FOUND"
    assert result["provider_source_context_ids"] == ()


def test_inactive_or_missing_source_binding_fails_closed():
    result, _ = _resolve_filter(
        _scope((ACCOUNT_A,), ("48298956",)),
        [_account(ACCOUNT_A, "48298956")],
        [_binding(ACCOUNT_A, "PROVIDER_SOURCE_CONTEXT", "psc:ctrader", state="INACTIVE")],
    )

    assert result["status"] == "UNRESOLVED"
    assert result["reason"] == "NO_ACTIVE_PROVIDER_SOURCE_BINDING"


def test_native_account_conflict_fails_closed():
    result, _ = _resolve_filter(
        _scope((ACCOUNT_A,), ("OTHER-ACCOUNT",)),
        [_account(ACCOUNT_A, "48298956")],
        [_binding(ACCOUNT_A, "PROVIDER_SOURCE_CONTEXT", "psc:ctrader")],
    )

    assert result["status"] == "UNRESOLVED"
    assert result["reason"] == "NATIVE_ACCOUNT_SCOPE_CONFLICT_OR_UNRESOLVED"


def test_unbounded_and_exclusion_only_claim_scopes_keep_legacy_query_behavior():
    unbounded = ClaimScope(account_ids=("48298956",))
    exclusion_only = ClaimScope(
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.ACCOUNT,
                mode=ScopeInclusionMode.EXCLUDE,
                values=(ACCOUNT_B,),
            ),
        )
    )

    assert ClaimMaterializationService._registry_account_source_filters(
        workspace_id=WORKSPACE_ID, scope=unbounded
    ) is None
    assert ClaimMaterializationService._registry_account_source_filters(
        workspace_id=WORKSPACE_ID, scope=exclusion_only
    ) is None


def test_sql_filter_keeps_each_native_account_paired_with_its_source_ids():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        query = _apply_claim_account_scope_filter(
            session.query(EvidenceRegistryModel),
            {
                "status": "RESOLVED",
                "account_source_filters": (
                    {
                        "broker_account_id": "48298956",
                        "provider_source_context_ids": ("psc:ctrader",),
                        "provider_connection_ids": ("2:cTrader:cTrader Demo",),
                    },
                    {
                        "broker_account_id": "117070167",
                        "provider_source_context_ids": ("psc:mt5",),
                        "provider_connection_ids": (),
                    },
                ),
            },
        )
        sql = str(query.statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )).lower()

    assert "v2_evidence_registry.broker_account_id = '48298956'" in sql
    assert "v2_evidence_registry.broker_account_id = '117070167'" in sql
    assert "psc:ctrader" in sql
    assert "psc:mt5" in sql
    assert "2:ctrader:ctrader demo" in sql
    assert " or " in sql


def test_unresolved_sql_account_filter_compiles_to_false_predicate():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        query = _apply_claim_account_scope_filter(
            session.query(EvidenceRegistryModel),
            {
                "status": "UNRESOLVED",
                "reason": "NO_ACTIVE_PROVIDER_SOURCE_BINDING",
                "account_source_filters": (),
            },
        )
        sql = str(query.statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )).lower()

    assert "false" in sql or "0 = 1" in sql


def _record(record_id: str, native_id: str, psc_id: str):
    return EvidenceRegistryRecord(
        canonical_evidence_id=record_id,
        provider=ProviderIdentity(
            provider_name="cTrader",
            provider_platform="cTrader",
            broker_account_id=native_id,
        ),
        workspace_id=WORKSPACE_ID,
        provider_id="ctrader",
        evidence_hash=(record_id.lower() + "0" * 64)[:64],
        evidence_type="TRADE",
        lifecycle=EvidenceLifecycle.REGISTERED,
        metadata={"provider_source_context_id": psc_id},
    )


def test_memory_adapter_returns_only_exact_native_account_and_source_pair():
    persistence = MemoryEvidenceRegistryPersistence()
    persistence.save(_record("ev-ctrader-a", "48298956", "psc:ctrader"))
    persistence.save(_record("ev-mt5", "117070167", "psc:mt5"))
    persistence.save(_record("ev-cross-pair", "117070167", "psc:ctrader"))

    records = persistence.workspace_records(
        WORKSPACE_ID,
        evidence_types=["TRADE"],
        include_payload=True,
        account_scope_filter={
            "status": "RESOLVED",
            "account_source_filters": (
                {
                    "broker_account_id": "48298956",
                    "provider_source_context_ids": ("psc:ctrader",),
                    "provider_connection_ids": (),
                },
            ),
        },
    )

    assert [record.canonical_evidence_id for record in records] == ["ev-ctrader-a"]


def test_memory_adapter_unresolved_account_filter_returns_no_candidates():
    persistence = MemoryEvidenceRegistryPersistence()
    persistence.save(_record("ev-ctrader-a", "48298956", "psc:ctrader"))

    records = persistence.workspace_records(
        WORKSPACE_ID,
        evidence_types=["TRADE"],
        account_scope_filter={
            "status": "UNRESOLVED",
            "account_source_filters": (),
        },
    )

    assert records == []


def test_memory_adapter_without_account_filter_preserves_workspace_scope():
    persistence = MemoryEvidenceRegistryPersistence()
    persistence.save(_record("ev-ctrader-a", "48298956", "psc:ctrader"))
    persistence.save(_record("ev-mt5", "117070167", "psc:mt5"))

    records = persistence.workspace_records(
        WORKSPACE_ID,
        evidence_types=["TRADE"],
    )

    assert {record.canonical_evidence_id for record in records} == {
        "ev-ctrader-a",
        "ev-mt5",
    }
