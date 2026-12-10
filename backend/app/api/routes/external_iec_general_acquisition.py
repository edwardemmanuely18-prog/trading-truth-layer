"""Dormant external API V2 IEC acquisition router.

This router is intentionally NOT included by app.main. Mounting it is blocked
until API_CLIENT grant lifecycle, inbound request metering, and provider-attempt
outbox integration have passed acceptance and the separate release gate.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.api_client_auth_v2_deps import APIClientAuthorization, require_api_client_operation
from app.api.deps import get_db
from app.api.workspace_rls_scope import with_api_client_workspace_rls_context
from app.services.api_clients_v2.operation_registry import IEC_GENERAL_ACQUISITION_CREATE
from app.services.api_clients_v2.request_metering import (
    APIRequestMeteringError,
    accept_api_client_request,
    finalize_api_client_request,
    mark_api_client_request_processing,
)
from app.services.institutional_evidence_connectivity.general_acquisition_use_case import (
    GeneralSourceAcquisitionBody,
    GeneralSourceAcquisitionResponse,
    execute_general_institutional_source_evidence,
)

router = APIRouter(tags=["External API V2 — IEC General Acquisition"])


def _metering_http_exception(exc: APIRequestMeteringError) -> HTTPException:
    return HTTPException(status_code=exc.http_status, detail={"code": exc.code})


def _commit_or_503(db: Session, *, code: str, api_request_id: str | None = None) -> None:
    try:
        db.commit()
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        detail: dict[str, object] = {"code": code}
        if api_request_id:
            detail["api_request_id"] = api_request_id
        raise HTTPException(status_code=503, detail=detail) from exc


def _finalize_failed_after_accept(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: str,
    api_request_id: str,
    response_status_code: int,
) -> bool:
    """Best-effort terminal ledger transition; never releases committed usage."""
    try:
        db.rollback()
        finalize_api_client_request(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=api_request_id,
            outcome="failed_after_accept",
            response_status_code=response_status_code,
        )
        db.commit()
        return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return False


@router.post(
    IEC_GENERAL_ACQUISITION_CREATE.route_path,
    response_model=GeneralSourceAcquisitionResponse,
    summary="Create an IEC general institutional source acquisition",
)
@with_api_client_workspace_rls_context
def create_iec_general_acquisition(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    body: GeneralSourceAcquisitionBody,
    request: Request,
    api_client_access: APIClientAuthorization = Depends(
        require_api_client_operation(IEC_GENERAL_ACQUISITION_CREATE.operation_key)
    ),
    db: Session = Depends(get_db),
) -> GeneralSourceAcquisitionResponse:
    """Meter one accepted request before invoking the common IEC use case.

    The verified API_CLIENT workspace scope remains active around this wrapper.
    Each explicit commit starts a new transaction; the SQLAlchemy session hook
    reapplies its transaction-local RLS context before the next database work.
    """
    api_client_id = str(api_client_access.identity.api_client_id)

    # Include every path-scoped resource identity in the canonical fingerprint.
    # The operation path template is constant for the operation, but the profile
    # and source-connection path parameters are not. Omitting them would let the
    # same client idempotency key alias a different IEC source target.
    fingerprint_material = {
        "path": {
            "workspace_id": int(workspace_id),
            "profile_id": str(profile_id),
            "system_connection_id": str(system_connection_id),
        },
        "body": body.model_dump(mode="json"),
    }

    try:
        acceptance = accept_api_client_request(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            operation_key=IEC_GENERAL_ACQUISITION_CREATE.operation_key,
            route_key=IEC_GENERAL_ACQUISITION_CREATE.route_path,
            http_method=request.method,
            idempotency_key=body.idempotency_key,
            request_body=fingerprint_material,
        )
    except APIRequestMeteringError as exc:
        try:
            db.rollback()
        except Exception:
            pass
        raise _metering_http_exception(exc) from exc
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        raise

    if acceptance.conflicting_replay or acceptance.idempotent_replay:
        # The meter records replay/conflict events. Persist that event, then stop.
        # The current ledger stores a response status/reference, not the original
        # response body, so a replay must never re-execute source acquisition.
        _commit_or_503(
            db,
            code="api_request_replay_event_persistence_failed",
            api_request_id=acceptance.api_request_id,
        )
        if acceptance.conflicting_replay:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "api_request_idempotency_key_conflict",
                    "api_request_id": acceptance.api_request_id,
                    "request_status": acceptance.request_status,
                },
            )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "api_request_replay_response_unavailable",
                "message": "This idempotency key has already been accepted. The acquisition was not re-executed; this endpoint does not retain the original response body.",
                "api_request_id": acceptance.api_request_id,
                "request_status": acceptance.request_status,
                "response_status_code": acceptance.response_status_code,
                "result_reference": acceptance.result_reference,
            },
        )

    # Persist the acceptance ledger, reservation and one committed inbound usage
    # event before any IEC business/provider execution can begin.
    _commit_or_503(
        db,
        code="api_request_acceptance_persistence_failed",
        api_request_id=acceptance.api_request_id,
    )

    try:
        processing = mark_api_client_request_processing(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=acceptance.api_request_id,
        )
        if processing.idempotent_replay:
            # A newly-created acceptance must not already be processing. Stop
            # rather than risk executing the business operation twice.
            try:
                db.rollback()
            except Exception:
                pass
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "api_request_processing_already_claimed",
                    "api_request_id": acceptance.api_request_id,
                    "request_status": processing.request_status,
                },
            )
        db.commit()
    except HTTPException:
        raise
    except APIRequestMeteringError as exc:
        finalized = _finalize_failed_after_accept(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=acceptance.api_request_id,
            response_status_code=exc.http_status,
        )
        if not finalized:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "api_request_failure_finalization_pending",
                    "api_request_id": acceptance.api_request_id,
                },
            ) from exc
        raise _metering_http_exception(exc) from exc
    except Exception as exc:
        finalized = _finalize_failed_after_accept(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=acceptance.api_request_id,
            response_status_code=503,
        )
        if not finalized:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "api_request_failure_finalization_pending",
                    "api_request_id": acceptance.api_request_id,
                },
            ) from exc
        raise HTTPException(
            status_code=503,
            detail={
                "code": "api_request_processing_transition_failed",
                "api_request_id": acceptance.api_request_id,
            },
        ) from exc

    try:
        response = execute_general_institutional_source_evidence(
            workspace_id=workspace_id,
            profile_id=profile_id,
            system_connection_id=system_connection_id,
            body=body,
            request=request,
            db=db,
            api_client_id=api_client_id,
        )
    except HTTPException as exc:
        finalized = _finalize_failed_after_accept(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=acceptance.api_request_id,
            response_status_code=exc.status_code,
        )
        if not finalized:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "api_request_failure_finalization_pending",
                    "api_request_id": acceptance.api_request_id,
                    "original_response_status_code": exc.status_code,
                },
            ) from exc
        raise
    except Exception as exc:
        finalized = _finalize_failed_after_accept(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=acceptance.api_request_id,
            response_status_code=500,
        )
        if not finalized:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "api_request_failure_finalization_pending",
                    "api_request_id": acceptance.api_request_id,
                },
            ) from exc
        raise HTTPException(
            status_code=500,
            detail={
                "code": "iec_general_acquisition_failed_after_accept",
                "api_request_id": acceptance.api_request_id,
            },
        ) from exc

    outcome = "failed_after_accept" if str(response.status).upper() == "FAILED" else "completed"
    result_reference = str(getattr(response, "request_id", "") or "").strip() or None
    try:
        finalize_api_client_request(
            db,
            workspace_id=workspace_id,
            api_client_id=api_client_id,
            api_request_id=acceptance.api_request_id,
            outcome=outcome,
            response_status_code=200,
            result_reference=result_reference,
        )
        db.commit()
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        raise HTTPException(
            status_code=503,
            detail={
                "code": "api_request_completion_finalization_pending",
                "api_request_id": acceptance.api_request_id,
            },
        ) from exc

    return response


__all__ = ["router", "create_iec_general_acquisition"]
