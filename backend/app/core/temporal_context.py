"""Transaction-local temporal invariants for TTL PostgreSQL sessions.

This module deliberately does not own or modify RLS state. It establishes UTC
as the PostgreSQL session timezone for each outer SQLAlchemy ORM transaction.
SET LOCAL is scoped to the transaction and is automatically discarded on
COMMIT/ROLLBACK, so pooled connections cannot leak a timezone setting between
transactions.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session


_UTC_LOCAL_TIMEZONE_SQL = "SET LOCAL TIME ZONE 'UTC'"


def apply_temporal_context_after_begin(
    session: Session,
    transaction: Any,
    connection: Any,
) -> None:
    """Set UTC before application statements in each outer PostgreSQL transaction.

    Nested SAVEPOINT transactions inherit the outer transaction's setting and
    are intentionally ignored. Non-PostgreSQL engines are unchanged.
    """
    if getattr(transaction, "parent", None) is not None:
        return

    dialect_name = getattr(getattr(connection, "dialect", None), "name", None)
    if dialect_name != "postgresql":
        return

    connection.exec_driver_sql(_UTC_LOCAL_TIMEZONE_SQL)


def register_temporal_session_hook() -> None:
    """Idempotently register the UTC hook for SQLAlchemy Session instances.

    The hook is attached to SQLAlchemy's base Session class so normal
    sessionmaker factories and subclasses share the same invariant. Standalone
    database workers that construct their own Engine must call this function
    before creating their Session.
    """
    if not event.contains(Session, "after_begin", apply_temporal_context_after_begin):
        event.listen(Session, "after_begin", apply_temporal_context_after_begin)
