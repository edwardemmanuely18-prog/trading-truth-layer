from __future__ import annotations

import ast
from pathlib import Path
import re

BACKEND = Path(__file__).resolve().parents[2]
PROJECT = Path(__file__).resolve().parents[3]


def _top_level_assignment(tree: ast.Module, name: str) -> ast.AST:
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return node.value
    raise AssertionError(f"Missing top-level assignment: {name}")


def test_page_access_api_whitelists_parent_and_six_matrix_pages():
    source = (BACKEND / "app/api/routes/entitlements_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    keys = {
        "feature.claim_operations.access",
        "feature.claim_operations.page.overview.access",
        "feature.claim_operations.page.evidence_review.access",
        "feature.claim_operations.page.claim_builder.access",
        "feature.claim_operations.page.schema_registry.access",
        "feature.claim_operations.page.claim_library.access",
        "feature.claim_operations.page.templates.access",
        "feature.claims.read",
    }

    domain_map = ast.literal_eval(_top_level_assignment(tree, "SUPPORTED_PAGE_ACCESS_DOMAINS"))
    assert isinstance(domain_map, dict)
    assert keys.issubset(domain_map)
    assert all(domain_map[key] == "claim_operations" for key in keys)

    # The public allowlist is derived from the owner-domain map, preventing a
    # second independently maintained list from drifting across domains.
    allowlist_expression = _top_level_assignment(tree, "SUPPORTED_PAGE_ACCESS_ENTITLEMENTS")
    assert isinstance(allowlist_expression, ast.Call)
    assert isinstance(allowlist_expression.func, ast.Name)
    assert allowlist_expression.func.id == "frozenset"
    assert len(allowlist_expression.args) == 1
    assert isinstance(allowlist_expression.args[0], ast.Name)
    assert allowlist_expression.args[0].id == "SUPPORTED_PAGE_ACCESS_DOMAINS"


def test_frontend_parent_and_six_child_page_gates_match_matrix():
    root = PROJECT / "frontend/src/app/workspace/[workspaceId]/claim-operations"
    expected = {
        "layout.tsx": "feature.claim_operations.access",
        "page.tsx": "feature.claim_operations.page.overview.access",
        "builder/layout.tsx": "feature.claim_operations.page.claim_builder.access",
        "evidence-review/layout.tsx": "feature.claim_operations.page.evidence_review.access",
        "schema-registry/layout.tsx": "feature.claim_operations.page.schema_registry.access",
        "library/layout.tsx": "feature.claim_operations.page.claim_library.access",
        "templates/layout.tsx": "feature.claim_operations.page.templates.access",
    }
    for relative, key in expected.items():
        source = (root / relative).read_text(encoding="utf-8")
        assert key in source, f"{relative} does not gate {key}"
        assert "EntitlementPageGate" in source


def test_claim_operations_routes_require_actor_capability_and_parent_entitlement():
    source = (BACKEND / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    assert '"claims.read", _CLAIM_OPERATIONS_PAGE_KEY' in source
    assert '"claims.manage", _CLAIM_OPERATIONS_PAGE_KEY' in source
    assert "Depends(_READ_CLAIM_OPERATIONS_ACCESS)" in source
    assert "Depends(_MANAGE_CLAIM_OPERATIONS_ACCESS)" in source
    # Compatibility helper remains defined/exported, but canonical routes no longer use it.
    assert source.count("require_ucs_workspace_access") == 2


def test_operation_and_claim_pillar_entitlements_are_checked_server_side():
    source = (BACKEND / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    required = {
        "feature.claims.create",
        "feature.claims.edit",
        "feature.claims.materialize",
        "feature.claims.verification.submit",
        "feature.claims.publish",
        "feature.claims.lock",
        "feature.claims.review.team",
    }
    assert required.issubset(set(re.findall(r'"(feature\.claims\.[a-zA-Z0-9_.]+)"', source)))
    assert 'return f"feature.claims.pillar.{slug}"' in source
    assert "claim.specification.claim_type" in source
    assert "_require_claim_operation_entitlements(" in source


def test_plan_entitlement_checks_remain_staged_and_fail_closed_when_enabled():
    auth = (BACKEND / "app/api/authorization_v2_deps.py").read_text(encoding="utf-8")
    routes = (BACKEND / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    assert "require_v2_capability_and_optional_entitlement" in auth
    assert "access = actor_dependency(access)" in auth
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in auth
    assert "evaluate_feature_entitlement" in auth
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in routes
    assert "workspace_entitlement_denied" in routes


def test_parent_page_migration_adds_only_proposed_unverified_records():
    sql_dir = BACKEND / "sql/billing_v2/batch_2_4_3"
    migration = (sql_dir / "01_add_claim_operations_parent_entitlement.sql").read_text(encoding="utf-8")
    preflight = (sql_dir / "00_preflight_read_only.sql").read_text(encoding="utf-8")
    postcheck = (sql_dir / "02_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN;" in migration and "COMMIT;" in migration
    assert "lifecycle_status='draft'" in migration
    assert "'proposed'" in migration
    assert "'unverified'" in migration
    assert "'true'::jsonb" in migration
    assert "576" in migration and "142" in migration
    assert "BEGIN READ ONLY;" in preflight and "ROLLBACK;" in preflight
    assert "BEGIN READ ONLY;" in postcheck and "ROLLBACK;" in postcheck
    upper = migration.upper()
    assert " GRANT " not in upper
    assert " DELETE " not in upper
    assert "UPDATE PUBLIC.TTL_" not in upper


def test_claim_pillar_enforcement_uses_enum_allowlist_not_client_wildcards():
    source = (BACKEND / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    assert "allowed = {item.value.lower() for item in ClaimType}" in source
    assert "unsupported_claim_pillar" in source
    assert "feature.claims.pillar.*" not in source


def test_sandbox_claims_cannot_enter_production_claim_operation_pipeline():
    source = (BACKEND / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    assert 'entitlement_key="configuration.claims.execution_scope"' in source
    assert 'execution_scope == "sandbox_isolated"' in source
    assert '"sandbox_claim_isolation_not_available"' in source
    assert 'execution_scope != "production_eligible"' in source
