from __future__ import annotations

from pathlib import Path

_TEST_PATH = Path(__file__).resolve()
_PACKAGE_ROOT = next(
    (parent for parent in _TEST_PATH.parents if (parent / "payload" / "backend" / "app").is_dir()),
    None,
)
if _PACKAGE_ROOT is not None:
    # Standalone release-package layout.
    ROOT = _PACKAGE_ROOT
    PAYLOAD = ROOT / "payload" / "backend" / "app"
    REPLACEMENTS = ROOT / "payload" / "replacements" / "backend" / "app"
    SQL = ROOT / "sql"
else:
    # Installed repository layout: backend/tests/billing_v2_batch_2_2/...
    ROOT = _TEST_PATH.parents[2]
    PAYLOAD = ROOT / "app"
    REPLACEMENTS = ROOT / "app"
    SQL = ROOT / "sql" / "billing_v2" / "batch_2_2"


def test_runtime_flags_default_disabled():
    source = (REPLACEMENTS / "core" / "config.py").read_text(encoding="utf-8")
    assert "TTL_ENTITLEMENTS_V2_ENABLED: bool = False" in source
    assert "TTL_USAGE_METERING_V2_ENABLED: bool = False" in source


def test_shared_authorization_v2_guard_requires_actor_and_entitlement():
    source = (REPLACEMENTS / "api" / "authorization_v2_deps.py").read_text(encoding="utf-8")
    assert "def require_v2_capability_and_entitlement" in source
    assert "access.service.require" in source
    assert "evaluate_feature_entitlement" in source
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in source


def test_api_routes_use_existing_authorization_v2_capabilities_and_disabled_flags():
    source = (PAYLOAD / "api" / "routes" / "entitlements_v2.py").read_text(encoding="utf-8")
    assert "require_v2_capability(\"billing.read\")" in source
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in source
    assert "TTL_USAGE_METERING_V2_ENABLED" in source


def test_monthly_quota_window_is_actual_provider_billing_period():
    source = (PAYLOAD / "services" / "entitlements_v2" / "usage.py").read_text(encoding="utf-8")
    assert "s.current_period_start, s.current_period_end" in source
    assert "subscription_period_not_current" in source
    assert "monthly_quota_requires_subscription_period" in source


def test_iec_capacity_adapters_are_lifecycle_aware_and_mapping_gated():
    source = (PAYLOAD / "services" / "entitlements_v2" / "usage.py").read_text(encoding="utf-8")
    mappings = (PAYLOAD / "services" / "entitlements_v2" / "resource_mappings.py").read_text(encoding="utf-8")
    for quota_key in (
        "quota.iec.active_grants",
        "quota.iec.institutions",
        "quota.iec.internal_systems",
        "quota.iec.provider_sources",
    ):
        assert quota_key in source
        assert quota_key in mappings
    assert "lifecycle_status = 'ACTIVE'" in source
    assert "read_only IS TRUE" in source
    assert "effective_from <= :effective_at" in source
    assert "expires_at > :effective_at" in source
    assert "revoked_at > :effective_at" in source
    assert "require_validated_resource_mapping" in source


def test_workspace_capacity_is_serialized_by_billing_account():
    source = (PAYLOAD / "services" / "entitlements_v2" / "usage.py").read_text(encoding="utf-8")
    assert "ttl-quota-account-v2:" in source
    assert 'quota_key == "quota.workspaces"' in source
    assert "billing_account_id = CAST(:billing_account_id AS uuid)" in source


def test_storage_is_cumulative_gauge_and_release_is_object_scoped():
    source = (PAYLOAD / "services" / "entitlements_v2" / "usage.py").read_text(encoding="utf-8")
    assert "_GAUGE_OPERATION_BALANCE_SQL" in source
    assert "operation_reference = :operation_reference" in source
    assert "usage_release_exceeds_operation_balance" in source


def test_snapshot_maintenance_includes_historical_grants_and_previous_snapshots():
    source = (PAYLOAD / "services" / "entitlements_v2" / "maintenance.py").read_text(encoding="utf-8")
    start = source.index("_SNAPSHOT_CANDIDATES_SQL")
    end = source.index("_SNAPSHOT_ROWS_SQL", start)
    block = source[start:end]
    assert "FROM public.ttl_entitlement_grants_v2" in block
    assert "FROM public.ttl_entitlement_snapshots_v2" in block
    assert "UNION" in block


def test_snapshot_rebuild_flag_cannot_run_continuously():
    source = (PAYLOAD / "scripts" / "run_entitlement_usage_maintenance.py").read_text(encoding="utf-8")
    assert "args.rebuild_snapshots and not args.once" in source


def test_price_correction_keeps_sandbox_and_professional_and_updates_requested_prices():
    source = (SQL / "01_correct_draft_catalogue_prices.sql").read_text(encoding="utf-8")
    assert "('firm','month',24900::bigint)" in source
    assert "('firm','year',249000::bigint)" in source
    assert "('institutional','month',99900::bigint)" in source
    assert "('institutional','year',999000::bigint)" in source
    assert "('professional','month',4900::bigint)" in source
    assert "('professional','year',49000::bigint)" in source
    assert "('sandbox','month',0::bigint)" in source
    assert "paddle_price_id IS NULL" in source
    assert "lifecycle_status = 'draft'" in source


def test_database_migration_fails_closed_on_ambiguous_workspace_mappings():
    source = (SQL / "04_schema_and_privileges.sql").read_text(encoding="utf-8")
    assert "workspaces_with_nonunique" not in source
    assert "v_ambiguous_workspaces" in source
    assert "v_orphan_accounts" in source
    assert "v_mapping_count <> 1" in source


def test_workspace_count_security_definer_is_not_publicly_executable():
    source = (SQL / "04_schema_and_privileges.sql").read_text(encoding="utf-8")
    assert "SECURITY DEFINER" in source
    assert "SET search_path = pg_catalog" in source
    assert "REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_count_account_workspaces() FROM PUBLIC" in source
    assert "GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_count_account_workspaces() TO ttl_app_runtime" in source


def test_sql_migration_does_not_publish_or_approve_commercial_catalogue():
    source = (SQL / "04_schema_and_privileges.sql").read_text(encoding="utf-8").lower()
    assert "proposal_status = 'approved'" not in source
    assert "lifecycle_status = 'published'" not in source
    assert "update public.ttl_plan_entitlement_values_v2" not in source
    assert "insert into public.ttl_entitlement_grants_v2" not in source


def test_price_and_schema_scripts_are_transactionally_separated():
    assert "BEGIN TRANSACTION READ ONLY" in (SQL / "00_price_correction_preflight_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN;" in (SQL / "01_correct_draft_catalogue_prices.sql").read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in (SQL / "02_price_correction_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in (SQL / "03_preflight_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN;" in (SQL / "04_schema_and_privileges.sql").read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in (SQL / "05_postcheck_read_only.sql").read_text(encoding="utf-8")


def test_account_workspace_reservations_use_narrow_rls_safe_aggregate():
    source = (PAYLOAD / "services" / "entitlements_v2" / "usage.py").read_text(encoding="utf-8")
    migration = (SQL / "04_schema_and_privileges.sql").read_text(encoding="utf-8")
    assert "ttl_entitlements_v22_sum_account_workspace_reservations" in source
    assert "CREATE FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations" in migration
    assert "wm.membership_status='active'" in migration
    assert "SET search_path = pg_catalog" in migration
    assert "REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) FROM PUBLIC" in migration
    assert "GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) TO ttl_app_runtime" in migration


def test_account_reservation_aggregate_cannot_exclude_a_sibling_workspace_hold():
    migration = (SQL / "04_schema_and_privileges.sql").read_text(encoding="utf-8")
    start = migration.index("CREATE FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations")
    end = migration.index("$ttl_sum_account_workspace_reservations$;", start)
    function_body = migration[start:end]
    assert "p_exclude_reservation_id IS NOT NULL AND NOT EXISTS" in function_body
    assert "own_reservation.workspace_id=v_workspace_id" in function_body
    assert "own_reservation.billing_account_id=v_billing_account_id" in function_body
    assert "own_reservation.quota_key='quota.workspaces'" in function_body
    assert "own_reservation.reservation_status='reserved'" in function_body
    assert "excluded reservation must be an active quota.workspaces reservation in the caller workspace" in function_body


def test_snapshot_rebuild_is_idempotent_for_semantically_unchanged_state():
    source = (PAYLOAD / "services" / "entitlements_v2" / "maintenance.py").read_text(encoding="utf-8")
    assert "_LATEST_SNAPSHOT_STATE_SQL" in source
    assert "previous_semantic.pop(\"effective_at\", None)" in source
    assert "snapshot_created\": False" in source
    assert "after_workspace_id" in source
    worker = (PAYLOAD / "scripts" / "run_entitlement_usage_maintenance.py").read_text(encoding="utf-8")
    assert "while True:" in worker and "next_after_workspace_id" in worker
