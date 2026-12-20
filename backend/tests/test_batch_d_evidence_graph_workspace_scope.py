from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import evidence_graph
from app.models.account_snapshot import AccountSnapshot
from app.models.audit_event import AuditEvent
from app.models.broker_account import BrokerAccount
from app.models.broker_connection import BrokerConnection
from app.models.claim_dispute import ClaimDispute
from app.models.claim_schema import ClaimSchema
from app.models.import_batch import ImportBatch
from app.models.integrity_alert import IntegrityAlert
from app.models.integrity_scan import IntegrityScan
from app.models.review_statement import ReviewStatement
from app.models.trade import Trade


class _Query:
    def __init__(self, model, results):
        self.model = model
        self.results = results
        self.filters = []

    def filter(self, *conditions):
        self.filters.extend(conditions)
        return self

    def all(self):
        return self.results

    def first(self):
        return self.results[0] if self.results else None


class _DB:
    def __init__(self, results=None):
        self.results = results or {}
        self.queries = {}

    def query(self, model):
        query = _Query(model, self.results.get(model, []))
        self.queries[model] = query
        return query


class _GraphBuilder:
    def __init__(self):
        self.nodes = []
        self.edges = []

    def add_claim(self, _claim):
        return None

    def add_trade(self, _trade):
        return None

    def connect_claim_trades(self, _claim, _trades):
        return None

    def connect_trade_infrastructure(self, *_args):
        return None

    def connect_claim_governance(self, *_args):
        return None

    def build_investigation_summary(self, *_args):
        return {}

    def build_risk_layer(self, *_args):
        return None

    def resolve_claim_trade_set(self, _claim, trades):
        return trades

    def export(self):
        return {"nodes": [], "edges": [], "node_count": 0, "edge_count": 0}

    def export_mode(self, _mode):
        return {"nodes": [], "edges": [], "node_count": 0, "edge_count": 0}


def _filter_keys(query):
    return {
        getattr(getattr(condition, "left", None), "key", None)
        for condition in query.filters
    }


def _assert_workspace_filter(db, model, workspace_id):
    query = db.queries[model]
    assert "workspace_id" in _filter_keys(query), model.__name__
    matching = [
        condition for condition in query.filters
        if getattr(getattr(condition, "left", None), "key", None) == "workspace_id"
    ]
    assert any(
        str(getattr(condition.right, "value", None)) == str(workspace_id)
        for condition in matching
    ), (model.__name__, matching)


def test_workspace_graph_filters_all_workspace_owned_evidence(monkeypatch):
    monkeypatch.setattr(evidence_graph, "GraphBuilder", _GraphBuilder)
    db = _DB()
    evidence_graph.get_evidence_graph.__wrapped__(workspace_id=42, db=db)

    for model in (
        ClaimSchema, Trade, BrokerConnection, BrokerAccount, AccountSnapshot,
        ImportBatch, ReviewStatement, ClaimDispute, AuditEvent,
        IntegrityAlert, IntegrityScan,
    ):
        _assert_workspace_filter(db, model, 42)


def test_claim_graph_binds_claim_id_to_workspace_and_scopes_related_records(monkeypatch):
    monkeypatch.setattr(evidence_graph, "GraphBuilder", _GraphBuilder)
    claim = SimpleNamespace(id=301, workspace_id=42)
    db = _DB({ClaimSchema: [claim]})

    result = evidence_graph.get_claim_graph.__wrapped__(
        claim_id=301, workspace_id=42, db=db
    )

    assert result["nodes"] == []
    assert {"id", "workspace_id"}.issubset(_filter_keys(db.queries[ClaimSchema]))
    for model in (
        Trade, BrokerConnection, BrokerAccount, AccountSnapshot,
        ImportBatch, ReviewStatement, ClaimDispute, AuditEvent,
        IntegrityAlert, IntegrityScan,
    ):
        _assert_workspace_filter(db, model, 42)


def test_claim_graph_returns_same_404_for_missing_or_cross_workspace_claim(monkeypatch):
    monkeypatch.setattr(evidence_graph, "GraphBuilder", _GraphBuilder)
    db = _DB({ClaimSchema: []})

    with pytest.raises(HTTPException) as raised:
        evidence_graph.get_claim_graph.__wrapped__(
            claim_id=301, workspace_id=99, db=db
        )

    assert raised.value.status_code == 404
    assert raised.value.detail == "Claim not found"
    assert {"id", "workspace_id"}.issubset(_filter_keys(db.queries[ClaimSchema]))


def test_all_evidence_graph_routes_require_workspace_evidence_registry_access():
    expected = {
        "/evidence-graph/workspace/{workspace_id}",
        "/evidence-graph/claim/{claim_id}",
        "/evidence-graph/claim/{claim_id}/critical-path",
        "/evidence-graph/claim/{claim_id}/risk",
        "/evidence-graph/claim/{claim_id}/full",
    }
    routes = {
        route.path: route
        for route in evidence_graph.router.routes
        if getattr(route, "path", None) in expected
    }
    assert set(routes) == expected
    for path, route in routes.items():
        dependency_names = {
            getattr(dependency.call, "__name__", "")
            for dependency in route.dependant.dependencies
        }
        assert "require_v2_domain_evidence_registry_read_only" in dependency_names, path
        assert any(
            parameter.name == "workspace_id"
            for parameter in route.dependant.query_params
        ) or "{workspace_id}" in path
        assert hasattr(route.endpoint, "__wrapped__")
