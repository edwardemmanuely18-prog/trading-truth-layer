from __future__ import annotations

from functools import partial
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session as SQLAlchemySession
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.rls_context import apply_rls_context_after_begin, clear_rls_context
from app.core.temporal_context import register_temporal_session_hook
from app.core.config import settings


_SERVICE_ROLES = {
    "api": ("ttl_app_runtime", 5, 10),
    "market_environment_worker": ("ttl_market_environment_worker", 2, 2),
    "iec_dispatcher": ("ttl_iec_dispatcher", 1, 1),
    "notifications_dispatcher": ("ttl_notifications_dispatcher_worker", 1, 1),
    # The source projector uses a separate NOLOGIN capability-group member.
    # Database LOGIN provisioning is a separate, explicitly authorized gate.
    "notifications_source_projector": ("ttl_notifications_source_projector_worker", 1, 0),
    "billing_processor": ("ttl_billing_processor_worker", 1, 2),
    "trust_intelligence_projection_worker": ("ttl_ti_workspace_projection_worker_login", 2, 0),
    # Separate LOGIN; the SQL package grants this login membership in the
    # RLS-enforced application runtime role, but not the other way around.
    "ucs_materialization_worker": ("ttl_ucs_materialization_worker_login", 3, 0),
}


def _verify_expected_database_role(
    dbapi_connection: Any,
    connection_record: Any,
    *,
    expected_role: str,
    service_name: str,
) -> None:
    """Fail closed if a PostgreSQL process authenticates as the wrong role."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SELECT current_user")
        row = cursor.fetchone()
        actual_role = str(row[0]) if row else ""
    finally:
        cursor.close()
        # psycopg starts a transaction for SELECT current_user; clear it before
        # SQLAlchemy begins the caller transaction and before PgBouncer reuse.
        dbapi_connection.rollback()
    if actual_role != expected_role:
        raise RuntimeError(
            "TTL_DATABASE_ROLE_MISMATCH:"
            f"service={service_name}:expected={expected_role}:actual={actual_role or 'UNKNOWN'}"
        )


def _configured_service() -> tuple[str, str, int, int]:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service not in _SERVICE_ROLES:
        raise RuntimeError(
            "TTL_DATABASE_SERVICE_INVALID: expected api, market_environment_worker, iec_dispatcher, billing_processor, notifications_dispatcher, notifications_source_projector, trust_intelligence_projection_worker, or ucs_materialization_worker"
        )
    role, pool_size, max_overflow = _SERVICE_ROLES[service]
    return service, role, pool_size, max_overflow


service_name, expected_role, pool_size, max_overflow = _configured_service()
configured_url = make_url(settings.DATABASE_URL)
if configured_url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
    configured_url = configured_url.set(drivername="postgresql+psycopg")

database_url = configured_url
connect_args: dict[str, object] = {}
if database_url.drivername.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
elif database_url.drivername.startswith("postgresql"):
    connect_args = {
        "connect_timeout": 10,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
        "application_name": f"ttl-{service_name}",
    }

engine_kwargs: dict[str, object] = {
    "connect_args": connect_args,
    "pool_pre_ping": True,
    "pool_recycle": 300,
    "pool_reset_on_return": "rollback",
    "future": True,
}
if database_url.drivername.startswith("postgresql"):
    engine_kwargs.update(
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=15,
        pool_use_lifo=True,
    )

engine = create_engine(database_url, **engine_kwargs)
if database_url.drivername.startswith("postgresql"):
    event.listen(
        engine,
        "connect",
        partial(
            _verify_expected_database_role,
            expected_role=expected_role,
            service_name=service_name,
        ),
    )

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)
Base = declarative_base()

# Reapply transaction-local RLS settings whenever SQLAlchemy starts an outer transaction.
register_temporal_session_hook()
event.listen(SQLAlchemySession, "after_begin", apply_rls_context_after_begin)


def get_db():
    """FastAPI dependency. Only the API deployment may use this process identity."""
    if service_name != "api":
        raise RuntimeError(f"API_DATABASE_DEPENDENCY_USED_BY_NON_API_PROCESS:{service_name}")
    db = SessionLocal()
    try:
        yield db
    finally:
        try:
            db.close()
        finally:
            clear_rls_context(db)

def get_worker_db():
    """Session generator reserved for the isolated UCS materialization process."""
    if service_name != "ucs_materialization_worker":
        raise RuntimeError(
            f"UCS_WORKER_DATABASE_DEPENDENCY_USED_BY_WRONG_PROCESS:{service_name}"
        )
    db = SessionLocal()
    try:
        yield db
    finally:
        try:
            db.close()
        finally:
            clear_rls_context(db)
