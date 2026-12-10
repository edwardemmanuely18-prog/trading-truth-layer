from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ROUTE_PATH = BACKEND_ROOT / "app/api/routes/provider_connections.py"
SERVICE_PATH = BACKEND_ROOT / "app/services/provider_connections/service.py"
PERSISTENCE_PATH = BACKEND_ROOT / "app/services/provider_connections/persistence/database.py"
USAGE_PATH = BACKEND_ROOT / "app/services/entitlements_v2/usage.py"
CAPACITY_PATH = BACKEND_ROOT / "app/services/entitlements_v2/provider_connection_capacity.py"
PSC_REPOSITORY_PATH = BACKEND_ROOT / "app/services/provider_source_context/repository.py"
INVENTORY_PATH = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
API_PATH = BACKEND_ROOT.parent / "frontend/src/lib/api.ts"
PAGE_PATH = BACKEND_ROOT.parent / "frontend/src/app/workspace/[workspaceId]/provider-connections/page.tsx"

EXPECTED_POLICIES = {
    "overview": "workspace.provider_connections.overview.read",
    "engines": "workspace.provider_connections.engines.read",
    "connections": "workspace.provider_connections.connections.read",
    "activity": "workspace.provider_connections.activity.read",
    "get_connection": "workspace.provider_connections.connection.read",
    "test_desktop_connection": "workspace.provider_connections.desktop_test.manage",
    "create_desktop_connection": "workspace.provider_connections.desktop_create.manage",
    "download_desktop_bridge": "workspace.provider_connections.bridge_download.read",
    "test_financial_connection": "workspace.provider_connections.financial_test.manage",
    "create_financial_connection": "workspace.provider_connections.financial_create.manage",
    "test_gateway_connection": "workspace.provider_connections.gateway_test.manage",
    "create_gateway_connection": "workspace.provider_connections.gateway_create.manage",
    "synchronize_connection": "workspace.provider_connections.synchronize.manage",
    "verify_provider_connection": "workspace.provider_connections.verify.manage",
    "delete_provider_connection": "workspace.provider_connections.delete.manage",
    "start_ctrader_oauth_authorization": "workspace.provider_connections.verify.manage",
    "complete_ctrader_oauth_authorization": "workspace.provider_connections.verify.manage",
    "list_ctrader_oauth_accounts": "workspace.provider_connections.verify.manage",
    "select_ctrader_oauth_account": "workspace.provider_connections.verify.manage",
}


def _functions(path: Path) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _default_source(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    defaults = [*node.args.defaults, *[item for item in node.args.kw_defaults if item is not None]]
    return " ".join(ast.unparse(item) for item in defaults)


def test_all_provider_connection_routes_bind_expected_authorization_v2_policies():
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    rows = [row for row in inventory["routes"] if row.get("module") == "app.api.routes.provider_connections"]

    # The route surface now includes four cTrader OAuth flow endpoints. They
    # intentionally share the existing verify/manage authorization policy,
    # while each route remains separately registered and workspace-scoped.
    assert len(rows) == 19
    assert {row["endpoint"]: row["policy_id"] for row in rows} == EXPECTED_POLICIES
    assert len({row["route_id"] for row in rows}) == 19
    assert len({row["policy_id"] for row in rows}) == 15

    verify_policy_endpoints = {
        "verify_provider_connection",
        "start_ctrader_oauth_authorization",
        "complete_ctrader_oauth_authorization",
        "list_ctrader_oauth_accounts",
        "select_ctrader_oauth_account",
    }
    assert {
        row["endpoint"] for row in rows
        if row["policy_id"] == "workspace.provider_connections.verify.manage"
    } == verify_policy_endpoints
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in rows)

    functions = _functions(ROUTE_PATH)
    for endpoint, policy_id in EXPECTED_POLICIES.items():
        rendered = _default_source(functions[endpoint])
        assert "require_route_policy" in rendered and policy_id in rendered, endpoint


def test_provider_delete_retains_workspace_operator_capability_and_manage_entitlement_guards():
    source = ROUTE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = _functions(ROUTE_PATH)["delete_provider_connection"]
    rendered = ast.unparse(node)
    decorator_source = " ".join(ast.unparse(item) for item in node.decorator_list)
    assert "_require_workspace_operator" in decorator_source
    assert "EVIDENCE_ACQUISITION_MANAGE" in source
    assert "feature.evidence.acquisition.provider_connections.manage" in decorator_source
    assert "workspace.provider_connections.delete.manage" in rendered
    assert "with_workspace_rls_context" in decorator_source
    assert "synchronization_in_progress" in rendered
    assert "pending_retry" in rendered
    cleanup = SERVICE_PATH.read_text(encoding="utf-8")
    cleanup = cleanup[cleanup.index("    def _cleanup_connection_runtime("):cleanup.index("    def delete_connection(")]
    assert "can_unregister = False" in cleanup
    assert "if can_unregister:" in cleanup


def test_all_three_provider_create_routes_pass_the_verified_request_session_and_actor():
    functions = _functions(ROUTE_PATH)
    for name, service_method in (
        ("create_desktop_connection", "create_desktop_connection"),
        ("create_financial_connection", "create_financial_connection"),
        ("create_gateway_connection", "create_gateway_connection"),
    ):
        node = functions[name]
        args = {arg.arg for arg in node.args.args}
        assert "db" in args and "current_user" in args
        source = ast.unparse(node)
        assert f"service.{service_method}(" in source
        assert "db=db" in source
        assert "actor_user_id=int(current_user.id)" in source


def test_provider_creation_stages_capacity_and_canonical_row_before_external_io():
    source = SERVICE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    service_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ProviderConnectionsService")
    functions = {node.name: node for node in service_class.body if isinstance(node, ast.FunctionDef)}
    stage = ast.unparse(functions["_stage_provider_connection_create"])
    assert stage.index("reserve_provider_connection(") < stage.index("save_in_session(db, connection)")
    assert stage.index("save_in_session(db, connection)") < stage.index("commit_provider_connection(")
    assert stage.index("commit_provider_connection(") < stage.index("db.commit()")
    assert "_provider_create_in_progress" in stage
    assert "provider_connection_metering_requires_verified_request_session" in stage
    for name in ("create_desktop_connection", "create_gateway_connection", "create_financial_connection"):
        body = ast.unparse(functions[name])
        stage_index = body.index("_stage_provider_connection_create(")
        external_candidates = [i for needle in (".connect(", "test_gateway_connection(") if (i := body.find(needle)) >= 0]
        assert external_candidates, name
        assert stage_index < min(external_candidates), name

    finalizer = ast.unparse(functions["_finalize_staged_provider_connection_create"])
    assert "update_in_session" in finalizer and "db.commit()" in finalizer
    assert "_repair_provider_source_context_if_missing" in finalizer

    abort = ast.unparse(functions["_abort_staged_provider_connection_create"])
    assert "_disconnect_runtime_after_failed_create" in abort
    assert "_mark_provider_create_cleanup_pending" in abort


def test_provider_capacity_uses_shared_entitlements_usage_engine_and_three_release_gates():
    helper = CAPACITY_PATH.read_text(encoding="utf-8")
    usage = USAGE_PATH.read_text(encoding="utf-8")
    assert "from .usage import commit_quota_reservation, reserve_quota" in helper
    for flag in (
        "TTL_BILLING_V2_ENABLED",
        "TTL_ENTITLEMENTS_V2_ENABLED",
        "TTL_USAGE_METERING_V2_ENABLED",
    ):
        assert flag in helper
    assert 'PROVIDER_CONNECTION_QUOTA_KEY = "quota.provider_connections"' in helper
    assert "require_validated_resource_mapping" in usage
    assert 'resource_type="provider"' in usage
    assert 'resource_key="provider_connections"' in usage
    assert "public.provider_connections WHERE workspace_id = :workspace_id" in usage
    assert "broker_connections" not in usage
    assert "workspace_accounts" not in usage


def test_request_session_persistence_methods_do_not_commit_independently():
    source = PERSISTENCE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DatabaseConnectionPersistence")
    selected = {
        node.name: node
        for node in cls.body
        if isinstance(node, ast.FunctionDef)
    }
    for name in (
        "get_for_workspace_in_session",
        "save_in_session",
        "update_in_session",
        "delete_for_workspace_in_session",
    ):
        assert name in selected
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "commit"
            for node in ast.walk(selected[name])
        ), name
    delete_source = ast.unparse(selected["delete_for_workspace_in_session"])
    assert "ProviderConnectionModel.workspace_id == int(workspace_id)" in delete_source


def test_provider_source_context_cleanup_deactivates_bindings_and_preserves_history():
    source = PSC_REPOSITORY_PATH.read_text(encoding="utf-8")
    start = source.index("    def deactivate_connection_bindings(")
    end = source.index("    def upsert_capability(", start)
    body = source[start:end]
    assert 'ProviderSourceConnectionBindingModel.state == "ACTIVE"' in body
    assert 'row.state = "INACTIVE"' in body
    assert "ProviderSourceContextEventModel(" in body
    assert 'event_type="PROVIDER_CONNECTION_BINDING_DEACTIVATED"' in body
    assert '"psc_history_retained": True' in body
    assert "db.delete(" not in body


def test_gateway_mt4_wait_state_bug_and_financial_test_service_method_are_resolved():
    source = SERVICE_PATH.read_text(encoding="utf-8")
    assert "mt4_waiting" not in source
    tree = ast.parse(source)
    service_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "ProviderConnectionsService")
    functions = {node.name: node for node in service_class.body if isinstance(node, ast.FunctionDef)}
    assert "test_financial_connection" in functions
    assert "financial_provider.authenticate()" in ast.unparse(functions["test_financial_connection"])


def test_frontend_exposes_governed_provider_connection_delete_action():
    api = API_PATH.read_text(encoding="utf-8")
    page = PAGE_PATH.read_text(encoding="utf-8")
    assert "export async function deleteProviderConnection(" in api
    assert '{ method: "DELETE" }' in api
    assert "deleteProviderConnection(workspaceId, connection.id)" in page
    assert "handleDelete(connection)" in page
    assert "Provider Source Context history will be retained" in page
    assert "synchronizingConnectionId === connection.id" in page


def test_provider_connection_capacity_adapter_counts_every_persisted_workspace_row(monkeypatch):
    from app.services.entitlements_v2 import usage
    from datetime import datetime, timezone
    from decimal import Decimal

    calls = []

    class Result:
        def scalar_one(self):
            return 16

    class FakeDB:
        def execute(self, statement, params=None):
            calls.append((str(statement), dict(params or {})))
            return Result()

    mapping_calls = []
    monkeypatch.setattr(
        usage,
        "require_validated_resource_mapping",
        lambda db, **kwargs: mapping_calls.append(kwargs),
    )
    result = usage._measure_capacity(
        FakeDB(),
        workspace_id=1,
        billing_account_id=None,
        quota_key="quota.provider_connections",
        now=datetime.now(timezone.utc),
    )

    assert result == Decimal(16)
    assert mapping_calls == [{
        "entitlement_key": "quota.provider_connections",
        "resource_type": "provider",
        "resource_key": "provider_connections",
    }]
    sql, params = calls[0]
    assert "count(DISTINCT id)" in sql and "FROM public.provider_connections WHERE workspace_id = :workspace_id" in sql
    assert params == {"workspace_id": 1}
    assert all(state not in sql.lower() for state in ("status", "verified", "connected"))


def test_provider_connection_metering_gate_requires_all_three_release_flags(monkeypatch):
    from types import SimpleNamespace
    from app.services.entitlements_v2 import provider_connection_capacity as capacity

    flags = SimpleNamespace(
        TTL_BILLING_V2_ENABLED=False,
        TTL_ENTITLEMENTS_V2_ENABLED=True,
        TTL_USAGE_METERING_V2_ENABLED=True,
    )
    monkeypatch.setattr(capacity, "settings", flags)
    assert capacity.provider_connection_metering_enabled() is False
    flags.TTL_BILLING_V2_ENABLED = True
    assert capacity.provider_connection_metering_enabled() is True
    flags.TTL_USAGE_METERING_V2_ENABLED = False
    assert capacity.provider_connection_metering_enabled() is False


def test_provider_connection_reservation_delegates_one_unit_to_shared_usage_engine(monkeypatch):
    from types import SimpleNamespace
    from app.services.entitlements_v2 import provider_connection_capacity as capacity

    observed = {}
    monkeypatch.setattr(capacity, "provider_connection_metering_enabled", lambda: True)

    def reserve(db, **kwargs):
        observed["db"] = db
        observed.update(kwargs)
        return {"usage_reservation_id": "reservation-1", "reservation_status": "reserved"}

    committed = {}
    def commit(db, **kwargs):
        committed["db"] = db
        committed.update(kwargs)
        return {"reservation_status": "committed"}

    monkeypatch.setattr(capacity, "reserve_quota", reserve)
    monkeypatch.setattr(capacity, "commit_quota_reservation", commit)
    db = object()
    reservation = capacity.reserve_provider_connection(
        db,
        workspace_id=12,
        connection_id="12:ibkr:primary",
        actor_user_id=41,
    )
    assert observed["db"] is db
    assert observed["workspace_id"] == 12
    assert observed["quota_key"] == "quota.provider_connections"
    assert observed["requested_quantity"] == 1
    assert observed["operation_key"] == "provider_connection.create"
    assert observed["actor_user_id"] == 41
    assert observed["ttl_seconds"] == 900
    result = capacity.commit_provider_connection(
        db,
        workspace_id=12,
        reservation=reservation,
        actor_user_id=41,
    )
    assert committed["db"] is db
    assert committed["reservation_id"] == "reservation-1"
    assert committed["workspace_id"] == 12
    assert committed["committed_quantity"] == 1
    assert result["reservation_status"] == "committed"
