from __future__ import annotations

import ast
from pathlib import Path


def _route_source() -> str:
    route_path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "api"
        / "routes"
        / "evidence_registry_v2.py"
    )
    return route_path.read_text(encoding="utf-8")


def test_evidence_registry_routes_keep_existing_authorization_and_rls_context():
    source = _route_source()
    tree = ast.parse(source)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for name in (
        "evidence_registry_v2",
        "evidence_packages_v2",
        "evidence_registry_v2_summary",
        "evidence_registry_v2_search",
        "evidence_registry_v2_record",
    ):
        assert name in functions
        decorators = [ast.unparse(item) for item in functions[name].decorator_list]
        assert "with_workspace_rls_context" in decorators
        assert "_authorize_workspace" in ast.unparse(functions[name].body)


def test_registered_evidence_context_is_bound_only_to_exact_workspace_and_db_session():
    source = _route_source()
    tree = ast.parse(source)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    helper = ast.unparse(functions["_evidence_registry_governance_context"])
    assert "record_type_code='REGISTERED_EVIDENCE'" in helper or 'record_type_code=\"REGISTERED_EVIDENCE\"' in helper
    assert "workspace_id=workspace_id" in helper
    assert "db" in helper
    assert "resolve_workspace_record_path" in helper

    for endpoint_name in (
        "evidence_registry_v2",
        "evidence_registry_v2_summary",
        "evidence_registry_v2_search",
        "evidence_registry_v2_record",
    ):
        body = ast.unparse(functions[endpoint_name])
        assert "_evidence_registry_governance_context" in body
        assert "workspace_id" in body
        assert "db" in body


def test_package_registry_is_not_mislabelled_as_registered_evidence_family():
    source = _route_source()
    tree = ast.parse(source)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    package_body = ast.unparse(functions["evidence_packages_v2"])
    assert "_evidence_registry_governance_context" not in package_body


def test_route_metadata_is_descriptive_and_does_not_replace_existing_gates():
    source = _route_source()
    assert "require_v2_domain_access(\"evidence_registry\", \"read_only\")" in source
    assert "require_registry_core_access" in source
    assert "require_workspace_member" in source
    assert "@with_workspace_rls_context" in source
    assert "activation_enabled" not in source
    assert "commit(" not in source
    assert "UPDATE " not in source
    assert "INSERT INTO " not in source
