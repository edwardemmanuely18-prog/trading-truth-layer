"""Dedicated database provider for Artifact Integrity V2 persistence.

The main application database remains owned by app.core.db. Local acceptance
uses its explicitly approved isolated branch. Hosted production may use a
separate SQLAlchemy engine/session against the same production Neon branch,
but only when all production-colocation and low-privilege identity markers match.
This provider never rewrites DATABASE_URL, .env files, or DPAPI material.
"""
from __future__ import annotations

import os
import threading
from functools import partial
from typing import Any, Callable

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.rls_context import clear_rls_context

DATABASE_URL_ENV = "TTL_ARTIFACT_INTEGRITY_DATABASE_URL"
TARGET_ENV = "TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET"
EXPECTED_HOST_ENV = "TTL_ARTIFACT_INTEGRITY_EXPECTED_NEON_HOST"
EXPECTED_DATABASE_ENV = "TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_NAME"
EXPECTED_ROLE_ENV = "TTL_ARTIFACT_INTEGRITY_EXPECTED_DATABASE_ROLE"

_APPROVED_TARGET = "notifications_acceptance"
_APPROVED_HOST = "ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech"
_APPROVED_BRANCH_ID = "br-round-dust-al1pfdjf"
_APPROVED_DATABASE = "neondb"
_APPROVED_ROLE = "ttl_app_runtime"

_PRODUCTION_TARGET = "production"
_PRODUCTION_HOST = "ep-red-breeze-al5mya6l.c-3.eu-central-1.aws.neon.tech"
_PRODUCTION_BRANCH_ID = "br-wandering-sky-alilqrvr"
_PRODUCTION_DATABASE = "neondb"
_PRODUCTION_ROLE = "ttl_app_runtime"

def _normalized_neon_host(host: str | None) -> str:
    """Normalize Neon pooled/direct endpoint aliases to one branch identity."""
    normalized = str(host or "").strip().lower().rstrip(".")
    labels = normalized.split(".") if normalized else []
    if labels and labels[0].endswith("-pooler"):
        labels[0] = labels[0][:-7]
    return ".".join(labels)


def _local_acceptance_same_target_allowed(
    integrity_url: URL,
    application_url: URL,
    *,
    environment_name: str,
) -> bool:
    """Allow two independent local Sessions to the one explicitly approved acceptance branch."""
    environment = str(environment_name or "").strip().casefold()
    return (
        environment in {"local", "development", "test"}
        and os.environ.get("TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING") == _APPROVED_TARGET
        and os.environ.get("TTL_DATABASE_SERVICE") == "api"
        and os.environ.get("TTL_DATABASE_TARGET") == _APPROVED_TARGET
        and os.environ.get("TTL_EXPECTED_NEON_HOST", "").lower() == _APPROVED_HOST
        and os.environ.get("TTL_EXPECTED_DATABASE_NAME") == _APPROVED_DATABASE
        and os.environ.get("TTL_EXPECTED_DATABASE_ROLE") == _APPROVED_ROLE
        and (integrity_url.host or "").lower() == _APPROVED_HOST
        and integrity_url.database == _APPROVED_DATABASE
        and (integrity_url.username or "") == _APPROVED_ROLE
        and (application_url.host or "").lower() == _APPROVED_HOST
        and application_url.database == _APPROVED_DATABASE
        and (application_url.username or "") == _APPROVED_ROLE
    )


class ArtifactIntegrityDatabaseUnavailable(RuntimeError):
    """The approved Artifact Integrity V2 database is not configured safely."""


_engine_lock = threading.RLock()
_engine = None
_session_factory: Callable[[], Session] | None = None


def validate_artifact_integrity_database_url(
    raw_url: str,
    *,
    target_name: str,
    expected_host: str,
    expected_database: str,
    expected_role: str,
    production_url: str,
) -> URL:
    """Validate the explicitly approved AIV2 target without revealing credentials."""
    try:
        url = make_url(raw_url)
        production = make_url(production_url)
    except Exception as exc:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_URL_INVALID") from exc
    if not url.drivername.startswith("postgresql"):
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_MUST_BE_POSTGRESQL")

    if target_name == _PRODUCTION_TARGET:
        approved = (
            os.environ.get("TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION") == "1"
            and os.environ.get("TTL_DATABASE_SERVICE") == "api"
            and os.environ.get("TTL_DATABASE_TARGET") == _PRODUCTION_TARGET
            and _normalized_neon_host(os.environ.get("TTL_EXPECTED_NEON_HOST", "")) == _PRODUCTION_HOST
            and os.environ.get("TTL_EXPECTED_DATABASE_NAME") == _PRODUCTION_DATABASE
            and os.environ.get("TTL_EXPECTED_DATABASE_ROLE") == _PRODUCTION_ROLE
            and _normalized_neon_host(expected_host) == _PRODUCTION_HOST
            and expected_database == _PRODUCTION_DATABASE
            and expected_role == _PRODUCTION_ROLE
            and _normalized_neon_host(url.host) == _PRODUCTION_HOST
            and url.database == _PRODUCTION_DATABASE
            and (url.username or "") == _PRODUCTION_ROLE
            and _normalized_neon_host(production.host) == _PRODUCTION_HOST
            and production.database == _PRODUCTION_DATABASE
            and (production.username or "") == _PRODUCTION_ROLE
        )
        if not approved:
            raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION_NOT_APPROVED_OR_TARGET_MISMATCH")
        if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
            url = url.set(drivername="postgresql+psycopg")
        return url

    if target_name != _APPROVED_TARGET:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_TARGET_NOT_APPROVED")
    if expected_host.lower() != _APPROVED_HOST or expected_database != _APPROVED_DATABASE:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_TARGET_METADATA_MISMATCH")
    if expected_role != _APPROVED_ROLE:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_ROLE_NOT_APPROVED")
    if (url.host or "").lower() != _APPROVED_HOST or url.database != _APPROVED_DATABASE:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_URL_TARGET_MISMATCH")
    if (url.username or "") != _APPROVED_ROLE:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_URL_ROLE_MISMATCH")
    same_database_target = (
        _normalized_neon_host(production.host) == _normalized_neon_host(url.host)
        and production.database == url.database
    )
    local_acceptance_mode = os.environ.get("TTL_ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DUAL_ROUTING", "")
    if same_database_target:
        if not _local_acceptance_same_target_allowed(
            url,
            production,
            environment_name=getattr(settings, "environment_name", ""),
        ):
            raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_MUST_NOT_ALIAS_PRODUCTION")
    elif local_acceptance_mode:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_LOCAL_ACCEPTANCE_DATABASE_TARGET_MISMATCH")
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
        url = url.set(drivername="postgresql+psycopg")
    return url


def _verify_connection_role(
    dbapi_connection: Any,
    connection_record: Any,
    *,
    expected_role: str,
    expected_database: str,
    expected_branch_id: str,
) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("""
            SELECT current_database(),
                   current_user,
                   session_user,
                   role.rolsuper,
                   role.rolbypassrls,
                   pg_has_role(current_user, 'neondb_owner', 'MEMBER'),
                   current_setting('neon.branch_id', true)
            FROM pg_roles AS role
            WHERE role.rolname = current_user
        """)
        row = cursor.fetchone()
    finally:
        cursor.close()
        dbapi_connection.rollback()
    if not row or str(row[0]) != expected_database:
        raise RuntimeError("ARTIFACT_INTEGRITY_LIVE_DATABASE_MISMATCH")
    if str(row[1]) != expected_role or str(row[2]) != expected_role:
        raise RuntimeError("ARTIFACT_INTEGRITY_LIVE_ROLE_MISMATCH")
    if bool(row[3]) or bool(row[4]):
        raise RuntimeError("ARTIFACT_INTEGRITY_RUNTIME_ROLE_ELEVATED")
    if str(row[6] or "") != expected_branch_id:
        raise RuntimeError("ARTIFACT_INTEGRITY_LIVE_BRANCH_MISMATCH")
    if bool(row[5]):
        raise RuntimeError("ARTIFACT_INTEGRITY_RUNTIME_ROLE_HAS_OWNER_MEMBERSHIP")


def _build_engine() -> tuple[Any, Callable[[], Session]]:
    target_name = os.environ.get(TARGET_ENV, "")
    raw_url = os.environ.get(DATABASE_URL_ENV, "").strip()
    if target_name == _PRODUCTION_TARGET:
        if os.environ.get("TTL_ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION") != "1":
            raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_PRODUCTION_COLOCATION_MARKER_MISSING")
        # Reuse the already-configured API URL; never rewrite DATABASE_URL or .env.
        raw_url = raw_url or settings.DATABASE_URL
    if not raw_url:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_URL_NOT_PROVISIONED")
    try:
        url = validate_artifact_integrity_database_url(
            raw_url,
            target_name=target_name,
            expected_host=os.environ.get(EXPECTED_HOST_ENV, ""),
            expected_database=os.environ.get(EXPECTED_DATABASE_ENV, ""),
            expected_role=os.environ.get(EXPECTED_ROLE_ENV, ""),
            production_url=settings.DATABASE_URL,
        )
    except ArtifactIntegrityDatabaseUnavailable:
        raise
    except Exception as exc:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_CONFIGURATION_INVALID") from exc

    kwargs: dict[str, Any] = {
        "connect_args": {
            "connect_timeout": 10,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 5,
            "application_name": "ttl-artifact-integrity-v2",
        },
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_reset_on_return": "rollback",
        "pool_size": 2,
        "max_overflow": 3,
        "pool_timeout": 15,
        "pool_use_lifo": True,
        "future": True,
    }
    try:
        if target_name == _PRODUCTION_TARGET:
            expected_role = _PRODUCTION_ROLE
            expected_database = _PRODUCTION_DATABASE
            expected_branch_id = _PRODUCTION_BRANCH_ID
        else:
            expected_role = _APPROVED_ROLE
            expected_database = _APPROVED_DATABASE
            expected_branch_id = _APPROVED_BRANCH_ID
        engine = create_engine(url, **kwargs)
        event.listen(
            engine,
            "connect",
            partial(
                _verify_connection_role,
                expected_role=expected_role,
                expected_database=expected_database,
                expected_branch_id=expected_branch_id,
            ),
        )
        factory = sessionmaker(
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            bind=engine,
        )
        return engine, factory
    except Exception as exc:
        raise ArtifactIntegrityDatabaseUnavailable("ARTIFACT_INTEGRITY_DATABASE_ENGINE_INITIALIZATION_FAILED") from exc


def get_artifact_integrity_session_factory() -> Callable[[], Session]:
    """Return a lazily initialized session factory for the isolated AIV2 target."""
    global _engine, _session_factory
    with _engine_lock:
        if _session_factory is None:
            _engine, _session_factory = _build_engine()
        return _session_factory


def get_artifact_integrity_session() -> Session:
    """Create one independent AIV2 Session; caller owns close/rollback."""
    return get_artifact_integrity_session_factory()()


def dispose_artifact_integrity_database() -> None:
    global _engine, _session_factory
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None


def close_artifact_integrity_session(session: Session) -> None:
    """Rollback any uncommitted work, close the connection, then clear metadata."""
    try:
        if session.in_transaction():
            session.rollback()
    finally:
        try:
            session.close()
        finally:
            clear_rls_context(session)


__all__ = [
    "ArtifactIntegrityDatabaseUnavailable",
    "close_artifact_integrity_session",
    "dispose_artifact_integrity_database",
    "get_artifact_integrity_session",
    "get_artifact_integrity_session_factory",
    "validate_artifact_integrity_database_url",
]
