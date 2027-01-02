from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import text

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.rls_context import clear_rls_context
from app.services.notifications_v2.delivery.resend_webhook import (
    parse_resend_notification_webhook,
    verify_resend_webhook_signature,
)

logger = logging.getLogger("ttl.notifications_v2.resend_webhook")

router = APIRouter(tags=["notifications-v2-webhooks"])

_MAX_WEBHOOK_BODY_BYTES = 64 * 1024
_APPLY_EVENT_SQL = text(
    """
    SELECT result_code, workspace_id
    FROM public.ttl_notifications_apply_resend_event_v2(
        :provider_event_id,
        CAST(:delivery_id AS uuid),
        :provider_message_id,
        :event_type,
        :recipient_sha256,
        :payload_sha256,
        :provider_occurred_at,
        :suppression_reason
    )
    """
)


@router.post("/webhooks/resend/notifications-v2", status_code=status.HTTP_202_ACCEPTED)
async def receive_resend_notifications_v2_webhook(request: Request) -> dict[str, Any]:
    """Receive only signed, delivery-tagged Resend events for Notifications V2."""
    secret = getattr(settings, "RESEND_WEBHOOK_SECRET", None)
    secret_value = secret.get_secret_value().strip() if secret is not None else ""
    if not secret_value:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "resend_webhook_secret_not_configured"},
        )

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > _MAX_WEBHOOK_BODY_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail={"code": "resend_webhook_body_too_large"},
            )
        chunks.append(chunk)
    raw_body = b"".join(chunks)
    if not raw_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "resend_webhook_body_empty"},
        )

    event_id = request.headers.get("svix-id")
    timestamp = request.headers.get("svix-timestamp")
    signature = request.headers.get("svix-signature")
    if not verify_resend_webhook_signature(
        payload=raw_body,
        message_id=event_id,
        timestamp=timestamp,
        signature=signature,
        secret=secret_value,
        tolerance_seconds=300,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "resend_webhook_signature_invalid"},
        )

    try:
        event = parse_resend_notification_webhook(
            payload=raw_body,
            provider_event_id=str(event_id),
        )
    except ValueError as exc:
        logger.warning(
            "Resend Notifications V2 webhook rejected (reason=%s)",
            str(exc)[:80],
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "resend_webhook_payload_invalid"},
        ) from exc

    if event is None:
        return {"accepted": True, "ignored": True}

    db = SessionLocal()
    try:
        row = db.execute(
            _APPLY_EVENT_SQL,
            {
                "provider_event_id": event.provider_event_id,
                "delivery_id": str(event.delivery_id),
                "provider_message_id": event.provider_message_id,
                "event_type": event.event_type,
                "recipient_sha256": event.recipient_sha256,
                "payload_sha256": event.payload_sha256,
                "provider_occurred_at": event.provider_occurred_at,
                "suppression_reason": event.suppression_reason,
            },
        ).mappings().one()
        db.commit()
    except Exception as exc:
        db.rollback()
        # A non-2xx response asks Resend to retry. Do not log the request body,
        # signature, email address, provider headers or database URL.
        logger.error(
            "Resend Notifications V2 webhook persistence failed (error_type=%s)",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "resend_webhook_persistence_unavailable"},
        ) from exc
    finally:
        clear_rls_context(db)
        db.close()

    result_code = str(row["result_code"])
    if result_code == "DELIVERY_NOT_FOUND":
        # The tag may belong to a message sent by another TTL email path or an
        # event for a delivery no longer retained. Acknowledge without retry.
        return {"accepted": True, "ignored": True}
    return {
        "accepted": True,
        "duplicate": result_code == "DUPLICATE",
        "event_type": event.event_type,
        "result": result_code.lower(),
    }


__all__ = ["router", "receive_resend_notifications_v2_webhook"]
