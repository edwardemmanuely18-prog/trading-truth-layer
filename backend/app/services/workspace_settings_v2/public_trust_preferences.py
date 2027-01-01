"""Workspace-scoped Public Trust preference lookups used as PTL action ceilings."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.workspace_preferences import WorkspacePreferences


PUBLIC_TRUST_PREFERENCE_DEFAULTS: dict[str, bool] = {
    "public_profile_publication_enabled": False,
    "public_report_publication_enabled": False,
    "recipient_file_distribution_enabled": False,
    "public_artifact_verification_enabled": False,
}


def get_workspace_public_trust_preference_values(
    db: Session, *, workspace_id: int
) -> dict[str, bool]:
    row = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace_id)
        .first()
    )
    return {
        key: bool(getattr(row, "ptl_" + key, default)) if row is not None else default
        for key, default in PUBLIC_TRUST_PREFERENCE_DEFAULTS.items()
    }


def workspace_public_trust_preference_enabled(
    db: Session, *, workspace_id: int, preference: str
) -> bool:
    values = get_workspace_public_trust_preference_values(db, workspace_id=workspace_id)
    if preference not in values:
        raise ValueError(f"Unknown Public Trust preference: {preference}.")
    return values[preference]
