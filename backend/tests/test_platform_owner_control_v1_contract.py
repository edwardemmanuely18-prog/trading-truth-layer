from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ROUTE = ROOT / "app" / "api" / "routes" / "platform_owner_control_v1.py"
DEPENDENCY = ROOT / "app" / "api" / "platform_owner_deps.py"
RLS_CONTEXT = ROOT / "app" / "core" / "rls_context.py"
RLS_APPLY = ROOT / "app" / "services" / "platform_owner_control_v1" / "sql" / "002_platform_owner_directory_select_policies_apply.sql"


def test_owner_authority_uses_workspace_one_founder_and_v2_owner_assignment():
    source = DEPENDENCY.read_text(encoding="utf-8")
    assert "PLATFORM_OWNER_WORKSPACE_ID = 1" in source
    assert "WorkspaceFounderBootstrap" in source
    assert "WorkspaceFounderBootstrap.founder_user_id == current_user.id" in source
    assert 'OWNER_BASELINE_CODE = "workspace_owner_v2"' in source
    assert 'WorkspaceMemberAccessAssignment.status == "active"' in source
    assert 'WorkspaceMemberAccessAssignment.baseline_code == OWNER_BASELINE_CODE' in source
    assert 'WorkspaceMemberAccessAssignment.id == founder.assignment_id' in source
    assert 'WorkspaceMemberAccessAssignment.assignment_version == founder.assignment_version' in source
    assert 'ttl_auth_type", None) != "browser_session"' in source
    assert 'ttl_session_mfa_verified", None) is not True' in source
    assert "owner@tradingtruthlayer.com" not in source
    assert "current_user.email" not in source
    assert "WorkspaceMembership.role" not in source


def test_platform_owner_directory_flag_is_transaction_scoped_and_cleared_on_identity_transitions():
    source = RLS_CONTEXT.read_text(encoding="utf-8")
    assert '"platform_owner_directory"' in source
    assert "set_config('ttl.platform_owner_directory', :platform_owner_directory, true)" in source
    assert "def set_rls_platform_owner_directory_context" in source
    user_context = source[source.index("def set_rls_user_context"):source.index("def set_rls_session_token_context")]
    workspace_context = source[source.index("def set_rls_workspace_context"):source.index("def set_rls_api_client_credential_context")]
    assert '"platform_owner_directory": None' in user_context
    assert "platform_owner_directory=None" in workspace_context


def test_platform_owner_api_is_private_read_only_and_exposes_only_allowlisted_fields():
    source = ROUTE.read_text(encoding="utf-8")
    assert 'prefix="/platform/owner/v1"' in source
    assert 'response.headers["Cache-Control"] = "no-store, private"' in source
    for route in ('@router.get("/access")', '@router.get("/overview")', '@router.get("/users")',
                  '@router.get("/users/{user_id}")', '@router.get("/workspaces")', '@router.get("/subscriptions")',
                  '@router.get("/audit")'):
        assert route in source
    assert "@router.post" not in source
    assert "@router.patch" not in source
    assert "@router.delete" not in source
    for forbidden in ("password_hash", "token_hash", "paddle_subscription_id", "stripe_customer_id",
                      "lemon_customer_id", "provider_customer_id", "ip_address", "user_agent"):
        assert forbidden not in source


def test_platform_owner_rls_policies_are_select_only_and_separate_from_workspace_scope():
    source = RLS_APPLY.read_text(encoding="utf-8")
    assert "ttl.platform_owner_directory" in source
    assert source.count("FOR SELECT TO ttl_app_runtime") == 12
    assert "FOR UPDATE" not in source
    assert "FOR INSERT" not in source
    assert "FOR DELETE" not in source
    for table in ("workspace_memberships", "workspaces", "workspace_member_access_assignments",
                  "workspace_access_profiles", "workspace_access_profile_versions",
                  "workspace_founder_bootstraps_v2", "ttl_billing_account_workspaces_v2",
                  "ttl_billing_accounts_v2", "ttl_subscriptions_v2", "ttl_plan_versions_v2",
                  "ttl_price_versions_v2", "audit_events"):
        assert f"public.{table}" in source


def test_no_customer_mutation_or_secret_fields_are_added_to_frontend_api_contract():
    api = (ROOT.parent / "frontend" / "src" / "lib" / "platform-owner-control-api.ts").read_text(encoding="utf-8")
    assert "cache: \"no-store\"" in api
    assert "listPlatformOwnerUsers" in api
    assert "listPlatformOwnerWorkspaces" in api
    assert "listPlatformOwnerSubscriptions" in api
    for forbidden in ("password_hash", "token_hash", "paddle_subscription_id", "stripe_customer_id", "ip_address", "user_agent"):
        assert forbidden not in api


def test_platform_owner_mfa_is_bound_to_a_verified_browser_session():
    auth_deps = (ROOT / "app" / "api" / "deps.py").read_text(encoding="utf-8")
    mfa_policy = (ROOT / "app" / "services" / "authentication_v2" / "mfa.py").read_text(encoding="utf-8")
    auth_routes = (ROOT / "app" / "api" / "routes" / "auth.py").read_text(encoding="utf-8")
    founder_policy = (ROOT / "sql" / "phase1ab" / "01_apply_founder_bootstrap_v2.sql").read_text(encoding="utf-8")

    # Founder bootstrap is minted only for the owner membership; owner is an MFA-required role.
    assert "wm.role='owner'" in founder_policy
    assert '"owner"' in mfa_policy
    assert "WorkspaceMembership.role.in_(privileged_roles)" in mfa_policy
    assert "if user_requires_mfa(db, user.id) or mfa_configured:" in auth_routes

    # Authentication records MFA on the server-managed session row; the owner
    # dependency accepts only this browser-session signal, never service auth.
    assert "mfa_verified = session_row.mfa_verified_at is not None" in auth_deps
    assert 'request.state.ttl_auth_type = "browser_session"' in auth_deps
    assert "request.state.ttl_session_mfa_verified = mfa_verified" in auth_deps
    assert 'getattr(request.state, "ttl_auth_type", None) != "browser_session"' in (
        DEPENDENCY.read_text(encoding="utf-8")
    )
    assert 'getattr(request.state, "ttl_session_mfa_verified", None) is not True' in (
        DEPENDENCY.read_text(encoding="utf-8")
    )


def test_platform_owner_directory_reads_write_platform_provenance_audit_events():
    source = ROUTE.read_text(encoding="utf-8")
    assert "def _audit_read(" in source
    assert "log_audit_event_without_returning(" in source
    assert 'event_type="PLATFORM_OWNER_DIRECTORY_READ"' in source
    assert 'entity_type="platform_owner_resource"' in source
    assert 'provenance_scope="PLATFORM"' in source
    assert "set_rls_platform_audit_context(db)" in source
    assert "set_rls_platform_audit_context(db, enabled=False)" in source
    for resource in (
        "access_handshake", "overview", "users", "user_detail", "workspaces", "subscriptions", "audit_log"
    ):
        assert f'"{resource}"' in source
    # Search terms and direct customer identifiers are deliberately not copied
    # into platform audit metadata.
    audit_helper = source[source.index("def _audit_read"):source.index("@router.get(\"/access\")")]
    assert "q" not in audit_helper
    assert "email" not in audit_helper
    assert "user_agent" not in audit_helper
    assert "ip_address" not in audit_helper
    assert 'entity_id=str(user_id)' not in source


def test_platform_owner_audit_reads_require_exact_owner_context_and_event_scoped_rls():
    context = RLS_CONTEXT.read_text(encoding="utf-8")
    apply = RLS_APPLY.read_text(encoding="utf-8")
    route = ROUTE.read_text(encoding="utf-8")
    preflight = (ROOT / "app" / "services" / "platform_owner_control_v1" / "sql" / "001_platform_owner_directory_preflight_read_only.sql").read_text(encoding="utf-8")
    postcheck = (ROOT / "app" / "services" / "platform_owner_control_v1" / "sql" / "003_platform_owner_directory_postcheck_read_only.sql").read_text(encoding="utf-8")
    inventory = (ROOT / "app" / "services" / "authorization_v2" / "route_policy_inventory.json").read_text(encoding="utf-8")

    assert preflight.count("'audit_events'") == 2
    assert "'audit_events'" in postcheck
    assert "ttl_platform_owner_directory_audit_select_v1" in postcheck
    assert "GET|/api/platform/owner/v1/audit|app.api.routes.platform_owner_control_v1.list_platform_owner_audit_events" in inventory

    # Both duplicate helper definitions must fail closed unless the full owner
    # directory context is active and the principal is an internal human user.
    assert context.count('current.get("platform_owner_directory") != "true"') == 2
    assert context.count('current.get("api_client_id")') >= 2
    assert context.count("def set_rls_platform_audit_context") == 2
    assert context.count("def set_rls_platform_owner_audit_read_context") == 2
    assert context.count("ttl.platform_owner_audit_read") == 2
    assert context.count("def set_rls_platform_audit_context") == 2
    assert context.count("def set_rls_platform_owner_audit_read_context") == 2
    assert context.count('text("SELECT set_config(\\'ttl.platform_owner_audit_read\\', :value, true)")') == 2
    assert context.count("session.execute(") >= 2
    assert context.count('text("SELECT set_config(\'ttl.platform_audit_access\', :value, true)")') == 2
    assert "set_rls_context(session, platform_audit_access=True)" not in context
    assert "enabled: bool = True" in context

    policy = apply[apply.index("CREATE POLICY ttl_platform_owner_directory_audit_select_v1"):]
    assert "ON public.audit_events FOR SELECT TO ttl_app_runtime" in policy
    assert "current_setting('ttl.platform_owner_audit_read', true) = 'true'" in policy
    assert "current_setting('ttl.platform_audit_access', true)" not in policy
    assert "provenance_scope = 'PLATFORM'" in policy
    assert "workspace_id IS NULL" in policy
    assert "event_type = 'PLATFORM_OWNER_DIRECTORY_READ'" in policy
    assert "entity_type = 'platform_owner_resource'" in policy

    audit_route = route[route.index('@router.get("/audit")'):]
    for restriction in (
        "provenance_scope = 'PLATFORM'",
        "workspace_id IS NULL",
        "event_type = 'PLATFORM_OWNER_DIRECTORY_READ'",
        "entity_type = 'platform_owner_resource'",
        "set_rls_platform_owner_audit_read_context(db)",
        "metadata_json::jsonb",
    ):
        assert restriction in audit_route
    assert "password_hash" not in audit_route
    assert "token_hash" not in audit_route
    assert "ip_address" not in audit_route
    assert "user_agent" not in audit_route
