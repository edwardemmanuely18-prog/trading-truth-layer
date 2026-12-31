from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.data_governance_v2 import (
    RetentionPolicyActivationCreate,
    RetentionPolicyDecisionCreate,
    RetentionPolicySubmissionCreate,
)

BACKEND = Path(__file__).resolve().parents[2]
SQL = BACKEND / "app/services/data_governance_v2/sql/005_dg05_retention_governance_apply.sql"
SERVICE = BACKEND / "app/services/data_governance_v2/service.py"
ROUTES = BACKEND / "app/api/routes/workspace_settings_v2.py"
FRONTEND_API = BACKEND.parent / "frontend/src/lib/workspace-data-governance-v2-api.ts"
FRONTEND_PANEL = BACKEND.parent / "frontend/src/components/settings-v2/DataGovernancePanel.tsx"


def test_submission_contract_requires_latest_version_and_substantive_reason():
    valid = RetentionPolicySubmissionCreate(
        expected_latest_version=2,
        submission_reason="Submit the current policy version for independent review.",
    )
    assert valid.expected_latest_version == 2
    with pytest.raises(ValidationError):
        RetentionPolicySubmissionCreate(expected_latest_version=0, submission_reason="No")
    with pytest.raises(ValidationError):
        RetentionPolicySubmissionCreate(expected_latest_version=2, submission_reason="  No  ")


def test_decision_contract_is_closed_and_requires_reason():
    valid = RetentionPolicyDecisionCreate(
        decision_code="APPROVED",
        decision_reason="Reviewed the legal basis and scope; approve this immutable version.",
    )
    assert valid.decision_code == "APPROVED"
    with pytest.raises(ValidationError):
        RetentionPolicyDecisionCreate(decision_code="PUBLISHED", decision_reason="Not an allowed decision.")
    with pytest.raises(ValidationError):
        RetentionPolicyDecisionCreate(decision_code="REJECTED", decision_reason="No")


def test_activation_contract_requires_a_version_id_and_reason():
    valid = RetentionPolicyActivationCreate(
        policy_version_id="20000000-0000-4000-8000-000000000002",
        activation_reason="Activate the independently approved and effective policy version.",
    )
    assert str(valid.policy_version_id).endswith("0002")
    with pytest.raises(ValidationError):
        RetentionPolicyActivationCreate(policy_version_id="not-a-uuid", activation_reason="Valid reason")


def test_dg05_schema_has_four_workspace_scoped_rls_tables_and_no_runtime_disposition():
    sql = SQL.read_text(encoding="utf-8")
    for table in (
        "ttl_dg_retention_policy_submissions_v2",
        "ttl_dg_retention_policy_decisions_v2",
        "ttl_dg_retention_policy_activation_events_v2",
        "ttl_dg_retention_policy_current_v2",
    ):
        assert f"CREATE TABLE IF NOT EXISTS public.{table}" in sql
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"GRANT SELECT ON TABLE public.{table} TO ttl_app_runtime" in sql
    assert "ck_ttl_dg_retention_status" not in sql
    assert "GRANT DELETE" not in sql
    assert "GRANT TRUNCATE" not in sql
    assert "GRANT ALL PRIVILEGES" not in sql
    assert "GRANT UPDATE (POLICY_ID, ACTIVATION_EVENT_ID, POLICY_VERSION_ID" in sql.upper()
    assert "trg_ttl_dg_retention_submission_immutable_v2" in sql
    assert "trg_ttl_dg_retention_decision_immutable_v2" in sql
    assert "trg_ttl_dg_retention_activation_immutable_v2" in sql
    assert "trg_ttl_dg_retention_activation_validate_v2" in sql
    assert "trg_ttl_dg_retention_current_projection_guard_v2" in sql
    assert "ttl.workspace_id" in sql and "ttl.user_id" in sql


def test_independent_decision_is_database_enforced_and_activation_requires_approval():
    sql = SQL.read_text(encoding="utf-8")
    assert "ck_ttl_dg_retention_independent_decision_v2" in sql
    assert "decided_by_user_id <> policy_author_user_id" in sql
    assert "decided_by_user_id <> submitted_by_user_id" in sql
    assert "ck_ttl_dg_retention_activation_approved_v2" in sql
    assert "only the latest policy version can be activated" in sql
    assert "NEW.version_number IS DISTINCT FROM v_latest_version" in sql
    assert "CHECK (decision_code = 'APPROVED')" in sql
    assert "ck_ttl_dg_retention_activation_independent_v2" in sql
    assert "activated_by_user_id <> policy_author_user_id" in sql
    assert "activated_by_user_id <> submitted_by_user_id" in sql
    assert "ck_ttl_dg_retention_submission_actor_independent_v2" in sql
    assert "submitted_by_user_id <> policy_author_user_id" in sql
    assert "ck_ttl_dg_retention_activation_actor_separation_v3" in sql
    assert "activated_by_user_id <> decided_by_user_id" in sql


def test_current_projection_allows_one_active_policy_per_record_family():
    sql = SQL.read_text(encoding="utf-8")
    assert "PRIMARY KEY (workspace_id, record_type_code)" in sql
    assert "ON CONFLICT (workspace_id, record_type_code) DO UPDATE" in (SERVICE.read_text(encoding="utf-8"))
    assert "supersedes_activation_event_id" in sql
    assert "uq_ttl_dg_retention_activation_policy_version_v2" in sql


def test_service_uses_family_advisory_lock_canonical_hash_independent_actor_and_effective_gate():
    service = SERVICE.read_text(encoding="utf-8")
    assert "pg_advisory_xact_lock(hashtextextended(:lock_key, 0))" in service
    assert "json.dumps(snapshot, sort_keys=True, separators=(\",\", \":\"), default=str)" in service
    assert "hashlib.sha256(canonical.encode(\"utf-8\")).hexdigest()" in service
    assert "Independent review is required" in service
    assert "Resolve the pending independent review before creating a successor policy version." in service
    assert "Activate the approved policy version before creating its successor." in service
    assert "latest_version_was_activated" in service
    assert "Only an independently approved submission can be activated." in service
    assert "effective_from" in service and "activation is not permitted yet" in service
    assert "ON CONFLICT (workspace_id, record_type_code) DO UPDATE" in service
    assert "The policy author cannot submit their own policy version" in service
    assert "The activator must be distinct from the policy author, submitter and independent reviewer." in service


def test_three_dg05_routes_use_retention_manage_capability_and_bound_workspace_context():
    source = ROUTES.read_text(encoding="utf-8")
    expected_paths = (
        "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions/{policy_version_id}/submit",
        "/workspaces/{workspace_id}/settings/v2/data-governance/retention-submissions/{submission_id}/decision",
        "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/activate",
    )
    for path in expected_paths:
        assert path in source
    for function in (
        "submit_retention_policy_version(",
        "decide_retention_policy_submission(",
        "activate_retention_policy_version(",
    ):
        assert function in source
    assert source.count("DATA_GOVERNANCE_RETENTION_MANAGE") >= 6
    assert "workspace_id=workspace_id" in source and "actor_user_id=access.user_id" in source
    assert not re.search(r"@router\.delete\([^\n]*data-governance", source)


def test_frontend_exposes_explicit_review_and_activation_actions():
    api = FRONTEND_API.read_text(encoding="utf-8")
    panel = FRONTEND_PANEL.read_text(encoding="utf-8")
    for function in (
        "submitDataGovernanceRetentionPolicyVersion",
        "decideDataGovernanceRetentionSubmission",
        "activateDataGovernanceRetentionPolicyVersion",
    ):
        assert f"function {function}" in api
        assert function in panel
    assert "Approve" in panel and "Reject" in panel and "Request changes" in panel
    assert "Activate approved version" in panel
    assert "A submitted version must receive an independent decision first." in panel
    assert "Evaluate next source page" in panel
    assert "Record-level retention evaluation" in panel
    assert "does not authorize archival or disposition" in panel


def test_route_policy_inventory_reconciles_all_three_dg05_lifecycle_routes():
    inventory_path = BACKEND / "app/services/authorization_v2/route_policy_inventory.json"
    inventory = __import__("json").loads(inventory_path.read_text(encoding="utf-8"))
    expected = {
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions/{policy_version_id}/submit"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-submissions/{submission_id}/decision"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/activate"),
    }
    rows = {(row["method"], row["path"]): row for row in inventory["routes"]}
    assert expected.issubset(rows)
    assert inventory["route_registration_count"] == len(inventory["routes"])
    assert inventory["router_registration_count"] == 66
    for key in expected:
        row = rows[key]
        assert row["policy_id"] is None
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == "operating"
        assert row["dependency_scope"] == "workspace"
        assert row["implementation_status"] == "implemented_pending_dg05_acceptance"


def test_successor_version_cannot_bypass_pending_review_or_unactivated_approval():
    service = SERVICE.read_text(encoding="utf-8")
    successor = service.split("def create_retention_policy_version(", 1)[1].split("def create_retention_policy(", 1)[0]
    assert "ttl_dg_retention_policy_submissions_v2" in successor
    assert "ttl_dg_retention_policy_decisions_v2" in successor
    assert "Resolve the pending independent review before creating a successor policy version." in successor
    assert "Activate the approved policy version before creating its successor." in successor
    assert "Only an immutable DRAFT version can be submitted." in service


def test_dg05_actor_separation_preflight_and_postcheck_are_read_only_and_complete():
    preflight = (BACKEND / "app/services/data_governance_v2/sql/007_dg05_actor_separation_preflight_read_only.sql").read_text(encoding="utf-8")
    postcheck = (BACKEND / "app/services/data_governance_v2/sql/006_dg05_retention_governance_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in preflight
    assert "RAISE NOTICE" in preflight
    assert "INSERT INTO" not in preflight.upper()
    assert "UPDATE " not in preflight.upper()
    assert "DELETE FROM" not in preflight.upper()
    assert "actor_separation_constraints" in postcheck
    assert "submission_actor_separation_violations" in postcheck
    assert "activation_actor_separation_violations" in postcheck


def test_frontend_governance_banner_does_not_describe_all_policies_as_draft_only():
    panel = FRONTEND_PANEL.read_text(encoding="utf-8")
    assert "controlled approval and manual activation" in panel
    assert "Record-level expiry evaluation is available as an explicit, bounded operation" in panel
    assert "remain separate governed controls" in panel
