from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.deps import require_platform_owner
from app.api.routes import verify
from app.services.authorization_v2.route_policy_registry import ROUTE_INVENTORY
from app.services.claim_governance_service import can_access_verify_route


@pytest.mark.parametrize(
    ("status", "visibility", "expected"),
    [
        ("published", "public", True),
        ("locked", "public", True),
        ("published", "unlisted", True),
        ("locked", "unlisted", True),
        ("draft", "public", False),
        ("verified", "public", False),
        ("published", "private", False),
        ("locked", "private", False),
        ("draft", "private", False),
    ],
)
def test_public_verification_access_contract(status, visibility, expected):
    claim = SimpleNamespace(status=status, visibility=visibility)
    assert can_access_verify_route(claim) is expected


@pytest.mark.parametrize(
    ("status", "visibility"),
    [
        ("draft", "public"),
        ("verified", "public"),
        ("published", "private"),
        ("locked", "private"),
        ("draft", "private"),
    ],
)
def test_verification_guard_returns_non_disclosing_404_for_non_public_claims(status, visibility):
    claim = SimpleNamespace(status=status, visibility=visibility)
    with pytest.raises(HTTPException) as raised:
        verify._require_public_verification_access(claim)
    assert raised.value.status_code == 404
    assert raised.value.detail == "Claim not found"


@pytest.mark.parametrize(
    ("status", "visibility"),
    [
        ("published", "public"),
        ("locked", "public"),
        ("published", "unlisted"),
        ("locked", "unlisted"),
    ],
)
def test_verification_guard_preserves_published_public_and_unlisted_claims(status, visibility):
    claim = SimpleNamespace(status=status, visibility=visibility)
    assert verify._require_public_verification_access(claim) is claim


def test_debug_all_claim_index_requires_platform_owner_dependency():
    parameter = inspect.signature(verify.debug_all_claim_hashes).parameters["owner"]
    assert parameter.default.dependency is require_platform_owner


class _Query:
    def __init__(self, result):
        self.result = result
        self.filters = []

    def filter(self, *conditions):
        self.filters.extend(conditions)
        return self

    def all(self):
        return self.result

    def first(self):
        return self.result[0] if self.result else None


class _DB:
    def __init__(self, result):
        self.result = result
        self.query_obj = None

    def query(self, _model):
        self.query_obj = _Query(self.result)
        return self.query_obj


@pytest.mark.parametrize("endpoint_name", ["verify_claim_by_id", "verify_claim"])
def test_public_verification_routes_gate_claim_before_building_payload(monkeypatch, endpoint_name):
    claim = SimpleNamespace(status="draft", visibility="private")
    db = _DB([claim])

    def fail_if_built(*_args, **_kwargs):
        raise AssertionError("non-public claim payload must never be built")

    monkeypatch.setattr(verify, "build_verify_payload", fail_if_built)
    endpoint = getattr(verify, endpoint_name)
    with pytest.raises(HTTPException) as raised:
        endpoint(12 if endpoint_name == "verify_claim_by_id" else "claim-hash", db)
    assert raised.value.status_code == 404
    assert raised.value.detail == "Claim not found"


def test_locked_trade_lookup_is_workspace_scoped():
    claim = SimpleNamespace(workspace_id=17, locked_trade_ids_json='[101, 102]')
    db = _DB([
        SimpleNamespace(id=101, workspace_id=17, opened_at=None),
        SimpleNamespace(id=102, workspace_id=17, opened_at=None),
    ])

    result = verify.resolve_locked_verification_trades(claim, db)

    assert {trade.id for trade in result} == {101, 102}
    assert len(db.query_obj.filters) == 2
    filter_keys = {
        getattr(getattr(condition, "left", None), "key", None)
        for condition in db.query_obj.filters
    }
    assert filter_keys == {"id", "workspace_id"}


def test_verify_route_inventory_declares_explicit_guard_contracts():
    routes = {row["route_id"]: row for row in ROUTE_INVENTORY}
    debug = routes["GET|/verify/debug/all|app.api.routes.verify.debug_all_claim_hashes"]
    by_id = routes["GET|/verify/by-id/{claim_id}|app.api.routes.verify.verify_claim_by_id"]
    by_hash = routes["GET|/verify/{claim_hash}|app.api.routes.verify.verify_claim"]
    assert debug["coverage_status"] == "platform_owner_guard_verified"
    assert debug["authorization_scope"] == "platform_owner"
    assert "require_platform_owner" in debug["dependencies"]
    for row in (by_id, by_hash):
        assert row["coverage_status"] == "public_verification_access_gate_verified"
        assert row["authorization_scope"] == "public_claim_gate"
        assert row["source_guard"] == "_require_public_verification_access"
