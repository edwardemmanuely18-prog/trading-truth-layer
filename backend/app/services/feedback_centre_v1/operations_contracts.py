"""Pure workflow and link contracts for Feedback Centre internal operations."""
from __future__ import annotations

from urllib.parse import urlsplit


ALLOWED_WORKFLOW_TRANSITIONS: dict[str, frozenset[str]] = {
    "RECEIVED": frozenset({"TRIAGE", "DUPLICATE"}),
    "TRIAGE": frozenset({"UNDER_REVIEW", "INVESTIGATION", "AWAITING_SUBMITTER", "RESOLVED", "DUPLICATE"}),
    "UNDER_REVIEW": frozenset({"INVESTIGATION", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"}),
    "INVESTIGATION": frozenset({"UNDER_REVIEW", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"}),
    "AWAITING_SUBMITTER": frozenset({"UNDER_REVIEW", "INVESTIGATION", "ACTION_TRACKING", "RESOLVED", "DUPLICATE"}),
    "ACTION_TRACKING": frozenset({"INVESTIGATION", "RESOLVED", "DUPLICATE"}),
    "RESOLVED": frozenset({"UNDER_REVIEW", "CLOSED"}),
    "DUPLICATE": frozenset({"CLOSED"}),
    "CLOSED": frozenset(),
}


CUSTOMER_STATUS_BY_WORKFLOW: dict[str, tuple[str, str]] = {
    "RECEIVED": ("Received", "Your feedback has been received."),
    "TRIAGE": ("Under review", "The TTL team is reviewing your feedback."),
    "UNDER_REVIEW": ("Under review", "The TTL team is reviewing your feedback."),
    "INVESTIGATION": ("Investigating", "The TTL team is investigating your feedback."),
    "AWAITING_SUBMITTER": ("Action needed", "The TTL team needs more information from you."),
    "ACTION_TRACKING": ("Planned", "The TTL team is tracking follow-up work."),
    "RESOLVED": ("Resolved", "The TTL team has completed work on this feedback."),
    "DUPLICATE": ("Closed", "This feedback item has been linked to an existing report."),
    "CLOSED": ("Closed", "This feedback item is closed."),
}


def validate_feedback_workflow_transition(current_status: str, target_status: str) -> None:
    allowed = ALLOWED_WORKFLOW_TRANSITIONS.get(current_status)
    if allowed is None or target_status not in allowed:
        raise ValueError("FEEDBACK_WORKFLOW_TRANSITION_NOT_ALLOWED")


def customer_status_for_workflow(target_status: str) -> tuple[str, str]:
    try:
        return CUSTOMER_STATUS_BY_WORKFLOW[target_status]
    except KeyError as exc:
        raise ValueError("FEEDBACK_WORKFLOW_STATUS_UNSUPPORTED") from exc


def validate_feedback_target_uri(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    parsed = urlsplit(normalized)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("FEEDBACK_LINK_URI_MUST_BE_HTTPS_WITHOUT_CREDENTIALS")
    if len(normalized) > 2048:
        raise ValueError("FEEDBACK_LINK_URI_TOO_LONG")
    return normalized
