from app.services.investigation_center_v2.contracts.assignment import (
    AssignmentValidationError, OPERATIONAL_ROLES, INDEPENDENT_ROLES, validate_role_separation,
)

def validate_assignment_set(existing, new_role: str) -> None:
    validate_role_separation({str(row.get("role") or "").upper() for row in existing}, new_role)

def validate_reviewer_independence(*, actor_id: str, creator_id: str, submitter_id: str | None) -> None:
    if str(actor_id) in {str(creator_id), str(submitter_id or "")}:
        raise AssignmentValidationError("Workplan author or submitter cannot act as its independent reviewer")

def validate_approver_independence(*, actor_id: str, creator_id: str, submitter_id: str | None, reviewer_id: str | None) -> None:
    if str(actor_id) in {str(creator_id), str(submitter_id or ""), str(reviewer_id or "")}:
        raise AssignmentValidationError("Workplan author, submitter or reviewer cannot approve the same workplan")

__all__ = ["validate_assignment_set", "validate_reviewer_independence", "validate_approver_independence"]
