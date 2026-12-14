from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
_PACKAGED_SQL_ROOT = REPO_ROOT / "database"
_INSTALLED_SQL_ROOT = REPO_ROOT / "backend" / "sql" / "integrity_alerts_v2" / "batch_1b"
SQL_ROOT = (
    _PACKAGED_SQL_ROOT
    if (_PACKAGED_SQL_ROOT / "01_APPLY_ADDITIVE_FOUNDATION.sql").is_file()
    else _INSTALLED_SQL_ROOT
)


def _read(name: str) -> str:
    return (SQL_ROOT / name).read_text(encoding="utf-8")


def test_additive_foundation_preserves_original_alert_table_rows():
    sql = _read("01_APPLY_ADDITIVE_FOUNDATION.sql").lower()
    assert "create table public.ttl_integrity_alert_transitions_v2" in sql
    assert "create table public.ttl_integrity_alert_state_current_v2" in sql
    assert "create view public.ttl_integrity_alert_effective_v2" in sql
    assert "update public.integrity_alerts" not in sql
    assert "delete from public.integrity_alerts" not in sql
    assert "baseline_backfill" in sql
    assert "no prior transition history is inferred" in sql


def test_transition_writer_locks_parent_and_checks_workspace_and_expected_state():
    sql = _read("01_APPLY_ADDITIVE_FOUNDATION.sql").lower()
    assert "where id=p_alert_id and workspace_id=p_workspace_id" in sql
    assert "for update" in sql
    assert "current_setting('ttl.workspace_id', true)" in sql
    assert "p_expected_status" in sql
    assert "stale integrity alert state" in sql
    assert "invalid integrity alert transition" in sql


def test_event_ledger_is_append_only_and_runtime_direct_dml_is_revoked():
    sql = _read("01_APPLY_ADDITIVE_FOUNDATION.sql").lower()
    assert "before update or delete on public.ttl_integrity_alert_transitions_v2" in sql
    assert "revoke all on table public.ttl_integrity_alert_transitions_v2 from public, ttl_app_runtime" in sql
    assert "revoke all on table public.ttl_integrity_alert_state_current_v2 from public, ttl_app_runtime" in sql
    assert "grant execute on function public.ttl_integrity_alert_apply_transition_v2" in sql


def test_wlc_compatibility_patch_preserves_parent_row_lock():
    sql = _read("02_PATCH_WLC_EFFECTIVE_STATUS_COMPAT.sql").lower()
    assert "for share of a" in sql
    assert "ttl_wlc_create_request_v2" in sql
    assert "ttl_wlc_assess_request_v2" in sql
    assert "ttl_wlc_execute_request_v2" in sql
    assert "ttl_wlc_collect_disposition_evidence_v2" in sql
    assert "function_definition" in sql


def test_immutability_is_separate_and_not_part_of_stage_a_apply():
    foundation = _read("01_APPLY_ADDITIVE_FOUNDATION.sql").lower()
    finalize = _read("05_FINALIZE_ORIGINAL_ALERT_IMMUTABILITY.sql").lower()
    assert "trg_ttl_integrity_alerts_immutable_v2" not in foundation
    assert "before update or delete on public.integrity_alerts" in finalize
    assert "do not run during stage a/b" in finalize


def test_legacy_naive_timestamps_are_normalized_as_utc_and_baseline_is_observed_at_cutover():
    sql = _read("01_APPLY_ADDITIVE_FOUNDATION.sql")
    assert "a.acknowledged_at AT TIME ZONE 'UTC'" in sql
    assert "a.resolved_at AT TIME ZONE 'UTC'" in sql
    assert "v_alert.acknowledged_at AT TIME ZONE 'UTC'" in sql
    assert "v_alert.resolved_at AT TIME ZONE 'UTC'" in sql
    assert "  clock_timestamp()\nFROM public.integrity_alerts a;" in sql


def test_final_immutability_gate_uses_trigger_catalog_not_relation_lookup():
    sql = _read("05_FINALIZE_ORIGINAL_ALERT_IMMUTABILITY.sql").lower()
    assert "from pg_trigger" in sql
    assert "to_regclass('public.trg_ttl_integrity_alerts_immutable_v2')" not in sql
