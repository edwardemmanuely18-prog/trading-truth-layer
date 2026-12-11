#!/usr/bin/env python3
"""Live PostgreSQL A2C1 provider-capacity acceptance runner.

Uses the real TTL Entitlements V2 provider adapter/shared quota engine and a
restricted ttl_app_runtime connection. Application feature flags are enabled
only in this short-lived Python process; no deployment/environment config is
changed. The script never prints the database URL or password.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

# Process-local overrides only. These are applied before importing app settings.
os.environ["TTL_BILLING_V2_ENABLED"] = "true"
os.environ["TTL_ENTITLEMENTS_V2_ENABLED"] = "true"
os.environ["TTL_USAGE_METERING_V2_ENABLED"] = "true"

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.orm import Session
except ImportError as exc:  # pragma: no cover - local setup error
    raise SystemExit("SQLAlchemy/DB driver dependencies are missing. Run from the TTL backend environment.") from exc

try:
    from app.core.config import settings
    from app.services.entitlements_v2.contracts import QuotaExceeded, UsageReservationError
    from app.services.entitlements_v2.evaluator import get_entitlement_value
    from app.services.entitlements_v2.provider_connection_capacity import (
        commit_provider_connection,
        provider_connection_metering_enabled,
        reserve_provider_connection,
    )
    from app.services.entitlements_v2.usage import (
        get_quota_projection,
        release_quota_reservation,
        reserve_quota,
    )
except Exception as exc:  # pragma: no cover - local setup error
    raise SystemExit(f"Could not import TTL Entitlements V2 services: {type(exc).__name__}: {exc}") from exc

MARKER = "A2C1-PROVIDER-CAPACITY-ACCEPTANCE-20261124-01"
QUOTA_KEY = "quota.provider_connections"


def _ctx(db: Session, user_id: int, workspace_id: int) -> None:
    db.execute(
        text(
            "SELECT set_config('ttl.user_id', :user_id, true), "
            "set_config('ttl.workspace_id', :workspace_id, true)"
        ),
        {"user_id": str(int(user_id)), "workspace_id": str(int(workspace_id))},
    )


def _insert_provider_row(db: Session, *, workspace_id: int, connection_id: str) -> None:
    now = datetime.utcnow()
    config = json.dumps({"fixture_marker": MARKER, "test_only": True}, sort_keys=True)
    stats = json.dumps(
        {
            "synchronization_count": 0,
            "successful_synchronizations": 0,
            "failed_synchronizations": 0,
            "evidence_packages": 0,
            "last_synchronization": None,
        },
        sort_keys=True,
    )
    db.execute(
        text(
            "INSERT INTO public.provider_connections "
            "(id, workspace_id, connection_name, provider, engine, environment, configuration, "
            "status, health, verified, connected, statistics, created_at, updated_at) "
            "VALUES (:id, :workspace_id, :connection_name, :provider, :engine, :environment, "
            "CAST(:configuration AS json), :status, :health, :verified, :connected, "
            "CAST(:statistics AS json), :created_at, :updated_at)"
        ),
        {
            "id": connection_id,
            "workspace_id": int(workspace_id),
            "connection_name": f"A2C1 test {connection_id[-12:]}",
            "provider": "binance",
            "engine": "gateway_engine",
            "environment": "paper",
            "configuration": config,
            "status": "connecting",
            "health": "unknown",
            "verified": False,
            "connected": False,
            "statistics": stats,
            "created_at": now,
            "updated_at": now,
        },
    )


def _count(db: Session, sql: str, params: dict[str, Any] | None = None) -> int:
    return int(db.execute(text(sql), params or {}).scalar_one())


def _projection(engine, user_id: int, workspace_id: int):
    with Session(engine) as db:
        with db.begin():
            _ctx(db, user_id, workspace_id)
            return get_quota_projection(db, workspace_id=workspace_id, quota_key=QUOTA_KEY)


def _identity(engine) -> dict[str, Any]:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT current_database() AS database_name, session_user, current_user, "
                "current_setting('server_version') AS server_version, "
                "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS is_superuser, "
                "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) AS bypass_rls, "
                "has_table_privilege(current_user, 'public.provider_connections', 'INSERT') AS can_insert_provider, "
                "has_table_privilege(current_user, 'public.provider_connections', 'DELETE') AS can_delete_provider, "
                "has_table_privilege(current_user, 'public.ttl_usage_reservations_v2', 'INSERT') AS can_insert_reservation, "
                "has_table_privilege(current_user, 'public.ttl_usage_reservations_v2', 'SELECT') AS can_select_reservations"
            )
        ).mappings().one()
        return dict(row)



def _cleanup_fixture_test_artifacts(
    engine, *, primary_user_id: int, primary_workspace_id: int,
    isolation_user_id: int, isolation_workspace_id: int,
) -> dict[str, Any]:
    """Best-effort cleanup of only A2C1-marked provider rows/open reservations.

    Reservation rows already committed or released are intentionally preserved
    as acceptance evidence. This function is called only after the live runtime
    identity has been verified as ttl_app_runtime on ttl244_acceptance.
    """
    report: dict[str, Any] = {
        "scope": "A2C1 fixture marker only",
        "released_open_reservations": 0,
        "deleted_primary_provider_rows": 0,
        "deleted_isolation_provider_rows": 0,
        "errors": [],
    }
    try:
        with Session(engine) as db:
            with db.begin():
                _ctx(db, primary_user_id, primary_workspace_id)
                pending = db.execute(
                    text(
                        "SELECT usage_reservation_id "
                        "FROM public.ttl_usage_reservations_v2 "
                        "WHERE workspace_id=:workspace_id AND quota_key=:quota_key "
                        "AND reservation_status='reserved' "
                        "AND reservation_metadata->>'grant_source_reference'=:marker "
                        "ORDER BY created_at, usage_reservation_id"
                    ),
                    {
                        "workspace_id": int(primary_workspace_id),
                        "quota_key": QUOTA_KEY,
                        "marker": MARKER,
                    },
                ).scalars().all()
                for reservation_id in pending:
                    released = release_quota_reservation(
                        db,
                        workspace_id=int(primary_workspace_id),
                        reservation_id=str(reservation_id),
                        actor_user_id=int(primary_user_id),
                    )
                    if released.get("reservation_status") == "released":
                        report["released_open_reservations"] += 1
    except Exception as exc:  # Cleanup diagnostics must not hide the test failure.
        report["errors"].append(
            f"reservation_cleanup:{type(exc).__name__}:{str(exc)[:500]}"
        )

    for label, user_id, workspace_id in (
        ("primary", primary_user_id, primary_workspace_id),
        ("isolation", isolation_user_id, isolation_workspace_id),
    ):
        try:
            with Session(engine) as db:
                with db.begin():
                    _ctx(db, int(user_id), int(workspace_id))
                    deleted = db.execute(
                        text(
                            "DELETE FROM public.provider_connections "
                            "WHERE workspace_id=:workspace_id "
                            "AND configuration::jsonb @> CAST(:marker_json AS jsonb) "
                            "RETURNING id"
                        ),
                        {
                            "workspace_id": int(workspace_id),
                            "marker_json": json.dumps({"fixture_marker": MARKER}),
                        },
                    ).scalars().all()
                    report[f"deleted_{label}_provider_rows"] = len(deleted)
        except Exception as exc:  # Keep a structured report for manual follow-up.
            report["errors"].append(
                f"{label}_provider_cleanup:{type(exc).__name__}:{str(exc)[:500]}"
            )
    report["status"] = "PASS" if not report["errors"] else "REQUIRES_REVIEW"
    return report

def _assert(condition: bool, label: str, details: dict[str, Any]) -> None:
    if not condition:
        raise AssertionError(f"{label} failed: {details}")
    details[label] = "PASS"


def run(args: argparse.Namespace) -> dict[str, Any]:
    url = os.environ.get("TTL_A2C1_ACCEPTANCE_DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("Set TTL_A2C1_ACCEPTANCE_DATABASE_URL locally to the acceptance-branch connection URL for ttl_app_runtime. Do not paste it into chat.")
    engine = create_engine(url, pool_pre_ping=True, pool_size=4, max_overflow=4, pool_timeout=20)
    results: dict[str, Any] = {"fixture_marker": MARKER, "tests": {}}
    runtime_identity_verified = False
    fixture_ids: dict[str, int] | None = None
    try:
        ident = _identity(engine)
        results["database_identity"] = ident
        _assert(
            ident["database_name"] == "ttl244_acceptance"
            and ident["session_user"] == "ttl_app_runtime"
            and ident["current_user"] == "ttl_app_runtime"
            and ident["is_superuser"] is False
            and ident["bypass_rls"] is False,
            "RUNTIME_IDENTITY_AND_RLS_ROLE",
            results["tests"],
        )
        runtime_identity_verified = True
        _assert(
            all(ident[k] for k in ("can_insert_provider", "can_delete_provider", "can_insert_reservation", "can_select_reservations")),
            "RUNTIME_LEAST_PRIVILEGE_TABLE_ACCESS",
            results["tests"],
        )
        _assert(
            bool(settings.TTL_BILLING_V2_ENABLED)
            and bool(settings.TTL_ENTITLEMENTS_V2_ENABLED)
            and bool(settings.TTL_USAGE_METERING_V2_ENABLED)
            and provider_connection_metering_enabled(),
            "PROCESS_LOCAL_METERING_FLAGS",
            results["tests"],
        )

        wa, ua = int(args.primary_workspace_id), int(args.primary_user_id)
        wb, ub = int(args.isolation_workspace_id), int(args.isolation_user_id)
        fixture_ids = {
            "primary_workspace_id": wa,
            "primary_user_id": ua,
            "isolation_workspace_id": wb,
            "isolation_user_id": ub,
        }
        results["fixture_ids"] = fixture_ids

        # Exact fixture and cleanliness checks before any provider/usage writes.
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                grant = get_entitlement_value(db, workspace_id=wa, entitlement_key=QUOTA_KEY, expected_type="quota")
                _assert(grant["value"] == 1 and grant["value_type"] == "integer" and grant["quota_window"] == "capacity", "FIXTURE_GRANT_RESOLVES_AS_INTEGER_CAPACITY_ONE", results["tests"])
                _assert(grant["billing_account_id"] is not None and grant["source_reference"] == MARKER, "FIXTURE_GRANT_BILLING_AND_PROVENANCE", results["tests"])
                pa = get_quota_projection(db, workspace_id=wa, quota_key=QUOTA_KEY)
                _assert(pa.used == 0 and pa.reserved == 0 and pa.remaining == 1, "PRIMARY_WORKSPACE_EMPTY_CAPACITY_BASELINE", results["tests"])
                _assert(_count(db, "SELECT count(*) FROM public.provider_connections WHERE workspace_id IN (:wa,:wb)", {"wa": wa, "wb": wb}) == 0, "NO_PROVIDER_ROWS_BEFORE_TEST", results["tests"])
                _assert(_count(db, "SELECT count(*) FROM public.ttl_usage_reservations_v2 WHERE workspace_id IN (:wa,:wb) AND quota_key=:q", {"wa": wa, "wb": wb, "q": QUOTA_KEY}) == 0, "NO_RESERVATIONS_BEFORE_TEST", results["tests"])

        # Rollback semantics: a reserved slot in an aborted transaction must disappear.
        rollback_key = f"a2c1-rollback-probe:{MARKER}"
        with Session(engine) as db:
            _ctx_started = False
            try:
                db.begin()
                _ctx(db, ua, wa)
                reserve_quota(
                    db,
                    workspace_id=wa,
                    quota_key=QUOTA_KEY,
                    requested_quantity=1,
                    idempotency_key=rollback_key,
                    operation_key="a2c1.rollback_probe",
                    operation_reference=MARKER,
                    actor_user_id=ua,
                )
                db.rollback()
            finally:
                if db.in_transaction():
                    db.rollback()
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                residue = _count(
                    db,
                    "SELECT count(*) FROM public.ttl_usage_reservations_v2 WHERE workspace_id=:w AND quota_key=:q AND idempotency_key=:k",
                    {"w": wa, "q": QUOTA_KEY, "k": rollback_key},
                )
                _assert(residue == 0, "RESERVATION_ROLLBACK_LEAVES_NO_ROW", results["tests"])

        # RLS isolation: the secondary workspace may insert its own row,
        # but the primary workspace cannot read it or insert into it.
        isolation_row_id = "a2c1-fixture-isolation-row-20261124-01"
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ub, wb)
                _insert_provider_row(db, workspace_id=wb, connection_id=isolation_row_id)
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                visible = _count(db, "SELECT count(*) FROM public.provider_connections WHERE id=:id", {"id": isolation_row_id})
                _assert(visible == 0, "RLS_CROSS_WORKSPACE_SELECT_HIDDEN", results["tests"])
        cross_insert_denied = False
        try:
            with Session(engine) as db:
                with db.begin():
                    _ctx(db, ua, wa)
                    _insert_provider_row(db, workspace_id=wb, connection_id="a2c1-fixture-crosswrite-denied-20261124-01")
        except DBAPIError as exc:
            original = getattr(exc, "orig", None)
            code = getattr(original, "pgcode", None) or getattr(original, "sqlstate", None)
            cross_insert_denied = code == "42501" or "row-level security" in str(exc).lower()
        _assert(cross_insert_denied, "RLS_CROSS_WORKSPACE_INSERT_DENIED", results["tests"])
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ub, wb)
                _assert(
                    _count(db, "SELECT count(*) FROM public.provider_connections WHERE id='a2c1-fixture-crosswrite-denied-20261124-01'") == 0,
                    "RLS_DENIED_INSERT_NOT_PERSISTED",
                    results["tests"],
                )
                db.execute(text("DELETE FROM public.provider_connections WHERE id=:id AND workspace_id=:w"), {"id": isolation_row_id, "w": wb})

        # Independent PostgreSQL sessions race for the single available slot.
        barrier = threading.Barrier(2, timeout=25)

        def concurrent_create(index: int) -> dict[str, Any]:
            connection_id = f"a2c1-fixture-concurrent-{index}-20261124-01"
            try:
                with Session(engine) as db:
                    with db.begin():
                        _ctx(db, ua, wa)
                        barrier.wait()
                        reservation = reserve_provider_connection(
                            db,
                            workspace_id=wa,
                            connection_id=connection_id,
                            actor_user_id=ua,
                        )
                        if reservation is None:
                            raise RuntimeError("provider adapter returned no reservation while process-local flags are enabled")
                        _insert_provider_row(db, workspace_id=wa, connection_id=connection_id)
                        db.flush()
                        committed = commit_provider_connection(
                            db,
                            workspace_id=wa,
                            reservation=reservation,
                            actor_user_id=ua,
                        )
                        return {
                            "status": "committed",
                            "connection_id": connection_id,
                            "reservation_id": reservation.get("usage_reservation_id"),
                            "commit_status": committed.get("reservation_status") if committed else None,
                        }
            except QuotaExceeded as exc:
                return {"status": "rejected_quota", "connection_id": connection_id, "message": str(exc)}

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(concurrent_create, (1, 2)))
        successes = [x for x in outcomes if x["status"] == "committed"]
        rejections = [x for x in outcomes if x["status"] == "rejected_quota"]
        _assert(len(successes) == 1 and len(rejections) == 1, "CONCURRENT_SINGLE_SLOT_NO_OVERSUBSCRIPTION", results["tests"])
        results["concurrency_outcomes"] = outcomes
        successful_id = successes[0]["connection_id"]

        projection = _projection(engine, ua, wa)
        _assert(projection.used == 1 and projection.reserved == 0 and projection.remaining == 0, "COMMIT_RECOUNTS_CANONICAL_PROVIDER_ROW", results["tests"])

        # A further create attempt at capacity must fail before a business row is inserted.
        overcap_denied = False
        try:
            with Session(engine) as db:
                with db.begin():
                    _ctx(db, ua, wa)
                    reserve_provider_connection(
                        db,
                        workspace_id=wa,
                        connection_id="a2c1-fixture-overcap-20261124-01",
                        actor_user_id=ua,
                    )
        except QuotaExceeded:
            overcap_denied = True
        _assert(overcap_denied, "OVER_CAPACITY_CREATE_REJECTED", results["tests"])

        # Delete is the canonical capacity-release boundary for this capacity meter.
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                deleted = _count(
                    db,
                    "WITH d AS (DELETE FROM public.provider_connections WHERE workspace_id=:w AND id=:id RETURNING 1) SELECT count(*) FROM d",
                    {"w": wa, "id": successful_id},
                )
                _assert(deleted == 1, "CANONICAL_PROVIDER_ROW_DELETE", results["tests"])
        projection = _projection(engine, ua, wa)
        _assert(projection.used == 0 and projection.reserved == 0 and projection.remaining == 1, "DELETE_RELEASES_PROVIDER_CAPACITY", results["tests"])

        # Shared usage engine idempotency, conflicting replay and explicit release.
        stable_key = f"a2c1-idempotency:{MARKER}"
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                first = reserve_quota(
                    db,
                    workspace_id=wa,
                    quota_key=QUOTA_KEY,
                    requested_quantity=1,
                    idempotency_key=stable_key,
                    operation_key="a2c1.idempotency_probe",
                    operation_reference=MARKER,
                    actor_user_id=ua,
                )
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                replay = reserve_quota(
                    db,
                    workspace_id=wa,
                    quota_key=QUOTA_KEY,
                    requested_quantity=1,
                    idempotency_key=stable_key,
                    operation_key="a2c1.idempotency_probe",
                    operation_reference=MARKER,
                    actor_user_id=ua,
                )
                _assert(replay.get("idempotent_replay") is True, "IDENTICAL_RESERVATION_REPLAY_IDEMPOTENT", results["tests"])
        conflict_rejected = False
        try:
            with Session(engine) as db:
                with db.begin():
                    _ctx(db, ua, wa)
                    reserve_quota(
                        db,
                        workspace_id=wa,
                        quota_key=QUOTA_KEY,
                        requested_quantity=2,
                        idempotency_key=stable_key,
                        operation_key="a2c1.idempotency_probe",
                        operation_reference=MARKER,
                        actor_user_id=ua,
                    )
        except UsageReservationError:
            conflict_rejected = True
        _assert(conflict_rejected, "CONFLICTING_IDEMPOTENCY_REPLAY_REJECTED", results["tests"])

        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                released = release_quota_reservation(
                    db,
                    workspace_id=wa,
                    reservation_id=str(first["usage_reservation_id"]),
                    actor_user_id=ua,
                )
                _assert(released["reservation_status"] == "released", "EXPLICIT_RESERVATION_RELEASE", results["tests"])
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                release_replay = release_quota_reservation(
                    db,
                    workspace_id=wa,
                    reservation_id=str(first["usage_reservation_id"]),
                    actor_user_id=ua,
                )
                _assert(release_replay.get("idempotent_replay") is True, "RELEASE_REPLAY_IDEMPOTENT", results["tests"])

        # Final runtime-side evidence: zero resource rows and zero open reservations.
        with Session(engine) as db:
            with db.begin():
                _ctx(db, ua, wa)
                provider_rows = _count(db, "SELECT count(*) FROM public.provider_connections WHERE workspace_id IN (:wa,:wb)", {"wa": wa, "wb": wb})
                open_reservations = _count(
                    db,
                    "SELECT count(*) FROM public.ttl_usage_reservations_v2 WHERE workspace_id=:w AND quota_key=:q AND reservation_status='reserved' AND expires_at>now()",
                    {"w": wa, "q": QUOTA_KEY},
                )
                usage_events = _count(db, "SELECT count(*) FROM public.ttl_usage_events_v2 WHERE workspace_id=:w AND quota_key=:q", {"w": wa, "q": QUOTA_KEY})
                reservation_rows = _count(db, "SELECT count(*) FROM public.ttl_usage_reservations_v2 WHERE workspace_id=:w AND quota_key=:q", {"w": wa, "q": QUOTA_KEY})
                statuses = db.execute(
                    text("SELECT reservation_status, count(*)::int AS n FROM public.ttl_usage_reservations_v2 WHERE workspace_id=:w AND quota_key=:q GROUP BY reservation_status ORDER BY reservation_status"),
                    {"w": wa, "q": QUOTA_KEY},
                ).mappings().all()
                final_projection = get_quota_projection(db, workspace_id=wa, quota_key=QUOTA_KEY)
                _assert(provider_rows == 0, "NO_PROVIDER_TEST_ROWS_LEFT", results["tests"])
                _assert(open_reservations == 0, "NO_OPEN_RESERVATIONS_LEFT", results["tests"])
                _assert(usage_events == 0, "CAPACITY_METER_WRITES_NO_MONTHLY_USAGE_EVENTS", results["tests"])
                _assert(final_projection.used == 0 and final_projection.reserved == 0 and final_projection.remaining == 1, "FINAL_CAPACITY_PROJECTION_BASELINE", results["tests"])
                results["final_database_evidence"] = {
                    "provider_rows_in_fixture_workspaces": provider_rows,
                    "provider_quota_usage_event_rows": usage_events,
                    "provider_quota_reservation_rows_preserved": reservation_rows,
                    "reservation_status_counts": [dict(x) for x in statuses],
                    "open_reservations": open_reservations,
                    "final_projection": {
                        "limit": str(final_projection.limit),
                        "used": str(final_projection.used),
                        "reserved": str(final_projection.reserved),
                        "remaining": str(final_projection.remaining),
                        "window_type": final_projection.window_type,
                    },
                }
        results["status"] = "PASS"
        return results
    finally:
        if runtime_identity_verified and fixture_ids is not None:
            cleanup = _cleanup_fixture_test_artifacts(
                engine,
                primary_user_id=fixture_ids["primary_user_id"],
                primary_workspace_id=fixture_ids["primary_workspace_id"],
                isolation_user_id=fixture_ids["isolation_user_id"],
                isolation_workspace_id=fixture_ids["isolation_workspace_id"],
            )
            results["runner_cleanup"] = cleanup
            if cleanup["status"] != "PASS":
                results["status"] = "FAIL"
                print("A2C1_RUNNER_CLEANUP=" + json.dumps(cleanup, sort_keys=True), file=sys.stderr)
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Live PostgreSQL A2C1 provider capacity acceptance")
    parser.add_argument("--primary-workspace-id", required=True, type=int)
    parser.add_argument("--primary-user-id", required=True, type=int)
    parser.add_argument("--isolation-workspace-id", required=True, type=int)
    parser.add_argument("--isolation-user-id", required=True, type=int)
    args = parser.parse_args()
    try:
        report = run(args)
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
        log_dir = PROJECT_ROOT / ".ttl_batch_2_4_4_a2c1_live_acceptance_logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        log_path = log_dir / f"A2C1_LIVE_POSTGRES_ACCEPTANCE_{stamp}.json"
        log_path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")
        print(f"REPORT_PATH={log_path}")
        return 0 if report.get("status") == "PASS" else 1
    except Exception as exc:
        print(f"A2C1_LIVE_POSTGRES_ACCEPTANCE=FAIL | {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
