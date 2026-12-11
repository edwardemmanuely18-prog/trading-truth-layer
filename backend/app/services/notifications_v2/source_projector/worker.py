from __future__ import annotations

import logging
from dataclasses import replace
import os
import re
import signal
import socket
from threading import Event
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.core.config import settings
from app.core.db import SessionLocal, engine
from app.core.rls_context import clear_rls_context
from app.services.notifications_v2.source_projector.contracts import (
    ClaimedEvent,
    ProjectorFailure,
)
from app.services.notifications_v2.source_projector.eligibility import (
    recipient_is_authorized,
    validate_event_envelope,
    validate_recipient_page,
)

logger = logging.getLogger("ttl.notifications_v2.source_projector")
_STOP_REQUESTED = Event()

_CLAIM_SQL = text(
    "SELECT * FROM public.ttl_notifications_source_projector_claim_v2(:lease_seconds)"
)
_NEXT_BATCH_SQL = text(
    "SELECT * FROM public.ttl_notifications_source_projector_next_recipient_batch_v2("
    "CAST(:event_id AS uuid), CAST(:lease_token AS uuid), :fencing_token, :batch_size)"
)
_RENEW_SQL = text(
    "SELECT public.ttl_notifications_source_projector_renew_lease_v2("
    "CAST(:event_id AS uuid), CAST(:lease_token AS uuid), :fencing_token, :lease_seconds)"
)
_PROJECT_SQL = text(
    "SELECT * FROM public.ttl_notifications_source_projector_project_v2("
    "CAST(:event_id AS uuid), CAST(:lease_token AS uuid), :fencing_token, "
    "CAST(:authorized_ids AS integer[]), :batch_size, :batch_last_user_id)"
)
_FAILURE_SQL = text(
    "SELECT public.ttl_notifications_source_projector_record_failure_v2("
    "CAST(:event_id AS uuid), CAST(:lease_token AS uuid), :fencing_token, "
    ":error_code, :retry_delay_seconds)"
)

_WORKER_ID_RE = re.compile(r"[^A-Za-z0-9._:-]")


def _request_shutdown(signum: int, _frame: Any) -> None:
    _STOP_REQUESTED.set()
    logger.info("Notifications source-projector shutdown requested (signal=%s)", signum)


def _worker_id() -> str:
    raw = f"{socket.gethostname()}:{os.getpid()}"
    return _WORKER_ID_RE.sub("_", raw)[:120]


def _require_projector_process() -> None:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "notifications_source_projector":
        raise RuntimeError("NOTIFICATIONS_SOURCE_PROJECTOR_REQUIRES_TTL_DATABASE_SERVICE")
    if not bool(getattr(settings, "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED", False)):
        raise RuntimeError("NOTIFICATIONS_SOURCE_PROJECTOR_DISABLED")


def _close_db(db: Any) -> None:
    try:
        clear_rls_context(db)
    finally:
        db.close()


def _claim_one(lease_seconds: int) -> ClaimedEvent | None:
    db = SessionLocal()
    try:
        row = db.execute(_CLAIM_SQL, {"lease_seconds": lease_seconds}).mappings().first()
        db.commit()
        if row is None:
            return None
        return ClaimedEvent.from_mapping(row)
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _fetch_page(event: ClaimedEvent, batch_size: int) -> tuple[Any, int, int | None, int, int]:
    db = SessionLocal()
    try:
        row = db.execute(
            _NEXT_BATCH_SQL,
            {
                "event_id": event.source_outbox_event_id,
                "lease_token": event.lease_token,
                "fencing_token": event.fencing_token,
                "batch_size": batch_size,
            },
        ).mappings().one()
        db.commit()
        return (
            row["recipient_snapshots"],
            int(row["recipient_batch_count"]),
            int(row["recipient_batch_last_user_id"]) if row["recipient_batch_last_user_id"] is not None else None,
            int(row["recipient_snapshot_count"]),
            int(row["processed_recipient_count"]),
        )
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _renew_lease(event: ClaimedEvent, lease_seconds: int) -> bool:
    db = SessionLocal()
    try:
        renewed = bool(db.execute(
            _RENEW_SQL,
            {
                "event_id": event.source_outbox_event_id,
                "lease_token": event.lease_token,
                "fencing_token": event.fencing_token,
                "lease_seconds": lease_seconds,
            },
        ).scalar_one())
        db.commit()
        return renewed
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _project_page(
    event: ClaimedEvent,
    authorized_ids: list[int],
    batch_size: int,
    batch_last_user_id: int | None,
) -> dict[str, Any]:
    db = SessionLocal()
    try:
        row = db.execute(
            _PROJECT_SQL,
            {
                "event_id": event.source_outbox_event_id,
                "lease_token": event.lease_token,
                "fencing_token": event.fencing_token,
                "authorized_ids": authorized_ids,
                "batch_size": batch_size,
                "batch_last_user_id": batch_last_user_id,
            },
        ).mappings().one()
        db.commit()
        return dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _record_failure(event: ClaimedEvent, error_code: str, retry_delay_seconds: int) -> str | None:
    db = SessionLocal()
    try:
        result = db.execute(
            _FAILURE_SQL,
            {
                "event_id": event.source_outbox_event_id,
                "lease_token": event.lease_token,
                "fencing_token": event.fencing_token,
                "error_code": error_code,
                "retry_delay_seconds": retry_delay_seconds,
            },
        ).scalar_one_or_none()
        db.commit()
        return str(result) if result is not None else None
    except Exception:
        db.rollback()
        raise
    finally:
        _close_db(db)


def _failure_code(exc: BaseException) -> str:
    if isinstance(exc, ProjectorFailure):
        return exc.code
    if isinstance(exc, OperationalError):
        sqlstate = str(
            getattr(exc.orig, "sqlstate", None)
            or getattr(exc.orig, "pgcode", None)
            or ""
        )
        if sqlstate == "55P03":
            return "LOCK_TIMEOUT"
        return "TRANSIENT_DATABASE"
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
        if sqlstate == "23505":
            return "PAYLOAD_CONFLICT"
        if sqlstate in {"22023", "23514", "22P02"}:
            return "SOURCE_EVENT_INVALID"
        if sqlstate == "42501":
            return "AUTHORIZATION_RECHECK_FAILED"
        if getattr(exc, "connection_invalidated", False):
            return "TRANSIENT_DATABASE"
        return "UNKNOWN_FAILURE"
    return "UNKNOWN_FAILURE"


def _process_claim(event: ClaimedEvent, *, lease_seconds: int, batch_size: int) -> None:
    try:
        validate_event_envelope(event)
        while not _STOP_REQUESTED.is_set():
            if not _renew_lease(event, lease_seconds):
                logger.warning("Projector lease became stale (event_id=%s)", event.source_outbox_event_id)
                return

            snapshots_json, count, last_user_id, total_count, page_processed_count = _fetch_page(event, batch_size)
            snapshots = validate_recipient_page(
                event, snapshots_json, count, last_user_id, total_count, page_processed_count
            )
            # A sealed zero-recipient source snapshot is valid. It must still be
            # passed through project_v2 so the database can seal the lifecycle as
            # SUPPRESSED instead of leaving an empty event leased until expiry.
            if not snapshots and event.recipient_snapshot_count > 0:
                if event.processed_recipient_count >= event.recipient_snapshot_count:
                    return
                raise ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")

            authorized_ids: list[int] = []
            for snapshot in snapshots:
                if _STOP_REQUESTED.is_set():
                    return
                if recipient_is_authorized(event, snapshot):
                    authorized_ids.append(snapshot.recipient_user_id)

            # Revalidate the lease immediately before the atomic database page.
            if not _renew_lease(event, lease_seconds):
                logger.warning("Projector lease became stale before page projection (event_id=%s)", event.source_outbox_event_id)
                return

            result = _project_page(event, authorized_ids, batch_size, last_user_id)
            result_code = str(result.get("result_code") or "")
            if result_code == "STALE_OR_EXPIRED_LEASE":
                logger.warning("Projector page rejected by lease fencing (event_id=%s)", event.source_outbox_event_id)
                return
            if result_code in {"PROJECTED", "SUPPRESSED"}:
                logger.info(
                    "Source event projection completed (event_id=%s, outcome=%s, created=%s, existing=%s, suppressed=%s)",
                    event.source_outbox_event_id,
                    result_code,
                    int(result.get("created_inbox_count", 0)),
                    int(result.get("existing_inbox_count", 0)),
                    int(result.get("suppressed_recipient_count", 0)),
                )
                return
            if result_code != "MORE_REMAINING":
                raise ProjectorFailure("UNKNOWN_FAILURE")

            # Refresh the immutable claim's durable progress from the DB only by
            # obtaining the next page. The database owns the cursor/fencing state.
            event = replace(
                event,
                processed_recipient_count=int(result.get("processed_recipient_count", 0)),
                last_projected_recipient_user_id=last_user_id,
            )
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
        code = _failure_code(exc)
        try:
            status = _record_failure(event, code, retry_delay_seconds=60)
            logger.error(
                "Source event projection failed (event_id=%s, failure_code=%s, recorded_status=%s, exception_type=%s)",
                event.source_outbox_event_id,
                code,
                status or "UNKNOWN",
                type(exc).__name__,
            )
        except Exception as failure_exc:
            # Do not expose SQL/driver text or connection strings in logs.
            logger.error(
                "Source event failure record could not be persisted (event_id=%s, exception_type=%s)",
                event.source_outbox_event_id,
                type(failure_exc).__name__,
            )


def process_one() -> bool:
    """Claim and process at most one sealed source event."""
    _require_projector_process()
    lease_seconds = int(getattr(settings, "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_LEASE_SECONDS", 120))
    batch_size = int(getattr(settings, "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_SIZE", 25))
    if not 15 <= lease_seconds <= 300 or not 1 <= batch_size <= 100:
        raise RuntimeError("NOTIFICATIONS_SOURCE_PROJECTOR_RUNTIME_RANGE_INVALID")

    event = _claim_one(lease_seconds)
    if event is None:
        return False
    _process_claim(event, lease_seconds=lease_seconds, batch_size=batch_size)
    return True


def run_forever() -> None:
    _require_projector_process()
    poll_seconds = float(getattr(settings, "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_POLL_SECONDS", 5.0))
    if not 1.0 <= poll_seconds <= 60.0:
        raise RuntimeError("NOTIFICATIONS_SOURCE_PROJECTOR_POLL_INTERVAL_INVALID")

    logger.info("Notifications source-projector started (worker_id=%s)", _worker_id())
    while not _STOP_REQUESTED.is_set():
        try:
            processed = process_one()
        except Exception as exc:
            logger.error("Source-projector cycle failed (exception_type=%s)", type(exc).__name__)
            processed = False
        if not processed:
            _STOP_REQUESTED.wait(poll_seconds)
    logger.info("Notifications source-projector stopped cleanly")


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
