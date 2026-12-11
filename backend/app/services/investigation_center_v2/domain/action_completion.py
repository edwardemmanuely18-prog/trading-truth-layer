from __future__ import annotations

from typing import Any, Mapping


class ActionCompletionConflict(RuntimeError):
    """Completion evidence, independent validation or issue resolution conflicts with current state."""


def validate_completion_submission(action: Mapping[str, Any]) -> None:
    if str(action.get("current_status") or "").upper() != "COMPLETED":
        raise ActionCompletionConflict("Completion evidence can only be submitted after the owner reports the action completed")
    state = str(action.get("completion_validation_status") or "NOT_STARTED").upper()
    if state not in {"EVIDENCE_PENDING", "VALIDATION_REJECTED"}:
        raise ActionCompletionConflict("The action is not awaiting completion evidence or resubmission after rejected validation")
    if str(action.get("issue_resolution_status") or "NOT_ASSESSED").upper() == "RESOLVED":
        raise ActionCompletionConflict("A resolved action cannot accept a new completion-evidence submission")


def require_independent_validator(*, validator_id: str, case_initiator_id: str,
                                  action_creator_id: str, action_owner_id: str | None,
                                  evidence_submitter_id: str) -> None:
    actor = str(validator_id)
    excluded = {
        str(value) for value in (
            case_initiator_id, action_creator_id, action_owner_id, evidence_submitter_id
        ) if value is not None and str(value).strip()
    }
    if actor in excluded:
        raise ActionCompletionConflict(
            "Completion validation must be independent of the case initiator, action creator, responsible owner and evidence submitter"
        )


def validation_state_for_decision(decision: str) -> str:
    value = str(decision).upper()
    if value == "ACCEPT":
        return "VALIDATED"
    if value == "REJECT":
        return "VALIDATION_REJECTED"
    raise ActionCompletionConflict("Unsupported completion validation decision")


def require_resolution_basis(*, resolution_status: str, completion_validation_status: str,
                             current_action_status: str) -> None:
    status = str(resolution_status).upper()
    validation = str(completion_validation_status).upper()
    action_status = str(current_action_status).upper()
    if status == "RESOLVED" and validation != "VALIDATED":
        raise ActionCompletionConflict(
            "Underlying issue resolution cannot be recorded as RESOLVED before independent completion evidence validation succeeds"
        )
    if status == "RESOLVED" and action_status != "COMPLETED":
        raise ActionCompletionConflict("An action must be owner-reported COMPLETED before its underlying issue can be resolved")
    if status == "NOT_APPLICABLE" and action_status not in {"REJECTED", "REFERRED", "CANCELLED", "COMPLETED"}:
        raise ActionCompletionConflict("NOT_APPLICABLE requires a completed or formally rejected, referred or cancelled action")


__all__ = [
    "ActionCompletionConflict", "validate_completion_submission", "require_independent_validator",
    "validation_state_for_decision", "require_resolution_basis",
]
