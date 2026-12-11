from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "backend/app/services/provider_connections/service.py"
USAGE_PATH = ROOT / "backend/app/services/entitlements_v2/usage.py"
CAPACITY_PATH = ROOT / "backend/app/services/entitlements_v2/provider_connection_capacity.py"
ROUTE_PATH = ROOT / "backend/app/api/routes/provider_connections.py"


def _service_functions() -> dict[str, ast.FunctionDef]:
    tree = ast.parse(SERVICE_PATH.read_text(encoding="utf-8"))
    cls = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ProviderConnectionsService"
    )
    return {node.name: node for node in cls.body if isinstance(node, ast.FunctionDef)}


def _source(node: ast.AST) -> str:
    return ast.unparse(node)


def test_provider_capacity_counts_distinct_canonical_persisted_ids_without_status_filtering():
    source = USAGE_PATH.read_text(encoding="utf-8")
    assert "count(DISTINCT id)" in source
    statement = source[
        source.index("_CAPACITY_PROVIDER_CONNECTIONS_SQL"):
        source.index("_CAPACITY_ACTIVE_INVESTIGATIONS_SQL")
    ]
    assert "public.provider_connections" in statement
    assert "workspace_id = :workspace_id" in statement
    assert all(term not in statement.lower() for term in ("status", "verified", "connected"))
    assert "broker_connections" not in source
    assert "workspace_accounts" not in source


def test_metered_staging_reserves_persists_and_commits_before_network_io():
    functions = _service_functions()
    stage = _source(functions["_stage_provider_connection_create"])
    assert stage.index("reserve_provider_connection(") < stage.index("save_in_session(db, connection)")
    assert stage.index("save_in_session(db, connection)") < stage.index("commit_provider_connection(")
    assert stage.index("commit_provider_connection(") < stage.index("db.commit()")
    assert "provider_connection_metering_enabled()" in stage
    assert "provider_connection_metering_requires_verified_request_session" in stage
    assert ".connect(" not in stage
    assert "connector.initialize(" not in stage
    assert "lease_expires_at" in stage
    assert "_recover_provider_create_post_commit" in stage


def test_all_three_provider_create_paths_stage_before_external_provider_activity():
    functions = _service_functions()
    gateway = _source(functions["create_gateway_connection"])
    gateway_stage = gateway.index("_stage_provider_connection_create(")
    for needle in ("gateway_provider.initialize(", "gateway_provider.connect(", "connector.synchronize("):
        assert gateway.index(needle) > gateway_stage
    # Gateway's metered path performs validation on the same connector and
    # does not open a preliminary throwaway test connection.
    assert "if not staged:" in gateway
    assert gateway.index("_build_gateway_connector(") > gateway_stage
    assert gateway.index("_build_gateway_connector(") < gateway.index("gateway_provider.initialize(")

    financial = _source(functions["create_financial_connection"])
    financial_stage = financial.index("_stage_provider_connection_create(")
    assert financial.index("_build_financial_provider(") < financial_stage
    assert financial.index("financial_provider.connect(") > financial_stage
    assert financial.index("financial_provider.authenticate(") > financial_stage

    desktop = _source(functions["create_desktop_connection"])
    desktop_stage = desktop.index("_stage_provider_connection_create(")
    assert desktop.rindex("self._ensure_desktop_engine_running(") > desktop_stage
    assert desktop.index("if not metering_enabled:") < desktop_stage
    assert desktop.index("desktop_provider.connect(") > desktop_stage


def test_stage_commit_finalization_and_failure_compensation_are_separate_transactions():
    functions = _service_functions()
    finalizer = _source(functions["_finalize_staged_provider_connection_create"])
    aborter = _source(functions["_abort_staged_provider_connection_create"])
    pending = _source(functions["_mark_provider_create_cleanup_pending"])
    assert "update_in_session" in finalizer and "db.commit()" in finalizer
    assert "commit_provider_connection" not in finalizer
    assert "_disconnect_runtime_after_failed_create" in aborter
    assert "_mark_provider_create_cleanup_pending" in aborter
    assert "ConnectionStatus.FAILED" in pending
    assert "cleanup_pending" in pending
    assert "self.registry.register(runtime)" in pending


def test_cleanup_pending_delete_retries_external_cleanup_before_releasing_canonical_capacity():
    delete = _source(_service_functions()["delete_connection"])
    assert "cleanup_pending" in delete and "post_commit_recovery_pending" in delete
    assert delete.index("_cleanup_connection_runtime(") < delete.index("deleter(")
    assert "capacity_released" in delete and "False" in delete
    assert "_hydrate_runtime_connection(existing, connect=False)" in delete
    assert "lease_expires_at" in delete


def test_cleanup_retry_releases_database_row_lock_before_network_disconnect():
    delete = _source(_service_functions()["delete_connection"] )
    claim_commit = delete.index("db.commit()")
    cleanup_call = delete.index("_cleanup_connection_runtime(workspace_id=int(workspace_id), connection_id=str(connection_id))")
    recheck = delete.index("claimed_row = getter(")
    delete_call = delete.index("deleter(", recheck)
    assert claim_commit < cleanup_call < recheck < delete_call
    assert "workspace_id=int(workspace_id)" in delete[cleanup_call:cleanup_call + 160]
    assert "cleanup_owner_token" in delete
    assert "cleanup_in_progress" in delete


def test_idempotency_does_not_return_incomplete_resources_as_success_and_retries_post_commit_recovery():
    functions = _service_functions()
    find_existing = _source(functions["_find_existing_connection_for_create"])
    assert "provider_connection_create_cleanup_pending" in find_existing
    assert "provider_connection_cleanup_in_progress" in find_existing
    assert "provider_connection_create_in_progress" in find_existing
    assert "post_commit_recovery_pending" in find_existing
    assert "_recover_provider_create_post_commit" in find_existing

    recovery = _source(functions["_recover_provider_create_post_commit"])
    assert "_repair_provider_source_context_if_missing" in recovery
    assert "_hydrate_runtime_connection(connection, connect=False)" in recovery
    assert "provider_runtime_registration_retry_failed" in recovery


def test_post_commit_failures_have_durable_retry_markers():
    functions = _service_functions()
    marker = _source(functions["_mark_provider_create_post_commit_pending"])
    finalizer = _source(functions["_finalize_staged_provider_connection_create"])
    assert "post_commit_recovery_pending" in marker
    assert "source_context" in marker and "phase" in marker
    assert "provider_connection_source_context_recovery_pending" in finalizer
    assert "provider_connection_runtime_registration_pending" in finalizer


def test_cleanup_pending_marker_retains_canonical_row_until_disconnect_succeeds():
    functions = _service_functions()
    disconnect = _source(functions["_disconnect_runtime_after_failed_create"])
    remove = _source(functions["_remove_staged_provider_connection"])
    abort = _source(functions["_abort_staged_provider_connection_create"])
    assert "cleanup_result is False" in disconnect
    assert "if not deleted" in remove
    assert abort.index("_disconnect_runtime_after_failed_create") < abort.index("_remove_staged_provider_connection")
    assert "_mark_provider_create_cleanup_pending" in abort


def test_retry_cleanup_keeps_capacity_record_when_disconnect_returns_false():
    cleanup = _source(_service_functions()["_cleanup_connection_runtime"])
    assert "cleanup_result = disconnect()" in cleanup
    assert "cleanup_result is False" in cleanup
    assert "can_unregister = False" in cleanup
    assert "if can_unregister" in cleanup


def test_legacy_registration_fails_closed_if_metering_is_enabled_without_pre_stage():
    register = _source(_service_functions()["_register_connection"])
    assert "provider_connection_metering_enabled()" in register
    assert "provider_connection_capacity_lifecycle_requires_pre_network_stage" in register


def test_gateway_test_endpoint_surfaces_connector_cleanup_failure():
    test_method = _source(_service_functions()["test_gateway_connection"])
    assert "cleanup_complete = False" in test_method
    assert "result_payload['cleanup_complete'] = cleanup_complete" in test_method
    assert "result_payload['cleanup_error'] = 'gateway_test_cleanup_failed'" in test_method


def test_api_create_routes_still_pass_verified_request_session_and_authenticated_actor():
    tree = ast.parse(ROUTE_PATH.read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for endpoint, service_method in (
        ("create_desktop_connection", "create_desktop_connection"),
        ("create_gateway_connection", "create_gateway_connection"),
        ("create_financial_connection", "create_financial_connection"),
    ):
        rendered = _source(functions[endpoint])
        assert f"service.{service_method}(" in rendered
        assert "db=db" in rendered
        assert "actor_user_id=int(current_user.id)" in rendered
        assert "with_workspace_rls_context" in rendered


def test_three_release_feature_gates_remain_required_and_unchanged():
    adapter = CAPACITY_PATH.read_text(encoding="utf-8")
    for flag in (
        "TTL_BILLING_V2_ENABLED",
        "TTL_ENTITLEMENTS_V2_ENABLED",
        "TTL_USAGE_METERING_V2_ENABLED",
    ):
        assert flag in adapter
    assert 'PROVIDER_CONNECTION_QUOTA_KEY = "quota.provider_connections"' in adapter



def test_provider_connection_delete_deactivates_v2_account_bindings_after_psc_cleanup():
    service_source = SERVICE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(service_source)
    service_class = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ProviderConnectionsService"
    )
    delete = next(
        node for node in service_class.body
        if isinstance(node, ast.FunctionDef) and node.name == "delete_connection"
    )
    rendered = ast.get_source_segment(service_source, delete)
    assert "institutional_account_topology_service.deactivate_connection_bindings(" in rendered
    assert rendered.index("source_context_cleanup_complete") < rendered.index(
        "institutional_account_topology_service.deactivate_connection_bindings("
    )
    assert rendered.index("runtime_cleanup_complete =") < rendered.index(
        "institutional_account_topology_service.deactivate_connection_bindings("
    )
    assert "connection_absent_or_deleted" in rendered
    assert '"institutional_account_topology_cleanup_complete"' in rendered



def test_quota_accounts_remains_fail_closed_without_using_legacy_broker_tables():
    source = USAGE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    measure = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_measure_capacity"
    )
    rendered = ast.get_source_segment(source, measure)
    assert "no_validated_capacity_adapter" in rendered
    assert "raise QuotaAdapterUnavailable" in rendered
    assert "quota.accounts" not in rendered
    assert "public.broker_accounts" not in source
    assert "public.broker_connections" not in source
