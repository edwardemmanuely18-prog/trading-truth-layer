from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, text

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.rls_context import clear_rls_context, set_rls_context
from app.services.market_environment.acquisition.execution import AcquisitionExecutionService
from app.services.market_environment.acquisition.notifications import reconcile_market_environment_source_notifications
from app.services.market_environment.models import MarketEnvironmentAcquisitionRun


def _require_worker_process() -> None:
    if str(getattr(settings, "TTL_DATABASE_SERVICE", "api")).strip().lower() != "market_environment_worker":
        raise RuntimeError("MARKET_ENVIRONMENT_WORKER_REQUIRES_TTL_DATABASE_SERVICE=market_environment_worker")


def execute_run(
    run_id: str,
    workspace_id: int,
    user_id: int | None = None,
    worker_id: str | None = None,
):
    """Execute a run only when its workspace scope is supplied by a trusted caller."""
    _require_worker_process()
    db = SessionLocal()
    try:
        set_rls_context(db, workspace_id=int(workspace_id), user_id=user_id)
        locked = db.execute(
            select(MarketEnvironmentAcquisitionRun).where(
                MarketEnvironmentAcquisitionRun.id == str(run_id),
                MarketEnvironmentAcquisitionRun.requested_workspace_id == int(workspace_id),
            ).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if locked is None:
            return None
        return AcquisitionExecutionService(db).execute_run(str(run_id), worker_id=worker_id)
    finally:
        try:
            db.close()
        finally:
            clear_rls_context(db)


def execute_next(worker_id: str | None = None):
    """Use the narrow DB queue locator, then read/lock the run under workspace RLS."""
    _require_worker_process()
    db = SessionLocal()
    try:
        # Reconcile durable terminal audit outcomes before requesting more work.
        # This is a bounded, best-effort operation; it commits independently so a
        # quiet queue still persists recovered Notifications events.
        reconcile_market_environment_source_notifications(db, limit=100)

        # SECURITY DEFINER returns only ID/workspace/requester metadata and holds a
        # SKIP LOCKED row lock in this transaction. The role cannot globally SELECT
        # the acquisition table; full row access is granted only after RLS context.
        candidate = db.execute(text(
            "SELECT run_id, requested_workspace_id, requested_by_user_id "
            "FROM public.ttl_market_environment_next_pending_run()"
        )).mappings().first()
        if candidate is None:
            return None

        workspace_id = int(candidate["requested_workspace_id"])
        user_id = int(candidate["requested_by_user_id"]) if candidate["requested_by_user_id"] is not None else None
        run_id = str(candidate["run_id"])
        set_rls_context(db, workspace_id=workspace_id, user_id=user_id)

        locked = db.execute(
            select(MarketEnvironmentAcquisitionRun).where(
                MarketEnvironmentAcquisitionRun.id == run_id,
                MarketEnvironmentAcquisitionRun.requested_workspace_id == workspace_id,
                MarketEnvironmentAcquisitionRun.status == "PENDING",
            ).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if locked is None:
            db.rollback()
            return None
        return AcquisitionExecutionService(db).execute_run(run_id, worker_id=worker_id)
    finally:
        try:
            db.close()
        finally:
            clear_rls_context(db)
