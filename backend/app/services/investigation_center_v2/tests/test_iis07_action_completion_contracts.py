from __future__ import annotations

import pytest

from app.services.investigation_center_v2.contracts.action_completion import (
    ActionCompletionContractError,
    normalize_completion_evidence_submission,
    normalize_completion_validation,
    normalize_issue_resolution_assessment,
)


def test_completion_submission_requires_one_to_fifty_unique_case_link_ids():
    item = normalize_completion_evidence_submission({
        "evidence_link_ids": ["evidence-link:one"],
        "submission_rationale": "The assigned action owner completed the approved corrective plan.",
        "idempotency_key": "completion-submit-0001",
    })
    assert item["evidence_link_ids"] == ["evidence-link:one"]
    with pytest.raises(ActionCompletionContractError, match="duplicates"):
        normalize_completion_evidence_submission({
            "evidence_link_ids": ["evidence-link:one", "evidence-link:one"],
            "submission_rationale": "The assigned action owner completed the approved corrective plan.",
            "idempotency_key": "completion-submit-0001",
        })


@pytest.mark.parametrize("ids", [[], [f"evidence-link:{i}" for i in range(51)]])
def test_completion_submission_rejects_empty_or_excessive_evidence_refs(ids):
    with pytest.raises(ActionCompletionContractError):
        normalize_completion_evidence_submission({
            "evidence_link_ids": ids,
            "submission_rationale": "The assigned action owner completed the approved corrective plan.",
            "idempotency_key": "completion-submit-0001",
        })


def test_completion_submission_rejects_unknown_fields_and_short_rationale():
    with pytest.raises(ActionCompletionContractError, match="Unsupported"):
        normalize_completion_evidence_submission({
            "evidence_link_ids": ["evidence-link:one"],
            "submission_rationale": "The assigned action owner completed the approved corrective plan.",
            "idempotency_key": "completion-submit-0001",
            "raw_payload": "must not be persisted",
        })
    with pytest.raises(ActionCompletionContractError, match="submission_rationale"):
        normalize_completion_evidence_submission({
            "evidence_link_ids": ["evidence-link:one"],
            "submission_rationale": "too short",
            "idempotency_key": "completion-submit-0001",
        })


@pytest.mark.parametrize(("decision", "expected"), [("accept", "ACCEPT"), ("REJECT", "REJECT")])
def test_validation_decision_normalizes(decision, expected):
    item = normalize_completion_validation({
        "submission_id": "completion-submission:one",
        "decision": decision,
        "validation_rationale": "The submitted canonical evidence supports the completion criteria.",
        "idempotency_key": "completion-validation-0001",
    })
    assert item["decision"] == expected


def test_validation_rejects_non_binary_decisions():
    with pytest.raises(ActionCompletionContractError, match="ACCEPT or REJECT"):
        normalize_completion_validation({
            "submission_id": "completion-submission:one",
            "decision": "APPROVE_WITH_CONDITIONS",
            "validation_rationale": "The submitted canonical evidence supports the completion criteria.",
            "idempotency_key": "completion-validation-0001",
        })


@pytest.mark.parametrize("status", ["RESOLVED", "UNRESOLVED", "NOT_APPLICABLE"])
def test_issue_resolution_statuses_are_explicit(status):
    item = normalize_issue_resolution_assessment({
        "resolution_status": status,
        "resolution_rationale": "The issue resolution status is recorded with a distinct assessment rationale.",
        "idempotency_key": "resolution-assess-0001",
    })
    assert item["resolution_status"] == status


def test_issue_resolution_rejects_unrecognized_status():
    with pytest.raises(ActionCompletionContractError, match="RESOLVED"):
        normalize_issue_resolution_assessment({
            "resolution_status": "CLOSED",
            "resolution_rationale": "The issue resolution status is recorded with a distinct assessment rationale.",
            "idempotency_key": "resolution-assess-0001",
        })


def test_idempotency_keys_have_minimum_opaque_length():
    with pytest.raises(ActionCompletionContractError, match="at least 8"):
        normalize_issue_resolution_assessment({
            "resolution_status": "UNRESOLVED",
            "resolution_rationale": "The issue resolution status is recorded with a distinct assessment rationale.",
            "idempotency_key": "short",
        })
