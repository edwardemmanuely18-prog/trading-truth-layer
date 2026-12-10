"""B4.3 Institutional Assurance Operations API — Batch 1.

This router exposes the read/open operations over exact workspace-scoped B4.2
reconciliation runs. Authorization is delegated to the existing Authorization
V2 route-policy registry; case reads verify the complete assurance bundle and
its event chain through the installed B4.3 service.
"""
from __future__ import annotations

import logging

from dataclasses import asdict
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import V2WorkspaceAuthorization
from app.api.route_policy_dependencies import require_route_policy
from app.api.artifact_integrity_dependencies import get_artifact_integrity_db
from app.services.artifact_integrity_v2.assurance import (
    AssuranceCaseNotFound,
    AssuranceConflict,
    AssuranceIntegrityError,
    AssuranceSourceNotFound,
    AssuranceWorkspaceMismatch,
    get_assurance_case_bundle,
    open_assurance_case,
    submit_assurance_review as submit_assurance_review_operation,
    propose_assurance_disposition as propose_assurance_disposition_operation,
    decide_assurance_disposition as decide_assurance_disposition_operation,
    close_assurance_case as close_assurance_case_operation,
    create_assurance_report_snapshot,
)


logger = logging.getLogger(__name__)

router = APIRouter(tags=["Artifact Integrity Institutional Assurance V2"])

_READ_ASSURANCE = require_route_policy("artifact_integrity.assurance.read")
_OPERATE_ASSURANCE = require_route_policy("artifact_integrity.assurance.operate")


class OpenAssuranceCaseRequest(BaseModel):
    """Only caller-controlled source identity and idempotency are accepted.

    Workspace and actor identifiers are deliberately taken from the authorized
    route context, never from the request body.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reconciliation_run_id: UUID
    idempotency_key: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]{8,128}$",
    )


def _raise_assurance_http_error(exc: Exception) -> None:
    if isinstance(exc, AssuranceWorkspaceMismatch):
        raise HTTPException(
            status_code=403,
            detail={"code": "assurance_workspace_scope_mismatch", "message": str(exc)},
        ) from exc
    if isinstance(exc, (AssuranceCaseNotFound, AssuranceSourceNotFound)):
        raise HTTPException(
            status_code=404,
            detail={"code": "assurance_resource_not_found", "message": str(exc)},
        ) from exc
    if isinstance(exc, AssuranceConflict):
        raise HTTPException(
            status_code=409,
            detail={"code": "assurance_operation_conflict", "message": str(exc)},
        ) from exc
    if isinstance(exc, AssuranceIntegrityError):
        raise HTTPException(
            status_code=409,
            detail={"code": "assurance_integrity_conflict", "message": str(exc)},
        ) from exc
    if isinstance(exc, (TypeError, ValueError)):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_assurance_request", "message": str(exc)},
        ) from exc
    raise exc


@router.get("/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases")
def list_assurance_cases(
    workspace_id: int,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
    access: V2WorkspaceAuthorization = Depends(_READ_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """List assurance-case summaries visible in the authorized workspace.

    The Authorization V2 dependency establishes active membership and the
    transaction-local RLS workspace context before either query executes.
    Detailed reads use get_assurance_case_bundle, which verifies the source
    snapshot, review ledger and complete event chain.
    """
    # Read-only diagnostic of the isolated Artifact Integrity V2 persistence session.
    runtime_diag = db.execute(
        text("""
            SELECT
                current_database() AS database_name,
                current_user AS database_role,
                inet_server_addr()::text AS server_address,
                inet_server_port() AS server_port,
                current_setting('search_path') AS search_path,
                current_setting('ttl.workspace_id', true)
                    AS rls_workspace_id,
                (
                    NULLIF(current_setting('ttl.user_id', true), '')
                    IS NOT NULL
                ) AS rls_user_context_present,
                to_regclass(
                    'public.ttl_artifact_integrity_assurance_cases_v2'
                )::text AS assurance_cases_relation
        """)
    ).mappings().one()

    logger.warning(
        "TTL_GATE6_ASSURANCE_RUNTIME_DIAGNOSTIC %s",
        dict(runtime_diag),
    )

    total = int(
        db.execute(
            text("""
                SELECT COUNT(*)
                FROM public.ttl_artifact_integrity_assurance_cases_v2
                WHERE workspace_id=:workspace_id
            """),
            {"workspace_id": workspace_id},
        ).scalar_one()
    )
    rows = db.execute(
        text("""
            SELECT assurance_case_id, reconciliation_run_id,
                   source_result_status, source_finding_count,
                   source_reconciliation_digest_sha256,
                   source_finding_snapshot_sha256,
                   opened_by_user_id, opened_at
            FROM public.ttl_artifact_integrity_assurance_cases_v2
            WHERE workspace_id=:workspace_id
            ORDER BY opened_at DESC, assurance_case_id
            LIMIT :limit OFFSET :offset
        """),
        {"workspace_id": workspace_id, "limit": limit, "offset": offset},
    ).mappings().all()
    return jsonable_encoder({
        "workspace_id": workspace_id,
        "items": [dict(row) for row in rows],
        "limit": limit,
        "offset": offset,
        "total": total,
    })


@router.post(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases",
    status_code=201,
)
def open_assurance_case_endpoint(
    workspace_id: int,
    payload: OpenAssuranceCaseRequest,
    access: V2WorkspaceAuthorization = Depends(_OPERATE_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Open exactly one assurance case over one eligible B4.2 run."""
    try:
        receipt = open_assurance_case(
            db,
            workspace_id=workspace_id,
            reconciliation_run_id=payload.reconciliation_run_id,
            actor_user_id=access.user_id,
            idempotency_key=payload.idempotency_key,
        )
        db.commit()
        return jsonable_encoder(asdict(receipt))
    except (
        AssuranceWorkspaceMismatch,
        AssuranceCaseNotFound,
        AssuranceSourceNotFound,
        AssuranceConflict,
        AssuranceIntegrityError,
        TypeError,
        ValueError,
    ) as exc:
        db.rollback()
        _raise_assurance_http_error(exc)
    except Exception:
        db.rollback()
        raise


@router.get("/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}")
def get_assurance_case(
    workspace_id: int,
    assurance_case_id: UUID,
    access: V2WorkspaceAuthorization = Depends(_READ_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Read a cryptographically verified assurance case bundle."""
    try:
        bundle = get_assurance_case_bundle(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
        )
        return jsonable_encoder(bundle)
    except (
        AssuranceWorkspaceMismatch,
        AssuranceCaseNotFound,
        AssuranceSourceNotFound,
        AssuranceConflict,
        AssuranceIntegrityError,
        TypeError,
        ValueError,
    ) as exc:
        db.rollback()
        _raise_assurance_http_error(exc)


class SubmitAssuranceReviewRequest(BaseModel):
    """Independent case review; reviewer identity comes only from Authorization V2."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["CONCUR", "CHALLENGE", "INSUFFICIENT_EVIDENCE", "REQUEST_REASSESSMENT"]
    rationale: str = Field(min_length=16, max_length=4000)
    assessment: dict[str, Any]
    idempotency_key: str = Field(
        min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]{8,128}$"
    )


class ProposeAssuranceDispositionRequest(BaseModel):
    """Disposition proposal for one exact finding in the assurance case."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    finding_id: UUID
    disposition_code: Literal[
        "ACCEPT_RISK",
        "NO_ACTION_REQUIRED",
        "REMEDIATION_REQUIRED",
        "ESCALATE",
        "EVIDENCE_INSUFFICIENT",
    ]
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(
        min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]{8,128}$"
    )


class DecideAssuranceDispositionRequest(BaseModel):
    """Independent approver decision for one exact disposition proposal event."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["APPROVE", "REJECT"]
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(
        min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]{8,128}$"
    )


class CloseAssuranceCaseRequest(BaseModel):
    """Controlled case closure after all findings have approved dispositions."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    outcome: Literal[
        "ASSURANCE_CONFIRMED",
        "ASSURANCE_WITH_RESERVATIONS",
        "LIMITED_CLOSED",
    ]
    rationale: str = Field(min_length=16, max_length=4000)
    idempotency_key: str = Field(
        min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]{8,128}$"
    )


_ASSURANCE_OPERATION_ERRORS = (
    AssuranceWorkspaceMismatch,
    AssuranceCaseNotFound,
    AssuranceSourceNotFound,
    AssuranceConflict,
    AssuranceIntegrityError,
    TypeError,
    ValueError,
)


def _commit_assurance_receipt(db: Session, operation: Any) -> dict[str, Any]:
    """Commit one service-owned append-only operation or roll it back fully."""
    try:
        receipt = operation()
        db.commit()
        return jsonable_encoder(asdict(receipt))
    except _ASSURANCE_OPERATION_ERRORS as exc:
        db.rollback()
        _raise_assurance_http_error(exc)
    except Exception:
        db.rollback()
        raise


@router.post(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/reviews",
    status_code=201,
)
def submit_assurance_review_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    payload: SubmitAssuranceReviewRequest,
    access: V2WorkspaceAuthorization = Depends(_OPERATE_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Record an independent review against the exact case finding snapshot."""
    return _commit_assurance_receipt(
        db,
        lambda: submit_assurance_review_operation(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
            reviewer_user_id=access.user_id,
            decision=payload.decision,
            rationale=payload.rationale,
            assessment=payload.assessment,
            idempotency_key=payload.idempotency_key,
        ),
    )


@router.post(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/dispositions",
    status_code=201,
)
def propose_assurance_disposition_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    payload: ProposeAssuranceDispositionRequest,
    access: V2WorkspaceAuthorization = Depends(_OPERATE_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Append a proposed disposition for one linked reconciliation finding."""
    return _commit_assurance_receipt(
        db,
        lambda: propose_assurance_disposition_operation(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
            actor_user_id=access.user_id,
            finding_id=payload.finding_id,
            disposition_code=payload.disposition_code,
            rationale=payload.rationale,
            idempotency_key=payload.idempotency_key,
        ),
    )


@router.post(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/dispositions/{proposal_event_id}/decision",
    status_code=201,
)
def decide_assurance_disposition_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    proposal_event_id: UUID,
    payload: DecideAssuranceDispositionRequest,
    access: V2WorkspaceAuthorization = Depends(_OPERATE_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Approve or reject an exact proposal using an independent CONCUR reviewer."""
    return _commit_assurance_receipt(
        db,
        lambda: decide_assurance_disposition_operation(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
            approver_user_id=access.user_id,
            proposal_event_id=proposal_event_id,
            decision=payload.decision,
            rationale=payload.rationale,
            idempotency_key=payload.idempotency_key,
        ),
    )


@router.post(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/close",
    status_code=201,
)
def close_assurance_case_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    payload: CloseAssuranceCaseRequest,
    access: V2WorkspaceAuthorization = Depends(_OPERATE_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Close only after independent review and approved dispositions for all findings."""
    return _commit_assurance_receipt(
        db,
        lambda: close_assurance_case_operation(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
            actor_user_id=access.user_id,
            outcome=payload.outcome,
            rationale=payload.rationale,
            idempotency_key=payload.idempotency_key,
        ),
    )


class CreateAssuranceReportSnapshotRequest(BaseModel):
    """Request a canonical JSON report snapshot for a verified assurance case.

    report_body is author-supplied commentary, never evidence. The service
    derives assurance facts from the immutable B4.2 source and verified event
    prefix, and binds the snapshot to that exact source state.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    report_type: Literal["INTERIM_ASSURANCE", "FINAL_ASSURANCE", "LIMITED_ASSURANCE"]
    report_body: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(
        min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]{8,128}$"
    )


@router.get(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/integrity",
)
def verify_assurance_case_integrity_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    access: V2WorkspaceAuthorization = Depends(_READ_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Verify and summarize the exact case source snapshot and event chain.

    get_assurance_case_bundle performs the authoritative recomputation of the
    B4.2 reconciliation/finding snapshot, review ledger, proposal transitions,
    case closure and report/event bindings. A response is returned only after
    the complete bundle verifies successfully.
    """
    try:
        bundle = get_assurance_case_bundle(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
        )
        case = bundle["case"]
        events = bundle["events"]
        return jsonable_encoder({
            "workspace_id": workspace_id,
            "assurance_case_id": assurance_case_id,
            "integrity_status": "VERIFIED",
            "event_chain_verified": bool(bundle["event_chain_verified"]),
            "finding_snapshot_verified": bool(bundle["finding_snapshot_verified"]),
            "source_reconciliation_digest_sha256": case["source_reconciliation_digest_sha256"],
            "source_finding_snapshot_sha256": case["source_finding_snapshot_sha256"],
            "event_count": len(events),
            "review_count": len(bundle["reviews"]),
            "report_count": len(bundle["reports"]),
            "current_lifecycle_state": bundle["current_lifecycle_state"],
            "current_event_sequence_number": bundle["current_event_sequence_number"],
            "current_event_sha256": bundle["current_event_sha256"],
            "automatic_object_disposition": False,
        })
    except _ASSURANCE_OPERATION_ERRORS as exc:
        db.rollback()
        _raise_assurance_http_error(exc)


@router.post(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/reports",
    status_code=201,
)
def create_assurance_report_snapshot_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    payload: CreateAssuranceReportSnapshotRequest,
    access: V2WorkspaceAuthorization = Depends(_OPERATE_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Create a versioned, immutable canonical JSON assurance report.

    PDF rendering and Artifact Integrity artifact registration are explicitly
    not performed by this endpoint. The event records both as false until a
    separately authorized renderer/provider integration is implemented.
    """
    return _commit_assurance_receipt(
        db,
        lambda: create_assurance_report_snapshot(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
            actor_user_id=access.user_id,
            report_type=payload.report_type,
            report_body=payload.report_body,
            idempotency_key=payload.idempotency_key,
        ),
    )


@router.get(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/reports",
)
def list_assurance_report_snapshots_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    access: V2WorkspaceAuthorization = Depends(_READ_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """List immutable report versions after verifying the complete case bundle."""
    try:
        bundle = get_assurance_case_bundle(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
        )
        items = []
        for report in bundle["reports"]:
            items.append({
                "report_id": report["report_id"],
                "version_number": report["version_number"],
                "report_type": report["report_type"],
                "report_sha256": report["report_sha256"],
                "source_snapshot_sha256": report["source_snapshot_sha256"],
                "source_event_sequence_number": report["source_event_sequence_number"],
                "source_event_sha256": report["source_event_sha256"],
                "created_by_user_id": report["created_by_user_id"],
                "created_at": report["created_at"],
                "pdf_rendered": False,
                "artifact_integrity_registered": False,
            })
        return jsonable_encoder({
            "workspace_id": workspace_id,
            "assurance_case_id": assurance_case_id,
            "items": items,
            "total": len(items),
            "report_storage_status": "IMMUTABLE_JSON_SNAPSHOTS_ONLY",
        })
    except _ASSURANCE_OPERATION_ERRORS as exc:
        db.rollback()
        _raise_assurance_http_error(exc)


@router.get(
    "/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}/reports/{report_id}",
)
def get_assurance_report_snapshot_endpoint(
    workspace_id: int,
    assurance_case_id: UUID,
    report_id: UUID,
    access: V2WorkspaceAuthorization = Depends(_READ_ASSURANCE),
    db: Session = Depends(get_artifact_integrity_db),
) -> dict[str, Any]:
    """Retrieve one exact immutable report version after whole-case verification."""
    try:
        bundle = get_assurance_case_bundle(
            db,
            workspace_id=workspace_id,
            assurance_case_id=assurance_case_id,
        )
        report = next(
            (item for item in bundle["reports"] if UUID(str(item["report_id"])) == report_id),
            None,
        )
        if report is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "assurance_report_not_found", "message": "Assurance report not found."},
            )
        return jsonable_encoder({
            "workspace_id": workspace_id,
            "assurance_case_id": assurance_case_id,
            "report_id": report_id,
            "version_number": report["version_number"],
            "report_type": report["report_type"],
            "report_sha256": report["report_sha256"],
            "source_snapshot_sha256": report["source_snapshot_sha256"],
            "source_event_sequence_number": report["source_event_sequence_number"],
            "source_event_sha256": report["source_event_sha256"],
            "report_document": report["report_document_json"],
            "pdf_rendered": False,
            "artifact_integrity_registered": False,
            "report_body_classification": "AUTHOR_SUPPLIED_COMMENTARY_NOT_EVIDENCE",
        })
    except _ASSURANCE_OPERATION_ERRORS as exc:
        db.rollback()
        _raise_assurance_http_error(exc)



__all__ = [
    "OpenAssuranceCaseRequest",
    "SubmitAssuranceReviewRequest",
    "ProposeAssuranceDispositionRequest",
    "DecideAssuranceDispositionRequest",
    "CloseAssuranceCaseRequest",
    "CreateAssuranceReportSnapshotRequest",
    "router",
]
