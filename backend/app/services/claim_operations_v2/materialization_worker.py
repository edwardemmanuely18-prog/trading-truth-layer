from __future__ import annotations

import logging
import signal
import threading
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from app.api.deps import get_ucs_service
from app.api.authorization_v2_deps import _resolve_v2_workspace_authorization
from app.api.routes.claim_operations_v2 import (
    _fail_durable_snapshot_request,
    _require_claim_operation_entitlements,
    _run_materialization_operation,
    _try_claim_durable_snapshot_request,
)
from app.core.config import settings
from app.core.db import engine, get_worker_db
from app.core.rls_context import context_values, set_rls_user_context, verified_workspace_rls_scope
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotRequest
from app.models.user import User
from app.services.claim_operations_v2.snapshot_revision_repository import (
    load_snapshot_request,
    transition_snapshot_request,
)

logger = logging.getLogger(__name__)
_STOP_REQUESTED = threading.Event()


def _request_shutdown(signum: int, frame: Any) -> None:
    del signum, frame
    _STOP_REQUESTED.set()


def _open_worker_session():
    generator = get_worker_db()
    return generator, next(generator)


def _close_worker_session(generator: Any, db: Any, scope: Any = None) -> None:
    if scope is not None:
        try:
            scope.close()
        except Exception:
            logger.debug("UCS worker RLS scope cleanup failed", exc_info=True)
    if db is not None:
        try:
            db.close()
        except Exception:
            logger.debug("UCS worker session close failed", exc_info=True)
    try:
        next(generator)
    except StopIteration:
        pass
    except Exception:
        logger.debug("UCS worker session generator cleanup failed", exc_info=True)


def _claim_next_request() -> dict[str, Any] | None:
    """Locate one durable request, then validate it under its workspace RLS scope."""
    generator = None
    db = None
    scope = None
    candidate = None
    lease_owner = None
    try:
        generator, db = _open_worker_session()
        # The SECURITY DEFINER function is a minimal locator. It locks one
        # QUEUED/expired row with SKIP LOCKED and exposes no evidence payload.
        candidate = db.execute(
            text(
                "SELECT request_id, workspace_id, claim_id, version_number, requested_by_user_id "
                "FROM public.ttl_ucs_materialization_next_request_v1()"
            )
        ).mappings().first()
        if candidate is None:
            db.rollback()
            return None

        workspace_id = int(candidate["workspace_id"])
        claim_id = int(candidate["claim_id"])
        version_number = int(candidate["version_number"])
        actor_user_id = int(candidate["requested_by_user_id"])
        request_id = str(candidate["request_id"])

        # Queue metadata identifies the original requester but is not an
        # authorization credential. Resolve their current membership and V2
        # access assignment before establishing a verified workspace context.
        set_rls_user_context(db, actor_user_id)
        actor = db.query(User).filter(User.id == actor_user_id).one_or_none()
        if actor is None:
            raise RuntimeError("MATERIALIZATION_REQUESTER_UNAVAILABLE")
        worker_request = SimpleNamespace(
            state=SimpleNamespace(
                ttl_auth_type="materialization_worker",
                ttl_session_mfa_verified=False,
            )
        )
        access = _resolve_v2_workspace_authorization(
            workspace_id,
            worker_request,
            db,
            actor,
            enforce_workspace_state=True,
        )
        access.service.require_capability(access.context, "claims.manage")

        scope = ExitStack()
        scope.enter_context(
            verified_workspace_rls_scope(db, workspace_id=workspace_id)
        )

        durable = (
            db.query(UCSClaimSnapshotRequest)
            .filter(
                UCSClaimSnapshotRequest.id == request_id,
                UCSClaimSnapshotRequest.workspace_id == workspace_id,
                UCSClaimSnapshotRequest.claim_id == claim_id,
                UCSClaimSnapshotRequest.version_number == version_number,
                UCSClaimSnapshotRequest.operation_code == "MATERIALIZE",
            )
            .one_or_none()
        )
        if durable is None:
            db.rollback()
            logger.warning("UCS request is not visible in its verified workspace scope")
            return None

        lease_owner = _try_claim_durable_snapshot_request(
            db,
            workspace_id=workspace_id,
            request_id=request_id,
            actor_user_id=actor_user_id,
        )
        if lease_owner is None:
            db.rollback()
            return None

        reservation = load_snapshot_request(
            db,
            workspace_id=workspace_id,
            request_id=request_id,
        )
        if reservation is None or not reservation.source_claim_hash:
            raise RuntimeError("MATERIALIZATION_SOURCE_HASH_UNAVAILABLE")

        ucs = get_ucs_service(db=db)
        claim_state = ucs.load_claim_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=None,
            load_snapshot=False,
        )
        if not claim_state.found or claim_state.claim is None:
            raise RuntimeError("MATERIALIZATION_CANONICAL_CLAIM_UNAVAILABLE")

        claim = claim_state.claim
        identity = claim.specification.identity
        if int(identity.claim_id) != claim_id or int(identity.version_number) != version_number:
            raise RuntimeError("MATERIALIZATION_CLAIM_VERSION_MISMATCH")

        lineage = getattr(claim, "lineage", None)
        current_source_hash = str(getattr(lineage, "claim_hash", None) or "").strip().casefold()
        if current_source_hash != str(reservation.source_claim_hash).strip().casefold():
            raise RuntimeError("MATERIALIZATION_SOURCE_CLAIM_CHANGED")

        # Re-evaluate entitlement state before the queued request is executed.
        _require_claim_operation_entitlements(
            db,
            workspace_id=workspace_id,
            operation_key="feature.claims.materialize",
            claim_type=claim.specification.claim_type,
        )

        job = {
            "operation_id": reservation.operation_id,
            "request_id": request_id,
            "source_claim_hash": reservation.source_claim_hash,
            "lease_owner": lease_owner,
            "claim": claim,
            "workspace_id": workspace_id,
            "actor_user_id": actor_user_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "claim_type": claim.specification.claim_type,
            "scope": claim.specification.scope,
        }
        db.commit()
        return job
    except Exception as exc:
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
        if db is not None and candidate is not None:
            try:
                if lease_owner is not None:
                    _fail_durable_snapshot_request(
                        db,
                        workspace_id=int(candidate["workspace_id"]),
                        request_id=str(candidate["request_id"]),
                        actor_user_id=int(candidate["requested_by_user_id"]),
                        failure_code=(
                            "MATERIALIZATION_SOURCE_CHANGED"
                            if "SOURCE_CLAIM_CHANGED" in str(exc)
                            else "MATERIALIZATION_WORKER_PREFLIGHT_FAILED"
                        ),
                        lease_owner=lease_owner,
                    )
                else:
                    rls = context_values(db)
                    authorization_denied = (
                        isinstance(exc, PermissionError)
                        or getattr(exc, "status_code", None) in {401, 403, 423}
                    )
                    if (
                        authorization_denied
                        and rls.get("user_id") == str(int(candidate["requested_by_user_id"]))
                        and rls.get("workspace_id") == str(int(candidate["workspace_id"]))
                    ):
                        transition_snapshot_request(
                            db,
                            workspace_id=int(candidate["workspace_id"]),
                            request_id=str(candidate["request_id"]),
                            target_status="FAILED",
                            actor_user_id=int(candidate["requested_by_user_id"]),
                            failure_code="WORKER_AUTHORIZATION_REVOKED",
                            event_payload={"worker_kind": "UCS_MATERIALIZATION_WORKER"},
                        )
                        db.commit()
            except Exception:
                db.rollback()
        logger.error("UCS worker preflight failed (error_type=%s)", type(exc).__name__)
        return None
    finally:
        if generator is not None:
            _close_worker_session(generator, db, scope)


def process_one() -> bool:
    """Claim and execute at most one request; concurrent jobs are not permitted."""
    if str(getattr(settings, "TTL_DATABASE_SERVICE", "")).strip().lower() != "ucs_materialization_worker":
        raise RuntimeError("UCS_MATERIALIZATION_WORKER_REQUIRES_TTL_DATABASE_SERVICE")
    if not bool(getattr(settings, "TTL_UCS_MATERIALIZATION_WORKER_ENABLED", False)):
        raise RuntimeError("UCS_MATERIALIZATION_WORKER_FEATURE_DISABLED")

    job = _claim_next_request()
    if job is None:
        return False

    logger.info(
        "UCS materialization request leased (claim_id=%s version=%s operation_id=%s)",
        job["claim_id"],
        job["version_number"],
        job["operation_id"],
    )
    _run_materialization_operation(
        operation_id=job["operation_id"],
        revision_request_id=job["request_id"],
        source_claim_hash=job["source_claim_hash"],
        lease_owner=job["lease_owner"],
        claim=job["claim"],
        workspace_id=job["workspace_id"],
        authorized_user_id=job["actor_user_id"],
        claim_id=job["claim_id"],
        version_number=job["version_number"],
        claim_type=job["claim_type"],
        scope=job["scope"],
        db_factory=get_worker_db,
    )
    return True


def run_forever() -> None:
    if not bool(getattr(settings, "TTL_UCS_MATERIALIZATION_WORKER_ENABLED", False)):
        raise RuntimeError("UCS_MATERIALIZATION_WORKER_FEATURE_DISABLED")
    poll_seconds = float(getattr(settings, "TTL_UCS_MATERIALIZATION_WORKER_POLL_SECONDS", 5.0))
    if not 1.0 <= poll_seconds <= 60.0:
        raise RuntimeError("UCS_MATERIALIZATION_WORKER_POLL_INTERVAL_INVALID")

    logger.info("UCS materialization worker started (concurrency=1)")
    while not _STOP_REQUESTED.is_set():
        try:
            processed = process_one()
        except Exception as exc:
            logger.error("UCS worker cycle failed (error_type=%s)", type(exc).__name__)
            processed = False
        if not processed:
            _STOP_REQUESTED.wait(poll_seconds)
    logger.info("UCS materialization worker stopped")


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGINT, _request_shutdown)
    signal.signal(signal.SIGTERM, _request_shutdown)
    try:
        run_forever()
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
