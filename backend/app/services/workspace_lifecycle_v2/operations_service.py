"""Controlled workspace lifecycle request, assessment, approval and execution.

Database mutations are delegated to narrowly scoped SECURITY DEFINER functions.
Application audit events are written in the same SQLAlchemy transaction.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.services.audit_service import log_audit_event
from app.core.audit_sanitization import sanitize_audit_text


def _clean_reason(value: str) -> str:
    cleaned = str(sanitize_audit_text(str(value or "").strip()) or "").strip()
    if len(cleaned) < 8:
        raise HTTPException(status_code=422, detail="Lifecycle reason is empty after security sanitization.")
    return cleaned


def _json_result(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        return json.loads(value)
    raise HTTPException(status_code=500, detail="Lifecycle operation returned an invalid database result.")


def _raise_mapped_db_error(exc: Exception) -> None:
    original = getattr(exc, "orig", None)
    code = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    message = str(original or exc)
    if code == "42501":
        raise HTTPException(status_code=403, detail={"code": "workspace_lifecycle_authorization_denied", "message": "The lifecycle operation is not authorized."}) from exc
    if code == "P0002":
        raise HTTPException(status_code=404, detail={"code": "workspace_lifecycle_request_not_found", "message": "The lifecycle request was not found in this workspace."}) from exc
    if code in {"40001", "23505", "55000", "55P03"}:
        raise HTTPException(status_code=409, detail={"code": "workspace_lifecycle_conflict", "message": "The lifecycle operation conflicts with the current request or workspace state."}) from exc
    if code in {"22023", "23514"}:
        raise HTTPException(status_code=422, detail={"code": "workspace_lifecycle_invalid_operation", "message": "The lifecycle request is invalid for the current workspace state."}) from exc
    raise HTTPException(status_code=500, detail={"code": "workspace_lifecycle_operation_failed", "message": "The lifecycle operation could not be completed."}) from exc


def _call(db: Session, sql: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        row = db.execute(text(sql), params).scalar_one()
        return _json_result(row)
    except HTTPException:
        raise
    except (DBAPIError, IntegrityError) as exc:
        _raise_mapped_db_error(exc)
    except Exception as exc:
        _raise_mapped_db_error(exc)


def _audit(db: Session, *, workspace_id: int, actor_id: int, request_id: str,
           event_type: str, old_state: Any, new_state: Any, reason: str) -> None:
    log_audit_event(
        db,
        event_type=event_type,
        entity_type="workspace_lifecycle_request",
        entity_id=str(request_id),
        actor_id=str(actor_id),
        workspace_id=str(workspace_id),
        provenance_scope="WORKSPACE",
        old_state=old_state,
        new_state=new_state,
        metadata={"configuration_group": "workspace_lifecycle", "reason": reason},
        commit=False,
    )


def create_lifecycle_request(db: Session, *, workspace_id: int, actor_id: int, payload: Any) -> dict[str, Any]:
    result = _call(db, """
        SELECT public.ttl_wlc_create_request_v2(
            :workspace_id, :request_type, :expected_state_version, :reason_code,
            :reason_text, :idempotency_key, :security_alert_id
        )
    """, {
        "workspace_id": int(workspace_id),
        "request_type": payload.request_type,
        "expected_state_version": int(payload.expected_state_version),
        "reason_code": payload.reason_code,
        "reason_text": _clean_reason(payload.reason_text),
        "idempotency_key": str(payload.idempotency_key),
        "security_alert_id": payload.security_alert_id,
    })
    if result.get("idempotent_replay") is True:
        return result
    _audit(
        db, workspace_id=workspace_id, actor_id=actor_id,
        request_id=result["request_id"],
        event_type=("workspace.lifecycle.quarantined" if result.get("status") == "EXECUTED" and payload.request_type == "QUARANTINE" else "workspace.lifecycle.requested"),
        old_state={"operational_state": result.get("from_state"), "state_version": result.get("expected_state_version")},
        new_state=result,
        reason=payload.reason_text,
    )
    db.commit()
    return result


def list_lifecycle_requests(db: Session, workspace_id: int, *, limit: int = 50) -> dict[str, Any]:
    rows = db.execute(text("""
        SELECT request_id, workspace_id, request_type, status, expected_state_version,
               reason_code, reason_text, requested_by_user_id, security_alert_id,
               created_at, updated_at, assessed_at, approved_at, executed_at
        FROM public.ttl_workspace_lifecycle_requests_v2
        WHERE workspace_id = :workspace_id
        ORDER BY created_at DESC, request_id DESC
        LIMIT :limit
    """), {"workspace_id": int(workspace_id), "limit": min(max(int(limit), 1), 100)}).mappings().all()
    return {"workspace_id": int(workspace_id), "requests": [dict(r) for r in rows], "returned_count": len(rows)}


def read_lifecycle_request(db: Session, workspace_id: int, request_id: UUID) -> dict[str, Any]:
    row = db.execute(text("""
        SELECT request_id, workspace_id, request_type, status, expected_state_version,
               reason_code, reason_text, requested_by_user_id, security_alert_id,
               created_at, updated_at, assessed_at, approved_at, executed_at
        FROM public.ttl_workspace_lifecycle_requests_v2
        WHERE workspace_id = :workspace_id AND request_id = :request_id
    """), {"workspace_id": int(workspace_id), "request_id": str(request_id)}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Workspace lifecycle request not found.")
    assessments = db.execute(text("""
        SELECT assessment_id, assessment_number, outcome, details_json,
               assessed_by_user_id, created_at
        FROM public.ttl_workspace_lifecycle_assessments_v2
        WHERE workspace_id = :workspace_id AND request_id = :request_id
        ORDER BY assessment_number
    """), {"workspace_id": int(workspace_id), "request_id": str(request_id)}).mappings().all()
    approvals = db.execute(text("""
        SELECT approval_id, decision, approver_user_id, reason_text, created_at,
               dependency_assessment_id, dependency_snapshot_sha256, approved_state_version
        FROM public.ttl_workspace_lifecycle_approvals_v2
        WHERE workspace_id = :workspace_id AND request_id = :request_id
        ORDER BY created_at
    """), {"workspace_id": int(workspace_id), "request_id": str(request_id)}).mappings().all()
    return {"request": dict(row), "assessments": [dict(r) for r in assessments], "approvals": [dict(r) for r in approvals]}


def _lifecycle_request_type(db: Session, *, workspace_id: int, request_id: UUID) -> str:
    row = db.execute(text("""
        SELECT request_type
        FROM public.ttl_workspace_lifecycle_requests_v2
        WHERE workspace_id = :workspace_id AND request_id = :request_id
    """), {"workspace_id": int(workspace_id), "request_id": str(request_id)}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Workspace lifecycle request not found.")
    return str(row["request_type"])


def assess_lifecycle_request(db: Session, *, workspace_id: int, actor_id: int, request_id: UUID, reason_text: str) -> dict[str, Any]:
    request_type = _lifecycle_request_type(db, workspace_id=workspace_id, request_id=request_id)
    assess_function = (
        "public.ttl_wlc_assess_disposition_request_v2"
        if request_type == "DISPOSITION"
        else "public.ttl_wlc_assess_request_v2"
    )
    result = _call(db, f"SELECT {assess_function}(:workspace_id, :request_id, :reason_text)", {
        "workspace_id": int(workspace_id), "request_id": str(request_id), "reason_text": _clean_reason(reason_text),
    })
    _audit(db, workspace_id=workspace_id, actor_id=actor_id, request_id=str(request_id),
           event_type="workspace.lifecycle.assessed", old_state=None, new_state=result, reason=_clean_reason(reason_text))
    db.commit()
    return result


def decide_lifecycle_request(db: Session, *, workspace_id: int, actor_id: int, request_id: UUID, decision: str, reason_text: str) -> dict[str, Any]:
    request_type = _lifecycle_request_type(db, workspace_id=workspace_id, request_id=request_id)
    decision_function = (
        "public.ttl_wlc_approve_disposition_request_v2"
        if request_type == "DISPOSITION"
        else "public.ttl_wlc_decide_request_v2"
    )
    result = _call(db, f"SELECT {decision_function}(:workspace_id, :request_id, :decision, :reason_text)", {
        "workspace_id": int(workspace_id), "request_id": str(request_id),
        "decision": decision, "reason_text": _clean_reason(reason_text),
    })
    _audit(db, workspace_id=workspace_id, actor_id=actor_id, request_id=str(request_id),
           event_type=("workspace.lifecycle.approval_recorded" if result.get("approval_created", True) else "workspace.lifecycle.approval_revalidation_blocked"),
           old_state=None, new_state=result, reason=_clean_reason(reason_text))
    db.commit()
    return result


def execute_lifecycle_request(db: Session, *, workspace_id: int, actor_id: int, request_id: UUID, reason_text: str) -> dict[str, Any]:
    request_type = _lifecycle_request_type(db, workspace_id=workspace_id, request_id=request_id)
    execute_function = (
        "public.ttl_wlc_execute_disposition_request_v2"
        if request_type == "DISPOSITION"
        else "public.ttl_wlc_execute_request_v2"
    )
    result = _call(db, f"SELECT {execute_function}(:workspace_id, :request_id, :reason_text)", {
        "workspace_id": int(workspace_id), "request_id": str(request_id), "reason_text": _clean_reason(reason_text),
    })
    executed = result.get("executed") is True or result.get("status") == "EXECUTED"
    _audit(db, workspace_id=workspace_id, actor_id=actor_id, request_id=str(request_id),
           event_type=("workspace.lifecycle.transition_executed" if executed else "workspace.lifecycle.decommission_revalidation_blocked"),
           old_state=result.get("from_state"), new_state=result, reason=_clean_reason(reason_text))
    db.commit()
    return result
