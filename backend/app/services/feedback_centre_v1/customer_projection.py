"""Customer-safe Feedback Centre response projections.

Kept free of application/model imports so the projection's privacy contract can
be unit tested without loading the complete backend settings/runtime graph.
"""
from __future__ import annotations

from typing import Any


def _customer_timeline_event(event: Any) -> dict[str, Any] | None:
    if event.visibility_class != "CUSTOMER_VISIBLE":
        return None
    if event.event_code not in {"SUBMITTED", "WITHDRAWAL_REQUESTED", "STATUS_UPDATED", "RESOLVED", "CLOSED", "DECISION_PUBLISHED"}:
        return None
    return {
        "event_id": event.event_id,
        "event_code": event.event_code,
        "occurred_at": event.occurred_at,
    }


def _customer_item(
    item: Any,
    messages: list[Any] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    timeline_events: list[Any] | None = None,
) -> dict[str, Any]:
    # Deliberately omit internal severity, priority, assignment, safe context,
    # internal status, internal messages, storage keys, staff identities and AI.
    return {
        "feedback_id": item.feedback_id,
        "workspace_id": item.workspace_id,
        "public_reference": item.public_reference,
        "feedback_type_code": item.feedback_type_code,
        "sentiment_code": item.sentiment_code,
        "form_version": item.form_version,
        "form_answers": item.form_answers_json or {},
        "product_area_code": item.product_area_code,
        "title": item.title,
        "description": item.description,
        "expected_outcome": item.expected_outcome,
        "actual_outcome": item.actual_outcome,
        "reproduction_steps": item.reproduction_steps,
        "frequency_code": item.frequency_code,
        "user_impact": item.user_impact,
        "visibility": item.visibility,
        "customer_status_label": item.customer_status_label,
        "customer_status_summary": item.customer_status_summary,
        # Expose only the permitted customer action, never the internal workflow status.
        "customer_reply_allowed": item.workflow_status not in {"RESOLVED", "CLOSED"},
        "customer_decision_code": item.customer_decision_code if item.decision_visibility != "HIDDEN" else None,
        "customer_decision_rationale": item.customer_decision_rationale if item.decision_visibility in {"SUMMARY_ONLY", "FULL_APPROVED"} else None,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "row_version": item.row_version,
        "attachments": attachments or [],
        "messages": [
            {
                "message_id": message.message_id,
                "author_kind": message.author_kind,
                "body_text": message.body_text,
                "created_at": message.created_at,
            }
            for message in (messages or [])
            if message.visibility_class == "CUSTOMER_VISIBLE"
        ],
        "timeline_events": [
            safe_event
            for event in (timeline_events or [])
            if (safe_event := _customer_timeline_event(event)) is not None
        ],
    }



