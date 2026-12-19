from __future__ import annotations

import logging
import os
import re
import signal
import socket
from threading import Event, Thread
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.api.deps import get_ucs_service
from app.core.config import settings
from app.core.db import SessionLocal, engine
from app.core.rls_context import clear_rls_context, set_rls_context
from app.services.trust_intelligence_v2.workspace_projection import (
    build_workspace_projection_payload,
    publish_workspace_projection,
)

logger = logging.getLogger("ttl.trust_intelligence.workspace_projection_worker")
_STOP_REQUESTED = Event()
_WORKER_ID_RE = re.compile(r"[^A-Za-z0-9._:-]")


def _worker_id() -> str:
    return _WORKER_ID_RE.sub("_", f"{socket.gethostname()}:{os.getpid()}")[:120]


def _require_worker_process() -> None:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "trust_intelligence_projection_worker":
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_REQUIRES_DEDICATED_DATABASE_SERVICE")
    if not bool(getattr(settings, "TTL_TI_WORKSPACE_PROJECTION_ENABLED", False)):
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_DISABLED")
    if not bool(getattr(settings, "TTL_TI_WORKSPACE_PROJECTION_WORKER_ENABLED", False)):
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_WORKER_DISABLED")


def _close_db(db: Any) -> None:
    try:
        clear_rls_context(db)
    finally:
        db.close()


def _claim_one(*, lease_seconds: int) -> dict[str, Any] | None:
    db = SessionLocal()
    try:
        row = db.execute(
            text(
                "SELECT * FROM public.ttl_ti_workspace_projection_claim_v1("
                ":worker_id, :lease_seconds)"
            ),
            {"worker_id": _worker_id(), "lease_seconds": lease_seconds},
        ).mappings().first()
        db.commit()
        return dict(row) if row else None
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _renew_lease(
    *,
    workspace_id: int,
    lease_token: str,
    lease_seconds: int,
) -> bool:
    """Renew the exact workspace lease on a separate, short-lived connection."""
    db = SessionLocal()
    try:
        worker_id = _worker_id()
        set_rls_context(
            db,
            workspace_id=int(workspace_id),
            ti_workspace_projection_worker_id=worker_id,
            ti_workspace_projection_lease_token=str(lease_token),
        )
        renewed = bool(
            db.execute(
                text(
                    """
                    SELECT public.ttl_ti_workspace_projection_renew_v1(
                        :workspace_id,
                        CAST(:lease_token AS uuid),
                        :worker_id,
                        :lease_seconds
                    )
                    """
                ),
                {
                    "workspace_id": int(workspace_id),
                    "lease_token": str(lease_token),
                    "worker_id": worker_id,
                    "lease_seconds": int(lease_seconds),
                },
            ).scalar_one()
        )
        db.commit()
        return renewed
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _lease_heartbeat(
    *,
    workspace_id: int,
    lease_token: str,
    lease_seconds: int,
    stop: Event,
    lease_lost: Event,
) -> None:
    interval = max(15.0, min(float(lease_seconds) / 3.0, 120.0))
    while not stop.wait(interval):
        try:
            if not _renew_lease(
                workspace_id=workspace_id,
                lease_token=lease_token,
                lease_seconds=lease_seconds,
            ):
                lease_lost.set()
                logger.warning(
                    "Trust Intelligence projection lease renewal rejected "
                    "(workspace_id=%s worker_id=%s)",
                    workspace_id,
                    _worker_id(),
                )
                return
        except Exception as exc:
            lease_lost.set()
            logger.error(
                "Trust Intelligence projection lease renewal failed "
                "(workspace_id=%s exception_type=%s)",
                workspace_id,
                type(exc).__name__,
            )
            return


def _failure_code(exc: BaseException) -> str:
    if isinstance(exc, OperationalError):
        sqlstate = str(
            getattr(exc.orig, "sqlstate", None)
            or getattr(exc.orig, "pgcode", None)
            or ""
        )
        return "LOCK_TIMEOUT" if sqlstate == "55P03" else "TRANSIENT_DATABASE"
    if isinstance(exc, DBAPIError):
        sqlstate = str(
            getattr(exc.orig, "sqlstate", None)
            or getattr(exc.orig, "pgcode", None)
            or ""
        )
        if sqlstate == "55P03":
            return "LOCK_TIMEOUT"
        if sqlstate in {"40001", "40P01", "57014"} or sqlstate.startswith("08"):
            return "TRANSIENT_DATABASE"
        if sqlstate == "42501":
            return "WORKSPACE_READ_AUTHORIZATION_FAILED"
        if sqlstate in {"22023", "23514", "22P02"}:
            return "PROJECTION_CONTRACT_INVALID"
        return "DATABASE_FAILURE"
    if isinstance(exc, (ValueError, TypeError)):
        return "PROJECTION_CONTRACT_INVALID"
    return "WORKSPACE_PROJECTION_BUILD_FAILED"


def _record_failure(
    *,
    workspace_id: int,
    lease_token: str,
    error_code: str,
    retry_delay_seconds: int,
) -> None:
    db = SessionLocal()
    try:
        set_rls_context(
            db,
            workspace_id=int(workspace_id),
            ti_workspace_projection_worker_id=_worker_id(),
            ti_workspace_projection_lease_token=str(lease_token),
        )
        db.execute(
            text(
                """
                SELECT public.ttl_ti_workspace_projection_fail_v1(
                    :workspace_id,
                    CAST(:lease_token AS uuid),
                    :worker_id,
                    :error_code,
                    :retry_delay_seconds
                )
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "lease_token": str(lease_token),
                "worker_id": _worker_id(),
                "error_code": str(error_code)[:96],
                "retry_delay_seconds": max(15, min(int(retry_delay_seconds), 3600)),
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _process_claim(claim: dict[str, Any], *, lease_seconds: int) -> None:
    workspace_id = int(claim["workspace_id"])
    generation = int(claim["requested_generation"])
    lease_token = str(claim["lease_token"])
    db = SessionLocal()
    heartbeat_stop = Event()
    lease_lost = Event()
    heartbeat = Thread(
        target=_lease_heartbeat,
        kwargs={
            "workspace_id": workspace_id,
            "lease_token": lease_token,
            "lease_seconds": lease_seconds,
            "stop": heartbeat_stop,
            "lease_lost": lease_lost,
        },
        name=f"ttl-ti-projection-lease-{workspace_id}",
        daemon=True,
    )
    heartbeat.start()
    try:
        set_rls_context(
            db,
            workspace_id=workspace_id,
            ti_workspace_projection_worker_id=_worker_id(),
            ti_workspace_projection_lease_token=lease_token,
        )
        ucs = get_ucs_service(db)
        payload = build_workspace_projection_payload(workspace_id=workspace_id, ucs=ucs)

        # Stop the heartbeat before publication so it cannot race the publisher's
        # row lock. Renew once synchronously and fail closed if the lease was lost.
        if lease_lost.is_set():
            raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_LEASE_LOST")
        heartbeat_stop.set()
        heartbeat.join(timeout=5)
        if heartbeat.is_alive() or lease_lost.is_set():
            raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_HEARTBEAT_DID_NOT_STOP")
        if not _renew_lease(
            workspace_id=workspace_id,
            lease_token=lease_token,
            lease_seconds=lease_seconds,
        ):
            raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_LEASE_LOST")

        publish_workspace_projection(
            db,
            workspace_id=workspace_id,
            generation=generation,
            lease_token=lease_token,
            payload=payload,
        )
        db.commit()
        diagnostics = payload.get("build_diagnostics") or {}
        logger.info(
            "Trust Intelligence workspace projection published "
            "(workspace_id=%s generation=%s claim_versions=%s series=%s build_seconds=%s)",
            workspace_id,
            generation,
            int(diagnostics.get("claim_version_count") or 0),
            int(diagnostics.get("claim_series_count") or 0),
            diagnostics.get("build_seconds"),
        )
    except BaseException as exc:
        heartbeat_stop.set()
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        db.rollback()
        code = _failure_code(exc)
        logger.error(
            "Trust Intelligence workspace projection failed "
            "(workspace_id=%s generation=%s error_code=%s exception_type=%s)",
            workspace_id,
            generation,
            code,
            type(exc).__name__,
        )
        try:
            _record_failure(
                workspace_id=workspace_id,
                lease_token=lease_token,
                error_code=code,
                retry_delay_seconds=60,
            )
        except Exception as failure_exc:
            logger.error(
                "Trust Intelligence workspace projection failure state could not be recorded "
                "(workspace_id=%s exception_type=%s)",
                workspace_id,
                type(failure_exc).__name__,
            )
    finally:
        heartbeat_stop.set()
        heartbeat.join(timeout=5)
        _close_db(db)


def process_one() -> bool:
    _require_worker_process()
    lease_seconds = int(getattr(settings, "TTL_TI_WORKSPACE_PROJECTION_LEASE_SECONDS", 600))
    if not 60 <= lease_seconds <= 1800:
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_LEASE_RANGE_INVALID")
    claim = _claim_one(lease_seconds=lease_seconds)
    if claim is None:
        return False
    _process_claim(claim, lease_seconds=lease_seconds)
    return True


def run_forever() -> None:
    _require_worker_process()
    poll_seconds = float(getattr(settings, "TTL_TI_WORKSPACE_PROJECTION_POLL_SECONDS", 5.0))
    if not 1.0 <= poll_seconds <= 60.0:
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_POLL_INTERVAL_INVALID")
    logger.info("Trust Intelligence workspace projection worker started (worker_id=%s)", _worker_id())
    while not _STOP_REQUESTED.is_set():
        try:
            processed = process_one()
        except Exception as exc:
            logger.error(
                "Trust Intelligence workspace projection worker cycle failed (exception_type=%s)",
                type(exc).__name__,
            )
            processed = False
        if not processed:
            _STOP_REQUESTED.wait(poll_seconds)
    logger.info("Trust Intelligence workspace projection worker stopped")


def _request_shutdown(signum: int, _frame: Any) -> None:
    _STOP_REQUESTED.set()
    logger.info("Trust Intelligence workspace projection shutdown requested (signal=%s)", signum)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGINT, _request_shutdown)
    signal.signal(signal.SIGTERM, _request_shutdown)
    try:
        run_forever()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
