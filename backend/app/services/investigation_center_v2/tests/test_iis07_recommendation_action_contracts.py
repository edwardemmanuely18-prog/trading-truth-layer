from __future__ import annotations

from copy import deepcopy

import pytest

from app.services.investigation_center_v2.contracts.recommendation_actions import (
    ActionContractError,
    normalize_action_plan,
    normalize_action_plan_revision,
    normalize_action_status_update,
    normalize_management_response,
    normalize_recommendation,
)


def party(kind="EXTERNAL_PARTY", party_id="provider-7"):
    return {"party_type": kind, "party_id": party_id, "display_name": "Responsible Provider"}


def plan(**overrides):
    value = {
        "action_rationale": "The accepted finding requires a controlled corrective response.",
        "required_outcome": "Restore complete and independently traceable control coverage.",
        "responsible_party": party(),
        "owner_assignment_id": None,
        "due_at": "2026-12-15T17:00:00+03:00",
        "dependency_action_ids": [],
        "acceptance_criteria": ["All required records are reconciled", "Control owner signs the result"],
        "milestones": [
            {"milestone_code": "ASSESS", "title": "Complete root cause assessment", "description": "Document and approve the principal contributing causes.", "due_at": "2026-11-20T12:00:00Z", "acceptance_criteria": ["Assessment is approved"], "dependencies": []},
            {"milestone_code": "REMEDIATE", "title": "Implement corrective control", "description": "Implement the corrective control and preserve operating records.", "due_at": "2026-12-05T12:00:00Z", "acceptance_criteria": ["Control is operating"], "dependencies": ["ASSESS"]},
        ],
    }
    value.update(overrides)
    return value


def recommendation(**overrides):
    value = {
        "recommendation_id": "recommendation-001",
        "recommendation_version": 1,
        "supersedes_version": None,
        "investigation_id": "iis-case-001",
        "scope_version_id": "scope-v3",
        "scope_version_number": 3,
        "recommendation_type": "CONTROL_REMEDIATION",
        "title": "Restore complete control evidence coverage",
        "rationale": "The approved finding identifies a material evidence and control coverage deficiency.",
        "expected_outcome": "The approved control operates with complete traceable records.",
        "priority": "HIGH",
        "finding_reference": {"finding_id": "finding-001", "finding_version": 2},
        "workplan_reference": None,
        "objective_text": None,
        "action_plan": plan(),
        "idempotency_key": "recommend-create-001",
    }
    value.update(overrides)
    return value


def response(**overrides):
    value = {
        "decision": "ACCEPT",
        "response_rationale": "Management accepts the recommendation and commits to the defined corrective outcome.",
        "responding_party": {"party_type": "INTERNAL_USER", "party_id": "manager-1", "display_name": "Case Manager"},
        "authorization_reference": "MANAGEMENT-DECISION-2026-001",
        "modified_action_plan": None,
        "deferred_until": None,
        "referred_to": None,
        "idempotency_key": "management-response-001",
    }
    value.update(overrides)
    return value


def test_finding_linked_recommendation_does_not_require_workplan():
    result = normalize_recommendation(recommendation())
    assert result["finding_reference"] == {"finding_id": "finding-001", "finding_version": 2}
    assert result["workplan_reference"] is None


def test_workplan_objective_alone_is_a_valid_recommendation_anchor():
    result = normalize_recommendation(recommendation(
        finding_reference=None,
        workplan_reference={"workplan_id": "workplan-1", "workplan_version": 4},
        objective_text="Establish independent source reconciliation controls",
    ))
    assert result["workplan_reference"]["workplan_version"] == 4


def test_recommendation_requires_finding_or_exact_workplan_objective():
    with pytest.raises(ActionContractError, match="exact finding version"):
        normalize_recommendation(recommendation(finding_reference=None))


def test_workplan_reference_and_objective_must_be_supplied_together():
    with pytest.raises(ActionContractError, match="supplied together"):
        normalize_recommendation(recommendation(objective_text="An objective without a workplan"))


def test_recommendation_rejects_non_positive_finding_version():
    with pytest.raises(ActionContractError):
        normalize_recommendation(recommendation(finding_reference={"finding_id": "finding-001", "finding_version": 0}))


def test_recommendation_revision_requires_immediate_predecessor():
    with pytest.raises(ActionContractError, match="immediately preceding"):
        normalize_recommendation(recommendation(recommendation_version=3, supersedes_version=1,
                                                idempotency_key="recommend-revision-003"))


def test_recommendation_rejects_unknown_fields():
    with pytest.raises(ActionContractError, match="Unsupported recommendation fields"):
        normalize_recommendation(recommendation(unrestricted=True))


def test_recommendation_priority_is_controlled():
    with pytest.raises(ActionContractError, match="priority"):
        normalize_recommendation(recommendation(priority="URGENT"))


def test_internal_action_owner_requires_exact_assignment_reference():
    with pytest.raises(ActionContractError, match="owner_assignment_id"):
        normalize_action_plan(plan(responsible_party=party("INTERNAL_USER", "analyst-1")))


def test_internal_action_owner_accepts_assignment_reference():
    result = normalize_action_plan(plan(responsible_party=party("INTERNAL_USER", "analyst-1"),
                                        owner_assignment_id="case-assignment-91"))
    assert result["owner_assignment_id"] == "case-assignment-91"


def test_action_plan_requires_acceptance_criteria():
    with pytest.raises(ActionContractError, match="acceptance_criteria"):
        normalize_action_plan(plan(acceptance_criteria=[]))


def test_milestone_dependencies_must_exist_in_same_plan():
    value = plan()
    value["milestones"][1]["dependencies"] = ["MISSING"]
    with pytest.raises(ActionContractError, match="same plan"):
        normalize_action_plan(value)


def test_milestone_dependency_graph_must_be_acyclic():
    value = plan()
    value["milestones"][0]["dependencies"] = ["REMEDIATE"]
    with pytest.raises(ActionContractError, match="cycles"):
        normalize_action_plan(value)


def test_milestone_codes_must_be_unique():
    value = plan()
    value["milestones"][1]["milestone_code"] = "ASSESS"
    with pytest.raises(ActionContractError, match="unique"):
        normalize_action_plan(value)


def test_action_plan_due_dates_require_timezones():
    with pytest.raises(ActionContractError, match="timezone"):
        normalize_action_plan(plan(due_at="2026-12-15T17:00:00"))


def test_accept_management_response_normalizes():
    result = normalize_management_response(response())
    assert result["decision"] == "ACCEPT"
    assert result["modified_action_plan"] is None


def test_modify_management_response_requires_replacement_plan():
    with pytest.raises(ActionContractError, match="action_plan"):
        normalize_management_response(response(decision="MODIFY"))


def test_modify_management_response_accepts_replacement_plan():
    result = normalize_management_response(response(decision="MODIFY", modified_action_plan=plan()))
    assert result["modified_action_plan"]["required_outcome"].startswith("Restore")


def test_defer_requires_timezone_aware_deferred_until():
    with pytest.raises(ActionContractError, match="timezone"):
        normalize_management_response(response(decision="DEFER", deferred_until="2026-12-15T12:00:00"))


def test_refer_requires_referred_to():
    with pytest.raises(ActionContractError, match="referred_to"):
        normalize_management_response(response(decision="REFER"))


def test_management_response_rejects_irrelevant_decision_fields():
    with pytest.raises(ActionContractError, match="only permitted"):
        normalize_management_response(response(decision="ACCEPT", referred_to="External authority"))


def test_reported_completion_requires_assertion():
    with pytest.raises(ActionContractError, match="completion_assertion"):
        normalize_action_status_update({
            "target_status": "COMPLETED", "progress_note": "The owner reports that the plan is complete.",
            "idempotency_key": "action-update-0001",
        })


def test_reported_completion_is_not_a_validation_decision():
    result = normalize_action_status_update({
        "target_status": "COMPLETED", "progress_note": "The owner reports the defined outcome is complete.",
        "completion_assertion": "The responsible party reports completion; validation remains pending.",
        "idempotency_key": "action-update-0002",
    })
    assert result["target_status"] == "COMPLETED"
    assert "validation" not in result


def test_milestone_updates_are_typed_and_unique():
    result = normalize_action_status_update({
        "target_status": "IN_PROGRESS", "progress_note": "Implementation has started under the approved plan.",
        "milestone_updates": [{"milestone_code": "ASSESS", "status": "IN_PROGRESS", "progress_note": "Assessment work has started."}],
        "idempotency_key": "action-update-0003",
    })
    assert result["milestone_updates"][0]["status"] == "IN_PROGRESS"


def test_action_plan_revision_requires_rationale():
    with pytest.raises(ActionContractError, match="revision_rationale"):
        normalize_action_plan_revision({"revision_rationale": "short", "action_plan": plan(), "idempotency_key": "action-revision-1"})


def test_action_plan_revision_normalizes_plan():
    result = normalize_action_plan_revision({
        "revision_rationale": "The original owner changed and the delivery date was renegotiated.",
        "action_plan": plan(), "idempotency_key": "action-revision-0001",
    })
    assert result["action_plan"]["milestones"][0]["status"] == "NOT_STARTED"


def test_action_contract_does_not_mutate_caller_payload():
    original = recommendation()
    snapshot = deepcopy(original)
    normalize_recommendation(original)
    assert original == snapshot
