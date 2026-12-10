from __future__ import annotations

from typing import Any, Mapping


class FindingReviewConflict(RuntimeError):
    """A finding/conclusion review or approval transition is not permitted."""


_REVIEW_TARGET = {
    "RECOMMEND": "UNDER_REVIEW",
    "CHALLENGE": "DRAFT",
    "RETURN_FOR_REVISION": "DRAFT",
}
_APPROVAL_TARGET = {
    "APPROVE": "APPROVED",
    "RETURN_FOR_REVISION": "DRAFT",
    "DECLINE_APPROVAL": "DRAFT",
}


def review_target_status(current: str, decision: str) -> str:
    state = str(current or "").upper().strip()
    action = str(decision or "").upper().strip()
    if state != "UNDER_REVIEW":
        raise FindingReviewConflict("Independent review requires an UNDER_REVIEW finding/conclusion version")
    try:
        return _REVIEW_TARGET[action]
    except KeyError as exc:
        raise FindingReviewConflict("Unsupported independent review decision") from exc


def approval_target_status(current: str, decision: str, latest_review: Mapping[str, Any] | None) -> str:
    state = str(current or "").upper().strip()
    action = str(decision or "").upper().strip()
    if state != "UNDER_REVIEW":
        raise FindingReviewConflict("Final approval requires an UNDER_REVIEW finding/conclusion version")
    if not isinstance(latest_review, Mapping) or str(latest_review.get("review_decision") or "").upper() != "RECOMMEND":
        raise FindingReviewConflict("The latest independent review must recommend approval before a final decision")
    try:
        return _APPROVAL_TARGET[action]
    except KeyError as exc:
        raise FindingReviewConflict("Unsupported final approval decision") from exc


def validate_reviewer_separation(*, actor_id: str, creator_id: str, submitter_id: str | None,
                                 initiator_id: str | None) -> None:
    actor = str(actor_id)
    prohibited = {str(creator_id), str(submitter_id or ""), str(initiator_id or "")}
    prohibited.discard("")
    if actor in prohibited:
        raise FindingReviewConflict("Finding/conclusion author, submitter or case initiator cannot perform independent review")


def validate_approver_separation(*, actor_id: str, creator_id: str, submitter_id: str | None,
                                 initiator_id: str | None, reviewer_id: str) -> None:
    actor = str(actor_id)
    prohibited = {str(creator_id), str(submitter_id or ""), str(initiator_id or ""), str(reviewer_id)}
    prohibited.discard("")
    if actor in prohibited:
        raise FindingReviewConflict("Approver must be independent of the author, submitter, case initiator and reviewer")


def require_reviewer_assignment(access: Mapping[str, Any]) -> str:
    if str(access.get("role") or "").upper() != "REVIEWER":
        raise FindingReviewConflict("Independent review requires an active REVIEWER case assignment")
    assignment_id = str(access.get("assignment_id") or "").strip()
    if not assignment_id:
        raise FindingReviewConflict("Reviewer authorization did not resolve an assignment identity")
    return assignment_id


def require_approver_assignment(access: Mapping[str, Any]) -> str:
    if str(access.get("role") or "").upper() != "APPROVER":
        raise FindingReviewConflict("Final decision requires an active APPROVER case assignment")
    assignment_id = str(access.get("assignment_id") or "").strip()
    if not assignment_id:
        raise FindingReviewConflict("Approver authorization did not resolve an assignment identity")
    return assignment_id


__all__ = [
    "FindingReviewConflict", "review_target_status", "approval_target_status",
    "validate_reviewer_separation", "validate_approver_separation",
    "require_reviewer_assignment", "require_approver_assignment",
]
