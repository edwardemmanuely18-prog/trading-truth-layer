from __future__ import annotations

import hashlib
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.user_auth_throttle import UserAuthThrottle
from app.services.authentication_v2.sessions import utc_now
from app.core.rls_context import set_rls_auth_throttle_context

WINDOW_SECONDS = 900
MAX_FAILURES = 10
BLOCK_SECONDS = 900


def _key_hash(kind: str, value: str) -> str:
    material = f"ttl-auth-throttle-v1:{kind}:{value.strip().lower()}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _keys(email: str, ip_address: str | None) -> list[str]:
    values = [_key_hash("email", email)]
    if ip_address:
        values.append(_key_hash("ip", ip_address))
    return values


def enforce_login_throttle(db: Session, email: str, ip_address: str | None) -> None:
    keys = _keys(email, ip_address)
    set_rls_auth_throttle_context(db, keys)
    now = utc_now()
    rows = (
        db.query(UserAuthThrottle)
        .filter(UserAuthThrottle.key_hash.in_(keys))
        .all()
    )
    if any(row.blocked_until is not None and row.blocked_until > now for row in rows):
        raise HTTPException(
            status_code=429,
            detail="Too many unsuccessful sign-in attempts. Try again later.",
        )


def record_login_failure(db: Session, email: str, ip_address: str | None) -> None:
    """Atomically increment per-email and per-IP failure counters in PostgreSQL."""
    keys = _keys(email, ip_address)
    set_rls_auth_throttle_context(db, keys)
    now = utc_now()
    cutoff = now - timedelta(seconds=WINDOW_SECONDS)
    table = UserAuthThrottle.__table__

    for key in keys:
        expired_window = table.c.window_started_at <= cutoff
        next_count = case((expired_window, 1), else_=table.c.failure_count + 1)
        next_window_start = case((expired_window, now), else_=table.c.window_started_at)
        next_block = case(
            (expired_window, None),
            (next_count >= MAX_FAILURES, now + timedelta(seconds=BLOCK_SECONDS)),
            else_=table.c.blocked_until,
        )
        statement = pg_insert(table).values(
            key_hash=key,
            failure_count=1,
            window_started_at=now,
            blocked_until=None,
            updated_at=now,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[table.c.key_hash],
            set_={
                "failure_count": next_count,
                "window_started_at": next_window_start,
                "blocked_until": next_block,
                "updated_at": now,
            },
        )
        db.execute(statement)
    db.commit()


def clear_login_failures(db: Session, email: str, ip_address: str | None) -> None:
    # Clear only the account-specific counter. A successful login must not
    # erase the shared IP counter for attempts against other accounts.
    email_key = _key_hash("email", email)
    set_rls_auth_throttle_context(db, [email_key])
    now = utc_now()
    db.query(UserAuthThrottle).filter(
        UserAuthThrottle.key_hash == email_key
    ).update(
        {
            UserAuthThrottle.failure_count: 0,
            UserAuthThrottle.window_started_at: now,
            UserAuthThrottle.blocked_until: None,
            UserAuthThrottle.updated_at: now,
        },
        synchronize_session=False,
    )
    db.commit()
