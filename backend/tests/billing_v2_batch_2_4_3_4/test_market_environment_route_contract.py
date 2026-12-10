from __future__ import annotations

import ast
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
ROUTE_FILE = (
    BACKEND_ROOT
    / "app"
    / "services"
    / "market_environment"
    / "api"
    / "routes.py"
)
DEPENDENCIES_FILE = (
    BACKEND_ROOT
    / "app"
    / "services"
    / "market_environment"
    / "api"
    / "dependencies.py"
)
FRONTEND_LAYOUT = (
    REPO_ROOT
    / "frontend"
    / "src"
    / "app"
    / "workspace"
    / "[workspaceId]"
    / "market-environment"
    / "layout.tsx"
)


def _route_functions():
    source = ROUTE_FILE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    result = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        route_decorators = [
            ast.unparse(decorator)
            for decorator in node.decorator_list
            if isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and ast.unparse(decorator.func.value) == "router"
            and decorator.func.attr in {"get", "post", "patch", "put", "delete"}
        ]
        if route_decorators:
            result[node.name] = {
                "node": node,
                "decorators": route_decorators,
                "source": ast.get_source_segment(source, node),
            }
    return result


def test_market_environment_router_retains_32_direct_operations():
    assert len(_route_functions()) == 32


def test_all_workspace_read_routes_use_matrix_aligned_v2_domain_page_dependency():
    routes = _route_functions()
    required = {
        "overview",
        "sources",
        "connectors",
        "datasets",
        "series",
        "acquisition_intelligence",
        "dimensions",
        "observations",
        "states",
        "state_snapshots",
        "analytics_methods",
        "analytics_availability",
        "indicators",
        "analytics_batches",
        "analytics_batch_results",
        "list_acquisition_runs",
        "get_claim_context",
        "releases",
    }
    assert required.issubset(routes)
    for name in required:
        source = routes[name]["source"]
        assert "require_market_environment_page_access" in source, name
        assert "require_v2_workspace_access" not in source, name


def test_market_environment_writes_use_operating_domain_authorization():
    routes = _route_functions()
    required = {
        "materialize_contemporaneous_claim_scope_states",
        "recompute_indicators",
        "create_acquisition_run",
        "execute_acquisition_run",
        "materialize_claim_context",
        "retry_acquisition_run",
    }
    for name in required:
        source = routes[name]["source"]
        assert "require_market_environment_operating_user" in source, name
        assert "minimum_level='operating'" in source or 'minimum_level="operating"' in source, name
        assert "market_environment_access" in source, name


def test_workspace_audit_read_keeps_audit_actor_restriction_and_domain_read():
    source = _route_functions()["audit_events"]["source"]
    assert "require_market_environment_audit_access" in source
    assert "require_v2_workspace_auditor_operator_or_owner" not in source


def test_global_state_snapshot_is_platform_owned_and_audited_as_platform():
    source = _route_functions()["create_state_snapshot"]["source"]
    assert "require_market_environment_platform_admin" in source
    assert 'workspace_id=None' in source
    assert 'provenance_scope="PLATFORM"' in source


def test_connector_mutation_remains_platform_owner_only():
    source = _route_functions()["update_connector"]["source"]
    assert "require_market_environment_platform_admin" in source


def test_platform_schedulers_and_platform_audit_are_not_workspace_page_gated():
    routes = _route_functions()
    for name in {
        "platform_audit_events",
        "materialize_due_contemporaneous_state_scopes",
        "list_contemporaneous_state_scope_profiles",
        "plan_due_runs",
        "execute_next_scheduled_run",
    }:
        source = routes[name]["source"]
        assert "require_market_environment_platform_admin" in source
        assert "require_market_environment_page_access" not in source


def test_direct_market_environment_routes_do_not_import_legacy_workspace_access_guards():
    source = ROUTE_FILE.read_text(encoding="utf-8")
    assert "from app.api.authorization_v2_deps import require_v2_workspace_access" not in source
    assert "from app.api.v2_workspace_access import require_v2_workspace_operator_or_owner" not in source


def test_entitlement_dependency_checks_exact_mapping_and_effective_projection():
    source = DEPENDENCIES_FILE.read_text(encoding="utf-8")
    assert "rm.mapping_status = 'validated'" in source
    assert "evaluate_feature_entitlement" in source
    assert "get_effective_entitlement_projection" in source
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in source


def test_sandbox_mode_fails_closed_until_sample_catalogue_exists():
    source = DEPENDENCIES_FILE.read_text(encoding="utf-8")
    assert "market_environment_sample_catalog_unavailable" in source
    assert "Do not let Sandbox read the shared live observations." in source


def test_frontend_layout_gates_all_twelve_market_environment_pages():
    source = FRONTEND_LAYOUT.read_text(encoding="utf-8")
    expected = [
        "feature.market_environment.page.overview.access",
        "feature.market_environment.page.sources.access",
        "feature.market_environment.page.connectors.access",
        "feature.market_environment.page.datasets.access",
        "feature.market_environment.page.series.access",
        "feature.market_environment.page.observation.access",
        "feature.market_environment.page.releases.access",
        "feature.market_environment.page.analytics.access",
        "feature.market_environment.page.dimension_states.access",
        "feature.market_environment.page.acquisition.access",
        "feature.market_environment.page.claim_context.access",
        "feature.market_environment.page.audit_events.access",
    ]
    for key in expected:
        assert key in source
    assert "EntitlementPageGate" in source


def test_iis_case_analysis_route_is_not_added_to_market_environment_router():
    source = ROUTE_FILE.read_text(encoding="utf-8")
    assert "/investigations/v2/cases/" not in source



def test_shared_page_decision_endpoint_is_domain_aware_not_claims_only():
    source = (
        BACKEND_ROOT
        / "app"
        / "api"
        / "routes"
        / "entitlements_v2.py"
    ).read_text(encoding="utf-8")

    assert "SUPPORTED_PAGE_ACCESS_DOMAINS" in source
    assert "SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES" in source
    assert 'Depends(get_v2_workspace_authorization)' in source
    assert "require_domain_level(" in source
    assert "require_claims_page_access" not in source


def test_shared_page_decision_allowlist_contains_registry_and_market_environment_pages():
    source = (
        BACKEND_ROOT
        / "app"
        / "api"
        / "routes"
        / "entitlements_v2.py"
    ).read_text(encoding="utf-8")

    required = [
        "feature.evidence.registry.page.evidence_explorer.access",
        "feature.evidence.registry.page.trading_records.access",
        "feature.evidence.registry.page.audit_integrity.access",
        "feature.evidence.registry.page.account_records.access",
        "feature.evidence.registry.page.document_records.access",
        "feature.evidence.registry.page.system_records.access",
        "feature.evidence.registry.page.evidence_package.access",
        "feature.market_environment.page.overview.access",
        "feature.market_environment.page.sources.access",
        "feature.market_environment.page.connectors.access",
        "feature.market_environment.page.datasets.access",
        "feature.market_environment.page.series.access",
        "feature.market_environment.page.observation.access",
        "feature.market_environment.page.releases.access",
        "feature.market_environment.page.analytics.access",
        "feature.market_environment.page.dimension_states.access",
        "feature.market_environment.page.acquisition.access",
        "feature.market_environment.page.claim_context.access",
        "feature.market_environment.page.audit_events.access",
    ]
    for key in required:
        assert key in source


def test_acquisition_engine_ui_gates_keep_operation_class_not_page_access_class():
    source = (
        BACKEND_ROOT
        / "app"
        / "api"
        / "routes"
        / "entitlements_v2.py"
    ).read_text(encoding="utf-8")

    for engine in ("desktop_trading", "gateway", "financial", "reporting", "iec"):
        key = f"feature.evidence.acquisition.engine.{engine}"
        assert key in source
    assert '"feature.evidence.acquisition.engine.financial": "operation"' in source


def test_claim_context_routes_require_claim_operations_read_domain():
    routes = _route_functions()
    for name in {
        "materialize_contemporaneous_claim_scope_states",
        "materialize_claim_context",
        "get_claim_context",
    }:
        source = routes[name]["source"]
        assert 'require_v2_domain_access("claim_operations", "read_only")' in source


def test_market_environment_operation_entitlements_are_explicitly_allowlisted():
    source = DEPENDENCIES_FILE.read_text(encoding="utf-8")
    required = [
        "feature.market_environment.live_data.read",
        "feature.market_environment.sample_data.read",
        "feature.market_environment.analytics.core",
        "feature.market_environment.analytics.advanced",
        "feature.market_environment.claim_context.read",
    ]
    assert "OPERATION_ENTITLEMENTS" in source
    for key in required:
        assert key in source
