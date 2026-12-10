"""Recover only the synthetic tenant left by the blocked IEC E2E run.

Requires explicit workspace/user IDs from the failed-run output, exact staging
host/database guards, matching app engine, zero Registry rows, synthetic root
identity validation, a complete dry-run cleanup graph, and an explicit console
confirmation before deleting anything.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import MetaData, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import iec_staging_claim_acquisition_e2e as e2e  # reuse the reviewed cleanup graph; never run its main()

EXPECTED_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
RECOVERY_TOKEN = "CLEANUP_FAILED_IEC_E2E_WORKSPACE_12_OWNER_12"
IDENTITY_KEYS = (
    "institutional_profile_id",
    "source_node_id",
    "psc_id",
    "system_connection_id",
    "grant_id",
    "authorization_scope_ref",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def url_identity(value: Any) -> tuple[str, str, str]:
    return (
        str(getattr(value, "drivername", "") or "").lower(),
        str(getattr(value, "host", "") or "").lower(),
        str(getattr(value, "database", "") or "").lower(),
    )


def count_rows(connection: Any, table: Any, clause: Any | None = None) -> int:
    query = select(func.count()).select_from(table)
    if clause is not None:
        query = query.where(clause)
    return int(connection.execute(query).scalar_one())


def main() -> int:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    require(raw_url, "DATABASE_URL was not supplied. URL value suppressed.")
    try:
        supplied_url = make_url(raw_url)
    except Exception:
        raise RuntimeError("DATABASE_URL is invalid; its value is suppressed.") from None
    supplied_identity = url_identity(supplied_url)
    require(supplied_identity[0].startswith("postgresql") or supplied_identity[0] == "postgres", "Recovery accepts PostgreSQL staging only.")
    require(supplied_identity[1] == EXPECTED_HOST, "Database host does not match the reviewed iec-staging host. No cleanup performed.")
    require(supplied_identity[2] == EXPECTED_DATABASE, "Database name does not match the reviewed iec-staging database. No cleanup performed.")
    require(os.environ.get("ENVIRONMENT", "").strip().lower() == "test", "ENVIRONMENT must be test for recovery.")
    require(os.environ.get("TTL_IEC_CLAIM_ACQUISITION_ENABLED", "").strip().lower() == "false", "Acquisition must remain disabled during cleanup recovery.")
    require(os.environ.get("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "").strip().lower() == "false", "Fixture loopback permission must remain disabled during cleanup recovery.")

    try:
        workspace_id = int(os.environ.get("IEC_RECOVERY_WORKSPACE_ID", ""))
        owner_id = int(os.environ.get("IEC_RECOVERY_OWNER_USER_ID", ""))
    except ValueError:
        raise RuntimeError("Recovery workspace/user IDs are missing or invalid.") from None
    require(workspace_id == 12 and owner_id == 12, "This reviewed recovery script is restricted to reported synthetic workspace 12 / owner 12.")

    # Import app DB settings only after URL, destination, and disabled gates are checked.
    from app.core.config import settings
    from app.core.db import engine

    settings_identity = url_identity(make_url(settings.DATABASE_URL))
    engine_identity = url_identity(engine.url)
    require(settings_identity == supplied_identity, "Pydantic settings do not match supplied staging URL identity.")
    require(engine_identity[0].startswith("postgresql") and engine_identity[1:] == supplied_identity[1:], "Application SQLAlchemy engine does not match the guarded staging identity.")

    is_postgres = getattr(engine.dialect, "name", "") == "postgresql"
    require(is_postgres, "Application engine is not PostgreSQL.")
    metadata = MetaData()
    metadata.reflect(bind=engine, schema="public")
    tables = {table.fullname: table for table in metadata.tables.values() if table.schema == "public"}
    required = ("public.users", "public.workspaces", "public.workspace_memberships", "public.ucs_claims", "public.v2_evidence_registry")
    require(all(name in tables for name in required), "One or more required recovery tables are missing. No cleanup performed.")

    with engine.connect() as connection:
        current_database = str(connection.execute(text("SELECT current_database()")).scalar_one()).lower()
        require(current_database == EXPECTED_DATABASE, "current_database() does not match expected staging database.")
        users = tables["public.users"]
        workspaces = tables["public.workspaces"]
        memberships = tables["public.workspace_memberships"]
        claims = tables["public.ucs_claims"]
        registry = tables["public.v2_evidence_registry"]

        user_rows = e2e._rows_for_table(connection, users, users.c.id == owner_id)
        workspace_rows = e2e._rows_for_table(connection, workspaces, workspaces.c.id == workspace_id)
        require(len(user_rows) == 1 and len(workspace_rows) == 1, "Expected exactly one reported synthetic user and workspace; no cleanup performed.")
        user = user_rows[0]
        workspace = workspace_rows[0]
        email = str(user.get("email") or "")
        user_name = str(user.get("name") or "")
        workspace_name = str(workspace.get("name") or "")
        require(re.fullmatch(r"iec-claim-e2e-[0-9a-f]+@example\.invalid", email) is not None, "Owner email does not match the synthetic E2E marker; no cleanup performed.")
        require(user_name.startswith("IEC Claim E2E "), "Owner name does not match the synthetic E2E marker; no cleanup performed.")
        require(workspace_name.startswith("IEC Claim E2E Workspace "), "Workspace name does not match the synthetic E2E marker; no cleanup performed.")
        member_rows = e2e._rows_for_table(
            connection, memberships,
            (memberships.c.workspace_id == workspace_id) & (memberships.c.user_id == owner_id),
        )
        require(any(str(row.get("role", "")).lower() == "owner" for row in member_rows), "Synthetic owner membership was not found; no cleanup performed.")

        registry_before = count_rows(connection, registry)
        workspace_registry_before = count_rows(connection, registry, registry.c.workspace_id == workspace_id)
        claims_before = count_rows(connection, claims, claims.c.workspace_id == workspace_id)
        require(registry_before == 0 and workspace_registry_before == 0, "Registry is not empty as expected for this pre-acquisition failure; stop for manual review.")
        require(claims_before == 0, "A UCS claim row exists despite the reported 422; stop for manual review rather than broadening cleanup.")

        workspace_rows_by_table: dict[str, list[dict[str, Any]]] = {}
        for table_name, table in tables.items():
            if "workspace_id" not in table.c:
                continue
            scope_value = e2e._workspace_scope_value(table.c.workspace_id, workspace_id)
            rows = e2e._rows_for_table(connection, table, table.c.workspace_id == scope_value)
            if rows:
                workspace_rows_by_table[table_name] = rows

    require(workspace_rows_by_table, "No workspace-scoped rows were found. Refusing cleanup because the target set is ambiguous.")
    print("RECOVERY_DATABASE_AND_APP_ENGINE: PASS")
    print("RECOVERY_TARGET_WORKSPACE_ID: 12")
    print("RECOVERY_TARGET_OWNER_USER_ID: 12")
    print("RECOVERY_OWNER_IDENTITY: SYNTHETIC_EXAMPLE_INVALID_CONFIRMED")
    print("FAILED_RUN_CLAIM_ROWS: 0")
    print("REGISTRY_ROWS_BEFORE_RECOVERY: 0")
    print("WORKSPACE_SCOPED_INVENTORY:")
    for table_name in sorted(workspace_rows_by_table):
        print(f"  {table_name}; ROWS={len(workspace_rows_by_table[table_name])}")

    identities: dict[str, Any] = {}
    for key in IDENTITY_KEYS:
        unique: dict[tuple[str, str], Any] = {}
        for rows in workspace_rows_by_table.values():
            for row in rows:
                if key not in row:
                    continue
                value = row.get(key)
                if value is None or (isinstance(value, str) and not value.strip()):
                    continue
                unique[(type(value).__name__, repr(value))] = value
        if len(unique) > 1:
            raise RuntimeError(f"Multiple distinct {key} values were found in workspace-scoped rows; no cleanup performed.")
        if unique:
            identities[key] = next(iter(unique.values()))
    # Deliberately do NOT supply `connection_id`: the institutional system
    # connection ID is a string and must not be compared with broker_credentials.connection_id (integer).
    print("UNSCOPED_SYNTHETIC_IDENTITY_KEYS_FOUND:", ",".join(sorted(identities.keys())) or "none")
    planned_tables = e2e._cleanup_synthetic_tenant(
        engine, workspace_id=workspace_id, owner_user_id=owner_id,
        identities=identities, dry_run=True,
    )
    require(planned_tables > 0, "Cleanup planner found no rows; refusing ambiguous recovery.")
    print(f"RECOVERY_CLEANUP_PLAN: PASS; TARGETED_TABLES={planned_tables}")
    print("No rows have been deleted yet.")
    confirmation = input(f"Type {RECOVERY_TOKEN} to delete only this verified synthetic tenant: ").strip()
    require(confirmation == RECOVERY_TOKEN, "Recovery confirmation mismatch; no rows were deleted.")

    # The shared cleanup helper builds all selectors and deletion order first; writes
    # happen in one transaction, so a constraint error rolls back the entire cleanup.
    e2e._cleanup_synthetic_tenant(
        engine, workspace_id=workspace_id, owner_user_id=owner_id,
        identities=identities, dry_run=False,
    )
    remaining_tables = e2e._cleanup_synthetic_tenant(
        engine, workspace_id=workspace_id, owner_user_id=owner_id,
        identities=identities, dry_run=True,
    )
    require(remaining_tables == 0, f"Cleanup verification found rows in {remaining_tables} targeted tables.")
    with engine.connect() as connection:
        registry_after = count_rows(connection, registry)
        user_after = count_rows(connection, users, users.c.id == owner_id)
        workspace_after = count_rows(connection, workspaces, workspaces.c.id == workspace_id)
        claims_after = count_rows(connection, claims, claims.c.workspace_id == workspace_id)
    require(registry_after == registry_before == 0, "Registry row count changed during recovery.")
    require(user_after == 0 and workspace_after == 0, "Synthetic root user/workspace still exists after cleanup.")
    require(claims_after == 0, "Unexpected synthetic UCS claim remains after cleanup.")
    print("SYNTHETIC_TENANT_REMAINING_TARGET_TABLES: 0")
    print("REGISTRY_ROWS_AFTER_RECOVERY: 0")
    print("RECOVERY_SYNTHETIC_TENANT_CLEANUP: PASS")
    print("RECOVERY_REGISTRY_UNCHANGED: True")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as exc:
        # Don't print DB URLs, credentials, raw rows, or a traceback.
        print("IEC_STAGING_FAILED_E2E_RECOVERY: BLOCKED")
        print("EXCEPTION_TYPE:", type(exc).__name__)
        text_value = str(exc)
        text_value = re.sub(r"(?i)postgres(?:ql)?(?:\+[a-z0-9_]+)?://\S+", "[REDACTED_DATABASE_URL]", text_value)
        text_value = re.sub(r"(?i)(password|token|secret|authorization)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]", text_value)
        print("REASON:", text_value[:600])
        print("DO_NOT_RERUN_UNTIL_REVIEWED: True")
        sys.exit(2)
