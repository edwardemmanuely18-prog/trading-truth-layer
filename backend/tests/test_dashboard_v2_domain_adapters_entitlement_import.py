from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
ADAPTER = BACKEND / "app/services/dashboard_v2/domain_adapters.py"
AUTH_DEPS = BACKEND / "app/api/authorization_v2_deps.py"
MAPPINGS = BACKEND / "app/services/entitlements_v2/resource_mappings.py"


def test_dashboard_adapter_imports_optional_mapped_entitlement_dependency():
    tree = ast.parse(ADAPTER.read_text(encoding="utf-8"))
    imports = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "app.api.authorization_v2_deps"
    ]
    assert len(imports) == 1
    imported_names = {alias.name for alias in imports[0].names}
    assert "require_v2_optional_mapped_entitlement" in imported_names


def test_authorization_dependency_is_defined_and_exported():
    source = AUTH_DEPS.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function_names = {
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "require_v2_optional_mapped_entitlement" in function_names
    all_assignments = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets)
    ]
    assert len(all_assignments) == 1
    exported = ast.literal_eval(all_assignments[0].value)
    assert "require_v2_optional_mapped_entitlement" in exported


def test_trust_intelligence_core_mapping_is_canonical_and_exact():
    source = MAPPINGS.read_text(encoding="utf-8")
    tree = ast.parse(source)
    assignment = next(
        node for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS"
    )
    mapping = ast.literal_eval(assignment.value)
    assert mapping["feature.trust_intelligence.core"] == (
        "subdomain", "trust_intelligence:overview"
    )


def test_dashboard_core_gate_uses_the_exact_mapped_entitlement():
    source = ADAPTER.read_text(encoding="utf-8")
    tree = ast.parse(source)
    assignment = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_TRUST_INTELLIGENCE_CORE" for target in node.targets)
    )
    call = assignment.value
    assert isinstance(call, ast.Call)
    assert isinstance(call.func, ast.Name)
    assert call.func.id == "require_v2_optional_mapped_entitlement"
    assert [ast.literal_eval(arg) for arg in call.args] == [
        "feature.trust_intelligence.core",
        "subdomain",
        "trust_intelligence:overview",
    ]


def test_dashboard_adapter_module_import_smoke():
    # This mirrors the failing import path during Uvicorn application startup.
    from app.services.dashboard_v2 import domain_adapters

    assert callable(domain_adapters._TRUST_INTELLIGENCE_CORE)
