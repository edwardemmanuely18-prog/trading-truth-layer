from __future__ import annotations

import hashlib
import hmac
import secrets
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rls_context import set_rls_context, set_rls_user_context, set_rls_session_token_context
from app.models.user_session import UserSession

SESSION_COOKIE_NAME_PROD = "__Host-ttl_session"
SESSION_COOKIE_NAME_DEV = "ttl_session_dev"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


def session_cookie_name() -> str:
    return SESSION_COOKIE_NAME_PROD if cookie_secure() else SESSION_COOKIE_NAME_DEV


def cookie_secure() -> bool:
    return _env_bool("SESSION_COOKIE_SECURE", True)


def _request_ip(request: Request) -> Optional[str]:
    client = getattr(request, "client", None)
    host = getattr(client, "host", None) if client is not None else None
    return str(host)[:64] if host else None


def issue_browser_session(
    db: Session,
    user_id: int,
    request: Request,
    response: Response,
    *,
    mfa_verified_at: Optional[datetime] = None,
    rotated_from_session_id: Optional[int] = None,
) -> UserSession:
    raw_token = secrets.token_urlsafe(48)
    now = utc_now()
    idle_minutes = _env_int("SESSION_IDLE_TIMEOUT_MINUTES", 480)
    absolute_minutes = _env_int("SESSION_ABSOLUTE_TIMEOUT_MINUTES", 720)
    if idle_minutes <= 0 or absolute_minutes <= 0 or idle_minutes > absolute_minutes:
        raise RuntimeError("Invalid browser session lifetime configuration")

    token_hash = sha256_hex(raw_token)
    # The new session row is owned by the just-authenticated user. The token
    # hash is retained as a one-row bootstrap scope for session lookup.
    set_rls_user_context(db, user_id, session_token_hash=token_hash)
    row = UserSession(
        user_id=user_id,
        token_hash=token_hash,
        created_at=now,
        last_seen_at=now,
        idle_expires_at=now + timedelta(minutes=idle_minutes),
        absolute_expires_at=now + timedelta(minutes=absolute_minutes),
        mfa_verified_at=mfa_verified_at,
        ip_address=_request_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:500] or None,
        rotated_from_session_id=rotated_from_session_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    response.set_cookie(
        key=session_cookie_name(),
        value=raw_token,
        max_age=absolute_minutes * 60,
        path="/",
        secure=cookie_secure(),
        httponly=True,
        samesite="lax",
    )
    return row


def load_browser_session(
    db: Session,
    raw_token: Optional[str],
    *,
    touch: bool = True,
) -> Optional[UserSession]:
    if not raw_token or len(raw_token) > 256:
        return None

    # Dashboard diagnostics are request-scoped and become a no-op outside
    # Dashboard Overview requests. Never log the raw token or its hash.
    from app.services.dashboard_v2.diagnostics import timed_stage

    with timed_stage("authentication.browser_session.token_hash"):
        token_hash = sha256_hex(raw_token)
    # Before the user_id is known, scope the bootstrap lookup to the supplied
    # opaque cookie hash. The row's user_id is promoted only after it matches.
    with timed_stage("authentication.browser_session.token_rls_context"):
        set_rls_session_token_context(db, token_hash)
    with timed_stage("authentication.browser_session.row_query"):
        row = (
            db.query(UserSession)
            .filter(UserSession.token_hash == token_hash)
            .first()
        )
    if row is None:
        return None

    with timed_stage("authentication.browser_session.user_rls_promotion"):
        set_rls_user_context(db, row.user_id, session_token_hash=token_hash)
    now = utc_now()
    if row.revoked_at is not None:
        return None
    if row.idle_expires_at is None or row.absolute_expires_at is None:
        return None
    if row.idle_expires_at <= now or row.absolute_expires_at <= now:
        row.revoked_at = now
        row.revocation_reason = "expired"
        with timed_stage("authentication.browser_session.expiry_commit"):
            db.commit()
        return None

    if touch and (row.last_seen_at is None or (now - row.last_seen_at).total_seconds() >= 300):
        idle_minutes = _env_int("SESSION_IDLE_TIMEOUT_MINUTES", 480)
        row.last_seen_at = now
        row.idle_expires_at = min(
            now + timedelta(minutes=idle_minutes),
            row.absolute_expires_at,
        )
        with timed_stage("authentication.browser_session.touch_commit"):
            db.commit()

        # SessionLocal uses expire_on_commit=False.
        # The updated ORM state remains available after commit, so avoid
        # an unnecessary SELECT round trip during browser authentication.
        # Preserve the refresh for other Session factories that expire objects.
        if db.expire_on_commit:
            with timed_stage("authentication.browser_session.touch_refresh"):
                db.refresh(row)

    return row


def revoke_browser_session(
    db: Session,
    raw_token: Optional[str],
    response: Response,
    *,
    reason: str = "logout",
) -> None:
    if raw_token:
        token_hash = sha256_hex(raw_token)
        # Logout is also a bootstrap path: scope the lookup by the opaque
        # cookie hash before the session row reveals its user_id.
        set_rls_session_token_context(db, token_hash)
        row = (
            db.query(UserSession)
            .filter(UserSession.token_hash == token_hash)
            .first()
        )
        if row is not None:
            set_rls_user_context(db, row.user_id, session_token_hash=token_hash)
        if row is not None and row.revoked_at is None:
            row.revoked_at = utc_now()
            row.revocation_reason = reason[:100]
            db.commit()

    response.delete_cookie(
        key=session_cookie_name(),
        path="/",
        secure=cookie_secure(),
        httponly=True,
        samesite="lax",
    )


def revoke_all_user_sessions(
    db: Session,
    user_id: int,
    *,
    reason: str,
) -> int:
    set_rls_user_context(db, user_id)
    now = utc_now()
    rows = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
        .all()
    )
    for row in rows:
        row.revoked_at = now
        row.revocation_reason = reason[:100]
    db.commit()
    return len(rows)


def csrf_token_for_session(raw_token: str) -> str:
    key = str(settings.SECRET_KEY).encode("utf-8")
    message = ("ttl-csrf-v1:" + raw_token).encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_csrf_token(raw_session_token: str, supplied_token: Optional[str]) -> bool:
    if not supplied_token:
        return False
    expected = csrf_token_for_session(raw_session_token)
    return hmac.compare_digest(expected, str(supplied_token))


def require_browser_session(request: Request, db: Session) -> tuple[str, UserSession]:
    raw_token = request.cookies.get(session_cookie_name())
    row = load_browser_session(db, raw_token, touch=True)
    if not raw_token or row is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return raw_token, row


def is_valid_session_cookie(db: Session, raw_token: Optional[str]) -> bool:
    return load_browser_session(db, raw_token, touch=False) is not None
