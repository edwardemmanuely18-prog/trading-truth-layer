from __future__ import annotations
import os, re, json
from pathlib import Path
import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = SERVICE_ROOT / "sql" / "010_iis_recommendations_actions_lifecycle.sql"
PACKAGE_ROOT = Path(os.environ["IIS07_0705_PACKAGE_ROOT"]).resolve() if os.environ.get("IIS07_0705_PACKAGE_ROOT") else None


def _migration():
    return MIGRATION.read_text(encoding="utf-8")


def _postcheck():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-05 release postcheck is optional; set IIS07_0705_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0705_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    path = PACKAGE_ROOT / "sql" / "IIS07_0705_NEON_POSTCHECK.sql"
    if not path.exists():
        pytest.fail(f"Missing IIS-07-05 release postcheck: {path}")
    return path.read_text(encoding="utf-8")


def _maps(sql):
    constraints=[]
    for table, body in re.findall(r"CREATE TABLE\s+(\w+)\s*\((.*?)\n\);", sql, re.S | re.I):
        constraints.extend((table, name) for name in re.findall(r"\bCONSTRAINT\s+(\w+)", body))
    indexes=[(table,name) for name,table in re.findall(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(\w+)\s+ON\s+(\w+)",sql,re.I)]
    triggers=[]
    for m in re.finditer(r"CREATE\s+(?:CONSTRAINT\s+)?TRIGGER\s+(\w+)(.*?)FOR EACH ROW",sql,re.S|re.I):
        on=re.search(r"\bON\s+(\w+)\s*\n",m.group(0),re.I)
        if on: triggers.append((on.group(1),m.group(1)))
    funcs=re.findall(r"CREATE OR REPLACE FUNCTION\s+(\w+)\s*\(",sql,re.I)
    return constraints,indexes,triggers,funcs


def test_only_five_additive_target_tables_are_created():
    sql=_migration()
    tables=re.findall(r"CREATE TABLE\s+(\w+)",sql,re.I)
    assert set(tables)=={
        "ttl_iis_recommendations_v2", "ttl_iis_recommendation_versions_v2",
        "ttl_iis_management_responses_v2", "ttl_iis_actions_v2", "ttl_iis_action_versions_v2"
    }
    assert "CREATE TABLE ttl_iis_action_events_v2" not in sql
    assert "CREATE TABLE ttl_iis_action_milestones_v2" not in sql


def test_migration_has_no_destructive_ddl():
    sql=_migration().upper()
    assert "DROP TABLE" not in sql
    assert "TRUNCATE" not in sql
    assert not re.search(r"ALTER\s+TABLE\s+\w+\s+DROP\s+COLUMN",sql)


def test_migration_uses_explicit_transaction_and_public_schema():
    sql=_migration()
    assert sql.lstrip().startswith("--")
    assert "BEGIN;" in sql and "SET LOCAL search_path TO public;" in sql and sql.rstrip().endswith("COMMIT;")


def test_existing_prototype_tables_are_blocked_not_adopted():
    sql=_migration()
    for table in ("ttl_iis_recommendations_v2", "ttl_iis_recommendation_versions_v2", "ttl_iis_management_responses_v2",
                  "ttl_iis_actions_v2", "ttl_iis_action_versions_v2", "ttl_iis_action_events_v2", "ttl_iis_action_milestones_v2"):
        assert f"to_regclass('public.{table}') IS NOT NULL" in sql


def test_parent_unique_keys_are_checked_by_table_owner_and_order():
    sql=_migration()
    assert "indkey[0]" in sql and "indkey[5]" in sql
    assert "indnkeyatts=6" in sql
    for index in ("uq_iis_cases_workspace_investigation", "uq_iis07_scope_version_ref", "uq_iis_workplan_reference", "uq_iis07_finding_version_scope"):
        assert index in sql


def test_recommendation_reference_requires_approved_finding_or_workplan_objective():
    sql=_migration()
    assert "v_finding_status IS DISTINCT FROM 'APPROVED'" in sql
    assert "v_workplan_status IS DISTINCT FROM 'APPROVED'" in sql
    assert "ck_iis07_recommendation_minimum_link" in sql


def test_management_responses_are_case_manager_bound_and_append_only():
    sql=_migration()
    assert "'CASE_MANAGER', 'UPDATE', NEW.responded_at" in sql
    assert "ttl_iis07_assignment_eligible(" in sql
    assert "ttl_iis07_has_active_conflict(" in sql
    assert "ck_iis07_management_response_decision" in sql
    assert "trg_iis07_05_management_response_immutable" in sql


def test_action_plan_tracks_owner_dependencies_and_milestones():
    sql=_migration()
    for name in ("owner_assignment_id", "dependency_action_ids", "milestones", "acceptance_criteria", "due_at"):
        assert name in sql
    assert "dependency graph cannot contain cycles" in sql


def test_completion_is_not_treated_as_issue_resolution():
    sql=_migration()
    assert "EVIDENCE_PENDING" in sql
    assert "NOT_ASSESSED" in sql
    assert "Owner-reported completion must remain pending evidence/validation" in sql


def test_mutable_state_changes_require_case_event_pairing():
    sql=_migration()
    assert "trg_iis07_05_recommendation_event_pair" in sql
    assert "trg_iis07_05_action_event_pair" in sql
    assert "RECOMMENDATION_CREATED" in sql and "ACTION_CREATED" in sql


def test_event_and_record_ledgers_have_idempotency_keys():
    sql=_migration()
    assert "uq_iis07_recommendation_version_idempotency" in sql
    assert "uq_iis07_management_response_idempotency" in sql
    assert "uq_iis07_action_version_idempotency" in sql


def test_preflight_is_read_only_and_has_legacy_collision_guard():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-05 release preflight is optional; set IIS07_0705_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0705_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    sql=(PACKAGE_ROOT/"sql/IIS07_0705_NEON_PREFLIGHT.sql").read_text(encoding="utf-8")
    assert sql.startswith("-- IIS-07 Batch 07-05 read-only")
    assert "BEGIN READ ONLY;" in sql
    assert "READY_FOR_IIS07_0705_MIGRATION" in sql
    for table in ("ttl_iis_action_events_v2", "ttl_iis_action_milestones_v2"):
        assert f"public.{table}" in sql


def test_database_rechecks_case_assignment_scope_clearance_and_conflicts():
    sql=_migration()
    assert "ttl_iis07_assignment_eligible(" in sql
    assert "ttl_iis07_has_active_conflict(" in sql
    assert "'CASE_MANAGER', 'UPDATE', NEW.responded_at" in sql
    assert "v_owner_role, 'UPDATE', NEW.created_at" in sql
    assert "scoped and cleared" in sql


def test_postcheck_owns_every_constraint_index_trigger_and_function():
    c,i,t,f=_maps(_migration())
    post=_postcheck()
    assert len(c)==56 and len(i)==10 and len(t)==10 and len(f)==8
    for table,name in c+i+t:
        assert f"('{table}','{name}')" in post or f"('{table}', '{name}')" in post, (table,name)
    for name in f:
        assert f"'{name}'" in post
    assert "IIS07_0705_POSTCHECK_PASSED" in post


def test_preflight_uses_explicit_zero_based_parent_index_keys_and_requires_0704_helpers():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-05 release preflight is optional; set IIS07_0705_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0705_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    sql=(PACKAGE_ROOT/"sql/IIS07_0705_NEON_PREFLIGHT.sql").read_text(encoding="utf-8")
    assert "indkey[0]" in sql and "indkey[5]" in sql
    assert "indnkeyatts=6" in sql
    assert "unnest(i.indkey)" not in sql
    assert "ttl_iis07_assignment_eligible" in sql
    assert "ttl_iis07_has_active_conflict" in sql


def test_migration_has_one_explicit_parent_index_validator_only():
    sql=_migration()
    assert sql.count("-- Independently verify every unique parent key used by composite foreign keys.") == 1
    assert "unnest(i.indkey)" not in sql
    assert "indkey[0]" in sql and "indkey[5]" in sql

def test_prototype_module_paths_are_not_in_release_payload():
    if PACKAGE_ROOT is None:
        pytest.skip("IIS-07-05 release payload manifest is optional; set IIS07_0705_PACKAGE_ROOT to validate the extracted release package")
    if not PACKAGE_ROOT.is_dir():
        pytest.fail(f"IIS07_0705_PACKAGE_ROOT does not exist: {PACKAGE_ROOT}")
    assert (SERVICE_ROOT/"contracts/recommendation_actions.py").exists()
    assert (SERVICE_ROOT/"domain/recommendation_actions.py").exists()
    assert (SERVICE_ROOT/"repositories/recommendation_actions_repository.py").exists()
    manifest=json.loads((PACKAGE_ROOT/"PAYLOAD_MANIFEST.json").read_text(encoding="utf-8"))
    paths={item["path"].replace("\\","/") for item in manifest["files"]}
    assert "app/services/investigation_center_v2/contracts/actions.py" not in paths
    assert "app/services/investigation_center_v2/domain/actions.py" not in paths
    assert "app/services/investigation_center_v2/repositories/actions_repository.py" not in paths
    assert "app/services/investigation_center_v2/sql/010_iis_recommendations_actions.sql" not in paths
