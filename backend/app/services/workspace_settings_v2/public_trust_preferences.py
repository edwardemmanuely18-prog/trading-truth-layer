"""Product-wide, workspace-scoped Public Trust & Verification preferences."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import SessionLocal

from app.models.audit_event import AuditEvent
from app.models.workspace import Workspace
from app.models.workspace_public_trust_preferences_v2 import WorkspacePublicTrustPreferencesV2
from app.services.audit_service import log_audit_event


PUBLIC_TRUST_PREFERENCE_FIELDS = (
    "public_profile_publication",
    "public_reports_and_certificates",
    "registered_recipient_file_distribution",
    "public_artifact_verification",
)


class WorkspacePublicTrustSettingsNotFound(LookupError):
    pass


class WorkspacePublicTrustSettingsConflict(RuntimeError):
    pass


class WorkspacePublicTrustPreferenceDisabled(PermissionError):
    pass


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def serialize_public_trust_preferences(
    row: WorkspacePublicTrustPreferencesV2 | None,
    *,
    workspace_id: int,
    can_manage: bool,
) -> dict[str, Any]:
    """Return explicit false defaults when no preference row exists."""
    return {
        "workspace_id": int(workspace_id),
        **{
            field: bool(getattr(row, field, False)) if row is not None else False
            for field in PUBLIC_TRUST_PREFERENCE_FIELDS
        },
        "version": int(row.version) if row is not None else 0,
        "updated_at": _iso(row.updated_at) if row is not None else None,
        "updated_by_user_id": int(row.updated_by_user_id) if row is not None and row.updated_by_user_id is not None else None,
        "can_manage": bool(can_manage),
    }


def _load_preference_row(db: Session, *, workspace_id: int, lock: bool = False):
    query = db.query(WorkspacePublicTrustPreferencesV2).filter(
        WorkspacePublicTrustPreferencesV2.workspace_id == int(workspace_id)
    )
    if lock and hasattr(query, "with_for_update"):
        query = query.with_for_update()
    return query.one_or_none()


def get_workspace_public_trust_preferences(
    db: Session,
    *,
    workspace_id: int,
    can_manage: bool,
) -> dict[str, Any]:
    workspace = db.query(Workspace).filter(Workspace.id == int(workspace_id)).first()
    if workspace is None:
        raise WorkspacePublicTrustSettingsNotFound("Workspace not found.")
    return serialize_public_trust_preferences(
        _load_preference_row(db, workspace_id=workspace_id),
        workspace_id=workspace_id,
        can_manage=can_manage,
    )


def workspace_public_trust_preference_enabled(
    db: Session,
    *,
    workspace_id: int,
    preference: str,
) -> bool:
    """Read one preference under the workspace RLS context; missing rows fail closed.

    The workspace ID must come from an already-authorized workspace request or
    from a server-verified public proof/report record, never from an untrusted
    cross-workspace lookup.
    """
    if preference not in PUBLIC_TRUST_PREFERENCE_FIELDS:
        raise ValueError("Unknown Public Trust & Verification preference.")
    db.execute(
        text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
        {"workspace_id": str(int(workspace_id))},
    )
    row = _load_preference_row(db, workspace_id=workspace_id)
    return bool(getattr(row, preference, False)) if row is not None else False


def workspace_public_trust_preference_enabled_isolated(
    *,
    workspace_id: int,
    preference: str,
) -> bool:
    """Read a public gate in its own transaction/session.

    Public UCS verification has already installed an exact claim-scoped RLS
    context on its canonical session. Do not widen that context for settings.
    """
    preference_db = SessionLocal()
    try:
        return workspace_public_trust_preference_enabled(
            preference_db,
            workspace_id=workspace_id,
            preference=preference,
        )
    finally:
        try:
            preference_db.rollback()
        finally:
            preference_db.close()


def require_workspace_public_trust_preference(
    db: Session,
    *,
    workspace_id: int,
    preference: str,
) -> None:
    if not workspace_public_trust_preference_enabled(
        db, workspace_id=workspace_id, preference=preference
    ):
        raise WorkspacePublicTrustPreferenceDisabled(
            f"The workspace Public Trust & Verification preference '{preference}' is disabled."
        )


def update_workspace_public_trust_preferences(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_version: int,
    updates: dict[str, bool],
    change_reason: str,
    can_manage: bool = True,
) -> dict[str, Any]:
    """Persist an allow-listed preference set and immutable audit evidence atomically."""
    reason = str(change_reason or "").strip()
    if len(reason) < 5 or len(reason) > 500:
        raise ValueError("A substantive change reason of 5–500 characters is required.")
    if not isinstance(updates, dict) or not updates:
        raise ValueError("At least one Public Trust & Verification preference must be supplied.")
    unknown = set(updates) - set(PUBLIC_TRUST_PREFERENCE_FIELDS)
    if unknown:
        raise ValueError("Unsupported Public Trust & Verification preference(s): " + ", ".join(sorted(unknown)))
    if any(type(value) is not bool for value in updates.values()):
        raise ValueError("Public Trust & Verification preferences must be boolean values.")

    workspace_query = db.query(Workspace).filter(Workspace.id == int(workspace_id))
    if hasattr(workspace_query, "with_for_update"):
        workspace_query = workspace_query.with_for_update()
    workspace = workspace_query.first()
    if workspace is None:
        raise WorkspacePublicTrustSettingsNotFound("Workspace not found.")

    row = _load_preference_row(db, workspace_id=workspace_id, lock=True)
    current_version = int(row.version) if row is not None else 0
    if isinstance(expected_version, bool) or int(expected_version) != current_version:
        raise WorkspacePublicTrustSettingsConflict(
            "Public Trust & Verification settings changed after they were loaded. Refresh and retry."
        )

    previous = {
        field: bool(getattr(row, field, False)) if row is not None else False
        for field in PUBLIC_TRUST_PREFERENCE_FIELDS
    }
    next_values = dict(previous)
    next_values.update(updates)
    changed_fields = [field for field in PUBLIC_TRUST_PREFERENCE_FIELDS if next_values[field] != previous[field]]
    if not changed_fields:
        return serialize_public_trust_preferences(row, workspace_id=workspace_id, can_manage=can_manage)

    now = datetime.now(timezone.utc)
    try:
        if row is None:
            row = WorkspacePublicTrustPreferencesV2(
                workspace_id=int(workspace_id),
                **next_values,
                version=1,
                updated_by_user_id=int(actor_user_id),
                created_at=now,
                updated_at=now,
            )
            db.add(row)
        else:
            for field in changed_fields:
                setattr(row, field, next_values[field])
            row.version = current_version + 1
            row.updated_by_user_id = int(actor_user_id)
            row.updated_at = now
        db.flush()

        log_audit_event(
            db,
            event_type="workspace.settings.public_trust.updated",
            entity_type="workspace",
            entity_id=str(workspace_id),
            actor_id=str(actor_user_id),
            workspace_id=str(workspace_id),
            old_state=previous,
            new_state=next_values,
            metadata={
                "settings_version": "2.0",
                "configuration_group": "public_trust_preferences",
                "change_reason": reason,
                "changed_fields": sorted(changed_fields),
                "workspace_wide_publication_gate_only": True,
            },
            commit=False,
        )
        response = serialize_public_trust_preferences(
            row, workspace_id=workspace_id, can_manage=can_manage
        )
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise
