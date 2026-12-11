from __future__ import annotations
from pathlib import Path
import pytest

SQL_DIR = Path(__file__).resolve().parents[2] / "app" / "services" / "notifications_v2" / "sql"


def _sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def test_apply_replaces_only_the_two_private_administration_functions():
    sql = _sql("019_notifications_v2_administration_recipient_authorization_binding_apply.sql").upper()
    assert sql.count("CREATE OR REPLACE FUNCTION PUBLIC.TTL_NOTIFICATIONS_ADMINISTRATION_ACTIVE_ADMIN_RECIPIENTS_V2") == 1
    assert sql.count("CREATE OR REPLACE FUNCTION PUBLIC.TTL_NOTIFICATIONS_ADMINISTRATION_APPEND_EVENT_INTERNAL_V2") == 1
    for forbidden in ("CREATE TABLE", "ALTER TABLE", "CREATE TRIGGER", "DROP TRIGGER", "CREATE POLICY", "DROP POLICY", "GRANT ", "REVOKE ", "UPDATE PUBLIC.", "DELETE FROM PUBLIC."):
        assert forbidden not in sql


def test_admin_resolver_returns_exact_four_part_authorization_chain():
    sql = _sql("019_notifications_v2_administration_recipient_authorization_binding_apply.sql")
    for fragment in (
        "DISTINCT ON (m.user_id)",
        "a.id::bigint AS access_assignment_id",
        "s.id::bigint AS access_scope_assignment_id",
        "d.id::bigint AS domain_access_grant_id",
        "e.id::bigint AS elevated_permission_grant_id",
        "d.scope_assignment_id=s.id",
        "e.scope_assignment_id=s.id",
        "s.resource_kind IS NULL",
        "s.resource_id IS NULL",
        "workspace_founder_bootstraps_v2",
        "active_workspace_admin_assignment",
    ):
        assert fragment in sql


def test_typed_wrappers_preserve_resolver_json_objects_without_stripping_binding_ids():
    baseline = SQL_DIR / "014_notifications_v2_administration_membership_publishers_apply.sql"
    if not baseline.exists():
        pytest.skip("run after installing into the full repository with the 02B-04D baseline SQL")
    sql = baseline.read_text(encoding="utf-8")
    assert "public.ttl_notifications_administration_active_admin_recipients_v2(v_workspace_id)" in sql
    assert "jsonb_array_elements(COALESCE(v_admins,'[]'::jsonb)) AS x(value)" in sql
    assert "jsonb_agg(x.value ORDER BY (x.value->>'recipient_user_id')::integer)" in sql


def test_append_engine_requires_bindings_only_for_designated_admin_branch():
    sql = _sql("019_notifications_v2_administration_recipient_authorization_binding_apply.sql")
    for fragment in (
        "access_assignment_id bigint",
        "access_scope_assignment_id bigint",
        "domain_access_grant_id bigint",
        "elevated_permission_grant_id bigint",
        "02B_05D_ADMIN_AUTHORIZATION_BINDING_INVALID",
        "02B_05D_UNEXPECTED_AUTHORIZATION_BINDING",
        "v_resolver_policy_key='designated_active_member_admin'",
    ):
        assert fragment in sql


def test_four_authorization_references_are_hashed_and_persisted():
    sql = _sql("019_notifications_v2_administration_recipient_authorization_binding_apply.sql")
    for key in (
        "'access_assignment_id',v_rec.access_assignment_id",
        "'access_scope_assignment_id',v_rec.access_scope_assignment_id",
        "'domain_access_grant_id',v_rec.domain_access_grant_id",
        "'elevated_permission_grant_id',v_rec.elevated_permission_grant_id",
        "access_assignment_id,access_scope_assignment_id,domain_access_grant_id,elevated_permission_grant_id",
    ):
        assert key in sql
    assert "r.access_assignment_id" in sql
    assert "r.access_scope_assignment_id" in sql
    assert "r.domain_access_grant_id" in sql
    assert "r.elevated_permission_grant_id" in sql


def test_resolver_version_is_bumped_and_legacy_replays_remain_immutable():
    sql = _sql("019_notifications_v2_administration_recipient_authorization_binding_apply.sql")
    assert "administration_membership_roles_v2" in sql
    assert "v_existing.resolver_version NOT IN (v_resolver_version,'administration_membership_roles_v1')" in sql


def test_postcheck_requires_projector_revalidation_contract_and_security():
    sql = _sql("020_notifications_v2_administration_recipient_authorization_binding_postcheck_read_only.sql")
    for fragment in (
        "g.id=v_recipient.domain_access_grant_id",
        "eg.id=v_recipient.elevated_permission_grant_id",
        "s.id=v_recipient.access_scope_assignment_id",
        "a.id=v_recipient.access_assignment_id",
        "02B_05D_POSTCHECK_PRIVATE_FUNCTION_PRIVILEGE_CHANGED",
    ):
        assert fragment in sql


def test_preflight_and_postcheck_are_read_only_and_rollback_is_narrow():
    for name in (
        "018_notifications_v2_administration_recipient_authorization_binding_preflight_read_only.sql",
        "020_notifications_v2_administration_recipient_authorization_binding_postcheck_read_only.sql",
    ):
        sql = _sql(name).upper()
        assert "BEGIN TRANSACTION READ ONLY" in sql
        for forbidden in ("INSERT INTO", "UPDATE ", "DELETE FROM", "CREATE FUNCTION", "ALTER FUNCTION", "CREATE TABLE"):
            assert forbidden not in sql
    rollback = _sql("021_notifications_v2_administration_recipient_authorization_binding_rollback.sql").upper()
    assert rollback.count("CREATE OR REPLACE FUNCTION PUBLIC.TTL_NOTIFICATIONS_ADMINISTRATION_") == 2
    assert "DROP TABLE" not in rollback
    assert "DROP POLICY" not in rollback
