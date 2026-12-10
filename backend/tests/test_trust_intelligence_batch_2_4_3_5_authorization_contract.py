"""Batch 2.4.3.5: Trust Intelligence actor-authorization contracts.

These tests protect the existing capability-based read boundary and the
Operating-domain boundary for durable Temporal Trust reconciliation.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
ROUTE_PATH = BACKEND_ROOT / "app" / "api" / "routes" / "trust_intelligence_v2.py"
AUTH_DEPS_PATH = BACKEND_ROOT / "app" / "api" / "authorization_v2_deps.py"
RESOLVER_PATH = BACKEND_ROOT / "app" / "services" / "authorization_v2" / "member_access_resolver.py"
ROUTE_INVENTORY_PATH = BACKEND_ROOT / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"

READ_ENDPOINTS = (
    "get_trust_intelligence_domain",
    "get_trust_intelligence_workspace_claim_page",
    "get_trust_intelligence_claim",
    "get_trust_intelligence_subdomain",
    "get_trust_intelligence_subdomain_analytics",
    "get_trust_intelligence_subdomain_compatibility",
    "get_trust_intelligence_subdomain_events",
)


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    matches = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    ]
    assert len(matches) == 1, f"Expected one function named {name}, found {len(matches)}"
    return matches[0]


def _access_default(function: ast.FunctionDef) -> ast.expr:
    positional = list(function.args.posonlyargs) + list(function.args.args)
    defaults = [None] * (len(positional) - len(function.args.defaults)) + list(function.args.defaults)
    for argument, default in zip(positional, defaults):
        if argument.arg == "access":
            assert default is not None, f"{function.name} must declare an access dependency"
            return default
    raise AssertionError(f"{function.name} has no access argument")


def _depends_argument(default: ast.expr) -> ast.expr:
    assert isinstance(default, ast.Call) and isinstance(default.func, ast.Name)
    assert default.func.id == "Depends", "access must be guarded through FastAPI Depends"
    assert len(default.args) == 1
    return default.args[0]


def test_all_trust_intelligence_read_routes_keep_intelligence_read_capability():
    tree = ast.parse(ROUTE_PATH.read_text(encoding="utf-8"))
    for name in READ_ENDPOINTS:
        dependency = _depends_argument(_access_default(_function(tree, name)))
        assert isinstance(dependency, ast.Name)
        assert dependency.id == "require_v2_intelligence_access", name


def test_temporal_reconciliation_requires_trust_intelligence_operating_access():
    tree = ast.parse(ROUTE_PATH.read_text(encoding="utf-8"))
    function = _function(tree, "reconcile_trust_intelligence_analytical_events")
    dependency = _depends_argument(_access_default(function))
    assert isinstance(dependency, ast.Call)
    assert isinstance(dependency.func, ast.Name)
    assert dependency.func.id == "require_v2_operating_domain_access"
    assert len(dependency.args) == 1
    assert isinstance(dependency.args[0], ast.Constant)
    assert dependency.args[0].value == "trust_intelligence"


def test_operating_domain_dependency_is_the_canonical_domain_level_guard():
    tree = ast.parse(AUTH_DEPS_PATH.read_text(encoding="utf-8"))
    factory = _function(tree, "require_v2_operating_domain_access")
    calls = [node for node in ast.walk(factory) if isinstance(node, ast.Call)]
    assert any(
        isinstance(call.func, ast.Name)
        and call.func.id == "require_v2_domain_access"
        and len(call.args) == 2
        and isinstance(call.args[1], ast.Constant)
        and call.args[1].value == "operating"
        for call in calls
    ), "Operating access must use the canonical domain-level guard"


def test_trust_intelligence_operating_domain_does_not_invent_a_fine_grained_capability():
    source = RESOLVER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    assignment = next(
        node for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "_DOMAIN_OPERATING_CAPABILITIES"
    )
    assert isinstance(assignment.value, ast.Dict)
    domain_values = {
        key.value: value
        for key, value in zip(assignment.value.keys, assignment.value.values)
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }
    trust_intelligence = domain_values.get("trust_intelligence")
    assert isinstance(trust_intelligence, ast.Call)
    assert isinstance(trust_intelligence.func, ast.Name)
    assert trust_intelligence.func.id == "frozenset"
    assert trust_intelligence.args == []


def test_route_inventory_classifies_reconciliation_as_operating():
    inventory = json.loads(ROUTE_INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = (
        "POST|/api/workspaces/{workspace_id}/trust-intelligence/"
        "subdomains/{subdomain_slug}/events/reconcile|"
        "app.api.routes.trust_intelligence_v2.reconcile_trust_intelligence_analytical_events"
    )
    matches = [row for row in inventory["routes"] if row.get("route_id") == route_id]
    assert len(matches) == 1
    assert matches[0]["required_domain"] == "trust_intelligence"
    assert matches[0]["minimum_level"] == "operating"
    assert "require_v2_domain_trust_intelligence_operating" in matches[0]["dependencies"]
    assert "require_v2_intelligence_access" not in matches[0]["dependencies"]

