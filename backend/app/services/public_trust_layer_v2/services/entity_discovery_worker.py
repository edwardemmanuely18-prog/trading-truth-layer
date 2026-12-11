"""Durable, workspace-isolated PTL Registry discovery worker (B2 reliability)."""
from __future__ import annotations

from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import logging
import threading
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rls_context import set_rls_workspace_context, verified_workspace_rls_scope
from app.models.ptl_entity_discovery_v2 import (
    PTLEntityDiscoveryRunV2,
    PTLEntityEvidenceObservationV2,
    PTLEntitySourceIdentifierV2,
    PTLSourceRelationshipObservationV2,
    PTLEntityDiscoveryCandidateV2,
)
from app.services.public_trust_layer_v2.services.entity_discovery_service import (
    PTLEntityDiscoveryConflict,
    PTLEntityDiscoveryUnavailable,
    _json_mapping,
    start_discovery_run,
)

_LOGGER = logging.getLogger(__name__)
_DISCOVERY_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ptl-entity-discovery")
_DISCOVERY_LEASE_DURATION = timedelta(minutes=15)
_DISCOVERY_HEARTBEAT_SECONDS = 300


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _has_committed_outputs(db: Session, *, workspace_id: int, run_id: UUID) -> bool:
    """Recovery is allowed only for a run whose scan transaction left no outputs."""
    checks = (
        db.query(PTLEntityEvidenceObservationV2)
        .filter(
            PTLEntityEvidenceObservationV2.workspace_id == workspace_id,
            PTLEntityEvidenceObservationV2.discovery_run_id == run_id,
        ).limit(1).first(),
        db.query(PTLSourceRelationshipObservationV2)
        .filter(
            PTLSourceRelationshipObservationV2.workspace_id == workspace_id,
            PTLSourceRelationshipObservationV2.discovery_run_id == run_id,
        ).limit(1).first(),
        db.query(PTLEntitySourceIdentifierV2)
        .filter(
            PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
            PTLEntitySourceIdentifierV2.last_seen_run_id == run_id,
        ).limit(1).first(),
        db.query(PTLEntityDiscoveryCandidateV2)
        .filter(
            PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
            PTLEntityDiscoveryCandidateV2.last_seen_run_id == run_id,
        ).limit(1).first(),
    )
    return any(check is not None for check in checks)


def _claim_discovery_run(
    db: Session,
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    discovery_run_id: UUID,
    actor_user_id: int,
) -> tuple[str, dict[str, Any]] | None:
    """Atomically claim a queued run or an expired, safely replayable attempt."""
    row = (
        db.query(PTLEntityDiscoveryRunV2)
        .filter(
            PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
            PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
            PTLEntityDiscoveryRunV2.discovery_run_id == discovery_run_id,
        )
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        db.rollback()
        return None

    context = dict(_json_mapping(row.run_context_json))
    execution = context.get("_execution")
    if not isinstance(execution, Mapping):
        db.rollback()
        _LOGGER.error("PTL discovery run cannot be dispatched: execution parameters are absent; run_id=%s", discovery_run_id)
        return None

    status = str(row.run_status or "").upper()
    worker_state = dict(_json_mapping(context.get("_worker")))
    expiry = _parse_time(worker_state.get("lease_expires_at"))
    now = datetime.now(timezone.utc)

    if status == "RUNNING":
        if expiry is None or expiry > now:
            db.rollback()
            return None
    elif status not in {"QUEUED", "FAILED"}:
        db.rollback()
        return None

    if (
        int(row.registry_records_scanned or 0) != 0
        or row.evidence_registered_at_watermark is not None
        or row.evidence_id_watermark is not None
        or _has_committed_outputs(db, workspace_id=workspace_id, run_id=discovery_run_id)
    ):
        db.rollback()
        _LOGGER.error("PTL discovery run recovery refused because committed scan outputs exist; run_id=%s", discovery_run_id)
        return None

    owner = str(uuid4())
    worker_state.update({
        "attempt_count": int(worker_state.get("attempt_count") or 0) + 1,
        "lease_owner": owner,
        "lease_expires_at": (now + _DISCOVERY_LEASE_DURATION).isoformat(),
        "heartbeat_at": now.isoformat(),
        "last_outcome": "RUNNING",
    })
    context["_worker"] = worker_state
    row.run_context_json = context
    row.run_status = "RUNNING"
    row.query_started_at = now
    row.query_completed_at = None
    row.error_code = None
    row.updated_by_user_id = actor_user_id
    db.commit()
    # SessionLocal is configured with expire_on_commit=False. Expire the run
    # identity so the scanner's final SELECT sees heartbeat updates from its
    # independent Session rather than this stale in-memory JSON snapshot.
    db.expire(row)
    return owner, dict(execution)


def _start_lease_heartbeat(
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    discovery_run_id: UUID,
    actor_user_id: int,
    lease_owner: str,
):
    stop_event = threading.Event()
    lease_lost_event = threading.Event()

    def _loop() -> None:
        while not stop_event.wait(_DISCOVERY_HEARTBEAT_SECONDS):
            generator = get_db()
            heartbeat_db: Session | None = None
            scope: ExitStack | None = None
            try:
                heartbeat_db = next(generator)
                set_rls_workspace_context(heartbeat_db, actor_user_id, workspace_id)
                scope = ExitStack()
                scope.enter_context(verified_workspace_rls_scope(heartbeat_db, workspace_id=workspace_id))
                row = (
                    heartbeat_db.query(PTLEntityDiscoveryRunV2)
                    .filter(
                        PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
                        PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
                        PTLEntityDiscoveryRunV2.discovery_run_id == discovery_run_id,
                    )
                    .with_for_update()
                    .one_or_none()
                )
                if row is None:
                    heartbeat_db.rollback()
                    lease_lost_event.set()
                    return
                context = dict(_json_mapping(row.run_context_json))
                worker_state = dict(_json_mapping(context.get("_worker")))
                expiry = _parse_time(worker_state.get("lease_expires_at"))
                now = datetime.now(timezone.utc)
                if (
                    str(row.run_status).upper() != "RUNNING"
                    or str(worker_state.get("lease_owner") or "") != lease_owner
                    or expiry is None
                    or expiry <= now
                ):
                    heartbeat_db.rollback()
                    lease_lost_event.set()
                    return
                new_expiry = now + _DISCOVERY_LEASE_DURATION
                worker_state["heartbeat_at"] = now.isoformat()
                worker_state["lease_expires_at"] = new_expiry.isoformat()
                context["_worker"] = worker_state
                row.run_context_json = context
                row.updated_at = now
                row.updated_by_user_id = actor_user_id
                heartbeat_db.commit()
            except Exception as exc:
                if heartbeat_db is not None:
                    heartbeat_db.rollback()
                _LOGGER.warning(
                    "PTL discovery lease heartbeat failed; run_id=%s error_type=%s",
                    discovery_run_id, type(exc).__name__,
                )
                # Do not immediately fence on one transient error. The scanner
                # verifies the durable owner and expiry again before its commit.
            finally:
                if scope is not None:
                    try:
                        scope.close()
                    except Exception:
                        _LOGGER.debug("PTL discovery heartbeat scope close failed", exc_info=True)
                if heartbeat_db is not None:
                    try:
                        heartbeat_db.close()
                    except Exception:
                        _LOGGER.debug("PTL discovery heartbeat Session close failed", exc_info=True)
                try:
                    next(generator)
                except StopIteration:
                    pass
                except Exception:
                    pass

    thread = threading.Thread(
        target=_loop,
        name=f"ptl-discovery-heartbeat-{str(discovery_run_id)[:8]}",
        daemon=True,
    )
    thread.start()
    return stop_event, lease_lost_event, thread


def _stop_lease_heartbeat(control) -> None:
    if not control:
        return
    stop_event, _lease_lost_event, thread = control
    stop_event.set()
    if thread.is_alive():
        thread.join(timeout=2.0)


def _run_worker(
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    discovery_run_id: UUID,
    actor_user_id: int,
) -> None:
    generator = get_db()
    db: Session | None = None
    scope: ExitStack | None = None
    heartbeat = None
    lease_owner: str | None = None
    try:
        db = next(generator)
        # Never reuse a request Session in a worker. Re-establish only the
        # user/workspace pair that was authorized before dispatch.
        set_rls_workspace_context(db, actor_user_id, workspace_id)
        scope = ExitStack()
        scope.enter_context(verified_workspace_rls_scope(db, workspace_id=workspace_id))

        claimed = _claim_discovery_run(
            db,
            workspace_id=workspace_id,
            institution_subject_id=institution_subject_id,
            discovery_run_id=discovery_run_id,
            actor_user_id=actor_user_id,
        )
        if claimed is None:
            return
        lease_owner, execution = claimed
        heartbeat = _start_lease_heartbeat(
            workspace_id=workspace_id,
            institution_subject_id=institution_subject_id,
            discovery_run_id=discovery_run_id,
            actor_user_id=actor_user_id,
            lease_owner=lease_owner,
        )
        stop_event, lease_lost_event, _thread = heartbeat
        cursor_time = _parse_time(execution.get("after_registered_at"))
        start_discovery_run(
            db,
            workspace_id=workspace_id,
            institution_subject_id=institution_subject_id,
            actor_user_id=actor_user_id,
            max_registry_records=int(execution.get("max_registry_records") or 500),
            after_registered_at=cursor_time,
            after_evidence_id=execution.get("after_evidence_id"),
            discovery_run_id=discovery_run_id,
            lease_owner=lease_owner,
            lease_lost_event=lease_lost_event,
        )
    except Exception as exc:
        _LOGGER.exception(
            "PTL Registry discovery worker failed: workspace_id=%s subject_id=%s run_id=%s error_type=%s",
            workspace_id, institution_subject_id, discovery_run_id, type(exc).__name__,
        )
        if db is not None:
            db.rollback()
            if lease_owner is not None:
                try:
                    row = (
                        db.query(PTLEntityDiscoveryRunV2)
                        .filter(
                            PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
                            PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
                            PTLEntityDiscoveryRunV2.discovery_run_id == discovery_run_id,
                        )
                        .with_for_update()
                        .one_or_none()
                    )
                    if row is not None and str(row.run_status).upper() == "RUNNING":
                        context = dict(_json_mapping(row.run_context_json))
                        worker_state = dict(_json_mapping(context.get("_worker")))
                        if str(worker_state.get("lease_owner") or "") == lease_owner:
                            now = datetime.now(timezone.utc)
                            row.run_status = "FAILED"
                            row.error_code = "DISCOVERY_WORKER_FAILED"
                            row.query_completed_at = now
                            row.updated_by_user_id = actor_user_id
                            worker_state.update({
                                "lease_owner": None,
                                "lease_expires_at": None,
                                "last_outcome": "FAILED",
                                "failure_class": type(exc).__name__[:64],
                            })
                            context["_worker"] = worker_state
                            context["failure_class"] = type(exc).__name__[:64]
                            row.run_context_json = context
                            db.commit()
                        else:
                            db.rollback()
                    elif row is not None:
                        db.rollback()
                except Exception:
                    db.rollback()
                    _LOGGER.warning("Unable to persist PTL discovery worker failure state", exc_info=True)
    finally:
        _stop_lease_heartbeat(heartbeat)
        if scope is not None:
            try:
                scope.close()
            except Exception:
                _LOGGER.debug("PTL discovery worker scope close failed", exc_info=True)
        if db is not None:
            try:
                db.close()
            except Exception:
                _LOGGER.debug("PTL discovery worker Session close failed", exc_info=True)
        try:
            next(generator)
        except StopIteration:
            pass
        except Exception:
            pass


def submit_entity_discovery_run(
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    discovery_run_id: UUID,
    actor_user_id: int,
) -> bool:
    """Dispatch asynchronously; the durable QUEUED row survives submit failure."""
    try:
        _DISCOVERY_EXECUTOR.submit(
            _run_worker,
            workspace_id=int(workspace_id),
            institution_subject_id=UUID(str(institution_subject_id)),
            discovery_run_id=UUID(str(discovery_run_id)),
            actor_user_id=int(actor_user_id),
        )
        return True
    except Exception:
        _LOGGER.exception("PTL discovery worker submission failed; queued run remains durable: run_id=%s", discovery_run_id)
        return False
