from __future__ import annotations

import ast
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
ROUTES = BACKEND / "app" / "api" / "routes" / "institutional_evidence_connectivity.py"
PERSISTENCE = BACKEND / "app" / "services" / "institutional_evidence_connectivity" / "persistence.py"
SYSTEM_REPOSITORY = BACKEND / "app" / "services" / "institutional_evidence_connectivity" / "institutional_system_repository.py"
USAGE = BACKEND / "app" / "services" / "entitlements_v2" / "usage.py"
MAPPINGS = BACKEND / "app" / "services" / "entitlements_v2" / "resource_mappings.py"


def _function(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node  # type: ignore[return-value]
    raise AssertionError(f"function_not_found:{name}")


def _decorated_with_workspace_scope(node: ast.FunctionDef) -> bool:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == "with_workspace_rls_context":
            return True
    return False


def test_capacity_write_routes_are_workspace_scoped_and_use_atomic_capacity_helper():
    source = ROUTES.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for name in (
        "create_profile",
        "attach_source",
        "create_authorization_grant",
        "create_institutional_system",
    ):
        fn = _function(tree, name)
        assert _decorated_with_workspace_scope(fn), name
        body = ast.get_source_segment(source, fn) or ""
        assert "_persist_iec_capacity_operation(" in body, name

    helper = _function(tree, "_persist_iec_capacity_operation")
    helper_source = ast.get_source_segment(source, helper) or ""
    assert "SessionLocal()" in helper_source
    assert "reserve_quota(" in helper_source
    assert "commit_quota_reservation(" in helper_source
    assert "db.commit()" in helper_source
    assert "db.rollback()" in helper_source
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in helper_source
    assert "TTL_USAGE_METERING_V2_ENABLED" in helper_source


def test_iec_repositories_support_caller_owned_sessions_without_inner_commit():
    source = PERSISTENCE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for name in ("put_profile", "put_node", "save"):
        fn = _function(tree, name)
        fn_source = ast.get_source_segment(source, fn) or ""
        assert "db: Session | None = None" in fn_source, name
        assert "owns_session = db is None" in fn_source, name
        assert "db.flush()" in fn_source, name
        assert "if owns_session:" in fn_source, name

    system_source = SYSTEM_REPOSITORY.read_text(encoding="utf-8")
    system_tree = ast.parse(system_source)
    create = _function(system_tree, "create")
    create_source = ast.get_source_segment(system_source, create) or ""
    assert "db: Session | None = None" in create_source
    assert "owns_session = db is None" in create_source
    assert "db.flush()" in create_source
    assert "if owns_session:" in create_source


def test_iec_capacity_mapping_and_count_contracts_are_explicit_and_fail_closed():
    mapping_source = MAPPINGS.read_text(encoding="utf-8")
    usage_source = USAGE.read_text(encoding="utf-8")
    for key, resource in {
        "quota.iec.active_grants": "iec_authorization_grants.effective_read_only_grant_count",
        "quota.iec.institutions": "iec_institutional_profiles.registered_institution_count",
        "quota.iec.internal_systems": "iec_institutional_system_connections.registered_system_count",
        "quota.iec.provider_sources": "iec_source_nodes.registered_provider_source_node_count",
    }.items():
        assert key in mapping_source
        assert resource in mapping_source
        assert key in usage_source
    assert "require_validated_resource_mapping" in usage_source
    assert "g.read_only IS TRUE" in usage_source
    assert "g.effective_from <= :effective_at" in usage_source
    assert "g.expires_at > :effective_at" in usage_source
    assert "g.revoked_at > :effective_at" in usage_source
    assert "s.lifecycle_status = 'ACTIVE'" in usage_source
    assert "p.lifecycle_status = 'ACTIVE'" in usage_source
