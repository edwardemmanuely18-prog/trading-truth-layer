"""Controlled real-route IEC acquisition E2E against dedicated synthetic staging.

This runner uses the app's real SQLAlchemy engine, JWT authentication, workspace
RBAC, IEC/PSC APIs, canonical UCS API, institutional fixture HTTP server, UEA
synchronizer and durable Evidence Registry. All created tenant data and the one
synthetic evidence row are removed in dependency order. It never invokes claim
materialization, lifecycle transitions, or TVS.

The PowerShell parent must set the dedicated staging URL and exact test-only
feature gates before this module imports app.main. Never point it to production.
"""
from __future__ import annotations

import json
import os
import re
import sys
import traceback
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from sqlalchemy import MetaData, and_, delete, func, inspect, or_, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

EXPECTED_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
FIXTURE_BASE_URL = "http://127.0.0.1:8877"
FIXTURE_MARKER = "SYNTHETIC_FIXTURE_ONLY"
SYSTEM_ID = "ttl-synthetic-institutional-source"
SYSTEM_NAME = "TTL Synthetic Institutional Source Fixture"
SCHEMA_VERSION = "synthetic-schema-1.1"
EXPECTED_ROUTE = (
    "/api/workspaces/{workspace_id}/institutional-evidence-connectivity/"
    "profiles/{profile_id}/institutional-sources/{system_connection_id}/"
    "claims/{claim_id}/versions/{claim_version_number}/acquisitions"
)
REQUIRED_PUBLIC_TABLES = frozenset(
    {
        "users", "workspaces", "workspace_memberships",
        "ucs_claims", "ucs_claim_snapshots",
        "provider_source_contexts", "provider_source_context_versions",
        "provider_source_context_events", "provider_source_connection_bindings",
        "provider_source_capabilities", "provider_evidence_profiles",
        "iec_institutional_profiles", "iec_source_nodes", "iec_source_relationships",
        "iec_authorization_grants", "iec_connection_events", "iec_event_delivery_outbox",
        "iec_coverage_snapshots", "iec_institutional_system_connections",
        "v2_evidence_registry",
    }
)


class E2EFailure(RuntimeError):
    """Expected safe test failure with no credential-bearing details."""


class ReadinessOnlyComplete(Exception):
    """Sentinel: readiness diagnostic completed; always run synthetic cleanup."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise E2EFailure(message)


def _url_identity(url: Any) -> tuple[str, str, str]:
    return (
        str(getattr(url, "drivername", "") or "").lower(),
        str(getattr(url, "host", "") or "").lower(),
        str(getattr(url, "database", "") or "").lower(),
    )


def _safe_text(value: Any) -> str:
    text_value = str(value or "")
    text_value = re.sub(r"(?i)postgres(?:ql)?(?:\+[a-z0-9_]+)?://\S+", "[REDACTED_DATABASE_URL]", text_value)
    text_value = re.sub(r"(?i)(password|token|secret|authorization)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]", text_value)
    return text_value[:700]


def _fixture_get(path: str, *, timeout: float = 3.0) -> dict[str, Any]:
    request = Request(FIXTURE_BASE_URL + path, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            body = response.read(1024 * 1024)
    except (URLError, TimeoutError, OSError) as exc:
        raise E2EFailure(f"Synthetic fixture GET {path} failed ({type(exc).__name__}). Start the loopback fixture and retry only after reviewing cleanup status.") from None
    require(status == 200, f"Synthetic fixture GET {path} returned HTTP {status}.")
    try:
        parsed = json.loads(body.decode("utf-8"))
    except Exception:
        raise E2EFailure(f"Synthetic fixture GET {path} returned invalid JSON.") from None
    require(isinstance(parsed, dict), f"Synthetic fixture GET {path} must return a JSON object.")
    return parsed


def _fixture_preflight() -> None:
    info = _fixture_get("/fixture-info")
    health = _fixture_get("/health")
    capability = _fixture_get("/.well-known/ttl-capabilities")
    require(info.get("fixture") == FIXTURE_MARKER, "Fixture marker missing or mismatched.")
    require(info.get("system_id") == SYSTEM_ID, "Fixture system_id differs from the reviewed synthetic contract.")
    require(info.get("schema_version") == SCHEMA_VERSION, "Fixture schema version differs from the reviewed synthetic contract.")
    require(str(info.get("network_scope", "")).upper() == "LOOPBACK_ONLY", "Fixture does not declare loopback-only network scope.")
    require(info.get("persistence") == "NONE", "Fixture must explicitly declare persistence NONE.")
    require(str(health.get("status", "")).lower() == "ok" and health.get("fixture") == FIXTURE_MARKER, "Fixture health check did not prove the synthetic marker.")
    require(capability.get("contract") == "TTL_INSTITUTIONAL_SOURCE_API" and str(capability.get("version")) == "1.1", "Fixture must expose institutional capability contract 1.1.")
    require(capability.get("system_id") == SYSTEM_ID and capability.get("schema_version") == SCHEMA_VERSION, "Fixture capability identity does not match the reviewed contract.")
    families = capability.get("family_capabilities")
    require(isinstance(families, list), "Fixture capability contract is missing family_capabilities.")
    trading = [item for item in families if isinstance(item, dict) and item.get("evidence_family") == "TRADING_ACTIVITY"]
    require(len(trading) == 1, "Fixture must declare exactly one TRADING_ACTIVITY family.")
    item = trading[0]
    require(item.get("record_types") == ["DEAL"], "Fixture TRADING_ACTIVITY must declare only DEAL.")
    require(set(item.get("fields", [])) >= {"deal_id", "account_id", "deal_time", "symbol", "realized_pnl", "commission"}, "Fixture DEAL fields do not satisfy the reviewed contract.")
    require(any(str(granularity).strip().lower() == "transaction" for granularity in item.get("granularities", [])), "Fixture DEAL capability is missing transaction granularity.")
    print("FIXTURE_LOOPBACK_HEALTH_AND_CAPABILITY_V1_1: PASS")
    print("FIXTURE_MARKER: SYNTHETIC_FIXTURE_ONLY")


def _safe_api_detail(response: Any) -> str:
    try:
        body = response.json()
    except Exception:
        return f"HTTP {response.status_code}; non-JSON response body suppressed"
    detail = body.get("detail", body) if isinstance(body, dict) else body
    return _safe_text(json.dumps(detail, sort_keys=True, default=str, ensure_ascii=True))


def _api(client: TestClient, method: str, path: str, *, headers: dict[str, str], expected: int, json_body: dict[str, Any] | None = None, label: str) -> dict[str, Any]:
    sender = getattr(client, method.lower())
    response = sender(path, headers=headers, json=json_body) if json_body is not None else sender(path, headers=headers)
    require(
        response.status_code == expected,
        f"{label}: expected HTTP {expected}, got {response.status_code}; detail={_safe_api_detail(response)}",
    )
    if expected == 204 or not response.content:
        return {}
    try:
        payload = response.json()
    except Exception:
        raise E2EFailure(f"{label}: successful response was not JSON.") from None
    require(isinstance(payload, dict), f"{label}: response root must be an object.")
    return payload


def _count_registry(engine: Any) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry")).scalar_one())


def _preflight_staging(*, readiness_only: bool = False) -> tuple[Any, Any, int]:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    require(bool(raw_url), "DATABASE_URL was not supplied by the hidden staging runner.")
    try:
        supplied = make_url(raw_url)
    except Exception:
        raise E2EFailure("Supplied DATABASE_URL is not a valid SQLAlchemy URL; value suppressed.") from None
    ident = _url_identity(supplied)
    require(ident[0].startswith("postgresql") or ident[0] == "postgres", "Safety stop: only PostgreSQL staging is permitted.")
    require(ident[1] == EXPECTED_HOST, "Safety stop: database host does not match the reviewed iec-staging host.")
    require(ident[2] == EXPECTED_DATABASE, "Safety stop: database name does not match the reviewed iec-staging database.")
    require(os.environ.get("ENVIRONMENT", "").strip().lower() == "test", "Safety stop: ENVIRONMENT must be test in the child process.")
    acquisition_gate_enabled = os.environ.get("TTL_IEC_CLAIM_ACQUISITION_ENABLED", "").strip().lower() == "true"
    if readiness_only:
        require(not acquisition_gate_enabled, "Readiness-only diagnostic requires the acquisition gate to remain disabled.")
    else:
        require(acquisition_gate_enabled, "The acquisition gate must be enabled only in this dedicated test process.")
    require(os.environ.get("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "").strip().lower() == "true", "Exact fixture loopback policy must be enabled only in this dedicated test process.")
    require(os.environ.get("IEC_EXPECTED_STAGING_HOST", "").strip().lower() == EXPECTED_HOST, "Expected staging host guard is missing/mismatched.")
    require(os.environ.get("IEC_EXPECTED_STAGING_DATABASE", "").strip().lower() == EXPECTED_DATABASE, "Expected staging database guard is missing/mismatched.")
    try:
        maximum_age = int(os.environ.get("TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS", ""))
    except ValueError:
        raise E2EFailure("Connection-test max-age setting must be an integer.") from None
    require(1 <= maximum_age <= 3600, "Connection-test max-age must be between 1 and 3600 seconds.")

    # Only import application/database after all process configuration is verified.
    from app.core.config import settings
    from app.core.db import SessionLocal, engine
    from app.core.security import create_access_token
    from app.main import app
    from app.models.user import User
    from app.models.workspace import Workspace
    from app.models.workspace_membership import WorkspaceMembership
    from app.models.evidence_registry import EvidenceRegistryModel

    settings_identity = _url_identity(make_url(settings.DATABASE_URL))
    engine_identity = _url_identity(engine.url)
    require(settings_identity == ident, "Pydantic settings did not resolve to the supplied staging URL identity.")
    # SQLAlchemy may normalize postgresql:// into postgresql+psycopg:// (or an
    # installed driver equivalent). Host/database must match exactly, and the
    # final engine must still be PostgreSQL; do not require driver strings to be
    # byte-identical across URL normalization.
    require(
        engine_identity[0].startswith("postgresql") and engine_identity[1:] == ident[1:],
        "The application's SQLAlchemy engine did not bind to the supplied staging host/database using PostgreSQL.",
    )
    with engine.connect() as connection:
        connection.execute(text("SELECT 1")).scalar_one()
        current_db = str(connection.execute(text("SELECT current_database()")).scalar_one())
        tables = set(connection.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")).scalars().all())
        index = connection.execute(text("""
            SELECT ix.indisunique, ix.indisvalid, ix.indislive
            FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
            JOIN pg_index ix ON ix.indrelid=t.oid JOIN pg_class i ON i.oid=ix.indexrelid
            WHERE n.nspname='public' AND t.relname='v2_evidence_registry'
              AND i.relname='uq_v2_evidence_registry_workspace_hash'
        """)).first()
    require(current_db.lower() == EXPECTED_DATABASE, "PostgreSQL current_database() differs from expected staging database.")
    missing = sorted(REQUIRED_PUBLIC_TABLES - tables)
    require(not missing, f"Required staging schema tables missing: {', '.join(missing)}. No test rows were created.")
    require(bool(index and index[0] and index[1] and index[2]), "Canonical Registry workspace/hash unique index is not unique, valid and live.")
    require(not app.dependency_overrides, "FastAPI app contains dependency overrides; refusing to claim a real auth/DB route test.")
    paths = {str(getattr(route, "path", "")) for route in app.routes}
    require(EXPECTED_ROUTE in paths, "Claim-scoped acquisition route is not mounted in app.main.")
    registry_before = _count_registry(engine)
    # Staging preflight previously reported zero Registry rows. Refuse to run on a
    # staging database that now contains unrelated evidence, because cleanup proof
    # must be unambiguous for the first real end-to-end acquisition.
    require(registry_before == 0, f"Safety stop: staging Registry is not empty (rows={registry_before}); no E2E fixtures created.")
    print("STAGING_DATABASE_AND_APP_ENGINE: PASS")
    print("REQUIRED_UCS_PSC_IEC_REGISTRY_TABLES: 20/20")
    print("REGISTRY_WORKSPACE_HASH_UNIQUE_INDEX: PASS")
    print("AUTHENTICATED_CLAIM_ACQUISITION_ROUTE_MOUNTED: PASS")
    if readiness_only:
        print("ACQUISITION_GATE: DISABLED_FOR_READINESS_DIAGNOSTIC")
    else:
        print("ACQUISITION_GATE: ENABLED_ONLY_IN_THIS_RUNNER_PROCESS")
    print("REGISTRY_ROWS_BEFORE: 0")
    return (app, (SessionLocal, create_access_token, User, Workspace, WorkspaceMembership, EvidenceRegistryModel, engine), registry_before)


def _rows_for_table(connection: Any, table: Any, where_clause: Any) -> list[dict[str, Any]]:
    return [dict(row._mapping) for row in connection.execute(select(table).where(where_clause)).all()]


def _row_key(table: Any, row: dict[str, Any]) -> tuple[Any, ...]:
    pk = list(table.primary_key.columns)
    if pk:
        return tuple(row[column.name] for column in pk)
    # Most application tables have primary keys. This fallback gives deterministic
    # target identity for keyless link tables using their reflected column values.
    return tuple(repr(row[column.name]) for column in table.columns)


def _workspace_scope_value(column: Any, workspace_id: int) -> Any:
    """Coerce the newly created workspace identifier to a reflected column type."""
    try:
        python_type = column.type.python_type
    except (AttributeError, NotImplementedError):
        python_type = int
    if python_type is int:
        return workspace_id
    if python_type is str:
        return str(workspace_id)
    raise E2EFailure(
        f"Cleanup found an unsupported workspace_id type in table {column.table.fullname}; no deletes were run."
    )


def _cleanup_synthetic_tenant(
    engine: Any,
    *,
    workspace_id: int | None,
    owner_user_id: int | None,
    identities: dict[str, Any] | None = None,
    dry_run: bool = False,
) -> int:
    """Delete only rows connected to the new synthetic workspace/user.

    Unique returned profile/node/PSC/connection/grant/claim/evidence IDs are
    also seeded explicitly, because not every legacy PSC/claim child table has a
    workspace_id or a declared foreign key. The function validates the deletion
    graph and selectors in the same serializable transaction used for deletion.
    Any preflight or deletion error rolls back that transaction. With
    ``dry_run=True`` it validates and reports the plan without deleting rows.
    """
    if workspace_id is None and owner_user_id is None:
        return 0
    metadata = MetaData()
    is_postgresql = getattr(getattr(engine, "dialect", None), "name", "") == "postgresql"
    metadata.reflect(bind=engine, schema="public" if is_postgresql else None)
    tables = {
        table.fullname: table for table in metadata.tables.values()
        if (table.schema == "public" if is_postgresql else table.schema is None)
    }
    targets: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {name: {} for name in tables}

    def add_rows(table_name: str, rows: list[dict[str, Any]]) -> bool:
        if not rows:
            return False
        target = targets[table_name]
        changed = False
        table = tables[table_name]
        for row in rows:
            key = _row_key(table, row)
            if key not in target:
                target[key] = row
                changed = True
        return changed

    with engine.connect().execution_options(isolation_level="SERIALIZABLE") as connection:
        with connection.begin():
            # Unique synthetic workspace: all workspace-scoped rows created by this
            # test must belong to this one fresh tenant. No existing workspace rows
            # can share this freshly allocated workspace identity.
            if workspace_id is not None:
                for table_name, table in tables.items():
                    if "workspace_id" in table.c:
                        try:
                            scope_value = _workspace_scope_value(table.c.workspace_id, workspace_id)
                            rows = _rows_for_table(connection, table, table.c.workspace_id == scope_value)
                        except SQLAlchemyError:
                            raise E2EFailure(f"Cleanup could not inspect workspace-scoped table {table_name}; no partial cleanup attempted.") from None
                        add_rows(table_name, rows)
            user_table_name = "public.users" if is_postgresql else "users"
            workspace_table_name = "public.workspaces" if is_postgresql else "workspaces"
            if owner_user_id is not None and user_table_name in tables and "id" in tables[user_table_name].c:
                add_rows(user_table_name, _rows_for_table(connection, tables[user_table_name], tables[user_table_name].c.id == owner_user_id))
            if workspace_id is not None and workspace_table_name in tables and "id" in tables[workspace_table_name].c:
                add_rows(workspace_table_name, _rows_for_table(connection, tables[workspace_table_name], tables[workspace_table_name].c.id == workspace_id))

            # Seed exact server-generated identifiers where a legacy table might not
            # carry workspace_id and may lack a reflected FK. IDs were freshly
            # returned by this run's authenticated create endpoints.
            identity_values = dict(identities or {})
            identity_values = {key: value for key, value in identity_values.items() if value is not None and str(value).strip()}
            for table_name, table in tables.items():
                for column_name, identity_value in identity_values.items():
                    if column_name not in table.c:
                        continue
                    # claim_id can occur in auxiliary unrelated domains; when it is
                    # not workspace-scoped, constrain it to canonical UCS tables.
                    if column_name == "claim_id" and "workspace_id" not in table.c and not table.name.startswith("ucs_"):
                        continue
                    predicate = table.c[column_name] == identity_value
                    if "workspace_id" in table.c and workspace_id is not None:
                        scope_value = _workspace_scope_value(table.c.workspace_id, workspace_id)
                        predicate = and_(predicate, table.c.workspace_id == scope_value)
                    try:
                        add_rows(table_name, _rows_for_table(connection, table, predicate))
                    except SQLAlchemyError:
                        raise E2EFailure(f"Cleanup could not inspect identity-scoped table {table_name}; no partial cleanup attempted.") from None

            # Expand target closure through declared foreign keys, catching rows such
            # as claim versions or PSC child rows that do not have workspace_id.
            changed = True
            while changed:
                changed = False
                for child_name, child_table in tables.items():
                    for constraint in child_table.foreign_key_constraints:
                        elements = list(constraint.elements)
                        if not elements:
                            continue
                        parent_table = elements[0].column.table
                        parent_name = parent_table.fullname
                        if parent_name not in targets or not targets[parent_name]:
                            continue
                        # Composite FKs are selected by the complete tuple set.
                        parent_rows = list(targets[parent_name].values())
                        clause_values: list[Any] = []
                        for element in elements:
                            remote_col_name = element.column.name
                            clause_values.extend(row.get(remote_col_name) for row in parent_rows if row.get(remote_col_name) is not None)
                        if not clause_values:
                            continue
                        unique_values = list(dict.fromkeys(clause_values))
                        if len(elements) == 1:
                            child_column = child_table.c[elements[0].parent.name]
                            rows = _rows_for_table(connection, child_table, child_column.in_(unique_values))
                        else:
                            tuple_clauses = []
                            for parent_row in parent_rows:
                                pair = []
                                for element in elements:
                                    value = parent_row.get(element.column.name)
                                    if value is None:
                                        pair = []
                                        break
                                    pair.append(child_table.c[element.parent.name] == value)
                                if pair:
                                    tuple_clauses.append(and_(*pair))
                            if not tuple_clauses:
                                continue
                            rows = _rows_for_table(connection, child_table, or_(*tuple_clauses))
                        if workspace_id is not None and "workspace_id" in child_table.c:
                            expected_scope = _workspace_scope_value(
                                child_table.c.workspace_id, workspace_id
                            )
                            if any(
                                row.get("workspace_id") != expected_scope
                                for row in rows
                            ):
                                raise E2EFailure(
                                    f"Cleanup found dependent rows outside the synthetic workspace "
                                    f"in {child_name}; no deletes were run."
                                )
                        if add_rows(child_name, rows):
                            changed = True

            target_names = {name for name, rows in targets.items() if rows}
            if not target_names:
                return 0

            # Build child -> parent dependency graph for only rows we own. Kahn ordering
            # starting at children ensures dependent rows are deleted before parents.
            outgoing: dict[str, set[str]] = {name: set() for name in target_names}
            incoming_count: dict[str, int] = {name: 0 for name in target_names}
            for child_name in target_names:
                child_table = tables[child_name]
                for constraint in child_table.foreign_key_constraints:
                    elements = list(constraint.elements)
                    if not elements:
                        continue
                    parent_name = elements[0].column.table.fullname
                    if parent_name in target_names and parent_name != child_name and parent_name not in outgoing[child_name]:
                        outgoing[child_name].add(parent_name)
                        incoming_count[parent_name] += 1
            queue = deque(sorted(name for name, degree in incoming_count.items() if degree == 0))
            deletion_order: list[str] = []
            while queue:
                child = queue.popleft()
                deletion_order.append(child)
                for parent in sorted(outgoing[child]):
                    incoming_count[parent] -= 1
                    if incoming_count[parent] == 0:
                        queue.append(parent)
            if len(deletion_order) != len(target_names):
                cyclic = sorted(name for name in target_names if name not in deletion_order)
                raise E2EFailure(f"Cleanup dependency graph has a cycle; no deletes were run. Targeted tables: {', '.join(cyclic[:12])}")

            # Validate each selector against the planned row set in this transaction before deletion.
            selectors: dict[str, Any] = {}
            for table_name in target_names:
                table = tables[table_name]
                rows = list(targets[table_name].values())
                pk = list(table.primary_key.columns)
                if pk:
                    selectors[table_name] = or_(*[
                        and_(*(column == row[column.name] for column in pk))
                        for row in rows
                    ])
                elif "workspace_id" in table.c and workspace_id is not None:
                    scope_value = _workspace_scope_value(table.c.workspace_id, workspace_id)
                    selectors[table_name] = table.c.workspace_id == scope_value
                else:
                    # A keyless table reached only through an FK: delete using those exact
                    # FK values (already known to be children of our synthetic parent).
                    fk_columns = []
                    for constraint in table.foreign_key_constraints:
                        elements = list(constraint.elements)
                        if elements and elements[0].column.table.fullname in target_names:
                            fk_columns.extend(table.c[item.parent.name] for item in elements)
                    fk_columns = list({column.name: column for column in fk_columns}.values())
                    if not fk_columns:
                        raise E2EFailure(f"Cleanup cannot safely identify rows in keyless table {table_name}; no deletes were run.")
                    selectors[table_name] = or_(*[
                        and_(*(column == row[column.name] for column in fk_columns))
                        for row in rows
                    ])

            # Verify the planned selector against the same transaction snapshot.
            for table_name in sorted(target_names):
                table = tables[table_name]
                expected_signatures = sorted(
                    repr(_row_key(table, row))
                    for row in targets[table_name].values()
                )
                selected_rows = _rows_for_table(
                    connection, table, selectors[table_name]
                )
                selected_signatures = sorted(
                    repr(_row_key(table, row))
                    for row in selected_rows
                )
                if selected_signatures != expected_signatures:
                    raise E2EFailure(
                        f"Cleanup selector for {table_name} does not exactly match "
                        "its preflight row set; no deletes were run."
                    )

            if dry_run:
                print(f"CLEANUP_DEPENDENCY_GRAPH_PREFLIGHT_TABLES: {len(target_names)}")
                return len(target_names)

            for table_name in deletion_order:
                result = connection.execute(delete(tables[table_name]).where(selectors[table_name]))
                # Rowcount may be zero where a previous FK cascade removed the exact
                # child; rowcount is therefore diagnostic, not an error condition.
                print(f"CLEANUP_TABLE: {table_name}; ROWS={max(int(result.rowcount or 0), 0)}")
            return len(target_names)


def _recursive_find(value: Any, expected: str) -> bool:
    if isinstance(value, dict):
        return any(_recursive_find(key, expected) or _recursive_find(item, expected) for key, item in value.items())
    if isinstance(value, (list, tuple, set)):
        return any(_recursive_find(item, expected) for item in value)
    return str(value) == expected


def main() -> int:
    args = sys.argv[1:]
    if len(args) != len(set(args)) or any(arg != "--readiness-only" for arg in args):
        print("Unsupported or duplicate argument. Supported option: --readiness-only.")
        return 2
    readiness_only = "--readiness-only" in args
    app = auth_bundle = None
    client: TestClient | None = None
    owner_id: int | None = None
    workspace_id: int | None = None
    profile_id: str | None = None
    source_node_id: str | None = None
    psc_id: str | None = None
    connection_id: str | None = None
    grant_id: str | None = None
    claim_id: int | None = None
    claim_version: int | None = None
    canonical_evidence_id: str | None = None
    evidence_hash: str | None = None
    authorization_scope_ref: str | None = None
    registry_before: int | None = None
    test_succeeded = False
    failure: BaseException | None = None
    suffix = uuid4().hex

    try:
        _fixture_preflight()
        app, auth_bundle, registry_before = _preflight_staging(readiness_only=readiness_only)
        SessionLocal, create_access_token, User, Workspace, WorkspaceMembership, EvidenceRegistryModel, engine = auth_bundle

        owner_email = f"iec-claim-e2e-{suffix}@example.invalid"
        owner_name = f"IEC Claim E2E {suffix[:10]}"
        workspace_name = f"IEC Claim E2E Workspace {suffix[:10]}"

        with SessionLocal() as db:
            owner = User(email=owner_email, name=owner_name, role="member", password_hash=None, email_verified=True)
            workspace = Workspace(name=workspace_name)
            db.add_all([owner, workspace])
            db.flush()
            db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=owner.id, role="owner"))
            db.commit()
            owner_id, workspace_id = int(owner.id), int(workspace.id)
        print("SYNTHETIC_OWNER_AND_WORKSPACE_CREATED: PASS")
        print(f"SYNTHETIC_WORKSPACE_ID: {workspace_id}")

        token = create_access_token(str(owner_id))
        headers = {"Authorization": f"Bearer {token}"}
        # Do not use a TestClient context manager: this staging runner deliberately
        # skips app lifespan jobs and calls only the routes under test.
        client = TestClient(app)
        base = f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity"

        profile_payload = _api(
            client, "post", f"{base}/profiles", headers=headers, expected=201,
            json_body={
                "legal_name": f"Synthetic IEC staging profile {suffix[:8]}",
                "institution_type": "TEST",
                "jurisdiction": "TEST",
                "operating_model": "CLAIM_ACQUISITION_E2E",
                "metadata": {"synthetic": True, "fixture_marker": FIXTURE_MARKER, "purpose": "staging_claim_acquisition_e2e"},
            }, label="Create synthetic institutional profile",
        )
        profile_id = str(profile_payload.get("institutional_profile_id") or "")
        require(profile_id.startswith("institution:"), "Profile API returned no canonical profile ID.")
        print("API_SYNTHETIC_PROFILE_CREATE: PASS")

        connection_payload = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources", headers=headers, expected=201,
            json_body={
                "system_key": SYSTEM_ID,
                "system_name": SYSTEM_NAME,
                "vendor_name": "TTL Synthetic Fixture",
                "source_role": "TRADING",
                "environment": "TEST",
                "base_url": FIXTURE_BASE_URL,
                "health_path": "/health",
                "capabilities_path": "/.well-known/ttl-capabilities",
                "acquisition_path": "/api/v1/ttl/acquire",
                "auth_mode": "NONE",
                "credential_reference": None,
                "expected_schema_version": SCHEMA_VERSION,
                "evidence_families": ["TRADING_ACTIVITY", "RISK_POSITION"],
                "record_types": ["DEAL", "RISK_SNAPSHOT"],
                "fields": [
                    "deal_id", "account_id", "deal_time", "symbol", "realized_pnl", "commission",
                    "risk_snapshot_id", "portfolio_id", "observed_at", "gross_exposure", "net_exposure",
                    "margin_used", "currency",
                ],
                "source_metric_keys": ["fixture_var_99_1d", "fixture_gross_exposure_usd"],
            }, label="Register synthetic institutional connection",
        )
        connection_id = str(connection_payload.get("system_connection_id") or "")
        source_node_id = str(connection_payload.get("source_node_id") or "")
        psc_id = str(connection_payload.get("psc_id") or "")
        require(connection_id.startswith("iec-inst-api:") and source_node_id.startswith("iec-source:") and psc_id.startswith("psc:"), "Connection API did not return all canonical connection/node/PSC IDs.")
        require(connection_payload.get("acquisition_enabled") is False, "Connection declaration must not advertise acquisition enabled before explicit staging dispatch.")
        print("API_SYNTHETIC_CONNECTION_AND_PSC_CREATE: PASS")

        tested = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test", headers=headers,
            expected=200, json_body={"reason": f"{FIXTURE_MARKER}: staging E2E health check"}, label="Test fixture connection",
        )
        require(tested.get("evidence_acquired") is False, "Connection health test must not acquire evidence.")
        require(int((tested.get("test") or {}).get("http_status", 0)) == 200, "Fixture health test did not report HTTP 200.")
        print("API_CONNECTION_TEST_PASSED_WITHOUT_EVIDENCE: PASS")

        discovered = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/discover", headers=headers,
            expected=200, json_body={"reason": f"{FIXTURE_MARKER}: staging E2E capability discovery"}, label="Discover fixture capabilities",
        )
        require(discovered.get("evidence_acquired") is False, "Capability discovery must not acquire evidence.")
        require(discovered.get("acquisition_enabled") is False, "Capability discovery must not enable general acquisition.")
        require(int(discovered.get("psc_capability_profiles_registered", 0)) >= 1, "Discovery did not register family-scoped PSC capability metadata.")
        require((discovered.get("system") or {}).get("state") == "CAPABILITIES_DISCOVERED", "Connection state is not CAPABILITIES_DISCOVERED after discovery.")
        print("API_FAMILY_SCOPED_CAPABILITY_DISCOVERY: PASS")

        now = datetime.now(timezone.utc).replace(microsecond=0)
        start = now - timedelta(hours=2)
        end = now + timedelta(minutes=5)
        start_iso = start.isoformat().replace("+00:00", "Z")
        end_iso = end.isoformat().replace("+00:00", "Z")
        expires = (now + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
        authorization_scope_ref = f"synthetic-e2e-grant:{suffix}"
        grant_payload = _api(
            client, "post", f"{base}/profiles/{profile_id}/authorization-grants", headers=headers,
            expected=201,
            json_body={
                "source_node_ids": [source_node_id],
                "psc_ids": [psc_id],
                "operations": ["ACQUIRE_EVIDENCE"],
                "evidence_families": ["TRADING_ACTIVITY"],
                "record_types": ["DEAL"],
                "fields": ["deal_id", "account_id", "deal_time", "symbol", "realized_pnl", "commission"],
                "source_metric_keys": [],
                "authorized_scope": {"account_ids": ["fixture-account-001"]},
                "authorized_time_scope": {"start": start_iso, "end": end_iso, "as_of": None},
                "authorization_scope_ref": authorization_scope_ref,
                "expires_at": expires,
                "license_state": "UNKNOWN",
                "consent_reference": f"{FIXTURE_MARKER}: read-only test grant {suffix[:8]}",
                "metadata": {"synthetic": True, "fixture_marker": FIXTURE_MARKER, "purpose": "single DEAL fixture acquisition"},
            }, label="Create least-privilege read-only grant",
        )
        grant_id = str(grant_payload.get("grant_id") or "")
        require(bool(grant_id), "Authorization grant API returned no grant ID.")
        require(str(grant_payload.get("state", "ACTIVE")).upper() == "ACTIVE", "Synthetic grant is not ACTIVE.")
        require(grant_payload.get("read_only") is True, "Synthetic grant response did not confirm the grant is read-only.")
        print("API_SCOPED_READ_ONLY_GRANT_CREATE: PASS")

        # Validate cleanup selectors and dependency graph before UCS draft creation.
        # This reflection must not be allowed to fail after a draft has committed.
        # No request is in flight here; discard idle pooled connections first.
        engine.dispose()
        cleanup_identities = {
            "institutional_profile_id": profile_id,
            "source_node_id": source_node_id,
            "psc_id": psc_id,
            "system_connection_id": connection_id,
            "grant_id": grant_id,
            "authorization_scope_ref": authorization_scope_ref,
        }
        cleanup_target_tables = _cleanup_synthetic_tenant(
            engine,
            workspace_id=workspace_id,
            owner_user_id=owner_id,
            identities=cleanup_identities,
            dry_run=True,
        )
        require(
            cleanup_target_tables >= 1,
            "Synthetic cleanup preflight found no workspace-owned rows to remove.",
        )
        print("SYNTHETIC_TENANT_CLEANUP_PLAN: PASS")
        print("PREFLIGHT_BEFORE_UCS_DRAFT_CREATE: PASS")

        claim_payload = _api(
            client, "post", f"/api/workspaces/{workspace_id}/claims/ucs", headers=headers, expected=201,
            json_body={
                "claim_type": "TRADING",
                "name": f"Synthetic staging Trading DEAL acquisition {suffix[:8]}",
                "institutional_question": "Can the synthetic source return the bounded Trading DEAL supporting record?",
                "purpose": "Exercise the authenticated claim-scoped IEC acquisition path in isolated staging.",
                "business_context": "Synthetic staging acceptance only; not a real institutional claim.",
                "decision_supported": "None; this draft is only for route and evidence registration validation.",
                "evidence_classes": "EXECUTION",
                "source_classes": "Synthetic institutional JSON API fixture",
                "temporal_scope": {
                    "mode": "PERIOD",
                    "period_start": start_iso,
                    "period_end": end_iso,
                    "as_of_date": None,
                    "lookback_value": None,
                    "lookback_unit": None,
                    "freshness_requirement": "30 days",
                    "temporal_notes": FIXTURE_MARKER,
                },
                "account_ids": ["fixture-account-001"],
                "boundaries": [{
                    "boundary_type": "SOURCE_ENVIRONMENT",
                    "values": ["TEST"],
                    "mode": "INCLUDE",
                    "source": FIXTURE_MARKER,
                    "required": True,
                    "notes": "Explicit synthetic TEST-only source environment boundary.",
                }],
                "verification_method": "Not run by this acquisition-only E2E test.",
                "sufficiency_rules": "No claim-sufficiency decision is performed in this staging test.",
                "methodology_notes": f"{FIXTURE_MARKER}; claim-scoped route acceptance only.",
            }, label="Create canonical UCS DRAFT claim",
        )
        navigation = claim_payload.get("navigation") or {}
        claim_id = int(navigation.get("claim_id") or (claim_payload.get("claim") or {}).get("claim_id") or 0)
        claim_version = int(navigation.get("version_number") or (claim_payload.get("claim") or {}).get("version_number") or 0)
        require(claim_id > 0 and claim_version > 0, "Canonical UCS create response did not include claim_id/version_number.")
        require(str((claim_payload.get("metadata") or {}).get("lifecycle", "")).upper() == "DRAFT", "Created UCS claim response does not explicitly report DRAFT lifecycle.")
        # Cleanup planning already passed before this request could commit a draft.
        print("API_CANONICAL_UCS_DRAFT_CREATE: PASS")

        # Refresh the proof after all setup/cleanup-planning work so the route's
        # 300-second connection-test lease does not depend on machine speed.
        final_connection_test = _api(
            client, "post", f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}/test",
            headers=headers, expected=200,
            json_body={"reason": f"{FIXTURE_MARKER}: final freshness proof immediately before acquisition"},
            label="Refresh connection-test proof before first acquisition",
        )
        require(final_connection_test.get("evidence_acquired") is False, "Final connection-test proof unexpectedly acquired evidence.")
        require(int((final_connection_test.get("test") or {}).get("http_status", 0)) == 200, "Final connection-test proof was not HTTP 200.")
        print("API_FINAL_FRESH_CONNECTION_TEST_NO_EVIDENCE: PASS")

        # Read-only diagnostic: capture readiness as persisted immediately
        # before the first acquisition request. No credentials or URLs printed.
        from sqlalchemy import text as _sa_text

        returned_system = final_connection_test.get("system") or {}
        print(f"FINAL_TEST_RESPONSE_STATE: {returned_system.get('state')!r}")
        print(
            "FINAL_TEST_RESPONSE_LAST_DISCOVERY_AT: "
            f"{returned_system.get('last_discovery_at')!r}"
        )

        with engine.connect() as readiness_connection:
            readiness = readiness_connection.execute(
                _sa_text(
                    """
                    SELECT state, last_discovery_at, last_test_at,
                           last_http_status, last_error_code
                    FROM public.iec_institutional_system_connections
                    WHERE workspace_id = :workspace_id
                      AND institutional_profile_id = :profile_id
                      AND system_connection_id = :readiness_connection_id
                    """
                ),
                {
                    "workspace_id": workspace_id,
                    "profile_id": profile_id,
                    "readiness_connection_id": connection_id,
                },
            ).mappings().first()

        if readiness is None:
            print("PERSISTED_CONNECTION_ROW: NOT_FOUND")
        else:
            for column in (
                "state",
                "last_discovery_at",
                "last_test_at",
                "last_http_status",
                "last_error_code",
            ):
                print(f"PERSISTED_{column.upper()}: {readiness.get(column)!r}")
        # Fail closed if persisted readiness is incomplete.
        require(
            readiness is not None,
            "PERSISTED_READINESS_PRECONDITION_FAILED: connection row missing; acquisition POST intentionally not attempted.",
        )
        require(
            str(readiness.get("state") or "").upper() == "CAPABILITIES_DISCOVERED",
            "PERSISTED_READINESS_PRECONDITION_FAILED: state is not CAPABILITIES_DISCOVERED; acquisition POST intentionally not attempted.",
        )
        require(
            readiness.get("last_discovery_at") is not None,
            "PERSISTED_READINESS_PRECONDITION_FAILED: last_discovery_at is NULL; acquisition POST intentionally not attempted.",
        )
        require(
            readiness.get("last_test_at") is not None
            and int(readiness.get("last_http_status") or 0) == 200
            and readiness.get("last_error_code") is None,
            "PERSISTED_READINESS_PRECONDITION_FAILED: final connection-test proof is not persisted successfully; acquisition POST intentionally not attempted.",
        )

        if readiness_only:
            # Confirm the returned API representation and repository read agree with SQL.
            require(
                str(returned_system.get("state") or "").upper() == "CAPABILITIES_DISCOVERED"
                and returned_system.get("last_discovery_at") is not None,
                "READINESS_DIAGNOSTIC_FAILED: final health-test response did not preserve discovery state; no acquisition POST sent.",
            )
            from app.services.institutional_evidence_connectivity.institutional_system_repository import institutional_system_repository
            repository_row = institutional_system_repository.get_model(
                workspace_id, profile_id, connection_id
            )
            require(repository_row is not None, "READINESS_DIAGNOSTIC_FAILED: repository could not re-read the connection; no acquisition POST sent.")
            repository_state = str(getattr(repository_row, "state", "") or "").upper()
            repository_discovery_at = getattr(repository_row, "last_discovery_at", None)
            repository_test_at = getattr(repository_row, "last_test_at", None)
            repository_http_status = int(getattr(repository_row, "last_http_status", 0) or 0)
            repository_error_code = getattr(repository_row, "last_error_code", None)
            print(f"REPOSITORY_READINESS_STATE: {repository_state!r}")
            print(f"REPOSITORY_LAST_DISCOVERY_AT_PRESENT: {repository_discovery_at is not None}")
            print(f"REPOSITORY_LAST_TEST_AT_PRESENT: {repository_test_at is not None}")
            print(f"REPOSITORY_LAST_HTTP_STATUS: {repository_http_status}")
            print(f"REPOSITORY_LAST_ERROR_CODE_PRESENT: {repository_error_code is not None}")
            require(
                repository_state == "CAPABILITIES_DISCOVERED"
                and repository_discovery_at is not None
                and repository_test_at is not None
                and repository_http_status == 200
                and repository_error_code is None,
                "READINESS_DIAGNOSTIC_FAILED: repository row fails the acquisition readiness predicate; no acquisition POST sent.",
            )
            # Invoke the real acquisition handler only as far as its readiness guard.
            # Activation is isolated for this direct probe. The next function is
            # intercepted so no planning, transport, or registration can execute.
            import importlib
            from unittest.mock import patch
            from fastapi import HTTPException

            acquisition_route = importlib.import_module(
                "app.api.routes.iec_claim_acquisition"
            )

            class _ReadinessGuardReached(Exception):
                pass

            def _stop_after_readiness_guard(*args, **kwargs):
                raise _ReadinessGuardReached()

            probe_body = acquisition_route.ClaimScopedAcquisitionBody(
                idempotency_key=f"iec-readiness-probe-{suffix}"
            )

            try:
                with (
                    patch.object(
                        acquisition_route,
                        "validate_staging_activation",
                        return_value=300,
                    ),
                    patch.object(
                        acquisition_route,
                        "normalize_source_environment",
                        side_effect=_stop_after_readiness_guard,
                    ),
                ):
                    acquisition_route.acquire_staging_claim_evidence(
                        workspace_id=workspace_id,
                        profile_id=profile_id,
                        system_connection_id=connection_id,
                        claim_id=claim_id,
                        claim_version_number=claim_version,
                        body=probe_body,
                        ucs_service=None,
                    )
            except _ReadinessGuardReached:
                print("ACTUAL_ACQUISITION_HANDLER_READINESS_GUARD: PASS")
            except HTTPException as exc:
                if exc.status_code == 409:
                    raise E2EFailure(
                        "ACTUAL_ACQUISITION_HANDLER_READINESS_GUARD: FAILED with HTTP 409."
                    ) from exc
                raise E2EFailure(
                    "ACTUAL_ACQUISITION_HANDLER_READINESS_GUARD: "
                    f"FAILED with HTTP {exc.status_code}."
                ) from exc
            else:
                raise E2EFailure(
                    "ACTUAL_ACQUISITION_HANDLER_READINESS_GUARD: "
                    "handler returned without reaching the guarded stop."
                )
            registry_now = _count_registry(engine)
            require(
                registry_before == 0 and registry_now == registry_before,
                "READINESS_DIAGNOSTIC_FAILED: Evidence Registry baseline changed before acquisition; no acquisition POST sent.",
            )
            print("REPOSITORY_READINESS_PREDICATE: PASS")
            print("REGISTRY_UNCHANGED_BEFORE_ACQUISITION: True")
            print("FIRST_ACQUISITION_POST_SENT: FALSE")
            print("ACQUISITION_GATE: DISABLED")
            test_succeeded = True
            raise ReadinessOnlyComplete()

        global_registry_before_acquisition = _count_registry(engine)
        require(global_registry_before_acquisition == 0, "Evidence Registry changed before acquisition; stop and inspect staging state.")
        body = {"idempotency_key": f"iec-stage-e2e-{suffix}"}
        acquisition_path = (
            f"{base}/profiles/{profile_id}/institutional-sources/{connection_id}"
            f"/claims/{claim_id}/versions/{claim_version}/acquisitions"
        )

        first = _api(client, "post", acquisition_path, headers=headers, expected=200, json_body=body, label="First claim-scoped synthetic acquisition")
        require(first.get("status") == "COMPLETED", f"First acquisition status is not COMPLETED (status={first.get('status')}).")
        require(first.get("transport_outcome") == "SUCCEEDED", "First acquisition transport outcome is not SUCCEEDED.")
        require(first.get("registration_outcome") == "REGISTERED", "First acquisition registration outcome is not REGISTERED.")
        refs_first = list(first.get("registered_evidence_refs") or [])
        require(len(refs_first) == 1 and bool(refs_first[0]), "First acquisition must return exactly one canonical registered evidence reference.")
        canonical_evidence_id = str(refs_first[0])
        require(first.get("fixture_marker") == FIXTURE_MARKER, "Acquisition API response is not marked synthetic.")
        require(first.get("claim_sufficiency_evaluated") is False, "IEC must not claim to have evaluated claim sufficiency.")
        require(first.get("tvs_verdict") is None, "IEC must not issue a TVS verdict.")
        require(first.get("claim_lifecycle_mutated") is False, "Acquisition must not mutate claim lifecycle.")
        require(first.get("selected_requirement_count") == 1 and first.get("selected_mapping_ids") == ["staging-trading-deal-fixture-v1"], "Acquisition did not use the single bounded fixture-only mapping.")
        require(first.get("source_environment") == "TEST", "Acquisition response source environment is not TEST.")
        print("AUTHENTICATED_CLAIM_ACQUISITION_FIRST_REQUEST: PASS")
        print("ACQUISITION_STATUS: COMPLETED")
        print("TRANSPORT_OUTCOME: SUCCEEDED")
        print("REGISTRATION_OUTCOME: REGISTERED")
        print("REGISTERED_CANONICAL_EVIDENCE_COUNT: 1")
        print("FIXTURE_MARKER: SYNTHETIC_FIXTURE_ONLY")
        print("TVS_OR_LIFECYCLE_MUTATION: NONE")

        workspace_registry_count = 0
        with engine.connect() as connection:
            workspace_registry_count = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:workspace_id"), {"workspace_id": workspace_id}).scalar_one())
        require(workspace_registry_count == 1, f"Expected exactly one durable Registry row for the synthetic workspace, got {workspace_registry_count}.")
        require(_count_registry(engine) == global_registry_before_acquisition + 1, "Global Registry count did not increase by exactly one row after acquisition.")

        # Canonical owner readback by exact ID and workspace. Include all durable
        # provenance/payload columns in the serialized inspection without dumping
        # raw data or credentials to console.
        with SessionLocal() as db:
            evidence_row = db.get(EvidenceRegistryModel, canonical_evidence_id)
            require(evidence_row is not None, "Canonical Evidence Registry ORM readback returned no row for the API evidence reference.")
            require(int(evidence_row.workspace_id) == workspace_id, "Canonical evidence readback escaped the synthetic workspace.")
            require(str(evidence_row.evidence_hash or "").strip(), "Canonical evidence row has no evidence hash.")
            evidence_hash = str(evidence_row.evidence_hash)
            durable_view = {
                "metadata": evidence_row.metadata_payload or {},
                "canonical_payload": evidence_row.canonical_payload or {},
                "provenance_payload": evidence_row.provenance_payload or {},
            }
            serialized = json.dumps(durable_view, sort_keys=True, default=str, ensure_ascii=True)
            require("fixture-deal-0001" in serialized, "Canonical Registry readback did not preserve the native fixture DEAL ID.")
            require("fixture-account-001" in serialized, "Canonical Registry readback did not preserve the synthetic account scope.")
            require("institutional_source_record_type" in serialized and "DEAL" in serialized, "Canonical Registry lineage did not preserve native record type DEAL.")
            require("institutional_source_raw_payload" in serialized or "raw_payload" in serialized, "Canonical Registry readback did not preserve the native source raw payload.")
            require("institutional_source_environment" in serialized and "TEST" in serialized, "Canonical Registry lineage did not preserve TEST environment.")
        print("CANONICAL_SQL_REGISTRY_READBACK: PASS")
        print("NATIVE_DEAL_ID_ACCOUNT_SCOPE_ENVIRONMENT_LINEAGE: PASS")
        print("WORKSPACE_REGISTRY_ROWS_AFTER_FIRST_REQUEST: 1")

        # Identical same-key retry. The request body, claim version, grant, scope
        # and source profile are unchanged; the route/bridge produces deterministic
        # request/correlation/route identifiers. Fixture cache and Registry unique
        # workspace/hash guard must each return/reuse the same record.
        second = _api(client, "post", acquisition_path, headers=headers, expected=200, json_body=body, label="Identical same-key idempotent retry")
        require(second.get("status") == "COMPLETED", "Same-key retry did not complete.")
        require(second.get("registered_evidence_refs") == refs_first, "Same-key retry returned different canonical evidence references.")
        require(second.get("request_id") == first.get("request_id"), "Same-key retry changed UEC request_id.")
        require(second.get("correlation_id") == first.get("correlation_id"), "Same-key retry changed UEC correlation_id.")
        require([item.get("route_id") for item in second.get("routes", [])] == [item.get("route_id") for item in first.get("routes", [])], "Same-key retry changed route IDs.")
        require(_count_registry(engine) == global_registry_before_acquisition + 1, "Same-key retry inserted a duplicate canonical Registry row.")
        with engine.connect() as connection:
            rows_after_retry = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:workspace_id"), {"workspace_id": workspace_id}).scalar_one())
            reread = connection.execute(text("SELECT evidence_hash FROM public.v2_evidence_registry WHERE workspace_id=:workspace_id AND canonical_evidence_id=:evidence_id"), {"workspace_id": workspace_id, "evidence_id": canonical_evidence_id}).first()
        require(rows_after_retry == 1 and reread is not None and str(reread[0]) == evidence_hash, "Idempotent retry did not preserve exactly one durable Registry record and hash.")
        print("IDENTICAL_SAME_KEY_RETRY: PASS")
        print("STABLE_REQUEST_CORRELATION_ROUTE_IDS: PASS")
        print("IDEMPOTENT_REGISTRY_ROW_COUNT: 1")
        print("IDEMPOTENT_REGISTRY_HASH_STABLE: True")
        test_succeeded = True

    except ReadinessOnlyComplete:
        print("READINESS_ONLY_CHECKS_COMPLETE: synthetic cleanup will run; no acquisition POST was sent.")
    except BaseException as exc:
        failure = exc
        # Sanitized diagnostics: never print locals, arguments or traceback text.
        tb = exc.__traceback__
        frames = []
        while tb is not None:
            code = tb.tb_frame.f_code
            frames.append((os.path.basename(code.co_filename), tb.tb_lineno, code.co_name))
            tb = tb.tb_next
        for filename, line_no, function_name in frames[-12:]:
            print(f"TRACEBACK_FRAME: {filename}:{line_no} in {function_name}")
        if isinstance(exc, E2EFailure):
            print("IEC_STAGING_CLAIM_ACQUISITION_E2E: BLOCKED")
            print("REASON:", _safe_text(exc))
        else:
            # Do not print locals/traceback because they can contain connection
            # metadata; output only exception class and sanitized message.
            print("IEC_STAGING_CLAIM_ACQUISITION_E2E: FAILED")
            print("EXCEPTION_TYPE:", type(exc).__name__)
            print("REASON:", _safe_text(exc))

    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        if auth_bundle is not None:
            SessionLocal, _create_access_token, _User, _Workspace, _Membership, _EvidenceRegistryModel, engine = auth_bundle
            if workspace_id is not None or owner_id is not None:
                try:
                    print("SYNTHETIC_TENANT_CLEANUP: START")
                    cleanup_identities = {
                        "institutional_profile_id": profile_id,
                        "source_node_id": source_node_id,
                        "psc_id": psc_id,
                        "system_connection_id": connection_id,
                                    "grant_id": grant_id,
                        "authorization_scope_ref": authorization_scope_ref,
                        "claim_id": claim_id,
                        "canonical_evidence_id": canonical_evidence_id,
                    }
                    _cleanup_synthetic_tenant(
                        engine,
                        workspace_id=workspace_id,
                        owner_user_id=owner_id,
                        identities=cleanup_identities,
                    )
                    remaining_tables = _cleanup_synthetic_tenant(
                        engine,
                        workspace_id=workspace_id,
                        owner_user_id=owner_id,
                        identities=cleanup_identities,
                        dry_run=True,
                    )
                    require(
                        remaining_tables == 0,
                        f"Synthetic tenant cleanup left rows in {remaining_tables} targeted tables; review cleanup before retry.",
                    )
                    print("SYNTHETIC_TENANT_REMAINING_TARGET_TABLES: 0")
                    with engine.connect() as connection:
                        registry_after = int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry")).scalar_one())
                        workspace_registry_after = (
                            int(connection.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry WHERE workspace_id=:workspace_id"), {"workspace_id": workspace_id}).scalar_one())
                            if workspace_id is not None else 0
                        )
                        workspace_left = (
                            int(connection.execute(text("SELECT COUNT(*) FROM public.workspaces WHERE id=:workspace_id"), {"workspace_id": workspace_id}).scalar_one())
                            if workspace_id is not None else 0
                        )
                        user_left = (
                            int(connection.execute(text("SELECT COUNT(*) FROM public.users WHERE id=:owner_id"), {"owner_id": owner_id}).scalar_one())
                            if owner_id is not None else 0
                        )
                    require(registry_before is not None and registry_after == registry_before, f"Cleanup did not restore global Registry count (before={registry_before}, after={registry_after}).")
                    require(workspace_registry_after == 0, f"Cleanup left {workspace_registry_after} Evidence Registry rows in synthetic workspace {workspace_id}.")
                    require(workspace_left == 0 and user_left == 0, f"Cleanup left synthetic root rows (workspace={workspace_left}, owner={user_left}); workspace ID={workspace_id}.")
                    print("SYNTHETIC_TENANT_CLEANUP: PASS")
                    print("REGISTRY_ROWS_AFTER_CLEANUP:", registry_after)
                    print("REGISTRY_UNCHANGED_AFTER_CLEANUP: True")
                except BaseException as cleanup_exc:
                    print("SYNTHETIC_TENANT_CLEANUP: FAILED")
                    print("CLEANUP_EXCEPTION_TYPE:", type(cleanup_exc).__name__)
                    print("CLEANUP_REASON:", _safe_text(cleanup_exc))
                    print(f"RECOVERY_WORKSPACE_ID: {workspace_id}")
                    print(f"RECOVERY_OWNER_USER_ID: {owner_id}")
                    print("DO_NOT_RERUN_UNTIL_REVIEWED: True")
                    test_succeeded = False

    if failure is not None or not test_succeeded:
        return 2
    if readiness_only:
        print("IEC_STAGING_READINESS_DIAGNOSTIC: PASS")
        print("SCOPE: Real FastAPI profile/connection setup, health test, capability discovery, scoped grant and UCS draft, persisted SQL and repository readiness checks, and cleanup; no acquisition POST or evidence registration.")
        return 0
    print("IEC_STAGING_CLAIM_ACQUISITION_E2E: PASS")
    print("SCOPE: Real FastAPI route + project JWT/RBAC + live loopback synthetic fixture + actual staging UEA/SQL Registry; no frontend, TVS, claim sufficiency, materialization, or lifecycle transition.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as exc:
        print("IEC_STAGING_CLAIM_ACQUISITION_E2E: FAILED")
        print("EXCEPTION_TYPE:", type(exc).__name__)
        print("REASON:", _safe_text(exc))
        sys.exit(2)
