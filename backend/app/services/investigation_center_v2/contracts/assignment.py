from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Mapping

class AssignmentValidationError(ValueError):
    pass

ROLE_ACTIONS = {
    "CASE_LEAD": ("READ", "UPDATE", "TRIAGE", "MANAGE_CASE", "DECLARE_CONFLICT", "READ_ANALYSIS", "MANAGE_ANALYSIS", "READ_REPORTS", "MANAGE_REPORTS"),
    "CASE_MANAGER": ("READ", "UPDATE", "TRIAGE", "MANAGE_CASE", "ASSIGN", "DECLARE_CONFLICT", "READ_ANALYSIS", "MANAGE_ANALYSIS", "READ_REPORTS", "MANAGE_REPORTS"),
    "INVESTIGATOR": ("READ", "UPDATE", "CONTRIBUTE", "DECLARE_CONFLICT", "READ_ANALYSIS", "MANAGE_ANALYSIS", "READ_REPORTS", "MANAGE_REPORTS"),
    "REVIEWER": ("READ", "REVIEW", "DECLARE_CONFLICT", "READ_ANALYSIS", "REVIEW_ANALYSIS", "READ_REPORTS", "REVIEW_REPORTS"),
    # Narrow case responsibility. REVIEW is the configured ceiling only; the
    # policy exposes the dedicated REVIEW_WORKPLAN action and no other review.
    "WORKPLAN_REVIEWER": ("READ", "REVIEW", "DECLARE_CONFLICT"),
    "OBSERVER": ("READ", "READ_REPORTS"),
}

CLEARANCE_RANK = {"INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED": 3}
OPERATIONAL_ROLES = frozenset({"CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"})
INDEPENDENT_ROLES = frozenset({"REVIEWER", "WORKPLAN_REVIEWER", "APPROVER"})

def parse_datetime(value: Any, field: str) -> datetime | None:
    if value is None: return None
    if isinstance(value, str):
        try: value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc: raise AssignmentValidationError(f"{field} must be ISO-8601") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise AssignmentValidationError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)

def normalize_assignment(payload: Mapping[str, Any], case: Mapping[str, Any]) -> dict[str, Any]:
    role = str(payload.get("role") or "").strip().upper()
    if role == "APPROVER": raise AssignmentValidationError("APPROVER must use the IIS-02 authority approver endpoint")
    if role not in ROLE_ACTIONS: raise AssignmentValidationError("Unsupported IIS case assignment role")
    try: user_id = int(payload.get("user_id"))
    except (TypeError, ValueError) as exc: raise AssignmentValidationError("user_id must be a positive internal user ID") from exc
    if user_id <= 0: raise AssignmentValidationError("user_id must be a positive internal user ID")
    reason = str(payload.get("assignment_reason") or "").strip()
    if not 16 <= len(reason) <= 2000: raise AssignmentValidationError("assignment_reason must contain 16 to 2000 characters")
    clearance = str(payload.get("clearance_level") or case.get("case_classification") or "CONFIDENTIAL").upper()
    classification = str(case.get("case_classification") or "CONFIDENTIAL").upper()
    if clearance not in CLEARANCE_RANK: raise AssignmentValidationError("clearance_level must be INTERNAL, CONFIDENTIAL or RESTRICTED")
    if CLEARANCE_RANK[clearance] < CLEARANCE_RANK.get(classification, 99): raise AssignmentValidationError("assignment clearance is below case classification")
    effective_at = parse_datetime(payload.get("effective_at"), "effective_at") or datetime.now(timezone.utc)
    expires_at = parse_datetime(payload.get("expires_at"), "expires_at")
    if expires_at is not None and expires_at <= effective_at: raise AssignmentValidationError("expires_at must be later than effective_at")
    return {"user_id": user_id, "role": role, "actions": list(ROLE_ACTIONS[role]), "clearance_level": clearance,
            "assignment_reason": reason, "effective_at": effective_at, "expires_at": expires_at}

def validate_role_separation(existing_roles: set[str], new_role: str) -> None:
    role, existing = str(new_role).upper(), {str(v).upper() for v in existing_roles}
    reviewer_roles = {"REVIEWER", "WORKPLAN_REVIEWER"}
    if role in OPERATIONAL_ROLES and existing.intersection(INDEPENDENT_ROLES):
        raise AssignmentValidationError("Operational and independent reviewer/approver roles cannot be combined")
    if role in reviewer_roles and existing.intersection(OPERATIONAL_ROLES | {"APPROVER"}):
        raise AssignmentValidationError("Reviewer cannot hold operational or approver assignment on the same case")
    if role in reviewer_roles and existing.intersection(reviewer_roles):
        raise AssignmentValidationError("A principal cannot hold multiple independent reviewer assignments on the same case")
    if role == "OBSERVER" and "APPROVER" in existing:
        raise AssignmentValidationError("Approver cannot receive an additional observer assignment")
    if role == "CASE_LEAD" and "CASE_LEAD" in existing:
        raise AssignmentValidationError("A case can have only one active CASE_LEAD")

def normalize_conflict(payload: Mapping[str, Any]) -> dict[str, str]:
    conflict_type = str(payload.get("conflict_type") or "").strip().upper()
    declaration = str(payload.get("declaration") or "").strip()
    if not conflict_type or len(conflict_type) > 64: raise AssignmentValidationError("conflict_type is required and must not exceed 64 characters")
    if not 16 <= len(declaration) <= 5000: raise AssignmentValidationError("conflict declaration must contain 16 to 5000 characters")
    return {"conflict_type": conflict_type, "declaration": declaration}

__all__ = ["AssignmentValidationError", "ROLE_ACTIONS", "CLEARANCE_RANK", "OPERATIONAL_ROLES", "INDEPENDENT_ROLES", "normalize_assignment", "validate_role_separation", "normalize_conflict", "parse_datetime"]
