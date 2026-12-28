from __future__ import annotations

import inspect
from types import SimpleNamespace

from fastapi.routing import APIRoute
from sqlalchemy import and_
from sqlalchemy.dialects import postgresql

from app.api.routes import ptl_account_intelligence_v2 as route


def _dependency_names(dependant):
    names = set()
    for dependency in dependant.dependencies:
        call = dependency.call
        names.add(getattr(call, "__name__", getattr(call, "__qualname__", str(call))))
        names.update(_dependency_names(dependency))
    return names


def test_account_evidence_route_is_read_only_and_uses_existing_registry_guards():
    routes = {
        item.path: item
        for item in route.router.routes
        if isinstance(item, APIRoute)
    }
    path = "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence/evidence"
    assert path in routes
    evidence = routes[path]
    assert evidence.methods == {"GET"}

    dependencies = _dependency_names(evidence.dependant)
    assert "require_route_policy_ptl_subjects_read" in dependencies
    assert "require_v2_domain_evidence_registry_read_only" in dependencies
    assert "require_registry_core_access" in dependencies
    assert "@with_workspace_rls_context" in source

    source = inspect.getsource(route.get_account_subject_evidence)
    assert "_active_account_subject(" in source
    assert "_account_evidence_scope_filters(" in source
    response_contract = source.split("return {", 1)[-1]
    assert '"canonical_payload":' not in response_contract
    assert '"provenance_payload":' not in response_contract
    assert '"payload_hash":' not in response_contract
    assert '"provider_account_id":' not in response_contract
    assert '"balance":' not in response_contract


def test_account_evidence_scope_requires_exact_workspace_provider_platform_account_and_environment():
    account = SimpleNamespace(
        provider_account_id="48298956",
        provider_name="cTrader",
        provider_id="ctrader",
        platform="ctrader",
        environment="demo",
    )
    filters = route._account_evidence_scope_filters(1, account)
    assert filters is not None

    statement = str(
        and_(*filters).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": False},
        )
    )
    literal_statement = str(
        and_(*filters).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    lowered = statement.lower()
    literal_lowered = literal_statement.lower()
    assert "workspace_id" in lowered
    assert "broker_account_id" in lowered
    assert "provider_name" in lowered
    assert "provider_platform" in lowered
    assert "account_state" in lowered
    assert "lifecycle" in lowered
    assert "registered" in str(and_(*filters).compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).lower()
    assert "institutional_profile_id" in literal_lowered
    assert "institutional_source_connection_id" in literal_lowered
    assert "source_node_id" in literal_lowered
    assert "psc_id" in literal_lowered
    assert "'environment'" in literal_lowered
    assert "48298956" in str(and_(*filters).compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    ))


def test_account_evidence_scope_fails_closed_for_unknown_or_incomplete_identity():
    base = {
        "provider_account_id": "48298956",
        "provider_name": "cTrader",
        "provider_id": "ctrader",
        "platform": "ctrader",
        "environment": "demo",
    }
    assert route._account_evidence_scope_filters(
        1,
        SimpleNamespace(**{**base, "environment": "unknown"}),
    ) is None
    assert route._account_evidence_scope_filters(
        1,
        SimpleNamespace(**{**base, "provider_account_id": ""}),
    ) is None
    assert route._account_evidence_scope_filters(
        1,
        SimpleNamespace(**{**base, "platform": None}),
    ) is None


def test_account_evidence_value_projection_returns_available_conflict_and_missing_states(monkeypatch):
    # Exercise the separate candidate source queries and aggregate contract.
    class CandidateQuery:
        def filter(self, *_conditions):
            return self

    class FakeUnion:
        def subquery(self):
            return SimpleNamespace(
                c=SimpleNamespace(candidate_value=object(), canonical_evidence_id=object())
            )

    class FinalQuery:
        def __init__(self, row):
            self.row = row

        def select_from(self, _selectable):
            return self

        def one(self):
            return self.row

    class QuerySession:
        def __init__(self, row):
            self.row = row
            self.calls = 0

        def query(self, *_entities):
            self.calls += 1
            if self.calls <= 2:
                return CandidateQuery()
            return FinalQuery(self.row)

    monkeypatch.setattr(route, "union_all", lambda *queries: FakeUnion())

    filters = route._account_evidence_scope_filters(
        1,
        SimpleNamespace(
            provider_account_id="48298956",
            provider_name="cTrader",
            provider_id="ctrader",
            platform="ctrader",
            environment="demo",
        ),
    )
    assert filters is not None

    available = route._account_evidence_value_projection(
        QuerySession(SimpleNamespace(distinct_value_count=1, single_value="HEDGED", record_count=8)),
        filters=filters,
        candidates=(route.EvidenceRegistryModel.metadata_payload["account_type"].as_string(),
                    route.EvidenceRegistryModel.canonical_payload["provider"]["account_type"].as_string()),
        normalization="UPPER",
    )
    assert available == {
        "availability": "AVAILABLE",
        "value": "HEDGED",
        "record_count": 8,
        "distinct_value_count": 1,
    }

    conflict = route._account_evidence_value_projection(
        QuerySession(SimpleNamespace(distinct_value_count=2, single_value="HEDGED", record_count=8)),
        filters=filters,
        candidates=(route.EvidenceRegistryModel.metadata_payload["account_type"].as_string(),
                    route.EvidenceRegistryModel.canonical_payload["provider"]["account_type"].as_string()),
        normalization="UPPER",
    )
    assert conflict == {
        "availability": "CONFLICTING_VALUES",
        "value": None,
        "record_count": 8,
        "distinct_value_count": 2,
    }

    missing = route._account_evidence_value_projection(
        QuerySession(SimpleNamespace(distinct_value_count=0, single_value=None, record_count=0)),
        filters=filters,
        candidates=(route.EvidenceRegistryModel.metadata_payload["account_type"].as_string(),
                    route.EvidenceRegistryModel.canonical_payload["provider"]["account_type"].as_string()),
        normalization="UPPER",
    )
    assert missing == {
        "availability": "NOT_FOUND_IN_MATCHED_ACCOUNT_EVIDENCE",
        "value": None,
        "record_count": 0,
        "distinct_value_count": 0,
    }
