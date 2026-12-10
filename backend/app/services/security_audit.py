from __future__ import annotations

import hashlib
import hmac
import json
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rls_context import set_rls_account_security_audit_context
from app.models.audit_event import AuditEvent

logger = logging.getLogger(__name__)
_SENSITIVE_KEY_PARTS = ("token", "secret", "password", "authorization", "cookie", "credential", "api_key")

_ACCOUNT_SECURITY_EVENT_TYPES = frozenset({
    "register",
    "email_verified",
    "verification_resent",
    "password_reset_delivery_failed",
    "password_reset_requested",
    "password_reset_completed",
    "login_failed",
    "login_mfa_challenge_issued",
    "login_success",
    "mfa_pending_secret_rotated",
    "mfa_manual_key_revealed",
    "mfa_enrolled",
    "mfa_login_success",
    "passkey_registered",
    "passkey_revoked",
    "mfa_passkey_login_success",
    "mfa_step_up_challenge_issued",
    "mfa_step_up_success",
    "mfa_step_up_failed",
    "session_revoked",
    "sessions_revoked_others",
})


def _fingerprint(value: str | None, label: str) -> str | None:
    if not value:
        return None
    key = str(settings.SECRET_KEY).encode("utf-8")
    message = ("ttl-security-audit-v1:" + label + ":" + value.strip().lower()).encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _safe_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        normalized = str(key).lower()
        if any(part in normalized for part in _SENSITIVE_KEY_PARTS):
            continue
        safe[str(key)] = value
    return safe


def log_security_event(
    db: Session,
    event_type: str,
    user_id: int | None = None,
    email: str | None = None,
    ip_address: str | None = None,
    metadata: dict | None = None,
) -> None:
    normalized_event_type = str(event_type or "").strip()
    if normalized_event_type not in _ACCOUNT_SECURITY_EVENT_TYPES:
        raise ValueError(
            f"Unsupported account-security audit event type: {normalized_event_type!r}"
        )

    payload = {
        "email_fingerprint": _fingerprint(email, "email"),
        "ip_fingerprint": _fingerprint(ip_address, "ip"),
        **_safe_metadata(metadata),
    }
    event = AuditEvent(
        event_type=normalized_event_type,
        entity_type="security",
        entity_id=str(user_id or 0),
        actor_id=str(user_id) if user_id else None,
        workspace_id=None,
        provenance_scope="ACCOUNT_SECURITY",
        metadata_json=json.dumps(payload, default=str, separators=(",", ":")),
    )

    try:
        set_rls_account_security_audit_context(db, enabled=True)

        # Use a parameterized INSERT without RETURNING. The runtime role
        # intentionally has no SELECT policy for account-security records.
        db.execute(
            text(
                """
                INSERT INTO public.audit_events (
                    event_type,
                    entity_type,
                    entity_id,
                    actor_id,
                    workspace_id,
                    provenance_scope,
                    metadata_json
                )
                VALUES (
                    :event_type,
                    :entity_type,
                    :entity_id,
                    :actor_id,
                    :workspace_id,
                    :provenance_scope,
                    :metadata_json
                )
                """
            ),
            {
                "event_type": event.event_type,
                "entity_type": event.entity_type,
                "entity_id": event.entity_id,
                "actor_id": event.actor_id,
                "workspace_id": event.workspace_id,
                "provenance_scope": event.provenance_scope,
                "metadata_json": event.metadata_json,
            },
        )

        set_rls_account_security_audit_context(db, enabled=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
