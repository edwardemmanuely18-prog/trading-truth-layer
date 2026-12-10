from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / "source_overlay" / "backend").is_dir():
    ROOT = ROOT / "source_overlay" / "backend"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_database_identity_is_one_process_one_role():
    source = read("app/core/db.py")
    assert '"api": ("ttl_app_runtime"' in source
    assert '"market_environment_worker": ("ttl_market_environment_worker"' in source
    assert '"iec_dispatcher": ("ttl_iec_dispatcher"' in source
    assert "SELECT current_user" in source
    assert 'application_name": f"ttl-{service_name}"' in source
    assert "MARKET_ENVIRONMENT_WORKER_DATABASE_URL" not in source
    assert "IEC_DISPATCHER_DATABASE_URL" not in source


def test_worker_requires_dedicated_identity_and_sets_workspace_context():
    source = read("app/services/market_environment/tasks/worker.py")
    assert "market_environment_worker" in source
    assert "set_rls_context" in source
    assert "ttl_market_environment_next_pending_run" in source
    assert "requested_workspace_id == workspace_id" in source
    assert "with_for_update(skip_locked=True)" in source


def test_api_acquisition_routes_enqueue_without_calling_worker():
    source = read("app/services/market_environment/api/routes.py")
    assert "from app.services.market_environment.tasks.worker import execute_next" not in source
    assert 'execution_mode": "DEDICATED_WORKER"' in source
    assert "AcquisitionExecutionService(db).execute_run" not in source


def test_market_environment_worker_does_not_require_series_catalogue_update():
    source = read("app/services/market_environment/acquisition/execution.py")
    assert "pg_advisory_xact_lock(42, hashtext(:lock_key))" in source
    assert "MarketEnvironmentSeries.id==candidate.id).with_for_update()" not in source


def test_market_environment_scheduler_sets_workspace_scope():
    source = read("app/services/market_environment/api/routes.py")
    assert "def plan_due_runs" in source
    assert "set_rls_context(db, workspace_id=workspace_id" in source


def test_iec_dispatcher_checks_marker_and_scopes_both_sessions():
    script = read("app/scripts/dispatch_iec_event_outbox.py")
    delivery = read("app/services/institutional_evidence_connectivity/event_delivery.py")
    assert "TTL_DATABASE_SERVICE" in script and "iec_dispatcher" in script
    assert "set_rls_context(db, workspace_id=int(workspace_id))" in delivery
    assert "set_rls_context(temporal_db, workspace_id=int(workspace_id))" in delivery
    assert "clear_rls_context" in delivery


def test_auth_workspace_creation_uses_shared_controlled_provisioner():
    source = read("app/api/routes/auth.py")
    service = read("app/services/administration_v2/workspace_provisioning.py")
    assert "provision_workspace_with_owner(" in source
    assert "ttl_create_workspace_with_owner" in service
    assert "set_rls_user_context(db, user.id)" in source
    assert "db.add(workspace)" not in source


def test_workspace_api_root_rows_are_only_created_by_the_definer_function():
    routes = read("app/api/routes/workspaces.py")
    service = read("app/services/administration_v2/workspace_provisioning.py")
    assert "provision_workspace_with_owner(" in routes
    assert "db.add(workspace)" not in routes
    assert "db.add(membership)" not in routes
    assert "public.ttl_create_workspace_with_owner" in service
    assert "db.add(workspace)" not in service
    assert "db.add(membership)" not in service
    assert "customer_pre_subscription_baseline=True" in service


def test_registration_workspace_provisioning_restores_account_user_scope():
    source = read("app/api/routes/auth.py")
    register = source.split("def register(", 1)[1].split("def ", 1)[0]
    provision_index = register.index("provision_workspace_with_owner(")
    restore_index = register.index("set_rls_user_context(db, user.id)", provision_index)
    assert provision_index < restore_index
    assert "ttl_create_workspace_with_owner" not in register


def test_rls_context_has_explicit_state_write_flag():
    source = read("app/core/rls_context.py")
    assert "ttl.market_environment_state_write" in source
    assert "set_rls_market_environment_state_write_context" in source


def test_membership_removal_is_auditable_soft_revoke():
    routes = read("app/api/routes/members_v2.py")
    lifecycle = read("app/services/administration_v2/membership_lifecycle.py")
    assert 'target_status="revoked"' in routes
    assert "transition_membership(" in routes
    delete_route = routes.split("def revoke_workspace_member_v2", 1)[1].split("@router.get", 1)[0]
    assert "try:" in delete_route
    assert "except Exception:" in delete_route
    assert "db.rollback()" in delete_route
    assert delete_route.index("transition_membership(") < delete_route.index("db.commit()")
    assert 'event_type="workspace_membership_lifecycle_changed"' in lifecycle
    assert 'entity_type="workspace_membership"' in lifecycle
    assert 'provenance_scope="WORKSPACE"' in lifecycle
    assert "affected_assignment_ids" in lifecycle
    assert "commit=False" in lifecycle
    assert "retire_assignment(db, assignment, reason=reason)" in lifecycle
    assert "db.delete(membership)" not in routes + lifecycle
    auth = read("app/api/routes/auth.py")
    assert 'WorkspaceMembership.membership_status == "active"' in auth


def test_auth_security_housekeeping_uses_update_not_delete():
    mfa = read("app/services/authentication_v2/mfa.py")
    limits = read("app/services/authentication_v2/rate_limits.py")
    assert "UserMFARecoveryCode.used_at.is_(None)" in mfa
    assert "UserMFARecoveryCode.used_at: utc_now()" in mfa
    assert ".delete(" not in mfa
    assert "UserAuthThrottle.failure_count: 0" in limits
    assert "UserAuthThrottle.blocked_until: None" in limits
    assert ").delete(" not in limits


def test_database_connect_guard_rolls_back_probe_transaction():
    source = read("app/core/db.py")
    assert "dbapi_connection.rollback()" in source


def test_changed_python_sources_parse():
    targets = [
        "app/core/config.py", "app/core/db.py", "app/core/rls_context.py",
        "app/api/routes/members_v2.py",
        "app/services/administration_v2/membership_lifecycle.py",
        "app/services/market_environment/tasks/worker.py",
        "app/services/market_environment/acquisition/execution.py",
        "app/services/market_environment/api/routes.py",
        "app/services/institutional_evidence_connectivity/event_delivery.py",
        "app/scripts/dispatch_iec_event_outbox.py", "app/scripts/run_market_environment_worker.py",
        "app/api/routes/auth.py", "app/api/routes/workspaces.py",
        "app/services/authentication_v2/mfa.py", "app/services/authentication_v2/rate_limits.py",
    ]
    for rel in targets:
        ast.parse(read(rel), filename=rel)


def test_market_environment_audit_events_preserve_c27_provenance_scope():
    source = read("app/services/market_environment/acquisition/execution.py")
    assert 'provenance_scope="WORKSPACE"' in source
    assert source.count('provenance_scope=("WORKSPACE" if run.requested_workspace_id is not None else "PLATFORM")') == 2
    assert "pg_advisory_xact_lock(42, hashtext(:lock_key))" in source




def test_local_config_features_survive_service_identity_reconciliation():
    source = read("app/core/config.py")
    assert 'APP_ENV: str = "production"' in source
    assert 'PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS: int = 300' in source
    assert 'TTL_DATABASE_SERVICE: str = "api"' in source
    assert '_REPOSITORY_ENV_FILE = _BACKEND_ROOT.parent / ".env"' in source

    # Validate the configuration contract structurally rather than requiring
    # a particular one-line formatting of the conditional expression.
    tree = ast.parse(source, filename="app/core/config.py")

    def assigned_values(name: str):
        values = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
                values.append(node.value)
        return values

    fallback_values = [
        value for value in assigned_values("_DEFAULT_SETTINGS_ENV_FILE")
        if isinstance(value, ast.IfExp)
    ]
    assert len(fallback_values) == 1
    expected_fallback = ast.parse(
        "_REPOSITORY_ENV_FILE if _REPOSITORY_ENV_FILE.is_file() else _BACKEND_ROOT / '.env'",
        mode="eval",
    ).body
    assert ast.dump(fallback_values[0], include_attributes=False) == ast.dump(
        expected_fallback, include_attributes=False
    )

    secret_service_values = assigned_values("_PROCESS_SECRET_SERVICES")
    assert len(secret_service_values) == 1
    assert {
        ast.literal_eval(value) for value in secret_service_values[0].elts
    } == {"notifications_dispatcher", "notifications_source_projector"}

    settings_file_values = [
        value for value in assigned_values("_SETTINGS_ENV_FILE")
        if isinstance(value, ast.IfExp)
    ]
    assert len(settings_file_values) == 1
    expected_settings_file = ast.parse(
        "None if _PROCESS_DATABASE_SERVICE in _PROCESS_SECRET_SERVICES else _DEFAULT_SETTINGS_ENV_FILE",
        mode="eval",
    ).body
    assert ast.dump(settings_file_values[0], include_attributes=False) == ast.dump(
        expected_settings_file, include_attributes=False
    )

    settings_config = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SettingsConfigDict"
    )
    config_keywords = {keyword.arg: keyword.value for keyword in settings_config.keywords}
    assert ast.unparse(config_keywords["env_file"]) == "_SETTINGS_ENV_FILE"
    assert ast.literal_eval(config_keywords["extra"]) == "ignore"


def test_reconciled_auth_keeps_current_security_hardening():
    source = read("app/api/routes/auth.py")
    assert "password_confirmation" in source
    assert "PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS" in source
    assert "build_password_reset_url(" in source
    assert "send_password_reset_confirmation_email" in source
    assert "invalidated_challenges" in source
    assert "PasskeyRegistrationVerifyPayload" in source
    assert 'response.headers["Cache-Control"]' in source
    assert "provision_workspace_with_owner(" in source
    assert 'WorkspaceMembership.membership_status == "active"' in source
