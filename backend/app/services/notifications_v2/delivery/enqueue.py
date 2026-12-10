from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import context_values


_ENQUEUE_SQL = text(
    """
    SELECT result_code, notification_id, email_delivery_id
    FROM public.ttl_notifications_enqueue_recipient_v2(
        :workspace_id,
        CAST(:receipt_id AS uuid),
        :recipient_user_id,
        :template_key,
        :title_text,
        :summary_text
    )
    """
)


@dataclass(frozen=True, slots=True)
class EnqueueResult:
    result_code: str
    notification_id: UUID | None
    email_delivery_id: UUID | None


def enqueue_recipient_notification(
    db: Session,
    *,
    workspace_id: int,
    receipt_id: UUID,
    recipient_user_id: int,
    template_key: str,
    title_text: str,
    summary_text: str,
) -> EnqueueResult:
    """Create one recipient copy under an already verified workspace request scope.

    Recipient identity/role eligibility must be resolved by the calling source adapter
    through Authorization V2 before invoking this helper. The database function adds
    active-membership, workspace-policy, self-context and preference enforcement.
    """
    scope = context_values(db)
    if scope.get("workspace_id") != str(int(workspace_id)) or not scope.get("user_id"):
        raise RuntimeError("NOTIFICATIONS_VERIFIED_WORKSPACE_SCOPE_REQUIRED")
    if not isinstance(receipt_id, UUID):
        raise ValueError("NOTIFICATIONS_RECEIPT_ID_MUST_BE_UUID")
    if isinstance(recipient_user_id, bool) or int(recipient_user_id) <= 0:
        raise ValueError("NOTIFICATIONS_RECIPIENT_ID_INVALID")
    if template_key != "workspace_notice_v1":
        raise ValueError("NOTIFICATIONS_TEMPLATE_NOT_ALLOWLISTED")
    title = str(title_text or "").strip()
    summary = str(summary_text or "").strip()
    if not title or len(title) > 160 or any(ord(ch) < 32 or ord(ch) == 127 for ch in title) or not summary or len(summary) > 1000:
        raise ValueError("NOTIFICATIONS_RENDER_FIELDS_INVALID")

    row = db.execute(
        _ENQUEUE_SQL,
        {
            "workspace_id": int(workspace_id),
            "receipt_id": str(receipt_id),
            "recipient_user_id": int(recipient_user_id),
            "template_key": template_key,
            "title_text": title,
            "summary_text": summary,
        },
    ).mappings().one()
    return EnqueueResult(
        result_code=str(row["result_code"]),
        notification_id=row["notification_id"],
        email_delivery_id=row["email_delivery_id"],
    )
