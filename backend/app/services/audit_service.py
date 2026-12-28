"""Transactional audit-event writer with strict provenance and value sanitization.

Audit records are evidence, not a general-purpose diagnostic sink. The shared
model-boundary sanitizer protects both normal service writes and direct ORM
inserts. Ambiguous NULL-workspace records are refused.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.audit_sanitization import sanitize_audit_text, sanitize_audit_value
from app.models.audit_event import AuditEvent


# Kept as private compatibility helpers for existing focused tests/callers.
_sanitize_text = sanitize_audit_text


def _sanitize_value(value: Any, *, key: str | None = None) -> Any:
    if key is not None:
        return sanitize_audit_value({key: value})[key]
    return sanitize_audit_value(value)


def _safe_json(value: Optional[Any]) -> Optional[str]:
    if value is None:
        return None
    sanitized = sanitize_audit_value(value)
    try:
        return json.dumps(sanitized, default=str, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return sanitize_audit_text(str(sanitized))


def _resolve_provenance_scope(workspace_id: Optional[str], provenance_scope: Optional[str]) -> str:
    normalized_workspace = str(workspace_id).strip() if workspace_id is not None else ""
    scope = str(provenance_scope or ("WORKSPACE" if normalized_workspace else "")).strip().upper()
    if scope not in {"WORKSPACE", "PLATFORM"}:
        raise ValueError(
            "provenance_scope must be WORKSPACE or PLATFORM; "
            "NULL-workspace events require explicit PLATFORM provenance"
        )
    if scope == "WORKSPACE" and not normalized_workspace:
        raise ValueError("WORKSPACE provenance requires a non-empty workspace_id")
    if scope == "PLATFORM" and normalized_workspace:
        raise ValueError("PLATFORM provenance requires workspace_id to be NULL")
    if normalized_workspace and not re.fullmatch(r"[1-9][0-9]*", normalized_workspace):
        raise ValueError("workspace_id must be a positive numeric identifier")
    return scope


def log_audit_event(
    db: Session,
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    actor_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    provenance_scope: Optional[str] = None,
    old_state: Optional[Any] = None,
    new_state: Optional[Any] = None,
    metadata: Optional[Any] = None,
    commit: bool = True,
) -> AuditEvent:
    """Append an audit event, rejecting ambiguous or inconsistent provenance.

    A non-empty workspace ID defaults to WORKSPACE. A NULL workspace must be
    explicitly identified as PLATFORM. LEGACY_UNCLASSIFIED is migration-only
    and cannot be emitted by application code.
    """
    if not str(event_type or "").strip():
        raise ValueError("event_type is required")
    if not str(entity_type or "").strip():
        raise ValueError("entity_type is required")
    if entity_id is None or not str(entity_id).strip():
        raise ValueError("entity_id is required")

    scope = _resolve_provenance_scope(workspace_id, provenance_scope)
    event = AuditEvent(
        event_type=sanitize_audit_text(str(event_type).strip()),
        entity_type=sanitize_audit_text(str(entity_type).strip()),
        entity_id=sanitize_audit_text(str(entity_id)),
        actor_id=sanitize_audit_text(str(actor_id)) if actor_id is not None else None,
        workspace_id=str(workspace_id).strip() if workspace_id is not None else None,
        provenance_scope=scope,
        old_state=_safe_json(old_state),
        new_state=_safe_json(new_state),
        metadata_json=_safe_json(metadata),
    )
    db.add(event)
    db.flush()

    if commit:
        db.commit()
        db.refresh(event)

    return event



def log_audit_event_without_returning(
    db: Session,
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    actor_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    provenance_scope: Optional[str] = None,
    old_state: Optional[Any] = None,
    new_state: Optional[Any] = None,
    metadata: Optional[Any] = None,
    commit: bool = True,
) -> None:
    """Append an audit row without requiring SELECT visibility for INSERT RETURNING.

    Use this for narrowly scoped RLS-protected audit inserts where the runtime
    role is intentionally not allowed to read the inserted row. The insert
    keeps the same provenance validation and shared sanitizer as log_audit_event
    but uses parameterized SQL with no RETURNING clause.
    """
    if not str(event_type or "").strip():
        raise ValueError("event_type is required")
    if not str(entity_type or "").strip():
        raise ValueError("entity_type is required")
    if entity_id is None or not str(entity_id).strip():
        raise ValueError("entity_id is required")

    scope = _resolve_provenance_scope(workspace_id, provenance_scope)
    parameters = {
        "event_type": sanitize_audit_text(str(event_type).strip()),
        "entity_type": sanitize_audit_text(str(entity_type).strip()),
        "entity_id": sanitize_audit_text(str(entity_id)),
        "actor_id": sanitize_audit_text(str(actor_id)) if actor_id is not None else None,
        "workspace_id": str(workspace_id).strip() if workspace_id is not None else None,
        "provenance_scope": scope,
        "old_state": _safe_json(old_state),
        "new_state": _safe_json(new_state),
        "metadata_json": _safe_json(metadata),
    }
    db.execute(
        text(
            """
            INSERT INTO public.audit_events (
                event_type,
                entity_type,
                entity_id,
                actor_id,
                workspace_id,
                provenance_scope,
                old_state,
                new_state,
                metadata_json
            )
            VALUES (
                :event_type,
                :entity_type,
                :entity_id,
                :actor_id,
                :workspace_id,
                :provenance_scope,
                :old_state,
                :new_state,
                :metadata_json
            )
            """
        ),
        parameters,
    )
    if commit:
        db.commit()
