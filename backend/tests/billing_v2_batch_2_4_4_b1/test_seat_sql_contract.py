from __future__ import annotations

from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]
SQL = BACKEND / "sql" / "billing_v2" / "batch_2_4_4_b1"


def test_apply_sql_is_guarded_by_live_invite_function_fingerprint() -> None:
    source = (SQL / "01_apply_seat_function_patch.sql").read_text(encoding="utf-8")
    assert "4fb5c560bf9a28d523eb449ddc6705f0" in source
    assert "ttl_b244b1_guard" in source
    assert "CREATE OR REPLACE FUNCTION public.ttl_prepare_workspace_invite_acceptance" in source
    assert "relrowsecurity AND c.relforcerowsecurity" in source
    assert "ttl_app_runtime_usage_reservations_update_v2" in source
    assert "ttl_app_runtime_workspace_memberships_select" in source
    assert "workspace membership RLS is not enabled" in source


def test_invite_sql_uses_active_membership_and_exact_reservation_reference() -> None:
    source = (SQL / "01_apply_seat_function_patch.sql").read_text(encoding="utf-8")
    assert "membership_status" in source
    count_start = source.index("SELECT count(*) INTO v_membership_count")
    count_end = source.index("INTO v_has_seat_reservation", count_start)
    legacy_count_block = source[count_start:count_end]
    assert "wm.workspace_id=v_invite.workspace_id" in legacy_count_block
    assert "wm.membership_status" not in legacy_count_block
    assert "IF NOT v_has_seat_reservation" in source
    assert "r.quota_key='quota.seats'" in source
    assert "r.operation_key='workspace_invite.accept'" in source
    assert "r.operation_reference=v_invite.id::text" in source
    assert "membership_inactive_requires_reactivation" in source


def test_preflight_and_postcheck_are_read_only() -> None:
    for name in ("00_preflight_read_only.sql", "02_postcheck_read_only.sql"):
        source = (SQL / name).read_text(encoding="utf-8").upper()
        assert "BEGIN TRANSACTION READ ONLY" in source
        assert "COMMIT;" in source
        assert "CREATE TABLE" not in source
        assert "INSERT INTO" not in source
        assert "UPDATE " not in source
        assert "DELETE FROM" not in source


def test_catalogue_stays_draft_and_unseeded_in_this_patch() -> None:
    source = (SQL / "01_apply_seat_function_patch.sql").read_text(encoding="utf-8").lower()
    assert "update public.ttl_entitlement_definitions_v2" not in source
    assert "insert into public.ttl_entitlement_resource_mappings_v2" not in source
    assert "insert into public.ttl_entitlement_grants_v2" not in source
    assert "insert into public.ttl_usage_events_v2" not in source
