"""API dependencies for workspace-scoped Artifact Integrity V2 database access."""
from __future__ import annotations

from typing import Iterator

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import V2WorkspaceAuthorization, get_v2_workspace_authorization
from app.core.db import get_db
from app.core.rls_context import attach_verified_workspace_rls_context
from app.services.artifact_integrity_v2.database import (
    ArtifactIntegrityDatabaseUnavailable,
    close_artifact_integrity_session,
    get_artifact_integrity_session,
)


def get_artifact_integrity_db(
    workspace_id: int,
    authorization: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
    production_db: Session = Depends(get_db),
) -> Iterator[Session]:
    """Yield AIV2 DB Session only after canonical Production authorization.

    FastAPI dependency caching ensures the authorization dependency and route
    policy share the same Production Session. The verified RLS helper transfers
    only the exact internal user/workspace pair to this independent session.
    """
    if authorization.workspace_id != workspace_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "artifact_integrity_workspace_scope_mismatch", "message": "The authorized workspace does not match the requested workspace."},
        )
    try:
        integrity_db = get_artifact_integrity_session()
    except ArtifactIntegrityDatabaseUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "artifact_integrity_database_unavailable", "message": "The Artifact Integrity V2 database is not available."},
        ) from exc

    try:
        try:
            attach_verified_workspace_rls_context(
                production_db,
                integrity_db,
                workspace_id=authorization.workspace_id,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=403,
                detail={"code": "artifact_integrity_workspace_context_unavailable", "message": "A verified workspace context is required."},
            ) from exc
        yield integrity_db
    finally:
        close_artifact_integrity_session(integrity_db)


__all__ = ["get_artifact_integrity_db"]
