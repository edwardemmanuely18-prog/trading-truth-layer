from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.recommendation_actions import ACTION_STATUSES, MANAGEMENT_RESPONSE_DECISIONS


class ActionLifecycleConflict(RuntimeError):
    """A recommendation or corrective-action transition is not permitted."""


ACTION_TRANSITIONS = {
    "OUTSTANDING": frozenset({"IN_PROGRESS", "OVERDUE", "DISPUTED", "ESCALATED", "COMPLETED", "CANCELLED"}),
    "IN_PROGRESS": frozenset({"OUTSTANDING", "OVERDUE", "DISPUTED", "ESCALATED", "COMPLETED", "CANCELLED"}),
    "OVERDUE": frozenset({"OUTSTANDING", "IN_PROGRESS", "DISPUTED", "ESCALATED", "COMPLETED", "CANCELLED"}),
    "DISPUTED": frozenset({"OUTSTANDING", "IN_PROGRESS", "ESCALATED", "COMPLETED", "CANCELLED"}),
    "ESCALATED": frozenset({"OUTSTANDING", "IN_PROGRESS", "DISPUTED", "COMPLETED", "CANCELLED"}),
    "DEFERRED": frozenset({"OUTSTANDING", "CANCELLED"}),
    "REFERRED": frozenset({"OUTSTANDING", "CANCELLED"}),
    "REJECTED": frozenset(),
    "COMPLETED": frozenset(),
    "CANCELLED": frozenset(),
}


def require_recommendation_submission(current_status: str) -> str:
    if str(current_status).upper() != "DRAFT":
        raise ActionLifecycleConflict("Only a DRAFT recommendation can be submitted")
    return "SUBMITTED"


def require_recommendation_revision(*, current_version: int, next_version: int,
                                    current_status: str, has_management_response: bool,
                                    has_action: bool) -> None:
    if int(next_version) != int(current_version) + 1:
        raise ActionLifecycleConflict("Recommendation revisions must advance exactly one version")
    if str(current_status).upper() not in {"DRAFT", "SUBMITTED"}:
        raise ActionLifecycleConflict("Only a draft or submitted recommendation may be revised")
    if has_management_response or has_action:
        raise ActionLifecycleConflict("A recommendation with a management response or action cannot be revised in place; create a controlled new recommendation")


def response_action_status(decision: str) -> str:
    normalized = str(decision).upper()
    mapping = {
        "ACCEPT": "OUTSTANDING",
        "MODIFY": "OUTSTANDING",
        "REJECT": "REJECTED",
        "DEFER": "DEFERRED",
        "REFER": "REFERRED",
    }
    if normalized not in MANAGEMENT_RESPONSE_DECISIONS:
        raise ActionLifecycleConflict("Unsupported management response decision")
    return mapping[normalized]


def validate_action_transition(current_status: str, target_status: str) -> None:
    current = str(current_status).upper()
    target = str(target_status).upper()
    if current not in ACTION_STATUSES or target not in ACTION_STATUSES:
        raise ActionLifecycleConflict("Unknown corrective-action status")
    if target not in ACTION_TRANSITIONS.get(current, frozenset()):
        raise ActionLifecycleConflict(f"Action transition {current} -> {target} is not permitted")


def validate_scope_binding(record: Mapping[str, Any], scope: Mapping[str, Any]) -> None:
    if (str(record.get("scope_version_id") or "") != str(scope.get("scope_version_id") or "")
            or int(record.get("scope_version_number") or 0) != int(scope.get("scope_version_number") or 0)):
        raise ActionLifecycleConflict("This action or recommendation belongs to an older approved scope version and cannot be mutated")


def validate_milestone_updates(plan: Mapping[str, Any], updates: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    milestones = [dict(item) for item in plan.get("milestones", [])]
    by_code = {str(item.get("milestone_code")): item for item in milestones}
    for update in updates:
        code = str(update.get("milestone_code") or "")
        if code not in by_code:
            raise ActionLifecycleConflict(f"Milestone {code} does not belong to this action-plan version")
        item = by_code[code]
        old = str(item.get("status") or "NOT_STARTED").upper()
        new = str(update.get("status") or "").upper()
        allowed = {
            "NOT_STARTED": {"IN_PROGRESS", "BLOCKED", "DEFERRED"},
            "IN_PROGRESS": {"REPORTED_COMPLETE", "BLOCKED", "DEFERRED"},
            "BLOCKED": {"IN_PROGRESS", "DEFERRED"},
            "DEFERRED": {"IN_PROGRESS", "BLOCKED"},
            "REPORTED_COMPLETE": set(),
        }
        if new != old and new not in allowed.get(old, set()):
            raise ActionLifecycleConflict(f"Milestone transition {old} -> {new} is not permitted")
        item["status"] = new
        item["last_progress_note"] = str(update.get("progress_note") or "")
    return milestones


def ensure_deferred_period_elapsed(deferred_until: Any, *, now: datetime | None = None) -> None:
    if deferred_until is None:
        raise ActionLifecycleConflict("A deferred action has no deferred_until timestamp")
    if isinstance(deferred_until, str):
        parsed = datetime.fromisoformat(deferred_until.replace("Z", "+00:00"))
    else:
        parsed = deferred_until
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ActionLifecycleConflict("deferred_until must include a timezone")
    current = now or datetime.now(timezone.utc)
    if current < parsed:
        raise ActionLifecycleConflict("A deferred action cannot be reactivated before its deferral date")


__all__ = [
    "ActionLifecycleConflict", "ACTION_TRANSITIONS", "require_recommendation_submission",
    "require_recommendation_revision", "response_action_status", "validate_action_transition",
    "validate_scope_binding", "validate_milestone_updates", "ensure_deferred_period_elapsed",
]
