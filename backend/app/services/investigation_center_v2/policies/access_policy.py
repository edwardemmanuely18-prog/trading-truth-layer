from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.domain.case import CASE_CLASSIFICATION_RANK
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.investigation_center_v2.commercial_access import (
    require_iis_case_action_entitlements,
)


class CaseAccessDenied(PermissionError):
    """A case-policy denial with safe, actionable context for the IIS client."""

    def __init__(
        self,
        message: str,
        *,
        reason_code: str = "IIS_CASE_ACCESS_DENIED",
        action: str | None = None,
        audit_recorded: bool = False,
    ) -> None:
        super().__init__(message)
        self.reason_code = str(reason_code or "IIS_CASE_ACCESS_DENIED").upper()
        self.action = str(action or "").upper() or None
        self.audit_recorded = bool(audit_recorded)

    def to_api_detail(self) -> dict[str, Any]:
        guidance = _case_access_denial_guidance(self.reason_code, self.action)
        return {
            "code": "iis_case_access_denied",
            "message": guidance["message"],
            "reason_code": self.reason_code,
            "action": self.action,
            "required_actor": guidance["required_actor"],
            "next_step": guidance["next_step"],
            "changes_applied": False,
            "audit_recorded": self.audit_recorded,
        }


def _case_access_denial_guidance(reason_code: str, action: str | None) -> dict[str, str]:
    """Translate policy reason codes into safe, role-aware remediation guidance."""
    normalized_reason = str(reason_code or "").upper()
    normalized_action = str(action or "").upper()

    required_actor_by_action = {
        "VERIFY_PRESERVATION": "An independent Reviewer (REVIEWER) assigned to this case",
        "APPROVE_DERIVED_EVIDENCE": "An independent Reviewer (REVIEWER) assigned to this case",
        "REVIEW": "An eligible independent Reviewer (REVIEWER) assigned to this case",
        "REVIEW_WORKPLAN": "An eligible Reviewer or Workplan Reviewer assigned to this case",
        "REVIEW_CONFLICT": "An eligible Reviewer or Workplan Reviewer assigned to this case",
        "REVIEW_TEMPORAL": "An eligible independent Reviewer (REVIEWER) assigned to this case",
        "REVIEW_ANALYSIS": "An eligible independent Reviewer (REVIEWER) assigned to this case",
        "REVIEW_REPORTS": "An eligible independent Reviewer (REVIEWER) assigned to this case",
        "VALIDATE_ACTION_COMPLETION": "An eligible independent Reviewer (REVIEWER) assigned to this case",
        "ASSESS_ISSUE_RESOLUTION": "An eligible independent Reviewer (REVIEWER) assigned to this case",
        "APPROVE": "The designated Approver with an active case-scoped approval grant",
        "APPROVE_REPORTS": "The designated Approver with an active case-scoped approval grant",
        "PRESERVE_EVIDENCE": "A Case Lead or Case Manager with the required case-scoped authority",
        "MANAGE_DERIVED_EVIDENCE": "A Case Lead or Case Manager with the required case-scoped authority",
        "COMMENCE_INVESTIGATION": "The assigned Case Manager for this exact investigation",
    }
    required_actor = required_actor_by_action.get(
        normalized_action,
        "An authorized case assignee with the required role, clearance and case scope",
    )

    if normalized_reason == "ACCESS_PURPOSE_TOO_SHORT":
        return {
            "message": "The access purpose must contain at least 8 characters before this IIS request can proceed.",
            "required_actor": "You, the current authenticated user",
            "next_step": "Enter and apply a specific need-to-know purpose of at least 8 characters. For RESTRICTED cases, the purpose must contain at least 16 characters. The purpose does not replace a case assignment.",
        }
    if normalized_reason == "NO_ACTIVE_CASE_ASSIGNMENT":
        return {
            "message": "No active IIS case assignment was found for your account on this investigation.",
            "required_actor": "An authorized Case Manager to arrange or restore your case assignment",
            "next_step": "Ask the Case Manager to review your assignment for this exact investigation, including role, action grant, clearance and case boundary. Retry only after the assignment is active.",
        }
    if normalized_reason == "ROLE_CLEARANCE_OR_SCOPE_NOT_PERMITTED":
        return {
            "message": "Your current IIS case assignment does not satisfy the role, action, classification-clearance or case-scope requirements for this operation.",
            "required_actor": required_actor,
            "next_step": "Ask the Case Manager to review whether your active case assignment grants the required action, sufficient classification clearance and the correct investigation scope. Workspace ownership or membership alone does not grant this case action.",
        }
    if normalized_reason == "SEPARATION_OF_DUTIES_VIOLATION":
        if normalized_action == "VERIFY_PRESERVATION":
            required_actor = "A different independent Reviewer (REVIEWER) who is not the case initiator and holds no incompatible operational assignment"
        return {
            "message": "Your current account is recorded as the case initiator or holds an incompatible operational case assignment. Separation of duties blocks this review action.",
            "required_actor": required_actor,
            "next_step": "This operation is protected by separation of duties. The case initiator and incompatible operational assignees cannot complete it. Ask the Case Manager to arrange an eligible independent reviewer; do not retry with the same account.",
        }
    if normalized_reason == "ACTIVE_CONFLICT_REQUIRES_RECUSAL":
        return {
            "message": "An active IIS conflict or recusal restriction prevents this account from performing the requested operation.",
            "required_actor": "A different eligible case assignee with no active conflict or recusal restriction",
            "next_step": "Follow the IIS conflict declaration and recusal process. The restricted actor must not perform this operation; ask the Case Manager to arrange an eligible alternate where required.",
        }
    if normalized_reason == "RESTRICTED_CASE_REQUIRES_DETAILED_PURPOSE":
        return {
            "message": "The applied access purpose does not meet the minimum detail required for this RESTRICTED investigation.",
            "required_actor": "You, the current authenticated user",
            "next_step": "Update and apply a specific need-to-know justification containing at least 16 characters. Do not broaden the purpose beyond the actual investigation task or use it to bypass case-access controls.",
        }
    if normalized_reason in {
        "CASE_UNAVAILABLE_DURING_ACCESS_REVALIDATION",
        "ASSIGNMENT_CHANGED_DURING_ACCESS_REVALIDATION",
    }:
        return {
            "message": "The case or assignment changed while IIS was revalidating access. The protected operation was stopped before applying a change.",
            "required_actor": "The authorized Case Manager or IIS access administrator",
            "next_step": "Refresh the case view and ask the Case Manager to confirm that the case and assignment remain active and unchanged. Retry only after the access state has been confirmed.",
        }

    return {
        "message": "The IIS case-access policy denied this operation because its authorization requirements were not satisfied.",
        "required_actor": required_actor,
        "next_step": "Ask the authorized Case Manager or workspace Authorization administrator to review the applicable IIS case assignment and authorization requirements. Do not switch workspaces or change the access purpose to bypass the denial.",
    }


_ROLE_ACTIONS = {
    "CASE_LEAD": frozenset({"READ", "UPDATE", "TRIAGE", "MANAGE_CASE", "DECLARE_CONFLICT",
                             "MANAGE_EVIDENCE", "LINK_EVIDENCE", "COORDINATE_EVIDENCE",
                             "PRESERVE_EVIDENCE", "MANAGE_DERIVED_EVIDENCE", "READ_TEMPORAL", "MANAGE_TEMPORAL", "RECONSTRUCT_TEMPORAL", "READ_ANALYSIS", "MANAGE_ANALYSIS", "MANAGE_ACTIONS", "SUBMIT_ACTION_EVIDENCE", "READ_REPORTS", "MANAGE_REPORTS"}),
    "CASE_MANAGER": frozenset({"READ", "UPDATE", "TRIAGE", "MANAGE_CASE", "ASSIGN", "DECLARE_CONFLICT",
                                "COMMENCE_INVESTIGATION",
                                "MANAGE_EVIDENCE", "LINK_EVIDENCE", "COORDINATE_EVIDENCE",
                                "PRESERVE_EVIDENCE", "MANAGE_DERIVED_EVIDENCE", "READ_TEMPORAL", "MANAGE_TEMPORAL", "RECONSTRUCT_TEMPORAL", "READ_ANALYSIS", "MANAGE_ANALYSIS", "MANAGE_ACTIONS", "RESPOND_ACTIONS", "SUBMIT_ACTION_EVIDENCE", "READ_REPORTS", "MANAGE_REPORTS"}),
    "INVESTIGATOR": frozenset({"READ", "UPDATE", "CONTRIBUTE", "DECLARE_CONFLICT",
                               "MANAGE_EVIDENCE", "LINK_EVIDENCE", "COORDINATE_EVIDENCE", "READ_TEMPORAL", "MANAGE_TEMPORAL", "RECONSTRUCT_TEMPORAL", "READ_ANALYSIS", "MANAGE_ANALYSIS", "MANAGE_ACTIONS", "SUBMIT_ACTION_EVIDENCE", "READ_REPORTS", "MANAGE_REPORTS"}),
    "REVIEWER": frozenset({"READ", "REVIEW", "REVIEW_WORKPLAN", "REVIEW_CONFLICT", "DECLARE_CONFLICT", "VERIFY_PRESERVATION", "APPROVE_DERIVED_EVIDENCE", "READ_TEMPORAL", "REVIEW_TEMPORAL", "READ_ANALYSIS", "REVIEW_ANALYSIS", "VALIDATE_ACTION_COMPLETION", "ASSESS_ISSUE_RESOLUTION", "READ_REPORTS", "REVIEW_REPORTS"}),
    # Workplan Reviewers have one additional, narrowly scoped governance duty:
    # independent conflict review. This does not confer general REVIEW or any
    # evidence, temporal, analysis, action or report review authority.
    "WORKPLAN_REVIEWER": frozenset({"READ", "REVIEW_WORKPLAN", "REVIEW_CONFLICT", "DECLARE_CONFLICT"}),
    "APPROVER": frozenset({"READ", "APPROVE", "DECLARE_CONFLICT", "READ_REPORTS", "APPROVE_REPORTS"}),
    "OBSERVER": frozenset({"READ", "READ_TEMPORAL", "READ_REPORTS"}),
}

_ACTION_CEILINGS = {
    "MANAGE_EVIDENCE": "UPDATE",
    "LINK_EVIDENCE": "UPDATE",
    "COORDINATE_EVIDENCE": "UPDATE",
    "PRESERVE_EVIDENCE": "MANAGE_CASE",
    "MANAGE_DERIVED_EVIDENCE": "MANAGE_CASE",
    "VERIFY_PRESERVATION": "REVIEW",
    "APPROVE_DERIVED_EVIDENCE": "REVIEW",
    "READ_TEMPORAL": "READ",
    "MANAGE_TEMPORAL": "UPDATE",
    "RECONSTRUCT_TEMPORAL": "UPDATE",
    "REVIEW_TEMPORAL": "REVIEW",
    "READ_ANALYSIS": "READ",
    "MANAGE_ANALYSIS": "UPDATE",
    "REVIEW_ANALYSIS": "REVIEW",
    "MANAGE_ACTIONS": "UPDATE",
    "RESPOND_ACTIONS": "UPDATE",
    "SUBMIT_ACTION_EVIDENCE": "UPDATE",
    "VALIDATE_ACTION_COMPLETION": "REVIEW",
    "ASSESS_ISSUE_RESOLUTION": "REVIEW",
    "READ_REPORTS": "READ",
    "MANAGE_REPORTS": "UPDATE",
    "REVIEW_REPORTS": "REVIEW",
    "COMMENCE_INVESTIGATION": "MANAGE_CASE",
    "REVIEW_WORKPLAN": "REVIEW",
    "REVIEW_CONFLICT": "REVIEW",
    "APPROVE_REPORTS": "APPROVE",
}


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _json_list(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    return [str(item).upper() for item in value]


def assignment_scope_matches(assignment_boundary: Any, case: Mapping[str, Any]) -> bool:
    """Fail closed unless the assignment explicitly matches the case boundary."""
    boundary = _json_object(assignment_boundary)
    if not boundary:
        return False

    case_subject = _json_object(case.get("subject_reference_json"))
    assigned_subject = boundary.get("subject_reference")
    if not isinstance(assigned_subject, Mapping) or dict(assigned_subject) != case_subject:
        return False
    # A mapping that merely exists is not a meaningful scope boundary. Require
    # the neutral canonical subject discriminator and identifier on both sides.
    for subject in (assigned_subject, case_subject):
        subject_type = subject.get("type")
        subject_id = subject.get("id")
        if not isinstance(subject_type, str) or not subject_type.strip():
            return False
        if not isinstance(subject_id, str) or not subject_id.strip():
            return False

    if boundary.get("claim_id") != (int(case["claim_id"]) if case.get("claim_id") is not None else None):
        return False
    if boundary.get("claim_version") != (int(case["version_number"]) if case.get("version_number") is not None else None):
        return False
    return True


def assignment_allows(assignment: Mapping[str, Any], case: Mapping[str, Any], action: str) -> bool:
    role = str(assignment.get("role") or "").upper()
    role_actions = _ROLE_ACTIONS.get(role, frozenset())
    configured_actions = set(_json_list(assignment.get("actions_json")))
    # A specialist action may be authorized by its role-specific capability,
    # but remains bounded by the action ceiling granted at assignment time.
    ceiling = _ACTION_CEILINGS.get(action, action)
    if action not in role_actions or ceiling not in configured_actions:
        return False

    case_classification = str(case.get("case_classification") or "CONFIDENTIAL").upper()
    assignment_clearance = str(assignment.get("clearance_level") or "INTERNAL").upper()
    if CASE_CLASSIFICATION_RANK.get(assignment_clearance, 0) < CASE_CLASSIFICATION_RANK.get(case_classification, 99):
        return False

    return assignment_scope_matches(assignment.get("access_boundary_json"), case)


_READ_ONLY_CASE_ACTIONS = frozenset({
    "READ",
    "READ_TEMPORAL",
    "READ_ANALYSIS",
    "READ_REPORTS",
})


def _evaluate_case_access(
    db,
    *,
    case: Mapping[str, Any],
    workspace_id: int,
    investigation_id: str,
    principal_id: str,
    action: str,
    purpose: str,
    lock_assignments: bool = False,
) -> tuple[dict[str, Any] | None, str]:
    """Evaluate current case grants; optionally lock every relevant assignment row.

    ``lock_assignments`` is used only after the parent case row has been locked.
    That lock order is shared by the IIS assignment/revocation services.
    """
    assignment_sql = """
        SELECT assignment_id, role, actions_json, clearance_level, access_boundary_json
        FROM ttl_iis_case_access_v2
        WHERE workspace_id=:workspace_id
          AND investigation_id=:investigation_id
          AND principal_type='INTERNAL_USER'
          AND principal_id=:principal_id
          AND revoked_at IS NULL
          AND effective_at <= NOW()
          AND (expires_at IS NULL OR expires_at > NOW())
        ORDER BY assigned_at DESC
    """
    if lock_assignments:
        assignment_sql += " FOR SHARE"
    assignments = db.execute(
        text(assignment_sql),
        {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "principal_id": str(principal_id),
        },
    ).mappings().all()

    permitted_assignment = next(
        (dict(item) for item in assignments if assignment_allows(item, case, action)),
        None,
    )
    permitted = permitted_assignment is not None
    if not assignments:
        reason = "NO_ACTIVE_CASE_ASSIGNMENT"
    elif not permitted:
        reason = "ROLE_CLEARANCE_OR_SCOPE_NOT_PERMITTED"
    else:
        reason = "ALLOW"

    conflict_sql = """
        SELECT conflict_id, conflict_status
        FROM ttl_iis_case_conflicts_v2
        WHERE workspace_id=:workspace_id
          AND investigation_id=:investigation_id
          AND principal_type='INTERNAL_USER'
          AND principal_id=:principal_id
          AND conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
    """
    if lock_assignments:
        conflict_sql += " FOR SHARE"
    conflicts = db.execute(
        text(conflict_sql),
        {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "principal_id": str(principal_id),
        },
    ).mappings().all()
    if conflicts and action != "DECLARE_CONFLICT":
        permitted = False
        reason = "ACTIVE_CONFLICT_REQUIRES_RECUSAL"

    if action in {
        "REVIEW", "REVIEW_WORKPLAN", "REVIEW_CONFLICT", "APPROVE", "VERIFY_PRESERVATION",
        "APPROVE_DERIVED_EVIDENCE", "REVIEW_ANALYSIS",
        "VALIDATE_ACTION_COMPLETION", "ASSESS_ISSUE_RESOLUTION",
        "REVIEW_REPORTS", "APPROVE_REPORTS",
    }:
        if str(case.get("initiated_by_user_id") or "") == str(principal_id):
            permitted = False
            reason = "SEPARATION_OF_DUTIES_VIOLATION"
        else:
            incompatible_roles = ("CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR")
            if action in {"APPROVE", "APPROVE_REPORTS"}:
                incompatible_roles = incompatible_roles + ("REVIEWER", "WORKPLAN_REVIEWER")
            elif action in {"REVIEW_WORKPLAN", "REVIEW_CONFLICT"}:
                incompatible_roles = incompatible_roles + ("APPROVER",)
            elif action in {
                "VERIFY_PRESERVATION", "APPROVE_DERIVED_EVIDENCE",
                "VALIDATE_ACTION_COMPLETION", "ASSESS_ISSUE_RESOLUTION", "REVIEW_REPORTS",
            }:
                incompatible_roles = incompatible_roles + ("APPROVER",)
            operational_assignment = any(
                str(item.get("role") or "").upper() in incompatible_roles
                for item in assignments
            )
            if operational_assignment:
                permitted = False
                reason = "SEPARATION_OF_DUTIES_VIOLATION"

    case_classification = str(case.get("case_classification") or "CONFIDENTIAL").upper()
    if case_classification == "RESTRICTED" and len(purpose) < 16:
        permitted = False
        reason = "RESTRICTED_CASE_REQUIRES_DETAILED_PURPOSE"

    return permitted_assignment if permitted else None, reason


def _record_access_decision(
    db,
    *,
    workspace_id: int,
    investigation_id: str,
    principal_id: str,
    action: str,
    purpose: str,
    permitted: bool,
    reason: str,
) -> None:
    db.execute(
        text("""
            INSERT INTO ttl_iis_access_decisions_v2
                (decision_id, workspace_id, investigation_id, principal_type,
                 principal_id, action, access_purpose, permitted, decision_reason, decided_at)
            VALUES
                (:decision_id, :workspace_id, :investigation_id, 'INTERNAL_USER',
                 :principal_id, :action, :purpose, :permitted, :reason, :decided_at)
        """),
        {
            "decision_id": f"iis-access:{uuid4()}",
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "principal_id": str(principal_id),
            "action": action,
            "purpose": purpose,
            "permitted": permitted,
            "reason": reason,
            "decided_at": datetime.now(timezone.utc),
        },
    )


def case_action_is_permitted(
    db,
    *,
    workspace_id: int,
    investigation_id: str,
    principal_id: str,
    action: str,
    purpose: str,
) -> bool:
    """Return a non-authoritative eligibility hint for UI capability projection.

    This function does not write an access-decision record or acquire locks.
    It must never protect a mutation. Every protected operation must still call
    ``require_case_access`` so its decision is audited and revalidated under
    the case/assignment lock protocol.
    """
    action = str(action or "").upper().strip()
    purpose = str(purpose or "").strip()
    if not action or len(purpose) < 8:
        return False

    case = db.execute(
        text("""
            SELECT investigation_id, workspace_id, claim_id, version_number,
                   case_classification, initiated_by_user_id, subject_reference_json
            FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """),
        {"workspace_id": workspace_id, "investigation_id": investigation_id},
    ).mappings().first()
    if case is None:
        return False

    assignment, _reason = _evaluate_case_access(
        db,
        case=dict(case),
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        principal_id=str(principal_id),
        action=action,
        purpose=purpose,
    )
    return assignment is not None


def require_case_access(
    db,
    *,
    workspace_id: int,
    investigation_id: str,
    principal_id: str,
    action: str,
    purpose: str,
) -> dict[str, Any]:
    """Enforce IIS case access and bind it to the subsequent request transaction.

    The initial allow/deny decision is committed independently so denied attempts
    remain auditable. For an allow, the function then locks the parent case row,
    re-reads and locks the principal's active assignments, and re-evaluates the
    exact case boundary. The lock remains held until the caller's transaction
    completes. IIS assignment/revocation workflows lock the same case row before
    changing assignments, so a concurrent revocation either completes before
    revalidation (and this request is denied) or waits until the protected
    operation finishes.

    This closes the check/commit/use window without committing the caller's
    subsequent domain mutation or event. Read actions take a shared case lock;
    mutating/review/approval actions take an exclusive case lock.
    """
    action = str(action).upper().strip()
    purpose = str(purpose or "").strip()
    if len(purpose) < 8:
        raise CaseAccessDenied("A specific access purpose of at least 8 characters is required", reason_code="ACCESS_PURPOSE_TOO_SHORT", action=action)

    case = db.execute(
        text("""
            SELECT investigation_id, workspace_id, claim_id, version_number,
                   case_classification, initiated_by_user_id, subject_reference_json
            FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """),
        {"workspace_id": workspace_id, "investigation_id": investigation_id},
    ).mappings().first()
    if case is None:
        raise KeyError("Investigation not found")
    case = dict(case)

    permitted_assignment, reason = _evaluate_case_access(
        db,
        case=case,
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        principal_id=str(principal_id),
        action=action,
        purpose=purpose,
    )
    initially_permitted = permitted_assignment is not None
    if not initially_permitted:
        _record_access_decision(
            db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=str(principal_id),
            action=action,
            purpose=purpose,
            permitted=False,
            reason=reason,
        )
        db.commit()
        raise CaseAccessDenied("IIS case access denied", reason_code=reason, action=action, audit_recorded=True)

    # Check the workspace's commercial grants only after the actor's current
    # case assignment, clearance, scope, conflict and separation-of-duties
    # rules have passed. An entitlement never grants case access.
    try:
        require_iis_case_action_entitlements(
            db,
            workspace_id=workspace_id,
            action=action,
        )
    except EntitlementError as exc:
        _record_access_decision(
            db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=str(principal_id),
            action=action,
            purpose=purpose,
            permitted=False,
            reason=f"COMMERCIAL_ENTITLEMENT_DENIED:{exc.code}",
        )
        db.commit()
        raise

    _record_access_decision(
        db,
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        principal_id=str(principal_id),
        action=action,
        purpose=purpose,
        permitted=True,
        reason="ALLOW",
    )
    db.commit()

    # Revalidate after the audit decision commit. Assignment/revocation services
    # acquire this parent-row lock before modifying ttl_iis_case_access_v2.
    lock_clause = "FOR SHARE" if action in _READ_ONLY_CASE_ACTIONS else "FOR UPDATE"
    locked_case = db.execute(
        text(f"""
            SELECT investigation_id, workspace_id, claim_id, version_number,
                   case_classification, initiated_by_user_id, subject_reference_json
            FROM ttl_investigation_cases_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            {lock_clause}
        """),
        {"workspace_id": workspace_id, "investigation_id": investigation_id},
    ).mappings().first()
    if locked_case is None:
        denial_reason = "CASE_UNAVAILABLE_DURING_ACCESS_REVALIDATION"
        _record_access_decision(
            db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(principal_id), action=action, purpose=purpose,
            permitted=False, reason=denial_reason,
        )
        db.commit()
        raise CaseAccessDenied("IIS case access changed before the operation could begin", reason_code=denial_reason, action=action, audit_recorded=True)

    current_assignment, current_reason = _evaluate_case_access(
        db,
        case=dict(locked_case),
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        principal_id=str(principal_id),
        action=action,
        purpose=purpose,
        lock_assignments=True,
    )
    if current_assignment is None or str(current_assignment["assignment_id"]) != str(permitted_assignment["assignment_id"]):
        denial_reason = (
            current_reason
            if current_assignment is None
            else "ASSIGNMENT_CHANGED_DURING_ACCESS_REVALIDATION"
        )
        _record_access_decision(
            db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(principal_id), action=action, purpose=purpose,
            permitted=False, reason=denial_reason,
        )
        db.commit()
        raise CaseAccessDenied("IIS case access changed before the operation could begin", reason_code=denial_reason, action=action, audit_recorded=True)

    return {
        "assignment_id": current_assignment["assignment_id"],
        "role": current_assignment["role"],
        "action": action,
        "purpose": purpose,
    }


__all__ = [
    "CaseAccessDenied",
    "assignment_allows",
    "case_action_is_permitted",
    "assignment_scope_matches",
    "require_case_access",
]
