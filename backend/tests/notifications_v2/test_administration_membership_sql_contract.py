from __future__ import annotations

from pathlib import Path


SQL_DIR = (
    Path(__file__).resolve().parents[2]
    / "app"
    / "services"
    / "notifications_v2"
    / "sql"
)

EVENT_FUNCTIONS = {
    "WORKSPACE_INVITATION_ACCEPTED": "ttl_notifications_administration_append_invitation_accepted_v2",
    "WORKSPACE_MEMBER_LIFECYCLE_CHANGED": "ttl_notifications_administration_append_membership_lifecycle_v2",
    "WORKSPACE_ACCESS_PROFILE_ASSIGNED": "ttl_notifications_administration_append_access_profile_assigned",
    "ELEVATED_PERMISSION_DECISION_RECORDED": "ttl_notifications_administration_append_elevated_permission_dec",
}


def _sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def test_apply_contains_exactly_the_four_typed_source_entrypoints():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    for event_type, function_name in EVENT_FUNCTIONS.items():
        assert f"CREATE FUNCTION public.{function_name}" in sql
        assert event_type in sql
    assert sql.count("CREATE FUNCTION public.ttl_notifications_administration_") == 7


def test_security_definer_functions_are_search_path_and_timeout_bounded():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    assert sql.count("SECURITY DEFINER") == 7
    assert sql.count("SET search_path TO 'pg_catalog'") == 7
    assert sql.count("SET statement_timeout TO '") == 7
    assert sql.count("REVOKE ALL ON FUNCTION public.ttl_notifications_administration_") == 7


def test_runtime_grants_are_limited_to_four_typed_wrappers_and_reconcile_role():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    assert sql.count("TO ttl_app_runtime;") == 4
    assert "TO ttl_notifications_source_projector;" in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_active_admin_recipients_v2" not in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_append_event_internal_v2" not in sql


def test_database_resolves_authoritative_recipients_and_fails_closed_on_empty_snapshot():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    assert "workspace_memberships" in sql
    assert "workspace_member_access_assignments" in sql
    assert "workspace_domain_access_grants" in sql
    assert "workspace_elevated_permission_grants" in sql
    assert "workspace_founder_bootstraps_v2" in sql
    assert "02B_04D_RECIPIENT_SNAPSHOT_EMPTY" in sql
    assert "active_workspace_admin_or_affected_member" in sql
    assert "original_inviter_or_active_admin" in sql
    assert "original_requester" in sql
    assert "affected_member" in sql
    assert "OR false" not in sql
    assert "d.access_level IN ('read_only','operating')" in sql


def test_audit_text_identifiers_are_validated_before_numeric_casts():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    for name in ("v_workspace_id_text", "v_actor_id_text", "v_membership_id_text", "v_assignment_id_text", "v_grant_id_text"):
        assert name in sql
    assert "pg_input_is_valid(v_workspace_id_text,'integer')" in sql
    assert "pg_input_is_valid(v_actor_id_text,'integer')" in sql
    assert "pg_input_is_valid(v_assignment_id_text,'bigint')" in sql
    assert "pg_input_is_valid(v_grant_id_text,'bigint')" in sql


def test_membership_lifecycle_state_requires_an_explicit_supported_status():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    assert "v_new_state::jsonb->>'membership_status' IS NULL" in sql
    assert "v_new_state::jsonb->>'membership_status' NOT IN ('active','suspended','revoked')" in sql


def test_notification_envelopes_exclude_source_reasons_and_are_internal_info_only():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    assert "p_severity IS DISTINCT FROM 'INFO'" in sql
    assert "'safe_context_json','{}'::jsonb" in sql
    assert "'{}'::jsonb" in sql
    assert "decision_reason" in sql  # used only to validate effective admin authorization
    assert "'decision_reason'," not in sql
    assert "'reason'," not in sql


def test_apply_does_not_change_tables_rls_policies_or_table_privileges():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql").upper()
    forbidden = (
        "CREATE TABLE",
        "ALTER TABLE",
        "CREATE POLICY",
        "DROP POLICY",
        "ENABLE ROW LEVEL SECURITY",
        "FORCE ROW LEVEL SECURITY",
        "GRANT SELECT ON TABLE",
        "GRANT INSERT ON TABLE",
        "GRANT UPDATE ON TABLE",
        "CREATE TRIGGER",
        "DROP TRIGGER",
    )
    for token in forbidden:
        assert token not in sql


def test_reconciliation_is_bounded_and_does_not_activate_a_worker():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    assert "p_batch_limit NOT BETWEEN 1 AND 100" in sql
    assert "FOR UPDATE OF a SKIP LOCKED" in sql
    assert "'worker_activation','NOT_PERFORMED'" in sql


def test_preflight_postcheck_and_rollback_are_read_only_or_narrowly_scoped():
    preflight = _sql("013_notifications_v2_administration_membership_publishers_preflight_read_only.sql").upper()
    postcheck = _sql("015_notifications_v2_administration_membership_publishers_postcheck_read_only.sql").upper()
    rollback = _sql("016_notifications_v2_administration_membership_publishers_rollback.sql").upper()
    for sql in (preflight, postcheck):
        assert "INSERT INTO" not in sql
        assert "UPDATE " not in sql
        assert "DELETE FROM" not in sql
        assert "CREATE FUNCTION" not in sql
        assert "ALTER FUNCTION" not in sql
    assert rollback.count("DROP FUNCTION IF EXISTS PUBLIC.TTL_NOTIFICATIONS_ADMINISTRATION_") == 7
    assert "DROP TABLE" not in rollback
    assert "DROP POLICY" not in rollback


def test_append_engine_uses_constraint_compatible_per_recipient_policy_keys():
    sql = _sql("014_notifications_v2_administration_membership_publishers_apply.sql")
    start = sql.index("CREATE FUNCTION public.ttl_notifications_administration_append_event_internal_v2(")
    end = sql.index("$function$;", start) + len("$function$;")
    engine = sql[start:end]

    assert "v_resolver_policy_key varchar(64)" in engine
    assert "02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID" in engine
    assert "active_original_inviter_membership" in engine
    assert "active_workspace_admin_assignment" in engine
    assert "affected_member_membership" in engine
    assert "original_requester_membership" in engine
    assert engine.count("'resolver_policy_key',v_resolver_policy_key") == 2
    assert "'resolver_policy_key',p_recipient_policy_key" not in engine
    # The broader policy remains on the outbox envelope; only recipient rows use
    # the specific, constraint-compatible resolver key.
    assert "'recipient_policy_key',p_recipient_policy_key" in engine


def test_canonical_function_identifiers_do_not_exceed_postgresql_limit():
    for name in EVENT_FUNCTIONS.values():
        assert len(name.encode("utf-8")) <= 63


def test_recipient_policy_hotfix_only_replaces_the_private_append_engine():
    sql = _sql("017_notifications_v2_administration_recipient_resolver_policy_hotfix.sql")
    upper = sql.upper()
    assert "BEGIN;" in upper and "COMMIT;" in upper
    assert "CREATE OR REPLACE FUNCTION PUBLIC.TTL_NOTIFICATIONS_ADMINISTRATION_APPEND_EVENT_INTERNAL_V2" in upper
    assert "02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID" in sql
    assert "v_resolver_policy_key" in sql
    forbidden = (
        "CREATE TABLE",
        "ALTER TABLE",
        "CREATE POLICY",
        "DROP POLICY",
        "GRANT ",
        "REVOKE ",
        "CREATE TRIGGER",
        "DROP TRIGGER",
        "UPDATE PUBLIC.",
        "DELETE FROM PUBLIC.",
    )
    for token in forbidden:
        assert token not in upper
