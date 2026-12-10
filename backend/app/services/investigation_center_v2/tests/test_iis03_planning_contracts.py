from datetime import datetime, timezone
import pytest

from app.services.investigation_center_v2.contracts.planning import (
    HYPOTHESIS_STATES, PlanningValidationError, normalize_hypothesis,
    normalize_question, normalize_workplan,
)
from app.services.investigation_center_v2.domain.planning import PlanningConflict
from app.services.investigation_center_v2.policies.planning_policy import next_status, require_status


def valid_question():
    return {
        "question_code": "Q-01",
        "question_text": "What evidence explains the reporting discrepancy?",
        "objective": "Establish the supported facts.",
        "criteria": ["Compare period and unit basis"],
        "assumptions": [],
        "exclusions": [],
    }


def valid_hypothesis():
    return {
        "hypothesis_code": "H-01", "question_id": "iis-question:abcde",
        "title": "Timing mismatch", "hypothesis_text": "The two records use different observation periods.",
        "alternative_explanation": "The records could use different valuation conventions.",
        "assumptions": [], "testability": "TESTABLE",
    }


def valid_workplan():
    return {
        "title": "Broker and administrator reconciliation",
        "rationale": "Determine whether different reporting conventions explain the variance.",
        "objectives": ["Reconcile the source records"],
        "assumptions": [], "exclusions": [],
        "question_ids": ["q-1"], "hypothesis_ids": ["h-1"],
        "procedures": [{
            "procedure_code": "P-01", "title": "Normalize reporting bases",
            "method": "Compare timestamps, units, period start and period end.",
            "permitted_activity": "Review internal records and verify source references.",
            "question_ids": ["q-1"], "hypothesis_ids": ["h-1"],
            "evidence_needs": ["Broker record", "Administrator record"],
            "expected_output": "A normalized comparison table.",
            "owner_assignment_id": "iis-assignment:12345",
            "due_at": "2026-11-20T10:00:00+03:00", "dependencies": [],
        }],
        "milestones": [{
            "milestone_code": "M-01", "title": "Source review complete",
            "description": "Canonical records and provenance have been reviewed.",
            "owner_assignment_id": "iis-assignment:12345",
            "due_at": "2026-11-21T10:00:00+03:00",
            "acceptance_criteria": ["Both records inspected", "Lineage retained"],
            "dependencies": [],
        }],
    }


def test_question_normalization_canonicalizes_code():
    assert normalize_question(valid_question())["question_code"] == "Q-01"


def test_hypothesis_starts_proposed_and_is_not_a_finding_state():
    result = normalize_hypothesis(valid_hypothesis())
    assert result["state"] == "PROPOSED"
    assert HYPOTHESIS_STATES == {
        "PROPOSED", "UNDER_EXAMINATION", "SUPPORTED", "PARTIALLY_SUPPORTED",
        "CONTRADICTED", "INCONCLUSIVE", "NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE",
    }


def test_hypothesis_requires_alternative_explanation():
    request = valid_hypothesis()
    request["alternative_explanation"] = "short"
    with pytest.raises(PlanningValidationError, match="alternative_explanation"):
        normalize_hypothesis(request)


def test_workplan_normalizes_due_times_to_utc():
    result = normalize_workplan(valid_workplan())
    assert result["procedures"][0]["due_at"].endswith("Z") or result["procedures"][0]["due_at"].endswith("+00:00")
    assert result["milestones"][0]["due_at"].endswith("+00:00")


def test_workplan_rejects_naive_due_time():
    request = valid_workplan()
    request["procedures"][0]["due_at"] = "2026-11-20T10:00:00"
    with pytest.raises(PlanningValidationError, match="explicit timezone"):
        normalize_workplan(request)


def test_workplan_rejects_dependency_cycle():
    request = valid_workplan()
    request["procedures"] = [
        {**request["procedures"][0], "dependencies": ["PRO-002"]},
        {**request["procedures"][0], "dependencies": ["PRO-001"]},
    ]
    with pytest.raises(PlanningValidationError, match="cycles"):
        normalize_workplan(request)


def test_workplan_rejects_cross_plan_question_reference():
    request = valid_workplan()
    request["procedures"][0]["question_ids"] = ["q-other"]
    with pytest.raises(PlanningValidationError, match="must belong to the workplan"):
        normalize_workplan(request)


def test_workplan_state_transitions_are_governed():
    assert next_status("SUBMITTED", "RECOMMEND") == "REVIEWED"
    assert next_status("REVIEWED", "APPROVE") == "APPROVED"
    assert next_status("REVIEWED", "REJECT") == "REJECTED"
    with pytest.raises(PlanningConflict):
        next_status("DRAFT", "APPROVE")
    with pytest.raises(PlanningConflict):
        require_status("RETURNED", "SUBMITTED", "Review")


def test_workplan_allows_explicit_no_hypothesis_path_and_generates_codes():
    request = valid_workplan()
    request["hypothesis_ids"] = []
    request["hypothesis_mode"] = "NOT_REQUIRED"
    request["hypothesis_rationale"] = "The approved-scope question is a direct control and record-validation test."
    request["procedures"][0].pop("procedure_code")
    request["procedures"][0]["hypothesis_ids"] = []
    request["milestones"][0].pop("milestone_code")

    result = normalize_workplan(request)

    assert result["hypothesis_ids"] == []
    assert result["hypothesis_mode"] == "NOT_REQUIRED"
    assert result["procedures"][0]["procedure_code"] == "PRO-001"
    assert result["procedures"][0]["hypothesis_ids"] == []
    assert result["milestones"][0]["milestone_code"] == "MS-001"


def test_workplan_without_hypotheses_requires_explicit_rationale():
    request = valid_workplan()
    request["hypothesis_ids"] = []
    request["procedures"][0]["hypothesis_ids"] = []
    request["hypothesis_mode"] = "NOT_REQUIRED"
    request["hypothesis_rationale"] = "too short"
    with pytest.raises(PlanningValidationError, match="rationale"):
        normalize_workplan(request)


def test_hypothesis_code_can_be_generated_by_server():
    request = valid_hypothesis()
    request.pop("hypothesis_code")
    assert normalize_hypothesis(request)["hypothesis_code"] == "HYP-001"


def test_workplan_codes_are_always_generated_by_ttl():
    request = valid_workplan()
    request["procedures"][0]["procedure_code"] = "CLIENT-PROCEDURE"
    request["milestones"][0]["milestone_code"] = "CLIENT-MILESTONE"
    result = normalize_workplan(request)
    assert result["procedures"][0]["procedure_code"] == "PRO-001"
    assert result["milestones"][0]["milestone_code"] == "MS-001"


def test_workplan_generates_identifiers_and_keeps_hypothesis_mode_explicit():
    request = valid_workplan()
    request.pop("hypothesis_ids")
    request["hypothesis_mode"] = "NOT_REQUIRED"
    request["hypothesis_rationale"] = "The questions are direct validation checks and need no explanatory proposition."
    request["procedures"][0].pop("procedure_code")
    request["procedures"][0].pop("hypothesis_ids")
    request["milestones"][0].pop("milestone_code")
    result = normalize_workplan(request)
    assert result["hypothesis_ids"] == []
    assert result["hypothesis_mode"] == "NOT_REQUIRED"
    assert result["procedures"][0]["procedure_code"] == "PRO-001"
    assert result["milestones"][0]["milestone_code"] == "MS-001"



def test_governance_planning_case_projection_uses_existing_case_schema_columns():
    from app.services.investigation_center_v2.repositories.governance_planning_repository import (
        CaseGovernanceRepository,
    )

    class _Mappings:
        def mappings(self):
            return self

        def first(self):
            return {
                "investigation_id": "iis:test",
                "workspace_id": 1,
                "status": "PLANNING",
                "authority_status": "AUTHORIZED",
                "current_mandate_version": 1,
                "current_scope_version": 1,
                "current_workplan_version": None,
                "initiated_by_user_id": "1",
                "case_classification": "CONFIDENTIAL",
                "subject_reference_json": {},
                "claim_id": None,
                "version_number": None,
                "composite_snapshot_id": None,
                "correlation_id": "test-correlation",
            }

    class _DB:
        statement = ""

        def execute(self, statement, _params):
            self.statement = str(statement)
            return _Mappings()

    db = _DB()
    case = CaseGovernanceRepository(db).get_case(
        workspace_id=1, investigation_id="iis:test"
    )

    assert case["authority_status"] == "AUTHORIZED"
    assert "authority_approved_at" not in db.statement
    assert "current_workplan_version" in db.statement
