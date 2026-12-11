from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.investigation_center_v2.contracts.assessment_criteria import (
    AssessmentCriteriaValidationError,
    normalize_assessment_criteria,
)

SERVICE_ROOT = Path(__file__).parents[1]
APP_ROOT = Path(__file__).parents[3]
ROUTE = APP_ROOT / "api" / "routes" / "investigation_center_v2.py"
SERVICE = SERVICE_ROOT / "services" / "case_governance_planning.py"
REPOSITORY = SERVICE_ROOT / "repositories" / "governance_planning_repository.py"
MIGRATION = SERVICE_ROOT / "sql" / "020_iis_question_assessment_criteria.sql"
PREFLIGHT = SERVICE_ROOT / "sql" / "020_iis_question_assessment_criteria_preflight.sql"
POSTCHECK = SERVICE_ROOT / "sql" / "020_iis_question_assessment_criteria_postcheck.sql"
INVENTORY = APP_ROOT / "services" / "authorization_v2" / "route_policy_inventory.json"


def valid_payload():
    return {
        "rationale": "These criteria operationalize the approved question for a repeatable assessment.",
        "criteria": [
            {
                "statement": "The recorded authority reference matches the approved synthetic authority instrument.",
                "evaluation_method": "Compare the case authority record with the immutable approved authority decision snapshot.",
                "acceptance_condition": "The reference, issuer and decision linkage match exactly.",
                "failure_condition": "Any required authority field is missing or inconsistent.",
                "evidence_requirements": ["Approved authority snapshot", "Case event record"],
            }
        ],
    }


def test_assessment_criteria_contract_generates_revision_local_codes_and_normalizes_inputs():
    normalized = normalize_assessment_criteria(valid_payload())
    assert normalized["criteria"][0]["criterion_code"] == "AC-001"
    assert normalized["criteria"][0]["evidence_requirements"] == [
        "Approved authority snapshot", "Case event record"
    ]
    assert normalized["rationale"].startswith("These criteria")


def test_assessment_criteria_contract_rejects_duplicate_statements_and_unbounded_lists():
    payload = valid_payload()
    payload["criteria"].append(dict(payload["criteria"][0]))
    with pytest.raises(AssessmentCriteriaValidationError, match="unique"):
        normalize_assessment_criteria(payload)

    payload = valid_payload()
    payload["criteria"] = payload["criteria"] * 26
    with pytest.raises(AssessmentCriteriaValidationError, match="between 1 and 25"):
        normalize_assessment_criteria(payload)


def test_assessment_criteria_contract_rejects_incomplete_test_conditions():
    payload = valid_payload()
    payload["criteria"][0]["failure_condition"] = "bad"
    with pytest.raises(AssessmentCriteriaValidationError, match="failure condition"):
        normalize_assessment_criteria(payload)


def test_criteria_revision_schema_is_additive_and_pins_scope_question_and_workplan_hashes():
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    for token in (
        "ttl_iis_question_criteria_revisions_v2",
        "ttl_iis_question_criteria_reviews_v2",
        "ttl_iis_question_criteria_decisions_v2",
        "scope_hash char(64) not null",
        "question_record_hash char(64) not null",
        "workplan_hash char(64) not null",
        "fk_iis_criteria_revision_scope",
        "fk_iis_criteria_revision_question",
        "fk_iis_criteria_revision_workplan",
        "uq_iis_criteria_one_open_revision_per_workplan",
        "uq_iis_criteria_one_approved_revision_per_question_scope",
    ):
        assert token in sql
    assert "update public.ttl_iis_questions_v2" not in sql
    assert "update public.ttl_iis_scope_versions_v2" not in sql
    assert "update public.ttl_iis_workplans_v2" not in sql
    assert "delete from" not in sql
    assert "drop table" not in sql


def test_criteria_revision_and_decision_ledgers_are_immutable_and_append_only():
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "ttl_iis_guard_assessment_criteria_revision_v2" in sql
    assert "assessment-criteria content and provenance are immutable" in sql
    assert "ttl_iis_reject_assessment_criteria_ledger_mutation_v2" in sql
    assert "trg_iis_assessment_criteria_review_append_only" in sql
    assert "trg_iis_assessment_criteria_decision_append_only" in sql
    for transition in (
        "old.status='draft' and new.status in ('submitted','superseded')",
        "old.status='submitted' and new.status in ('reviewed','returned','superseded')",
        "old.status='reviewed' and new.status in ('approved','rejected','superseded')",
        "old.status='approved' and new.status='superseded'",
    ):
        assert transition in sql


def test_criteria_tables_inherit_workplan_rls_policy_set_and_use_least_privilege_runtime_grants():
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    preflight = PREFLIGHT.read_text(encoding="utf-8").lower()
    assert "alter table public.%i enable row level security" in sql
    assert "create function public.ttl_iis_guard_assessment_criteria_revision_v2()" in sql
    assert "create function public.ttl_iis_reject_assessment_criteria_ledger_mutation_v2()" in sql
    assert "to_regprocedure('public.ttl_iis_guard_assessment_criteria_revision_v2()') is not null" in sql
    assert "pg_policies" in sql and "from pg_policies" in sql
    assert "create policy" in sql
    assert "disable row level security" not in sql
    assert "force row level security" in sql
    assert "grant update (" in sql
    assert "status, submitted_by_user_id, submitted_at, updated_at" in sql
    assert "grant select, insert, update" not in sql
    assert "grant select, insert on table public.ttl_iis_question_criteria_revisions_v2" in sql
    assert "grant update (status, submitted_by_user_id, submitted_at, updated_at)" in sql
    assert "grant select, insert" in sql
    assert "to ttl_app_runtime" in sql
    assert "grant delete" not in sql
    assert "revoke on" not in sql
    assert "relrowsecurity" in preflight and "policy_count" in preflight
    assert "ledger_guard_function_absent" in preflight
    assert "ttl_iis_idempotency_v2" in preflight
    assert "can_create_public_objects" in preflight
    assert "runtime_role_exists" in preflight
    assert "workspace_scoped_runtime_update_policy_present" in preflight
    assert "can_grant_runtime_workplan_update" in preflight
    assert "runtime_workplans_non_lifecycle_update_column_count_before_migration" in preflight
    assert "ttl_app_runtime" in preflight


def test_migration_grants_only_required_runtime_privileges_and_preserves_workspace_update_policy():
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "ttl_app_runtime" in sql
    assert "p.cmd='update'" in sql
    assert "p.qual ilike '%ttl.workspace_id%'" in sql
    assert "p.with_check ilike '%ttl.workspace_id%'" in sql
    assert "update with grant option" in sql
    assert "has_column_privilege(current_user, 'public.ttl_iis_workplans_v2', 'status', 'update with grant option')" in sql
    assert "grant update (" in sql
    assert "grant select, insert on table public.ttl_iis_question_criteria_revisions_v2" in sql
    assert "grant update (status, submitted_by_user_id, submitted_at, updated_at)" in sql
    assert "grant select, insert" in sql
    assert "grant select, insert, update" not in sql
    assert "grant delete" not in sql
    assert "delete from" not in sql
    assert "drop table" not in sql
    assert "rolling back" in sql
    assert "runtime received update on an out-of-scope workplan column" in sql
    assert "criteria review ledger must remain select/insert only" in sql
    assert "criteria decision ledger must remain select/insert only" in sql

def test_criteria_preflight_and_postcheck_are_read_only_and_cover_all_three_tables():
    preflight = PREFLIGHT.read_text(encoding="utf-8").lower()
    postcheck = POSTCHECK.read_text(encoding="utf-8").lower()
    assert "create table" not in preflight
    assert "alter table" not in preflight
    for table in (
        "ttl_iis_question_criteria_revisions_v2",
        "ttl_iis_question_criteria_reviews_v2",
        "ttl_iis_question_criteria_decisions_v2",
    ):
        assert table in preflight
        assert table in postcheck
    assert "policy_clone_state" in postcheck
    assert "target_rls_enabled" in postcheck and "target_rls_forced" in postcheck
    assert "policy_definition_state" in postcheck and "target_policy.qual is not distinct from source_policy.qual" in postcheck
    assert "source_state.relforcerowsecurity" in postcheck
    assert "information_schema.triggers" in postcheck
    assert "runtime_privilege_state" in postcheck
    assert "can_any_column_update" in postcheck
    assert "non_lifecycle_update_privilege_count" in postcheck
    assert "column_privilege_boundary_state" in postcheck
    assert "('ttl_iis_workplans_v2', true, true, false, true, null)" in postcheck
    assert "expect_delete is null or can_delete=expect_delete" in postcheck
    assert "workplan_decision_rationale_update" in postcheck
    assert "revision_submitted_by_update" in postcheck
    assert "can_delete" in postcheck
    assert "ttl_app_runtime" in postcheck


def test_service_pins_current_scope_question_and_workplan_and_never_mutates_old_question_json():
    source = SERVICE.read_text(encoding="utf-8")
    block = source.split("def _current_criteria_binding", 1)[1].split("def _criteria_revision_hash_basis", 1)[0]
    assert "_require_current_scope" in block
    assert "get_workplan" in block
    assert 'str(plan.get("status") or "").upper() != "APPROVED"' in block
    assert 'str(plan.get("mandate_id") or "") != str(scope.get("mandate_id") or "")' in block
    assert 'int(plan.get("mandate_version") or 0) != int(scope.get("mandate_version") or 0)' in block
    assert '("approved scope", scope.get("scope_hash"))' in block
    assert '("approved question", question.get("record_hash"))' in block
    assert 'question.get("record_status") or "").upper() != "ACTIVE"' in block
    assert 'str(question.get("record_status") or "").upper() != "ACTIVE"' in block
    assert 'question_id not in {str(item) for item in (plan_payload.get("question_ids") or [])}' in block
    create_block = source.split("def create_assessment_criteria_revision", 1)[1].split("def submit_assessment_criteria_revision", 1)[0]
    assert '"scope_hash": str(scope["scope_hash"])' in create_block
    assert '"question_record_hash": str(_question["record_hash"])' in create_block
    assert '"workplan_hash": str(plan["plan_hash"])' in create_block
    assert "begin_idempotent_operation" in create_block
    assert "complete_idempotent_operation" in create_block
    assert "UPDATE ttl_iis_questions_v2" not in create_block


def test_criteria_lifecycle_rechecks_source_hashes_and_separate_reviewer_approver_roles():
    source = SERVICE.read_text(encoding="utf-8")
    validation = source.split("def _validate_current_criteria_revision", 1)[1].split("def materialize_current_scope_questions", 1)[0]
    for field in ("scope_hash", "question_record_hash", "workplan_hash", "revision_hash"):
        assert field in validation
    review = source.split("def review_assessment_criteria_revision", 1)[1].split("def decide_assessment_criteria_revision", 1)[0]
    assert 'action="REVIEW_WORKPLAN"' in review
    assert "validate_reviewer_independence" in review
    assert "INSERT INTO ttl_iis_question_criteria_reviews_v2" in review
    decide = source.split("def decide_assessment_criteria_revision", 1)[1].split("def get_planning_bundle", 1)[0]
    assert 'action="APPROVE"' in decide
    assert "validate_approver_independence" in decide
    assert "reviewer_user_id" in decide
    assert "UPDATE ttl_iis_question_criteria_revisions_v2" in decide
    assert "UPDATE ttl_iis_question_criteria_revisions_v2" in decide


def test_planning_bundle_remains_operational_without_criteria_schema_and_effective_projection_is_hash_pinned():
    source = SERVICE.read_text(encoding="utf-8")
    bundle = source.split("def get_planning_bundle", 1)[1]
    assert "_assessment_criteria_schema_available()" in bundle
    assert "if criteria_schema_available else []" in bundle
    assert '"assessment_criteria_available": criteria_schema_available' in bundle
    schema_check = source.split("def _assessment_criteria_schema_available", 1)[1].split("def _require_assessment_criteria_schema", 1)[0]
    assert "relrowsecurity" in schema_check and "pg_policies" in schema_check and "pg_trigger" in schema_check
    assert "target_policy.with_check is distinct from source_policy.with_check" in schema_check.lower()
    assert "has_column_privilege('ttl_app_runtime', 'public.ttl_iis_workplans_v2', 'status', 'update')" in schema_check.lower()
    assert "has_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'status', 'update')" in schema_check.lower()
    assert "has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'insert')" in schema_check.lower()
    assert "not has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'update')" in schema_check.lower()
    assert "information_schema.columns" in schema_check.lower()
    assert "column_name <> all" in schema_check.lower()
    assert "case when to_regclass('public.ttl_iis_question_criteria_revisions_v2') is not null" in schema_check.lower()
    assert "case when to_regclass('public.ttl_iis_question_criteria_reviews_v2') is not null" in schema_check.lower()
    assert "case when to_regclass('public.ttl_iis_question_criteria_decisions_v2') is not null" in schema_check.lower()
    assert 'revision["current_binding_valid"] = current_binding_valid' in bundle
    assert 'current_binding_valid and status == "SUBMITTED"' in bundle
    assert 'revision.get("integrity_valid") is True' in bundle
    assert 'revision.get("review_decision") or "").upper() == "RECOMMEND"' in bundle
    assert 'revision.get("final_decision") or "").upper() == "APPROVE"' in bundle
    assert 'revision.get("scope_hash") or "") == str(current_approved_workplan.get("scope_hash")' in bundle
    assert 'revision.get("question_record_hash") or "") == current_question_hashes.get(question_id)' in bundle


def test_assessment_criteria_routes_use_existing_planning_capabilities_and_case_scoped_service_gates():
    route = ROUTE.read_text(encoding="utf-8")
    for endpoint in (
        "create_case_assessment_criteria_revision",
        "submit_case_assessment_criteria_revision",
        "review_case_assessment_criteria_revision",
        "decide_case_assessment_criteria_revision",
    ):
        assert f"def {endpoint}" in route
    review = route.split("def review_case_assessment_criteria_revision", 1)[1].split("def decide_case_assessment_criteria_revision", 1)[0]
    decision = route.split("def decide_case_assessment_criteria_revision", 1)[1].split("def create_case_workplan", 1)[0]
    assert "Depends(_IIS_PLAN_REVIEW)" in review and "Depends(_IIS_BASE_ACCESS)" in review
    assert "Depends(_IIS_PLAN_DECIDE)" in decision and "Depends(_IIS_BASE_ACCESS)" in decision
    assert "idempotency_key: str = Field(min_length=8, max_length=256)" in route


def test_route_inventory_registers_exactly_four_new_iis_operations_with_existing_guard_aliases():
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    assert inventory["route_registration_count"] == 596
    assert inventory["unique_method_path_count"] == 592
    rows = [row for row in inventory["routes"] if "criteria-revisions" in row.get("path", "")]
    assert len(rows) == 4
    assert all(row["module"] == "app.api.routes.investigation_center_v2" for row in rows)
    assert all(row["case_access_policy_required"] is True for row in rows)
    by_endpoint = {row["endpoint"]: row for row in rows}
    assert by_endpoint["create_case_assessment_criteria_revision"]["dependency_aliases"] == ["_IIS_BASE_ACCESS"]
    assert by_endpoint["submit_case_assessment_criteria_revision"]["dependency_aliases"] == ["_IIS_BASE_ACCESS"]
    assert by_endpoint["review_case_assessment_criteria_revision"]["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_PLAN_REVIEW"]
    assert by_endpoint["decide_case_assessment_criteria_revision"]["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_PLAN_DECIDE"]


def test_repository_exposes_complete_criteria_history_without_cross_case_join_keys():
    source = REPOSITORY.read_text(encoding="utf-8")
    assert "def get_assessment_criteria_revision" in source
    block = source.split("def list_assessment_criteria", 1)[1].split("def list_planning", 1)[0]
    assert "r.workspace_id=:workspace_id AND r.investigation_id=:investigation_id" in block
    assert "reviewer_user_id" in block and "approver_user_id" in block
    assert "revision_hash" in block and "workplan_hash" in block



def test_existing_route_inventory_acceptance_counts_include_only_the_four_added_criteria_routes():
    root = APP_ROOT.parent
    policy_test = (root / "tests" / "test_a0_3_route_policy_registry.py").read_text(encoding="utf-8")
    reconciliation_test = (root / "tests" / "test_route_inventory_reconciliation.py").read_text(encoding="utf-8")
    assert 'route_registration_count"] == 596' in policy_test
    assert 'unique_method_path_count"] == 592' in policy_test
    assert 'len(iis_rows) == 151' in policy_test
    assert 'report.security_review_required_count == 376' in policy_test
    assert 'report.existing_v2_guard_route_count == 298' in policy_test
    assert 'existing_v2_dependency_review" for row in ROUTE_INVENTORY) == 147' in policy_test
    assert 'route_registration_count"] == len(routes) == 596' in reconciliation_test
    assert 'unique_method_path_count"] == len({(r["method"], r["path"]) for r in routes}) == 592' in reconciliation_test
    assert 'investigation_center_v2"]) == 151' in reconciliation_test


def test_no_authorized_scope_history_or_billing_entitlement_files_are_targets():
    targets = {
        "backend/app/api/routes/investigation_center_v2.py",
        "backend/app/services/investigation_center_v2/services/case_governance_planning.py",
        "backend/app/services/investigation_center_v2/repositories/governance_planning_repository.py",
        "backend/app/services/investigation_center_v2/contracts/assessment_criteria.py",
        "backend/app/services/authorization_v2/route_policy_inventory.json",
        "frontend/src/lib/institutional-investigation-v2-api.ts",
        "frontend/src/components/institutional-investigation-v2/authority/AuthorityPlanningWorkbench.tsx",
        "frontend/src/components/institutional-investigation-v2/authority/AssessmentCriteriaWorkbench.tsx",
        "frontend/tests/iisAssessmentCriteriaGovernance.regression.mjs",
    }
    assert not any("billing" in target.lower() or "entitlement" in target.lower() for target in targets)
    assert not any("scope_versions" in target.lower() for target in targets)

def test_criteria_revision_listing_projection_contains_all_digest_identity_fields():
    """The planning-list projection must contain every field used to rebuild a revision digest."""
    repository = REPOSITORY.read_text(encoding="utf-8")
    listing = repository.split("def list_assessment_criteria", 1)[1].split("def list_planning", 1)[0]
    projection = listing.split("FROM ttl_iis_question_criteria_revisions_v2 r", 1)[0]
    for field in (
        "r.workspace_id",
        "r.investigation_id",
        "r.question_id",
        "r.scope_version_id",
        "r.scope_hash",
        "r.question_record_hash",
        "r.mandate_id",
        "r.mandate_version",
        "r.workplan_id",
        "r.workplan_version_number",
        "r.workplan_hash",
        "r.version_number",
        "r.supersedes_revision_id",
        "r.criteria_payload_json",
    ):
        assert field in projection

    service = SERVICE.read_text(encoding="utf-8")
    hash_basis = service.split("def _criteria_revision_hash_basis", 1)[1].split("def _validate_current_criteria_revision", 1)[0]
    for field in ("row[\"workspace_id\"]", "row[\"investigation_id\"]", "row[\"mandate_id\"]", "row[\"mandate_version\"]"):
        assert field in hash_basis
