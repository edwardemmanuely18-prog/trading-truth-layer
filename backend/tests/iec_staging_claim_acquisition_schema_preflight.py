"""Read-only preflight for the TTL IEC claim-acquisition staging schema.

This script verifies the reviewed dedicated staging PostgreSQL target, the
application's Pydantic/SQLAlchemy URL binding, required UCS/PSC/IEC/Registry
tables, the workspace-scoped Registry hash index, and route mounting. It does
not create users, workspaces, claims, profiles, grants, or evidence; does not
send requests to the fixture; and does not enable acquisition.
"""
from __future__ import annotations

import os
from typing import Iterable

from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url

EXPECTED_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
EXPECTED_ROUTE = (
    "/api/workspaces/{workspace_id}/institutional-evidence-connectivity/"
    "profiles/{profile_id}/institutional-sources/{system_connection_id}/"
    "claims/{claim_id}/versions/{claim_version_number}/acquisitions"
)

REQUIRED_PUBLIC_TABLES = frozenset(
    {
        # Real JWT and workspace authorization.
        "users",
        "workspaces",
        "workspace_memberships",
        # Canonical UCS claim and materialized snapshot owners.
        "ucs_claims",
        "ucs_claim_snapshots",
        # Provider Source Context / capability persistence.
        "provider_source_contexts",
        "provider_source_context_versions",
        "provider_source_context_events",
        "provider_source_connection_bindings",
        "provider_source_capabilities",
        "provider_evidence_profiles",
        # IEC topology, connection, grants, events and coverage.
        "iec_institutional_profiles",
        "iec_source_nodes",
        "iec_source_relationships",
        "iec_authorization_grants",
        "iec_connection_events",
        "iec_event_delivery_outbox",
        "iec_coverage_snapshots",
        "iec_institutional_system_connections",
        # Canonical durable Evidence Registry.
        "v2_evidence_registry",
    }
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _url_identity(url: object) -> tuple[str, str, str]:
    """Return only driver/host/database; never expose username or password."""
    driver = str(getattr(url, "drivername", "") or "").lower()
    host = str(getattr(url, "host", "") or "").lower()
    database = str(getattr(url, "database", "") or "").lower()
    return driver, host, database


def _registry_count(engine: object) -> int:
    with engine.connect() as connection:  # type: ignore[attr-defined]
        return int(
            connection.execute(
                text("SELECT COUNT(*) FROM public.v2_evidence_registry")
            ).scalar_one()
        )


def _check_index(engine: object) -> None:
    query = text(
        """
        SELECT ix.indisunique, ix.indisvalid, ix.indislive
        FROM pg_class t
        JOIN pg_namespace n ON n.oid = t.relnamespace
        JOIN pg_index ix ON ix.indrelid = t.oid
        JOIN pg_class i ON i.oid = ix.indexrelid
        WHERE n.nspname = 'public'
          AND t.relname = 'v2_evidence_registry'
          AND i.relname = 'uq_v2_evidence_registry_workspace_hash'
        """
    )
    with engine.connect() as connection:  # type: ignore[attr-defined]
        row = connection.execute(query).first()
    _require(
        bool(row and row[0] and row[1] and row[2]),
        "Canonical Registry unique workspace/hash index is missing, invalid, or not live.",
    )
    print("REGISTRY_WORKSPACE_HASH_INDEX_VALID: True")


def _required_tables(engine: object) -> None:
    inspector = inspect(engine)
    available = set(inspector.get_table_names(schema="public"))
    missing = sorted(REQUIRED_PUBLIC_TABLES - available)
    if missing:
        print("REQUIRED_PUBLIC_TABLES_PRESENT: False")
        print("REQUIRED_TABLE_COUNT:", len(REQUIRED_PUBLIC_TABLES))
        print("AVAILABLE_REQUIRED_TABLE_COUNT:", len(REQUIRED_PUBLIC_TABLES) - len(missing))
        print("MISSING_REQUIRED_TABLES:", ", ".join(missing))
        raise RuntimeError(
            "Staging schema is incomplete for the claim-acquisition end-to-end test. "
            "Do not migrate or create tables as part of this preflight."
        )
    print("REQUIRED_PUBLIC_TABLES_PRESENT: True")
    print("REQUIRED_TABLE_COUNT:", len(REQUIRED_PUBLIC_TABLES))


def main() -> int:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    _require(bool(raw_url), "DATABASE_URL was not supplied by the secure staging runner.")
    supplied_url = make_url(raw_url)
    supplied_identity = _url_identity(supplied_url)
    _require(
        supplied_identity[0].startswith("postgresql") or supplied_identity[0] == "postgres",
        "Safety stop: staging preflight requires PostgreSQL, never SQLite or another driver.",
    )
    _require(supplied_identity[1] == EXPECTED_HOST, "Safety stop: supplied host is not the reviewed iec-staging host.")
    _require(supplied_identity[2] == EXPECTED_DATABASE, "Safety stop: supplied database is not the reviewed iec-staging database.")
    _require(
        os.environ.get("TTL_IEC_CLAIM_ACQUISITION_ENABLED", "").strip().lower() == "false",
        "Safety stop: acquisition must be explicitly false during schema preflight.",
    )
    _require(
        os.environ.get("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "").strip().lower() == "false",
        "Safety stop: fixture loopback is not enabled during schema preflight.",
    )

    # These imports deliberately occur only after the runner has supplied the
    # URL. No FastAPI lifespan or application server is started by this script.
    from app.core.config import settings
    from app.core.db import engine
    from app.main import app

    settings_identity = _url_identity(make_url(settings.DATABASE_URL))
    engine_identity = _url_identity(engine.url)
    _require(settings_identity == supplied_identity, "Pydantic settings did not resolve to the supplied staging URL identity.")
    _require(engine_identity[1:] == (EXPECTED_HOST, EXPECTED_DATABASE), "SQLAlchemy engine is not bound to the reviewed staging host/database.")
    _require(engine_identity[0].startswith("postgresql"), "SQLAlchemy application engine is not using PostgreSQL.")

    print("DATABASE_HOST_MATCHES_STAGING: True")
    print("DATABASE_NAME_MATCHES: True")
    print("DATABASE_DRIVER_IS_POSTGRESQL: True")
    print("PYDANTIC_SETTINGS_ENGINE_MATCH: True")
    print("ACQUISITION_DISABLED_FOR_PREFLIGHT: True")
    print("FIXTURE_LOOPBACK_DISABLED_FOR_PREFLIGHT: True")

    # Confirm connectivity, schema and Registry state using read-only SQL.
    with engine.connect() as connection:
        connection.execute(text("SELECT 1")).scalar_one()
        current_db = str(connection.execute(text("SELECT current_database()")).scalar_one())
    _require(current_db.lower() == EXPECTED_DATABASE, "PostgreSQL current_database() does not match the reviewed staging database.")
    print("DATABASE_CONNECTION: PASS")

    _required_tables(engine)
    _check_index(engine)

    registry_before = _registry_count(engine)
    paths = {str(getattr(route, "path", "")) for route in app.routes}
    _require(EXPECTED_ROUTE in paths, "Claim-scoped IEC acquisition route is not mounted in app.main.")
    print("APP_IMPORT_AND_CLAIM_ACQUISITION_ROUTE_MOUNT: PASS")
    print("REGISTRY_ROWS_BEFORE:", registry_before)

    registry_after = _registry_count(engine)
    _require(registry_after == registry_before, "Registry row count changed during a read-only preflight.")
    print("REGISTRY_ROWS_AFTER:", registry_after)
    print("REGISTRY_UNCHANGED: True")
    print("IEC_CLAIM_ACQUISITION_SCHEMA_PREFLIGHT: PASS")
    print("NEXT_GATE: Review the complete output before any acquisition test.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Do not print connection URLs, credentials, or traceback locals.
        print("IEC_CLAIM_ACQUISITION_SCHEMA_PREFLIGHT: BLOCKED")
        print(f"REASON: {type(exc).__name__}: {str(exc)}")
        raise SystemExit(2)
