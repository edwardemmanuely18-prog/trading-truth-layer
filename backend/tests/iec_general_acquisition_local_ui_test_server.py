"""Loopback-only UI test server for Wave 18.

This launcher enables the Wave 16 synthetic source mapping only in this Python
process and only when every test gate is present. It must be launched by the
reviewed PowerShell wrapper, which restricts DATABASE_URL to the dedicated
iec-staging Neon database. It snapshots and removes rows created during the
manual browser test from a narrow set of IEC acquisition/event tables when the
server is stopped normally with Ctrl+C.
"""
from __future__ import annotations

import os
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import MetaData, Table, and_, create_engine, delete, inspect, select, update
from sqlalchemy.engine import make_url

EXPECTED_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
SAMPLE_SYSTEM_KEY = "ttl-iec-wave16-sample-risk-api"
SAMPLE_SCHEMA_VERSION = "sample-risk-v1"
SAMPLE_MAPPING_ID = "wave16-test-only-risk-snapshot-var-v1"
SAMPLE_FIXTURE_MARKER = "IEC_WAVE16_SAMPLE_API_FIXTURE"

# New rows from the browser test are removed in the same dependency-aware order
# used by the existing IEC staging cleanup flow. Rows present at startup survive.
CLEANUP_ORDER = (
    # Dependency-aware order copied from the previously validated IEC staging cleanup flow.
    # This covers onboarding and acquisition rows created by the browser test, not just evidence rows.
    "iec_authorization_grants",
    "iec_event_delivery_outbox",
    "iec_institutional_acquisition_checkpoints",
    "iec_institutional_system_connections",
    "provider_source_capabilities",
    "provider_source_context_events",
    "provider_source_context_versions",
    "ucs_claims",
    "v2_evidence_registry",
    "workspace_memberships",
    "iec_connection_events",
    "iec_source_nodes",
    "provider_source_contexts",
    "users",
    "workspaces",
    "iec_institutional_profiles",
)


def _required_test_env() -> None:
    required_true = (
        "TTL_IEC_CLAIM_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
        "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    )
    if str(os.environ.get("ENVIRONMENT", "")).strip().lower() != "test":
        raise RuntimeError("WAVE18_ENVIRONMENT_GATE_BLOCKED")
    if any(str(os.environ.get(name, "")).strip().lower() != "true" for name in required_true):
        raise RuntimeError("WAVE18_EXPLICIT_TEST_GATES_MISSING")
    if not os.environ.get("TTL_IEC_CURSOR_ENCRYPTION_KEY", "").strip():
        raise RuntimeError("WAVE18_STABLE_CURSOR_KEY_MISSING")
    raw_age = str(os.environ.get("TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS", "")).strip()
    if not raw_age.isdigit() or not 1 <= int(raw_age) <= 3600:
        raise RuntimeError("WAVE18_CONNECTION_TEST_AGE_INVALID")
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("WAVE18_DATABASE_URL_MISSING")
    url = make_url(database_url)
    if not url.drivername.lower().startswith("postgresql"):
        raise RuntimeError("WAVE18_DATABASE_DRIVER_REJECTED")
    if (str(url.host or "").lower(), str(url.database or "").lower()) != (EXPECTED_HOST, EXPECTED_DATABASE):
        raise RuntimeError("WAVE18_DATABASE_TARGET_REJECTED")


def _snapshot_keys(engine, table_name: str) -> set[tuple]:
    inspector = inspect(engine)
    if not inspector.has_table(table_name, schema="public"):
        raise RuntimeError(f"WAVE18_CLEANUP_TABLE_MISSING:{table_name}")
    pk_cols = inspector.get_pk_constraint(table_name, schema="public").get("constrained_columns") or []
    if not pk_cols:
        raise RuntimeError(f"WAVE18_CLEANUP_PRIMARY_KEY_MISSING:{table_name}")
    table = Table(table_name, MetaData(), schema="public", autoload_with=engine)
    with engine.connect() as conn:
        rows = conn.execute(select(*(table.c[col] for col in pk_cols))).all()
    return {tuple(row) for row in rows}


def _snapshot_rows(engine, table_name: str) -> dict[tuple, dict]:
    """Snapshot complete rows for existing source readiness/context tables.

    The browser test may refresh a source health test. On shutdown we restore
    pre-existing row values so the synthetic session leaves no persistent setup
    mutations behind. Concurrent staging writers must remain stopped.
    """
    inspector = inspect(engine)
    if not inspector.has_table(table_name, schema="public"):
        raise RuntimeError(f"WAVE18_RESTORE_TABLE_MISSING:{table_name}")
    pk_cols = inspector.get_pk_constraint(table_name, schema="public").get("constrained_columns") or []
    if not pk_cols:
        raise RuntimeError(f"WAVE18_RESTORE_PRIMARY_KEY_MISSING:{table_name}")
    table = Table(table_name, MetaData(), schema="public", autoload_with=engine)
    with engine.connect() as conn:
        rows = conn.execute(select(table)).mappings().all()
    result = {}
    for row in rows:
        values = dict(row)
        result[tuple(values[col] for col in pk_cols)] = values
    return result


def _restore_preexisting_rows(engine, snapshots: dict[str, dict[tuple, dict]]) -> None:
    for table_name, old_rows in snapshots.items():
        table = Table(table_name, MetaData(), schema="public", autoload_with=engine)
        pk_cols = list(inspect(engine).get_pk_constraint(table_name, schema="public").get("constrained_columns") or [])
        restored = 0
        with engine.begin() as conn:
            for key, row_values in old_rows.items():
                predicate = and_(*(table.c[col] == value for col, value in zip(pk_cols, key)))
                current = conn.execute(select(*(table.c[col] for col in pk_cols)).where(predicate)).first()
                if current is None:
                    raise RuntimeError(f"WAVE18_BASELINE_ROW_MISSING:{table_name}")
                values = {name: value for name, value in row_values.items() if name not in pk_cols and not getattr(table.c[name], "computed", None) and not getattr(table.c[name], "identity", None)}
                if values:
                    conn.execute(update(table).where(predicate).values(**values))
                restored += 1
        print(f"WAVE18_RESTORED_BASELINE_ROWS: {table_name}; ROWS={restored}")


def _cleanup_new_rows(engine, baseline: dict[str, set[tuple]]) -> None:
    failed = []
    for table_name in CLEANUP_ORDER:
        try:
            table = Table(table_name, MetaData(), schema="public", autoload_with=engine)
            pk_cols = list(inspect(engine).get_pk_constraint(table_name, schema="public").get("constrained_columns") or [])
            with engine.connect() as conn:
                keys_now = {tuple(row) for row in conn.execute(select(*(table.c[col] for col in pk_cols))).all()}
            new_keys = keys_now - baseline[table_name]
            deleted = 0
            if new_keys:
                with engine.begin() as conn:
                    for key in new_keys:
                        predicate = and_(*(table.c[col] == value for col, value in zip(pk_cols, key)))
                        result = conn.execute(delete(table).where(predicate))
                        deleted += int(result.rowcount or 0)
            print(f"WAVE18_CLEANUP_TABLE: {table_name}; NEW_ROWS_REMOVED={deleted}")
        except Exception as exc:
            failed.append(table_name)
            print(f"WAVE18_CLEANUP_TABLE_FAILED: {table_name}; ERROR={type(exc).__name__}")
    if failed:
        raise RuntimeError("WAVE18_CLEANUP_INCOMPLETE:" + ",".join(failed))


def _build_test_only_binding():
    from app.api.routes.iec_claim_acquisition import (
        _STAGING_RISK_MAPPING_ID,
        _build_staging_risk_mapping_registry,
    )
    from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import UCSRequirementMappingRegistry

    staged = _build_staging_risk_mapping_registry()
    source = staged._mappings_by_id[_STAGING_RISK_MAPPING_ID]
    metadata = {
        **dict(source.metadata or {}),
        "deployment_tier": "TEST_ONLY",
        "fixture_marker": SAMPLE_FIXTURE_MARKER,
        "not_for_production": True,
        "test_purpose": "wave18_local_browser_general_acquisition_only",
    }
    cloned = replace(
        source,
        mapping_id=SAMPLE_MAPPING_ID,
        approval_reference="IEC_WAVE16_SAMPLE_TEST_ONLY_NOT_PRODUCTION_APPROVAL",
        metadata=metadata,
    )
    registry = UCSRequirementMappingRegistry(registry_version=staged.registry_version, mappings=(cloned,))
    binding = SimpleNamespace(
        system_key=SAMPLE_SYSTEM_KEY,
        schema_version=SAMPLE_SCHEMA_VERSION,
        source_role="RISK",
        selected_mapping_ids=(SAMPLE_MAPPING_ID,),
        mapping_registry=registry,
        test_only=True,
    )
    if SAMPLE_MAPPING_ID in getattr(staged, "_mappings_by_id", {}):
        raise RuntimeError("WAVE18_TEST_MAPPING_ID_COLLISION")
    return binding


def _provision_temporary_ui_test_login(*, workspace_id: int = 1) -> tuple[str, int, int]:
    """Create a temporary authenticated UI-test owner in the approved staging DB.

    The caller's chosen password is read without echo and is never printed or
    stored outside the normal password hash. The user's row and workspace
    membership are created after the runner snapshots cleanup baselines, so the
    existing guarded shutdown removes them on normal Ctrl+C.
    """
    from getpass import getpass

    from app.core.db import SessionLocal
    from app.core.security import hash_password
    from app.models.user import User
    from app.models.workspace import Workspace
    from app.models.workspace_membership import WorkspaceMembership

    password = getpass(
        "Enter a temporary IEC staging UI-test password (12+ characters; hidden): "
    )
    if len(password) < 12:
        raise RuntimeError("WAVE18_UI_TEST_PASSWORD_TOO_SHORT")

    email = f"iec-wave18-ui-{uuid.uuid4().hex[:16]}@example.invalid"
    session = SessionLocal()
    try:
        workspace = session.query(Workspace).filter(Workspace.id == workspace_id).first()
        if workspace is None:
            raise RuntimeError("WAVE18_UI_TEST_WORKSPACE_NOT_FOUND")

        collision = session.query(User).filter(User.email == email).first()
        if collision is not None:
            raise RuntimeError("WAVE18_UI_TEST_EMAIL_COLLISION")

        user = User(
            email=email,
            name="IEC Wave 18 Temporary UI Test Owner",
            role="member",
            password_hash=hash_password(password),
            email_verified=True,
        )
        session.add(user)
        session.flush()
        membership = WorkspaceMembership(
            workspace_id=workspace_id,
            user_id=user.id,
            role="owner",
        )
        session.add(membership)
        session.commit()
        user_id = int(user.id)
        return email, user_id, workspace_id
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        password = ""


def main() -> int:
    _required_test_env()
    engine = None
    source_server = None
    source_thread = None
    sample_state = None
    baseline: dict[str, set[tuple]] | None = None
    row_baselines: dict[str, dict[tuple, dict]] | None = None
    baseline_verified = False
    exit_code = 0
    cleanup_failed = False
    try:
        # Local UI test may only start from an empty canonical registry/checkpoint
        # baseline so this controlled run does not overwrite existing evidence.
        engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
        baseline = {name: _snapshot_keys(engine, name) for name in CLEANUP_ORDER}
        row_baselines = {
            name: _snapshot_rows(engine, name)
            for name in ("iec_institutional_system_connections", "provider_source_capabilities", "provider_source_contexts")
        }
        if baseline["v2_evidence_registry"]:
            raise RuntimeError("WAVE18_REGISTRY_BASELINE_NOT_EMPTY")
        if baseline["iec_institutional_acquisition_checkpoints"]:
            raise RuntimeError("WAVE18_CHECKPOINT_BASELINE_NOT_EMPTY")
        baseline_verified = True
        print("WAVE18_STAGING_TARGET: PASS (dedicated host/database verified)")
        print("WAVE18_REGISTRY_BASELINE: EMPTY")
        print("WAVE18_CHECKPOINT_BASELINE: EMPTY")

        # Import the sample API only after explicit process gates and database
        # target verification. Its payload state remains in memory.
        from iec_general_acquisition_sample_source_api import (
            SampleInstitutionalSourceState,
            start_sample_api,
            stop_sample_api,
        )

        sample_state = SampleInstitutionalSourceState(
            run_id=uuid.uuid4().hex,
            account_id="",
            now=datetime.now(timezone.utc).replace(microsecond=0),
            bind_single_account_from_authorized_scope=True,
        )
        source_server, source_thread = start_sample_api(sample_state)
        print("WAVE18_SAMPLE_SOURCE_API: PASS (127.0.0.1:8877; in-memory; no persistence)")

        from app.main import app
        from app.api.routes import iec_general_acquisition as general_route
        from app.services.institutional_evidence_connectivity.general_acquisition_policy import GENERAL_SOURCE_MAPPING_BINDINGS

        # The existing owner credentials belong to the normal application's
        # database and are not assumed to exist in dedicated iec-staging. Create
        # a temporary owner for workspace 1 so the same frontend origin (3001)
        # can sign in through the guarded staging backend (8001).
        test_login_email, test_login_user_id, test_login_workspace_id = _provision_temporary_ui_test_login(workspace_id=1)
        print("WAVE18_UI_TEST_LOGIN: READY")
        print(f"WAVE18_UI_TEST_LOGIN_EMAIL: {test_login_email}")
        print(f"WAVE18_UI_TEST_LOGIN_USER_ID: {test_login_user_id}")
        print(f"WAVE18_UI_TEST_LOGIN_WORKSPACE_ID: {test_login_workspace_id}")
        print("WAVE18_UI_TEST_LOGIN_PASSWORD: ENTERED_HIDDEN_NOT_LOGGED")

        if GENERAL_SOURCE_MAPPING_BINDINGS != ():
            raise RuntimeError("WAVE18_PRODUCTION_MAPPING_BINDINGS_NOT_EMPTY")

        # Exercise the actual application resolver; do not monkeypatch its approved-mapping lookup.
        # The guarded test binding must be produced by the route's exact test-only fallback.
        sample_connection = SimpleNamespace(
            system_key=SAMPLE_SYSTEM_KEY,
            expected_schema_version=SAMPLE_SCHEMA_VERSION,
            source_role="RISK",
            base_url="http://127.0.0.1:8877",
        )
        binding = general_route.resolve_general_mapping_binding_for_runtime(
            sample_connection,
            runtime_environment="test",
            source_environment="TEST",
        )
        if binding is None or getattr(binding, "test_only", False) is not True:
            raise RuntimeError("WAVE18_APPLICATION_TEST_MAPPING_RESOLVER_FAILED")
        if tuple(getattr(binding, "selected_mapping_ids", ()) or ()) != (SAMPLE_MAPPING_ID,):
            raise RuntimeError("WAVE18_APPLICATION_TEST_MAPPING_ID_MISMATCH")
        if not general_route._test_sample_mapping_binding_allowed(
            binding,
            sample_connection,
            runtime_environment="test",
            source_environment="TEST",
        ):
            raise RuntimeError("WAVE18_APPLICATION_TEST_MAPPING_GATE_FAILED")
        print("WAVE18_APPLICATION_TEST_MAPPING_RESOLVER: PASS")
        if not any(str(getattr(route, "path", "")).endswith("/general-acquisitions") for route in app.routes):
            raise RuntimeError("WAVE18_GENERAL_ACQUISITION_ROUTE_MISSING")
        print("WAVE18_TEST_MAPPING: PROCESS_ONLY")
        print("WAVE18_PRODUCTION_MAPPING_BINDINGS: UNCHANGED_EMPTY")
        print("WAVE18_GENERAL_API: ENABLED FOR THIS TEST PROCESS ONLY")
        print("WAVE18_LOCAL_API_URL: http://127.0.0.1:8001")
        print("WAVE18_BROWSER_URL: http://localhost:3001/workspace/1/institutional-evidence-connectivity")
        print("Complete one test acquisition in the browser, capture the visible result, then press Ctrl+C here.")
        print("On normal shutdown, newly-created IEC acquisition rows in the guarded table set will be removed.")

        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=8001, reload=False, log_level="warning", access_log=False)
    except KeyboardInterrupt:
        print("WAVE18_LOCAL_UI_SERVER: STOP_REQUESTED")
        exit_code = 0
    except Exception as exc:
        # Error values are deliberately suppressed; avoid printing URL/secret details.
        print(f"WAVE18_LOCAL_UI_SERVER: BLOCKED_OR_FAILED ({type(exc).__name__})")
        exit_code = 2
    finally:
        if sample_state is not None:
            try:
                request_count = len(sample_state.requests)
                keys = list(sample_state.page_idempotency_keys)
                print(f"WAVE18_SAMPLE_API_SOURCE_REQUESTS: {request_count}")
                print(f"WAVE18_SAMPLE_API_PAGE_KEYS_UNIQUE: {bool(keys) and len(keys) == len(set(keys))}")
            except Exception:
                print("WAVE18_SAMPLE_API_REQUEST_SUMMARY: UNAVAILABLE")
        if source_server is not None:
            try:
                stop_sample_api(source_server, source_thread)
                print("WAVE18_SAMPLE_SOURCE_API: STOPPED")
            except Exception:
                print("WAVE18_SAMPLE_SOURCE_API_STOP: FAILED")
        if engine is not None and baseline is not None and baseline_verified:
            try:
                _cleanup_new_rows(engine, baseline)
                if row_baselines is not None:
                    _restore_preexisting_rows(engine, row_baselines)
                print("WAVE18_REGISTRY_BASELINE_RESTORED: True")
                print("WAVE18_CHECKPOINT_BASELINE_RESTORED: True")
                print("WAVE18_CLEANUP: PASS")
            except Exception as exc:
                cleanup_failed = True
                print(f"WAVE18_CLEANUP: FAILED ({type(exc).__name__}); do not rerun until reviewed")
            finally:
                engine.dispose()
    if cleanup_failed:
        return 3
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
