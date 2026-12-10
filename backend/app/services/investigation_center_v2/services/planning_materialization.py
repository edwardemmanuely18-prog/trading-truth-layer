from __future__ import annotations

import json
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.contracts.referral import payload_hash
from app.services.investigation_center_v2.events.case_event_handlers import append_event


class ScopeQuestionMaterializationError(ValueError):
    """The approved scope cannot be safely projected into the question register."""


def materialize_scope_questions(
    db,
    *,
    workspace_id: int,
    investigation_id: str,
    scope: Mapping[str, Any],
    actor_id: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Idempotently materialize exact approved-scope questions into IIS question records.

    The scope is authoritative. Question wording is copied verbatim; only administrative
    metadata (question code, UUID, timestamps and provenance hash) is generated here.
    Existing rows for the exact scope version are reused and never rewritten.
    """
    payload = scope.get("scope_payload_json")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError) as exc:
            raise ScopeQuestionMaterializationError("Approved scope payload is not valid JSON") from exc
    if not isinstance(payload, Mapping):
        raise ScopeQuestionMaterializationError("Approved scope payload is unavailable")

    raw_questions = payload.get("questions")
    if not isinstance(raw_questions, list) or not raw_questions:
        raise ScopeQuestionMaterializationError("Approved scope must contain at least one investigative question")
    questions: list[str] = []
    for item in raw_questions:
        question = str(item or "").strip()
        if len(question) < 10:
            raise ScopeQuestionMaterializationError("Every approved-scope question must contain at least 10 characters")
        if question not in questions:
            questions.append(question)
    if not questions:
        raise ScopeQuestionMaterializationError("Approved scope contains no materializable questions")

    objective = str(payload.get("objective") or "").strip()
    if len(objective) < 8:
        raise ScopeQuestionMaterializationError("Approved scope objective is too short to populate question objectives")

    scope_version_id = str(scope.get("scope_version_id") or "").strip()
    mandate_id = str(scope.get("mandate_id") or "").strip()
    mandate_version = int(scope.get("mandate_version") or 0)
    if not scope_version_id or not mandate_id or mandate_version < 1:
        raise ScopeQuestionMaterializationError("Approved scope is missing its mandate or version identity")

    existing_rows = db.execute(text("""
        SELECT question_id, question_code, question_text, record_status
        FROM ttl_iis_questions_v2
        WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
          AND scope_version_id=:scope_version_id
        ORDER BY created_at, question_code
        FOR UPDATE
    """), {
        "workspace_id": workspace_id,
        "investigation_id": investigation_id,
        "scope_version_id": scope_version_id,
    }).mappings().all()
    existing_by_text: dict[str, dict[str, Any]] = {}
    used_codes = {str(row.get("question_code") or "").upper() for row in existing_rows}
    for row in existing_rows:
        question_text = str(row.get("question_text") or "")
        if question_text in existing_by_text:
            raise ScopeQuestionMaterializationError(
                "Multiple question records already represent the same approved-scope question; resolve the duplicate records before materialization"
            )
        existing_by_text[question_text] = dict(row)

    materialized: list[dict[str, Any]] = []
    created: list[dict[str, Any]] = []
    next_number = 1
    for question_text in questions:
        existing = existing_by_text.get(question_text)
        if existing:
            materialized.append({
                "question_id": str(existing["question_id"]),
                "question_code": str(existing["question_code"]),
                "record_status": str(existing.get("record_status") or "ACTIVE"),
                "question_text": question_text,
                "created": False,
            })
            continue

        while True:
            question_code = f"Q-{next_number:03d}"
            next_number += 1
            if question_code not in used_codes:
                used_codes.add(question_code)
                break

        question_id = f"iis-question:{uuid4()}"
        source_record = {
            "source": "APPROVED_SCOPE",
            "scope_version_id": scope_version_id,
            "question_code": question_code,
            "question_text": question_text,
            "objective": objective,
        }
        record_hash = payload_hash(source_record)
        db.execute(text("""
            INSERT INTO ttl_iis_questions_v2
                (question_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 scope_version_id, question_code, question_text, objective, criteria_json,
                 assumptions_json, exclusions_json, record_status, record_hash,
                 created_by_user_id, created_at)
            VALUES (:question_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                    :scope_version_id, :question_code, :question_text, :objective,
                    CAST('[]' AS JSONB), CAST('[]' AS JSONB), CAST('[]' AS JSONB),
                    'ACTIVE', :record_hash, :actor_id, NOW())
        """), {
            "question_id": question_id,
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "mandate_id": mandate_id,
            "mandate_version": mandate_version,
            "scope_version_id": scope_version_id,
            "question_code": question_code,
            "question_text": question_text,
            "objective": objective,
            "record_hash": record_hash,
            "actor_id": str(actor_id),
        })
        created_item = {
            "question_id": question_id,
            "question_code": question_code,
            "record_status": "ACTIVE",
            "question_text": question_text,
            "created": True,
        }
        materialized.append(created_item)
        created.append(created_item)

    event = None
    if created:
        event = append_event(
            db,
            workspace_id=workspace_id,
            aggregate_type="CASE",
            aggregate_id=investigation_id,
            investigation_id=investigation_id,
            event_type="INVESTIGATION_SCOPE_QUESTIONS_MATERIALIZED",
            payload={
                "scope_version_id": scope_version_id,
                "scope_version_number": int(scope.get("version_number") or 0),
                "source_scope_hash": str(scope.get("scope_hash") or ""),
                "created_count": len(created),
                "question_count": len(materialized),
                "questions": [{"question_id": item["question_id"], "question_code": item["question_code"]} for item in created],
            },
            actor_id=str(actor_id),
            correlation_id=correlation_id,
            causation_id=scope_version_id,
        )

    return {
        "scope_version_id": scope_version_id,
        "question_count": len(materialized),
        "created_count": len(created),
        "existing_count": len(materialized) - len(created),
        "questions": materialized,
        "event": event,
    }


__all__ = ["ScopeQuestionMaterializationError", "materialize_scope_questions"]
