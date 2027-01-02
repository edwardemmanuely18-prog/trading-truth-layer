from __future__ import annotations

import logging
import os
import re
import signal
import socket
from threading import Event
from typing import Any

from sqlalchemy import text

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.rls_context import clear_rls_context
from app.services.notifications_v2.delivery.providers.resend_email import submit_notification_email
from app.services.administration_v2.iean.dispatch_worker import process_one_iean_invitation

logger = logging.getLogger("ttl.notifications_v2.dispatcher")

_STOP_REQUESTED = Event()


def _request_shutdown(signum: int, _frame: Any) -> None:
    """Stop after the current claimed delivery has been completed or fenced."""
    _STOP_REQUESTED.set()
    logger.info("Notifications dispatcher shutdown requested (signal=%s)", signum)

_CLAIM_SQL = text(
    """
    SELECT * FROM public.ttl_notifications_claim_next_email_delivery_v2(
        :worker_id, :lease_seconds
    )
    """
)
_COMPLETE_SQL = text(
    """
    SELECT public.ttl_notifications_complete_email_delivery_v2(
        CAST(:delivery_id AS uuid),
        CAST(:attempt_id AS uuid),
        CAST(:lease_token AS uuid),
        :result_code,
        :provider_message_id,
        :provider_status_code,
        :error_type
    )
    """
)


def _require_dispatcher_process() -> None:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "notifications_dispatcher":
        raise RuntimeError("NOTIFICATIONS_DISPATCHER_REQUIRES_TTL_DATABASE_SERVICE=notifications_dispatcher")
    if not bool(getattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_ENABLED", False)):
        raise RuntimeError("NOTIFICATIONS_DISPATCHER_BLOCKED: TTL_NOTIFICATIONS_DISPATCHER_ENABLED is false")
    if not str(getattr(settings, "RESEND_API_KEY", "") or "").strip():
        raise RuntimeError("NOTIFICATIONS_DISPATCHER_BLOCKED: RESEND_API_KEY is not configured")
    if not str(getattr(settings, "EMAIL_FROM", "") or "").strip():
        raise RuntimeError("NOTIFICATIONS_DISPATCHER_BLOCKED: EMAIL_FROM is not configured")


def _worker_id() -> str:
    raw = f"{socket.gethostname()}:{os.getpid()}"
    return re.sub(r"[^A-Za-z0-9._:-]", "_", raw)[:120]


def process_one(worker_id: str | None = None) -> bool:
    """Claim and submit at most one eligible email; return False when queue is empty."""
    _require_dispatcher_process()
    worker = (worker_id or _worker_id())[:120]
    lease_seconds = int(getattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_LEASE_SECONDS", 180))
    if not 30 <= lease_seconds <= 600:
        raise RuntimeError("NOTIFICATIONS_DISPATCHER_LEASE_SECONDS_OUT_OF_RANGE")

    db = SessionLocal()
    claim: dict[str, Any] | None = None
    try:
        row = db.execute(
            _CLAIM_SQL,
            {"worker_id": worker, "lease_seconds": lease_seconds},
        ).mappings().first()
        db.commit()
        if row is None:
            return False
        claim = dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        clear_rls_context(db)
        db.close()

    submission = submit_notification_email(
        recipient_email=str(claim["out_recipient_email"]),
        template_key=str(claim["out_template_key"]),
        title_text=str(claim["out_title_text"]),
        summary_text=str(claim["out_summary_text"]),
        delivery_id=str(claim["out_delivery_id"]),
    )

    result_db = SessionLocal()
    try:
        result_db.execute(
            _COMPLETE_SQL,
            {
                "delivery_id": str(claim["out_delivery_id"]),
                "attempt_id": str(claim["out_attempt_id"]),
                "lease_token": str(claim["out_lease_token"]),
                "result_code": submission.outcome,
                "provider_message_id": submission.provider_message_id,
                "provider_status_code": submission.provider_status_code,
                "error_type": submission.error_type,
            },
        )
        result_db.commit()
        logger.info(
            "Notification delivery attempt completed (delivery_id=%s, attempt_id=%s, outcome=%s)",
            claim["out_delivery_id"],
            claim["out_attempt_id"],
            submission.outcome,
        )
    except Exception:
        result_db.rollback()
        # The provider may already have accepted this message. Lease fencing prevents
        # this stale worker from overwriting a later attempt, but cannot promise exactly once.
        logger.exception(
            "Notification delivery result persistence failed (delivery_id=%s, attempt_id=%s)",
            claim["out_delivery_id"],
            claim["out_attempt_id"],
        )
        raise
    finally:
        clear_rls_context(result_db)
        result_db.close()
    return True


def run_forever() -> None:
    _require_dispatcher_process()
    poll_seconds = float(getattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_POLL_SECONDS", 5.0))
    if not 1.0 <= poll_seconds <= 60.0:
        raise RuntimeError("NOTIFICATIONS_DISPATCHER_POLL_SECONDS_OUT_OF_RANGE")
    worker = _worker_id()
    logger.info("Notifications dispatcher started (worker_id=%s)", worker)
    while not _STOP_REQUESTED.is_set():
        # External IEAN invitations use their own encrypted outbox and dedicated
        # database functions, but share this already-isolated dispatcher process
        # and provider transport. Try one IEAN job first, then the workspace
        # notification queue, so neither queue can permanently starve the other.
        # Service one item from each queue per pass. Always call the workspace
        # queue even when IEAN is busy; otherwise a continuous IEAN backlog could
        # starve existing Notifications V2 deliveries.
        processed_iean = process_one_iean_invitation(worker)
        processed_workspace = process_one(worker)
        if not (processed_iean or processed_workspace):
            _STOP_REQUESTED.wait(poll_seconds)
    logger.info("Notifications dispatcher stopped cleanly (worker_id=%s)", worker)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGINT, _request_shutdown)
    signal.signal(signal.SIGTERM, _request_shutdown)
    run_forever()


if __name__ == "__main__":
    main()
