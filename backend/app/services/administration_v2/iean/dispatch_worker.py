from __future__ import annotations

import html
import logging
import re
import socket
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import text

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.rls_context import clear_rls_context
from .delivery_crypto import decrypt_dispatch_value, recipient_email_sha256

logger = logging.getLogger("ttl.iean.invitation_dispatcher")

_CLAIM_SQL = text(
    "SELECT * FROM public.ttl_iean_claim_next_invitation_delivery_v2("
    ":worker_id, :lease_seconds)"
)
_COMPLETE_SQL = text(
    "SELECT public.ttl_iean_complete_invitation_delivery_v2("
    "CAST(:dispatch_id AS uuid), CAST(:attempt_id AS uuid), "
    "CAST(:lease_token AS uuid), :result_code, :provider_message_id, "
    ":provider_status_code, :error_type)"
)


def _worker_id() -> str:
    import os

    raw = f"{socket.gethostname()}:{os.getpid()}"
    return re.sub(r"[^A-Za-z0-9._:-]", "_", raw)[:120]


def _classify_provider_result(result: Any) -> tuple[str, str | None, int | None, str | None]:
    accepted = bool(getattr(result, "accepted", False))
    message_id = getattr(result, "provider_message_id", None)
    message_id = str(message_id) if message_id else None
    if message_id and not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", message_id):
        # Do not let provider response text leak into SQL parameters or logs.
        message_id = None
    status_code = getattr(result, "provider_status_code", None)
    if isinstance(status_code, bool) or not isinstance(status_code, int) or not 100 <= status_code <= 599:
        status_code = None

    if accepted:
        return "ACCEPTED_BY_PROVIDER", message_id, status_code, None

    error = str(getattr(result, "error_type", "") or "").strip().lower()
    if error == "api_key_missing":
        return "PERMANENT_FAILURE", None, status_code, "provider_configuration_missing"
    if status_code in {408, 425, 429} or (status_code is not None and status_code >= 500):
        return "RETRYABLE_FAILURE", None, status_code, "provider_transient_response"
    if status_code is not None and 400 <= status_code < 500:
        return "PERMANENT_FAILURE", None, status_code, "provider_permanent_response"
    return "RETRYABLE_FAILURE", None, status_code, "provider_transport_error"


def _render_message(*, invitation_url: str, expires_at: Any) -> tuple[str, str]:
    expiry = expires_at
    if isinstance(expiry, str):
        expiry = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
    if isinstance(expiry, datetime):
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= datetime.now(timezone.utc):
            raise ValueError("IEAN_INVITATION_EXPIRED_BEFORE_DISPATCH")
    base = str(getattr(settings, "FRONTEND_BASE_URL", "") or "").strip().rstrip("/")
    if not base.startswith("https://") and not (base.startswith("http://localhost") and settings.environment_name in {"local", "development", "test"}):
        raise ValueError("IEAN_INVITATION_FRONTEND_ORIGIN_INVALID")
    url = f"{base}/external/iean/redeem#token={invitation_url}"
    safe_url = html.escape(url, quote=True)
    expires = html.escape(str(expires_at or ""), quote=True)
    subject = "You have been invited to provide external evidence"
    body = (
        '<div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:24px;">'
        '<h1 style="font-size:20px;color:#111827;">External evidence invitation</h1>'
        '<p style="color:#374151;line-height:1.6;">You have been invited to provide information through Trading Truth Layer.</p>'
        f'<p><a href="{safe_url}">Open your secure invitation</a></p>'
        f'<p style="font-size:12px;color:#6b7280;">This invitation expires at {expires}.</p>'
        '<p style="font-size:12px;color:#6b7280;">If you were not expecting this invitation, you can ignore this message.</p>'
        '</div>'
    )
    return subject, body


def process_one_iean_invitation(
    worker_id: str | None = None,
    *,
    email_sender: Callable[[str, str, str], Any] | None = None,
) -> bool:
    """Claim and submit one IEAN invitation email using the dedicated worker role.

    The outbox table is never read directly. Both claim and completion are
    SECURITY DEFINER functions with exact worker-login checks. Provider delivery
    is at-least-once; the completion function is lease-fenced and idempotent.
    """
    if str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower() != "notifications_dispatcher":
        raise RuntimeError("IEAN_DISPATCH_REQUIRES_TTL_DATABASE_SERVICE=notifications_dispatcher")
    if not bool(getattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_ENABLED", False)):
        raise RuntimeError("IEAN_DISPATCH_BLOCKED: notifications dispatcher is disabled")
    if not bool(getattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", False)):
        return False
    if not str(getattr(settings, "RESEND_API_KEY", "") or "").strip():
        raise RuntimeError("IEAN_DISPATCH_BLOCKED: RESEND_API_KEY is not configured")
    if not str(getattr(settings, "EMAIL_FROM", "") or "").strip():
        raise RuntimeError("IEAN_DISPATCH_BLOCKED: EMAIL_FROM is not configured")
    if not getattr(settings, "TTL_IEAN_INVITATION_ENCRYPTION_KEY", None):
        raise RuntimeError("IEAN_DISPATCH_BLOCKED: invitation encryption key is not configured")

    worker = (worker_id or _worker_id())[:120]
    lease_seconds = int(getattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_LEASE_SECONDS", 180))
    if not 30 <= lease_seconds <= 600:
        raise RuntimeError("IEAN_DISPATCH_LEASE_SECONDS_OUT_OF_RANGE")

    db = SessionLocal()
    claim: dict[str, Any] | None = None
    try:
        row = db.execute(
            _CLAIM_SQL,
            {"worker_id": worker, "lease_seconds": lease_seconds},
        ).mappings().first()
        db.commit()
        if row is not None:
            claim = dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        clear_rls_context(db)
        db.close()

    if claim is None:
        return False

    result_code = "RETRYABLE_FAILURE"
    provider_message_id = None
    provider_status_code = None
    error_type = None
    try:
        recipient_email = decrypt_dispatch_value(str(claim["recipient_email_ciphertext"]))
        raw_token = decrypt_dispatch_value(str(claim["invitation_token_ciphertext"]))
        if not recipient_email or len(recipient_email) > 320 or "@" not in recipient_email:
            raise ValueError("IEAN_DISPATCH_RECIPIENT_INVALID")
        expected_email_hash = str(claim.get("recipient_email_sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", expected_email_hash):
            raise ValueError("IEAN_DISPATCH_EMAIL_HASH_MISSING")
        if recipient_email_sha256(recipient_email) != expected_email_hash:
            raise ValueError("IEAN_DISPATCH_EMAIL_HASH_MISMATCH")
        if not raw_token or len(raw_token) < 32 or len(raw_token) > 256:
            raise ValueError("IEAN_DISPATCH_TOKEN_INVALID")
        subject, body = _render_message(
            invitation_url=raw_token,
            expires_at=claim["expires_at"],
        )
        sender = email_sender
        if sender is None:
            # Use the existing Authentication/Notifications Resend transport;
            # no provider credentials or HTTP client are duplicated here.
            from app.services.email_service import send_email

            sender = send_email
        provider_result = sender(recipient_email, subject, body)
        result_code, provider_message_id, provider_status_code, error_type = _classify_provider_result(provider_result)
    except ValueError as exc:
        # Persist only a stable allow-listed error code. Exception messages can
        # contain untrusted/provider input and the database accepts snake_case
        # identifiers only.
        error_code = str(exc).strip()
        stable_errors = {
            "IEAN_INVITATION_EXPIRED_BEFORE_DISPATCH": "invitation_expired",
            "IEAN_DISPATCH_RECIPIENT_INVALID": "recipient_invalid",
            "IEAN_DISPATCH_EMAIL_HASH_MISSING": "recipient_hash_missing",
            "IEAN_DISPATCH_EMAIL_HASH_MISMATCH": "recipient_hash_mismatch",
            "IEAN_DISPATCH_TOKEN_INVALID": "token_invalid",
            "IEAN_DISPATCH_ENVELOPE_INVALID": "encrypted_envelope_invalid",
            "IEAN_DISPATCH_ENVELOPE_VALUE_REQUIRED": "encrypted_envelope_missing",
            "IEAN_INVITATION_FRONTEND_ORIGIN_INVALID": "frontend_origin_invalid",
        }
        result_code = "PERMANENT_FAILURE"
        error_type = stable_errors.get(error_code, "invitation_payload_invalid")
    except Exception as exc:
        # Exception strings from HTTP clients can contain request details. Log
        # only a stable class name and opaque database identifiers.
        logger.warning(
            "IEAN invitation provider submission failed "
            "(dispatch_id=%s, attempt_id=%s, error_class=%s)",
            claim.get("dispatch_id"),
            claim.get("attempt_id"),
            type(exc).__name__,
        )
        result_code = "RETRYABLE_FAILURE"
        error_type = "provider_transport_error"

    result_db = SessionLocal()
    try:
        completion = result_db.execute(
            _COMPLETE_SQL,
            {
                "dispatch_id": str(claim["dispatch_id"]),
                "attempt_id": str(claim["attempt_id"]),
                "lease_token": str(claim["lease_token"]),
                "result_code": result_code,
                "provider_message_id": provider_message_id,
                "provider_status_code": provider_status_code,
                "error_type": error_type,
            },
        ).scalar_one()
        result_db.commit()
        if not completion:
            logger.info(
                "IEAN invitation dispatch completion fenced by a newer lease "
                "(dispatch_id=%s, attempt_id=%s)",
                claim["dispatch_id"],
                claim["attempt_id"],
            )
        else:
            logger.info(
                "IEAN invitation dispatch attempt completed "
                "(dispatch_id=%s, attempt_id=%s, outcome=%s)",
                claim["dispatch_id"],
                claim["attempt_id"],
                result_code,
            )
    except Exception as exc:
        result_db.rollback()
        # Provider acceptance may already have happened. Avoid logging database
        # exception text because it can contain persisted parameter values.
        logger.error(
            "IEAN invitation dispatch completion persistence failed "
            "(dispatch_id=%s, attempt_id=%s, error_class=%s)",
            claim.get("dispatch_id"),
            claim.get("attempt_id"),
            type(exc).__name__,
        )
        raise
    finally:
        clear_rls_context(result_db)
        result_db.close()
    return True


__all__ = ["process_one_iean_invitation"]
