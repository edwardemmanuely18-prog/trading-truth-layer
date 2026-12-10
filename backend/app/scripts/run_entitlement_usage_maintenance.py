"""Run bounded TTL V2 entitlement/usage maintenance.

This process is a database-only maintenance worker. It does not invoke Paddle,
create subscriptions, publish commercial catalogue values, or enable runtime
feature flags. The process must be launched with
``TTL_DATABASE_SERVICE=billing_processor`` so ``app.core.db`` authenticates
through the dedicated ``ttl_billing_processor_worker`` role.

Examples (launch through the existing database-target router):
    python -m app.scripts.run_entitlement_usage_maintenance --once
    python -m app.scripts.run_entitlement_usage_maintenance --once --rebuild-snapshots
    python -m app.scripts.run_entitlement_usage_maintenance

Snapshot rebuilding is deliberately one-shot only. Continuous maintenance
performs a single bounded reservation/aggregate batch per poll, which allows
normal process supervision and fair re-selection between cycles.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import SessionLocal, service_name
from app.core.rls_context import clear_rls_context
from app.services.entitlements_v2.maintenance import (
    rebuild_effective_snapshots,
    run_usage_maintenance,
)

_LOG = logging.getLogger("ttl.entitlements.usage_maintenance")
_MIN_BATCH_SIZE = 1
_MAX_BATCH_SIZE = 2000
_MIN_POLL_SECONDS = 5.0
_MAX_POLL_SECONDS = 600.0
_REQUIRED_FLAGS = (
    "TTL_BILLING_V2_ENABLED",
    "TTL_BILLING_PROCESSOR_ENABLED",
    "TTL_ENTITLEMENTS_V2_ENABLED",
    "TTL_USAGE_METERING_V2_ENABLED",
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run bounded entitlement and usage maintenance as the billing worker."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one bounded maintenance cycle and exit instead of polling continuously.",
    )
    parser.add_argument(
        "--rebuild-snapshots",
        action="store_true",
        help="Also rebuild eligible workspace snapshots in committed keyset pages. Requires --once.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help=f"Batch limit ({_MIN_BATCH_SIZE}-{_MAX_BATCH_SIZE}); defaults to TTL_USAGE_MAINTENANCE_BATCH_SIZE.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=None,
        help=f"Continuous-mode polling interval ({_MIN_POLL_SECONDS:g}-{_MAX_POLL_SECONDS:g} seconds).",
    )
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )
    return parser


def _resolve_limits(args: argparse.Namespace, parser: argparse.ArgumentParser) -> tuple[int, float]:
    batch_size = int(
        args.batch_size
        if args.batch_size is not None
        else getattr(settings, "TTL_USAGE_MAINTENANCE_BATCH_SIZE", 250)
    )
    poll_seconds = float(
        args.poll_seconds
        if args.poll_seconds is not None
        else getattr(settings, "TTL_USAGE_MAINTENANCE_POLL_SECONDS", 30.0)
    )
    if not _MIN_BATCH_SIZE <= batch_size <= _MAX_BATCH_SIZE:
        parser.error(f"--batch-size must be between {_MIN_BATCH_SIZE} and {_MAX_BATCH_SIZE}")
    if not _MIN_POLL_SECONDS <= poll_seconds <= _MAX_POLL_SECONDS:
        parser.error(
            f"--poll-seconds must be between {_MIN_POLL_SECONDS:g} and {_MAX_POLL_SECONDS:g}"
        )
    return batch_size, poll_seconds


def _validate_process(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if (
        service_name != "billing_processor"
        or getattr(settings, "TTL_DATABASE_SERVICE", None) != "billing_processor"
    ):
        parser.error(
            "maintenance must run with TTL_DATABASE_SERVICE=billing_processor; "
            "the database engine must authenticate as ttl_billing_processor_worker"
        )

    # Keep the original four-flag gate for both one-shot and continuous modes.
    # Batch acceptance must not bypass billing/processor/entitlements/metering
    # controls, and this worker never changes those flags itself.
    missing = [name for name in _REQUIRED_FLAGS if not bool(getattr(settings, name, False))]
    if missing:
        parser.error(
            "entitlement usage maintenance is disabled; all four required flags "
            "must already be enabled: " + ", ".join(missing)
        )

    if args.rebuild_snapshots and not args.once:
        parser.error("--rebuild-snapshots is a bounded one-shot operation and requires --once")


def _close_session(db: Session) -> None:
    try:
        db.close()
    finally:
        # Mirrors the repository's established get_db cleanup ordering:
        # close/rollback the Session first, then clear in-memory RLS metadata.
        clear_rls_context(db)


def _run_maintenance_batch(
    *,
    batch_size: int,
    session_factory: Callable[[], Session] = SessionLocal,
    maintenance_fn: Callable[..., dict[str, int]] = run_usage_maintenance,
) -> dict[str, int]:
    """Run one bounded maintenance batch using a fresh worker session."""
    db = session_factory()
    try:
        return maintenance_fn(db, batch_size=batch_size)
    except BaseException:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _rebuild_all_snapshots(
    *,
    batch_size: int,
    session_factory: Callable[[], Session] = SessionLocal,
    rebuild_fn: Callable[..., dict[str, Any]] = rebuild_effective_snapshots,
) -> dict[str, int]:
    """Rebuild snapshots in committed keyset pages; never hold one global transaction."""
    after_workspace_id: int | None = None
    # The snapshot service caps each page at 1,000, while usage maintenance
    # legitimately accepts batches up to 2,000.
    snapshot_batch_size = min(int(batch_size), 1000)
    pages = 0
    workspaces_seen = 0
    snapshots_rebuilt = 0
    snapshots_unchanged = 0

    while True:
        db = session_factory()
        try:
            result = rebuild_fn(
                db,
                limit=snapshot_batch_size,
                after_workspace_id=after_workspace_id,
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            _close_session(db)

        pages += 1
        workspaces_seen += int(result.get("snapshot_workspaces_seen", 0))
        snapshots_rebuilt += int(result.get("snapshots_rebuilt", 0))
        snapshots_unchanged += int(result.get("snapshots_unchanged", 0))

        next_after = result.get("next_after_workspace_id")
        if next_after is None:
            break
        next_after = int(next_after)
        if after_workspace_id is not None and next_after <= after_workspace_id:
            raise RuntimeError("snapshot_rebuild_pagination_did_not_advance")
        after_workspace_id = next_after

    return {
        "snapshot_pages": pages,
        "snapshot_workspaces_seen": workspaces_seen,
        "snapshots_rebuilt": snapshots_rebuilt,
        "snapshots_unchanged": snapshots_unchanged,
    }


def _run_once(*, batch_size: int, rebuild_snapshots: bool) -> dict[str, Any]:
    maintenance_result = _run_maintenance_batch(batch_size=batch_size)
    result: dict[str, Any] = {"maintenance": maintenance_result}
    if rebuild_snapshots:
        result["snapshots"] = _rebuild_all_snapshots(batch_size=batch_size)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _validate_process(args, parser)
    batch_size, poll_seconds = _resolve_limits(args, parser)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    _LOG.info(
        "maintenance_start mode=%s batch_size=%d snapshot_rebuild=%s database_service=%s",
        "once" if args.once else "continuous",
        batch_size,
        bool(args.rebuild_snapshots),
        service_name,
    )

    if args.once:
        result = _run_once(batch_size=batch_size, rebuild_snapshots=bool(args.rebuild_snapshots))
        _LOG.info("maintenance_complete result=%s", result)
        return 0

    # Continuous mode is intentionally one bounded batch per cycle. Fresh
    # sessions and a delay between cycles preserve fair re-selection.
    while True:
        cycle_started = time.monotonic()
        result = _run_maintenance_batch(batch_size=batch_size)
        _LOG.info("maintenance_cycle_complete result=%s", result)
        elapsed = time.monotonic() - cycle_started
        time.sleep(max(0.0, poll_seconds - elapsed))


if __name__ == "__main__":  # pragma: no cover - exercised by CLI integration
    raise SystemExit(main())
