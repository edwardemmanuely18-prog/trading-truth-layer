"""DG-10 controlled disposition review and fail-closed execution workflow.

This module records eligibility, independent decisions and execution attempts.
It deliberately contains no generic SQL DELETE, object-store DELETE or dynamic
source-relation execution. A source-specific executor must be added as reviewed
code and pinned to the owner-managed adapter register before execution is possible.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


class DispositionNotFound(LookupError):
    pass


class DispositionConflict(RuntimeError):
    pass


class DispositionNotEligible(DispositionConflict):
    pass


# Intentionally empty. Database registration alone is insufficient to enable
# source mutation; an exact code-reviewed binding must also be shipped here.
# This stage adds no source deletion implementation.
DISPOSITION_ADAPTER_BINDINGS: dict[str, Any] = {}


def _hex_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    result.pop("source_record_key", None)
    if "source_record_key_sha256" not in result and result.get("source_record_key") is not None:
        result["source_record_key_sha256"] = _hex_digest(str(result["source_record_key"]))
    return _jsonable(result)


def _archive_context(db: Session, *, workspace_id: int, archive_id: UUID) -> dict[str, Any]:
    row = db.execute(text("""
        SELECT
          a.archive_id,a.workspace_id,a.record_type_code,a.source_relation,a.source_record_key,
          a.evaluation_id,a.evaluation_sha256,a.archive_status,a.inventory_consistency,
          a.archive_manifest_artifact_id,a.archive_manifest_artifact_version,a.archive_manifest_sha256,
          a.verified_at,a.source_content_sha256,a.source_manifest_sha256,
          e.retention_mode,e.record_status,e.expires_at,e.version_number,e.evaluation_sha256 AS observed_evaluation_sha256,
          c.record_status AS current_record_status,c.evaluation_id AS current_evaluation_id,
          c.evaluation_sha256 AS current_evaluation_sha256
        FROM public.ttl_dg_archives_v2 a
        JOIN public.ttl_dg_retention_evaluations_v2 e
          ON e.workspace_id=a.workspace_id
         AND e.record_type_code=a.record_type_code
         AND e.source_relation=a.source_relation
         AND e.source_record_key=a.source_record_key
         AND e.evaluation_id=a.evaluation_id
        LEFT JOIN public.ttl_dg_retention_current_v2 c
          ON c.workspace_id=e.workspace_id
         AND c.record_type_code=e.record_type_code
         AND c.source_relation=e.source_relation
         AND c.source_record_key=e.source_record_key
        WHERE a.workspace_id=:w AND a.archive_id=:archive_id
    """), {"w": workspace_id, "archive_id": archive_id}).mappings().first()
    if row is None:
        raise DispositionNotFound("DG-09 archive was not found in this workspace.")
    return dict(row)


def _active_holds(db: Session, *, workspace_id: int, archive: dict[str, Any]) -> list[dict[str, Any]]:
    rows = db.execute(text("""
        SELECT hold_id::text,scope_kind,record_type_code,source_relation,
               encode(sha256(convert_to(COALESCE(source_record_key,''),'UTF8')),'hex') AS source_record_key_sha256,
               status
        FROM public.ttl_dg_legal_holds_v2
        WHERE workspace_id=:w
          AND status IN ('ACTIVE','RELEASE_PENDING')
          AND (
            scope_kind='WORKSPACE'
            OR (scope_kind='RECORD_FAMILY' AND record_type_code=:code)
            OR (scope_kind='EXACT_RECORD' AND record_type_code=:code
                AND source_relation=:relation AND source_record_key=:source_key)
          )
        ORDER BY created_at,hold_id
    """), {
        "w": workspace_id,
        "code": archive["record_type_code"],
        "relation": archive["source_relation"],
        "source_key": archive["source_record_key"],
    }).mappings().all()
    return [dict(row) for row in rows]


def _active_adapter(db: Session, *, archive: dict[str, Any]) -> dict[str, Any] | None:
    rows = db.execute(text("""
        SELECT adapter_key,adapter_version,contract_sha256
        FROM public.ttl_dg_disposition_adapters_v2
        WHERE record_type_code=:code AND source_relation=:relation AND status='ACTIVE'
        ORDER BY created_at DESC,adapter_key
    """), {"code": archive["record_type_code"], "relation": archive["source_relation"]}).mappings().all()
    # A database row is only an administrative approval record. Select only an
    # entry for which an exact compiled implementation is shipped.
    for row in rows:
        adapter = dict(row)
        binding = DISPOSITION_ADAPTER_BINDINGS.get(str(adapter["adapter_key"]))
        if binding is None:
            continue
        if (
            getattr(binding, "record_type_code", None) == archive["record_type_code"]
            and getattr(binding, "source_relation", None) == archive["source_relation"]
            and getattr(binding, "adapter_version", None) == adapter["adapter_version"]
            and getattr(binding, "contract_sha256", None) == str(adapter["contract_sha256"]).strip()
            and callable(getattr(binding, "execute_exact", None))
        ):
            return adapter
    return None


def _eligibility(db: Session, *, workspace_id: int, archive_id: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    archive = _archive_context(db, workspace_id=workspace_id, archive_id=archive_id)
    holds = _active_holds(db, workspace_id=workspace_id, archive=archive)
    adapter = _active_adapter(db, archive=archive)
    now = datetime.now(timezone.utc)

    expiry = archive.get("expires_at")
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    retention_current = (
        archive.get("retention_mode") == "FIXED_PERIOD"
        and archive.get("record_status") == "EXPIRY_REACHED"
        and archive.get("current_record_status") == "EXPIRY_REACHED"
        and archive.get("current_evaluation_id") == archive.get("evaluation_id")
        and str(archive.get("observed_evaluation_sha256") or "").strip()
            == str(archive.get("evaluation_sha256") or "").strip()
        and str(archive.get("current_evaluation_sha256") or "").strip()
            == str(archive.get("evaluation_sha256") or "").strip()
        and expiry is not None and expiry <= now
    )
    verified_archive = (
        archive.get("archive_status") == "VERIFIED"
        and archive.get("inventory_consistency") == "STABLE"
        and archive.get("verified_at") is not None
        and archive.get("archive_manifest_artifact_id") is not None
        and archive.get("archive_manifest_sha256") is not None
    )
    no_holds = not holds
    review_eligible = verified_archive and retention_current and no_holds
    blockers: list[str] = []
    if not verified_archive:
        blockers.append("ARCHIVE_NOT_VERIFIED_WITH_STABLE_INVENTORY")
    if not retention_current:
        blockers.append("RETENTION_NOT_CURRENTLY_EXPIRED")
    if not no_holds:
        blockers.append("ACTIVE_OR_RELEASE_PENDING_LEGAL_HOLD")
    if adapter is None:
        blockers.append("NO_CODE_BOUND_SOURCE_DISPOSITION_ADAPTER")

    snapshot = {
        "schema": "ttl.dg10.disposition-eligibility",
        "version": 1,
        "workspace_id": workspace_id,
        "archive_id": str(archive_id),
        "record_type_code": archive["record_type_code"],
        "source_relation": archive["source_relation"],
        "source_record_key_sha256": _hex_digest(str(archive["source_record_key"])),
        "evaluation_id": str(archive["evaluation_id"]),
        "evaluation_sha256": str(archive["evaluation_sha256"]).strip(),
        "archive_status": archive["archive_status"],
        "inventory_consistency": archive["inventory_consistency"],
        "archive_manifest_artifact_id": (
            str(archive["archive_manifest_artifact_id"])
            if archive.get("archive_manifest_artifact_id") else None
        ),
        "archive_manifest_artifact_version": archive.get("archive_manifest_artifact_version"),
        "archive_manifest_sha256": (
            str(archive["archive_manifest_sha256"]).strip()
            if archive.get("archive_manifest_sha256") else None
        ),
        "retention_mode": archive["retention_mode"],
        "retention_record_status": archive["record_status"],
        "retention_current_status": archive.get("current_record_status"),
        "expires_at": expiry.isoformat() if expiry else None,
        "active_legal_hold_ids": [str(item["hold_id"]) for item in holds],
        "observed_at": now.isoformat(),
    }
    result = {
        "workspace_id": workspace_id,
        "archive_id": str(archive_id),
        "eligible_for_review": review_eligible,
        "approval_available": review_eligible and adapter is not None,
        "execution_available": False,
        "adapter_available": adapter is not None,
        "blockers": blockers,
        "active_legal_holds": _jsonable(holds),
        "retention_expires_at": expiry.isoformat() if expiry else None,
        "archive_status": archive["archive_status"],
        "inventory_consistency": archive["inventory_consistency"],
        "disposition_enabled": False,
    }
    return result, snapshot


def assess_disposition_eligibility(
    db: Session, *, workspace_id: int, archive_id: UUID
) -> dict[str, Any]:
    result, _snapshot = _eligibility(db, workspace_id=workspace_id, archive_id=archive_id)
    return result


def _append_event(
    db: Session, *, workspace_id: int, disposition_id: UUID, actor_user_id: int,
    event_type: str, payload: dict[str, Any],
) -> dict[str, Any]:
    parent = db.execute(text("""
        SELECT disposition_id FROM public.ttl_dg_dispositions_v2
        WHERE workspace_id=:w AND disposition_id=:id FOR UPDATE
    """), {"w": workspace_id, "id": disposition_id}).first()
    if parent is None:
        raise DispositionNotFound("Disposition request was not found in this workspace.")
    last = db.execute(text("""
        SELECT sequence_number,event_sha256 FROM public.ttl_dg_disposition_events_v2
        WHERE workspace_id=:w AND disposition_id=:id
        ORDER BY sequence_number DESC LIMIT 1
    """), {"w": workspace_id, "id": disposition_id}).mappings().first()
    sequence = int(last["sequence_number"]) + 1 if last else 1
    previous = str(last["event_sha256"]) if last else None
    digest = db.execute(text("""
        SELECT encode(sha256(convert_to(jsonb_build_object(
          'workspace_id',:w,'disposition_id',:id::text,'sequence_number',:seq,
          'event_type',:event_type,'actor_user_id',:actor,
          'event_payload',CAST(:payload AS jsonb),'previous_event_sha256',:previous
        )::text,'UTF8')),'hex')
    """), {
        "w": workspace_id, "id": str(disposition_id), "seq": sequence,
        "event_type": event_type, "actor": actor_user_id,
        "payload": json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str),
        "previous": previous,
    }).scalar()
    event_id = uuid4()
    row = db.execute(text("""
        INSERT INTO public.ttl_dg_disposition_events_v2
          (event_id,workspace_id,disposition_id,sequence_number,event_type,actor_user_id,
           event_payload,previous_event_sha256,event_sha256)
        VALUES (:event_id,:w,:id,:seq,:event_type,:actor,CAST(:payload AS jsonb),:previous,:digest)
        RETURNING event_id::text,event_type,sequence_number,event_sha256,created_at
    """), {
        "event_id": event_id, "w": workspace_id, "id": disposition_id,
        "seq": sequence, "event_type": event_type, "actor": actor_user_id,
        "payload": json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str),
        "previous": previous, "digest": digest,
    }).mappings().one()
    return _jsonable(dict(row))


def _get_row(db: Session, *, workspace_id: int, disposition_id: UUID, lock: bool = False) -> dict[str, Any]:
    row = db.execute(text("""
        SELECT * FROM public.ttl_dg_dispositions_v2
        WHERE workspace_id=:w AND disposition_id=:id
    """ + (" FOR UPDATE" if lock else "")), {
        "w": workspace_id, "id": disposition_id,
    }).mappings().first()
    if row is None:
        raise DispositionNotFound("Disposition request was not found in this workspace.")
    return dict(row)


def get_disposition(
    db: Session, *, workspace_id: int, disposition_id: UUID
) -> dict[str, Any]:
    row = _get_row(db, workspace_id=workspace_id, disposition_id=disposition_id)
    events = db.execute(text("""
        SELECT event_id::text,event_type,sequence_number,actor_user_id,event_payload,
               previous_event_sha256,event_sha256,created_at
        FROM public.ttl_dg_disposition_events_v2
        WHERE workspace_id=:w AND disposition_id=:id ORDER BY sequence_number
    """), {"w": workspace_id, "id": disposition_id}).mappings().all()
    return {
        **_serialize(row),
        "events": [_jsonable(dict(item)) for item in events],
        "execution_enabled": False,
    }


def list_dispositions(
    db: Session, *, workspace_id: int, status: str | None = None,
    page_size: int = 50, offset: int = 0,
) -> dict[str, Any]:
    if not 1 <= page_size <= 100 or not 0 <= offset <= 100000:
        raise ValueError("Invalid disposition pagination.")
    params: dict[str, Any] = {"w": workspace_id, "limit": page_size + 1, "offset": offset}
    where = ["workspace_id=:w"]
    if status:
        normalized = status.strip().upper()
        if normalized not in {
            "PENDING_APPROVAL", "APPROVED", "REJECTED", "EXECUTION_BLOCKED",
            "REVALIDATION_REQUIRED", "EXECUTED", "CANCELLED",
        }:
            raise ValueError("Unsupported disposition status.")
        where.append("status=:status")
        params["status"] = normalized
    clause = " AND ".join(where)
    total = db.execute(text(f"SELECT count(*) FROM public.ttl_dg_dispositions_v2 WHERE {clause}"), params).scalar()
    rows = db.execute(text(f"""
        SELECT disposition_id::text,workspace_id,archive_id::text,record_type_code,source_relation,
               source_record_key_sha256,evaluation_id::text,evaluation_sha256,
               archive_manifest_artifact_id::text,archive_manifest_artifact_version,
               archive_manifest_sha256,adapter_key,adapter_version,adapter_contract_sha256,
               status,requested_by_user_id,decided_by_user_id,decision_value,decided_at,
               approval_expires_at,executed_by_user_id,execution_receipt_sha256,affected_rows,
               executed_at,created_at,updated_at,version
        FROM public.ttl_dg_dispositions_v2 WHERE {clause}
        ORDER BY created_at DESC,disposition_id LIMIT :limit OFFSET :offset
    """), params).mappings().all()
    items = [_jsonable(dict(item)) for item in rows[:page_size]]
    has_more = len(rows) > page_size
    return {
        "workspace_id": workspace_id,
        "items": items,
        "pagination": {
            "offset": offset, "page_size": page_size, "total_items": int(total or 0),
            "has_more": has_more, "next_offset": offset + page_size if has_more else None,
        },
        "execution_enabled": False,
    }


def create_disposition_request(
    db: Session, *, workspace_id: int, actor_user_id: int, archive_id: UUID,
    idempotency_key: str, request_reason: str, legal_basis_type: str,
    legal_basis_reference: str,
) -> dict[str, Any]:
    if workspace_id <= 0 or actor_user_id <= 0:
        raise ValueError("Positive workspace and actor IDs are required.")
    idem = str(idempotency_key or "").strip()
    reason = str(request_reason or "").strip()
    basis_ref = str(legal_basis_reference or "").strip()
    basis = str(legal_basis_type or "").strip().upper()
    if len(idem) < 16 or len(idem) > 256:
        raise ValueError("idempotency_key must contain 16 to 256 characters.")
    if len(reason) < 10 or len(reason) > 2000:
        raise ValueError("request_reason must contain 10 to 2000 characters.")
    if basis not in {"LAW", "REGULATION", "COURT_ORDER", "CONTRACT", "INSTITUTIONAL_POLICY", "OTHER"}:
        raise ValueError("Unsupported legal basis type.")
    if len(basis_ref) < 3 or len(basis_ref) > 300:
        raise ValueError("legal_basis_reference must contain 3 to 300 characters.")

    idem_hash = _hex_digest(idem)
    existing = db.execute(text("""
        SELECT disposition_id,archive_id,requested_by_user_id,request_reason_sha256,
               legal_basis_type,legal_basis_reference_sha256
        FROM public.ttl_dg_dispositions_v2
        WHERE workspace_id=:w AND idempotency_key_sha256=:idem
    """), {"w": workspace_id, "idem": idem_hash}).mappings().first()
    if existing is not None:
        if (
            UUID(str(existing["archive_id"])) != archive_id
            or int(existing["requested_by_user_id"]) != actor_user_id
            or str(existing["request_reason_sha256"]).strip() != _hex_digest(reason)
            or existing["legal_basis_type"] != basis
            or str(existing["legal_basis_reference_sha256"]).strip() != _hex_digest(basis_ref)
        ):
            raise DispositionConflict("Idempotency key is already bound to another request payload or actor.")
        return get_disposition(db, workspace_id=workspace_id, disposition_id=UUID(str(existing["disposition_id"])))

    eligibility, snapshot = _eligibility(db, workspace_id=workspace_id, archive_id=archive_id)
    if not eligibility["eligible_for_review"]:
        raise DispositionNotEligible("Disposition request blocked: " + ", ".join(eligibility["blockers"]))
    archive = _archive_context(db, workspace_id=workspace_id, archive_id=archive_id)
    adapter = _active_adapter(db, archive=archive)
    snapshot_json = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
    snapshot_hash = db.execute(text("""
        SELECT encode(sha256(convert_to(CAST(:snapshot AS jsonb)::text,'UTF8')),'hex')
    """), {"snapshot": snapshot_json}).scalar()
    disposition_id = uuid4()
    adapter_key = str(adapter["adapter_key"]) if adapter else None
    adapter_version = str(adapter["adapter_version"]) if adapter else None
    adapter_hash = str(adapter["contract_sha256"]).strip() if adapter else None
    try:
        inserted = db.execute(text("""
            INSERT INTO public.ttl_dg_dispositions_v2 (
              disposition_id,workspace_id,archive_id,record_type_code,source_relation,
              source_record_key_sha256,evaluation_id,evaluation_sha256,
              archive_manifest_artifact_id,archive_manifest_artifact_version,archive_manifest_sha256,
              adapter_key,adapter_version,adapter_contract_sha256,idempotency_key_sha256,
              eligibility_snapshot_json,eligibility_snapshot_sha256,request_reason_sha256,
              legal_basis_type,legal_basis_reference_sha256,approval_expires_at,
              requested_by_user_id,updated_by_user_id
            ) VALUES (
              :id,:w,:archive_id,:code,:relation,:record_key_hash,:evaluation_id,:evaluation_hash,
              :manifest_id,:manifest_version,:manifest_hash,:adapter_key,:adapter_version,:adapter_hash,
              :idem,CAST(:snapshot AS jsonb),:snapshot_hash,:reason_hash,:basis,:basis_ref_hash,
              clock_timestamp()+interval '7 days',:actor,:actor
            ) RETURNING *
        """), {
            "id": disposition_id, "w": workspace_id, "archive_id": archive_id,
            "code": archive["record_type_code"], "relation": archive["source_relation"],
            "record_key_hash": snapshot["source_record_key_sha256"],
            "evaluation_id": archive["evaluation_id"], "evaluation_hash": str(archive["evaluation_sha256"]).strip(),
            "manifest_id": archive["archive_manifest_artifact_id"],
            "manifest_version": archive["archive_manifest_artifact_version"],
            "manifest_hash": str(archive["archive_manifest_sha256"]).strip(),
            "adapter_key": adapter_key, "adapter_version": adapter_version, "adapter_hash": adapter_hash,
            "idem": idem_hash, "snapshot": snapshot_json, "snapshot_hash": snapshot_hash,
            "reason_hash": _hex_digest(reason), "basis": basis, "basis_ref_hash": _hex_digest(basis_ref),
            "actor": actor_user_id,
        }).mappings().one()
        _append_event(db, workspace_id=workspace_id, disposition_id=disposition_id,
                      actor_user_id=actor_user_id, event_type="REQUESTED", payload={
            "archive_id": str(archive_id), "eligibility_snapshot_sha256": str(snapshot_hash),
            "request_reason_sha256": _hex_digest(reason), "legal_basis_type": basis,
            "legal_basis_reference_sha256": _hex_digest(basis_ref),
            "executor_binding_available": adapter is not None,
        })
        db.commit()
        return get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise DispositionConflict("Disposition request violated a current database authority or idempotency guard.") from exc


def decide_disposition_request(
    db: Session, *, workspace_id: int, disposition_id: UUID,
    actor_user_id: int, decision: str, reason: str,
) -> dict[str, Any]:
    normalized = str(decision or "").strip().upper()
    detail = str(reason or "").strip()
    if normalized not in {"APPROVE", "REJECT"}:
        raise ValueError("decision must be APPROVE or REJECT.")
    if len(detail) < 5 or len(detail) > 1000:
        raise ValueError("decision reason must contain 5 to 1000 characters.")
    row = _get_row(db, workspace_id=workspace_id, disposition_id=disposition_id, lock=True)
    if row["status"] != "PENDING_APPROVAL":
        raise DispositionConflict("Only pending disposition requests can be decided.")
    if int(row["requested_by_user_id"]) == actor_user_id:
        raise DispositionConflict("Disposition decision must be independent of the requester.")
    if normalized == "APPROVE":
        archive = _archive_context(db, workspace_id=workspace_id, archive_id=UUID(str(row["archive_id"])))
        adapter = _active_adapter(db, archive=archive)
        if adapter is None or row["adapter_key"] is None:
            raise DispositionNotEligible("Approval is unavailable: no active, code-bound source disposition adapter is registered.")
        if (
            str(adapter["adapter_key"]) != str(row["adapter_key"])
            or str(adapter["adapter_version"]) != str(row["adapter_version"])
            or str(adapter["contract_sha256"]).strip() != str(row["adapter_contract_sha256"]).strip()
        ):
            raise DispositionNotEligible("Pinned disposition adapter no longer matches the active code binding.")
        eligibility, _snapshot = _eligibility(db, workspace_id=workspace_id, archive_id=UUID(str(row["archive_id"])))
        if not eligibility["eligible_for_review"]:
            raise DispositionNotEligible("Approval blocked by fresh eligibility checks: " + ", ".join(eligibility["blockers"]))
    new_status = "APPROVED" if normalized == "APPROVE" else "REJECTED"
    try:
        db.execute(text("""
            UPDATE public.ttl_dg_dispositions_v2
            SET status=:status,decided_by_user_id=:actor,decision_value=:decision,
                decision_reason_sha256=:reason_hash,decided_at=clock_timestamp(),
                updated_by_user_id=:actor,updated_at=clock_timestamp(),version=version+1
            WHERE workspace_id=:w AND disposition_id=:id
        """), {
            "status": new_status, "actor": actor_user_id, "decision": normalized,
            "reason_hash": _hex_digest(detail), "w": workspace_id, "id": disposition_id,
        })
        _append_event(db, workspace_id=workspace_id, disposition_id=disposition_id,
                      actor_user_id=actor_user_id, event_type=new_status,
                      payload={"decision": normalized, "decision_reason_sha256": _hex_digest(detail)})
        db.commit()
        return get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise DispositionConflict("Disposition decision was rejected by the current governance authority.") from exc


def cancel_disposition_request(
    db: Session, *, workspace_id: int, disposition_id: UUID, actor_user_id: int, reason: str,
) -> dict[str, Any]:
    detail = str(reason or "").strip()
    if len(detail) < 5 or len(detail) > 1000:
        raise ValueError("Cancellation reason must contain 5 to 1000 characters.")
    row = _get_row(db, workspace_id=workspace_id, disposition_id=disposition_id, lock=True)
    if row["status"] not in {"PENDING_APPROVAL", "APPROVED", "EXECUTION_BLOCKED", "REVALIDATION_REQUIRED"}:
        raise DispositionConflict("This disposition request is already in a terminal state.")
    allowed_actors = {int(row["requested_by_user_id"])}
    if row.get("decided_by_user_id") is not None:
        allowed_actors.add(int(row["decided_by_user_id"]))
    if actor_user_id not in allowed_actors:
        raise DispositionConflict("Cancellation must be performed by the requester or independent approver.")
    try:
        db.execute(text("""
            UPDATE public.ttl_dg_dispositions_v2
            SET status='CANCELLED',updated_by_user_id=:actor,
                updated_at=clock_timestamp(),version=version+1
            WHERE workspace_id=:w AND disposition_id=:id
        """), {"actor": actor_user_id, "w": workspace_id, "id": disposition_id})
        _append_event(db, workspace_id=workspace_id, disposition_id=disposition_id,
                      actor_user_id=actor_user_id, event_type="CANCELLED",
                      payload={"reason_sha256": _hex_digest(detail)})
        db.commit()
        return get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise DispositionConflict("Disposition cancellation was rejected by the current lifecycle guard.") from exc


def execute_disposition(
    db: Session, *, workspace_id: int, disposition_id: UUID, actor_user_id: int,
) -> dict[str, Any]:
    row = _get_row(db, workspace_id=workspace_id, disposition_id=disposition_id, lock=True)
    if row["status"] not in {"APPROVED", "EXECUTION_BLOCKED"}:
        raise DispositionConflict("Only an approved disposition can be executed.")
    if actor_user_id in {int(row["requested_by_user_id"]), int(row["decided_by_user_id"])}:
        raise DispositionConflict("Execution requires a third independent actor.")
    approved_until = row.get("approval_expires_at")
    if approved_until is not None and approved_until.tzinfo is None:
        approved_until = approved_until.replace(tzinfo=timezone.utc)
    if row["status"] == "APPROVED" and (approved_until is None or approved_until <= datetime.now(timezone.utc)):
        db.execute(text("""
            UPDATE public.ttl_dg_dispositions_v2
            SET status='REVALIDATION_REQUIRED',updated_by_user_id=:actor,
                updated_at=clock_timestamp(),version=version+1
            WHERE workspace_id=:w AND disposition_id=:id
        """), {"actor": actor_user_id, "w": workspace_id, "id": disposition_id})
        _append_event(db, workspace_id=workspace_id, disposition_id=disposition_id,
                      actor_user_id=actor_user_id, event_type="REVALIDATION_REQUIRED",
                      payload={"blocker": "APPROVAL_EXPIRED", "source_mutation_performed": False})
        db.commit()
        return {
            **get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id),
            "execution_enabled": False,
            "execution_blocker": "APPROVAL_EXPIRED",
            "source_mutation_performed": False,
        }
    if row["status"] == "EXECUTION_BLOCKED":
        return {
            **get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id),
            "execution_enabled": False,
            "execution_blocker": "NO_COMPILED_SOURCE_DISPOSITION_ADAPTER",
            "source_mutation_performed": False,
            "reused_blocked_attempt": True,
        }
    fresh = _eligibility(db, workspace_id=workspace_id, archive_id=UUID(str(row["archive_id"])))[0]
    if not fresh["eligible_for_review"]:
        db.execute(text("""
            UPDATE public.ttl_dg_dispositions_v2
            SET status='REVALIDATION_REQUIRED',updated_by_user_id=:actor,
                updated_at=clock_timestamp(),version=version+1
            WHERE workspace_id=:w AND disposition_id=:id
        """), {"actor": actor_user_id, "w": workspace_id, "id": disposition_id})
        _append_event(db, workspace_id=workspace_id, disposition_id=disposition_id,
                      actor_user_id=actor_user_id, event_type="REVALIDATION_REQUIRED",
                      payload={"blockers": fresh["blockers"], "source_mutation_performed": False})
        db.commit()
        return {
            **get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id),
            "execution_enabled": False,
            "execution_blocker": "ELIGIBILITY_CHANGED",
            "blockers": fresh["blockers"],
            "source_mutation_performed": False,
        }
    # No compiled deletion adapters are shipped in DG-10. Do not attempt
    # SQL DELETE, object-store DELETE, or a generic dynamic relation operation.
    # Record the independently observed block and preserve the signed source.
    reason = "NO_COMPILED_SOURCE_DISPOSITION_ADAPTER"
    try:
        db.execute(text("""
            UPDATE public.ttl_dg_dispositions_v2
            SET status='EXECUTION_BLOCKED',updated_by_user_id=:actor,
                updated_at=clock_timestamp(),version=version+1
            WHERE workspace_id=:w AND disposition_id=:id
        """), {"actor": actor_user_id, "w": workspace_id, "id": disposition_id})
        _append_event(db, workspace_id=workspace_id, disposition_id=disposition_id,
                      actor_user_id=actor_user_id, event_type="EXECUTION_BLOCKED",
                      payload={"reason_code": reason, "source_mutation_performed": False})
        db.commit()
        return {
            **get_disposition(db, workspace_id=workspace_id, disposition_id=disposition_id),
            "execution_enabled": False,
            "execution_blocker": reason,
            "source_mutation_performed": False,
        }
    except SQLAlchemyError as exc:
        db.rollback()
        raise DispositionConflict("Execution attempt could not be durably recorded.") from exc


__all__ = [
    "DispositionNotFound","DispositionConflict","DispositionNotEligible",
    "assess_disposition_eligibility","create_disposition_request","list_dispositions",
    "get_disposition","decide_disposition_request","cancel_disposition_request","execute_disposition",
]
