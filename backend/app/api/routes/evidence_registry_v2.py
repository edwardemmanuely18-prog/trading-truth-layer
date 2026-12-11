"""
Trading Truth Layer (TTL)

V2 Evidence Registry API

Read-only API for the institutional V2 Evidence Registry.
"""

from __future__ import annotations


from app.api.workspace_rls_scope import with_workspace_rls_context
from app.api.authorization_v2_deps import require_v2_domain_access
from app.api.evidence_registry_entitlement import (
    has_advanced_lineage_access,
    require_registry_core_access,
)
from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException, Query

from app.api.deps import (
    get_current_user,
    require_workspace_member,
)
from app.core.db import get_db
from app.models.user import User
from app.services.evidence_registry_v2_service import (
    get_v2_evidence_record,
    get_v2_evidence_registry_page,
    get_v2_evidence_packages_page,
    get_v2_evidence_registry_summary,
    search_v2_evidence_registry_page,
)
from app.services.data_governance_v2.record_path import (
    resolve_workspace_record_path,
)

from sqlalchemy.orm import Session


def _require_workspace_member_scope(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    require_workspace_member(workspace_id, current_user, db)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/evidence-registry/v2",
    tags=["V2 Evidence Registry"],
    dependencies=[
        Depends(_require_workspace_member_scope),
        Depends(require_v2_domain_access("evidence_registry", "read_only")),
        Depends(require_registry_core_access),
    ],
)


def _authorize_workspace(
    workspace_id: int,
    db: Session,
    current_user: User,
) -> None:
    require_workspace_member(
        workspace_id,
        current_user,
        db,
    )


def _evidence_registry_governance_context(
    db: Session,
    workspace_id: int,
) -> dict:
    """Resolve REGISTERED_EVIDENCE classification metadata for this workspace.

    The caller has already passed the route membership/capability dependencies
    and the existing workspace RLS context decorator. This is descriptive
    metadata only; it does not gate reads or activate source adapters.
    """
    return resolve_workspace_record_path(
        db,
        workspace_id=workspace_id,
        record_type_code="REGISTERED_EVIDENCE",
    )


# ------------------------------------------------------------------
# Registry
# ------------------------------------------------------------------

@router.get(
    "",
    summary="V2 Evidence Registry",
)
@with_workspace_rls_context
def evidence_registry_v2(
    workspace_id: int,
    page: int = 1,
    page_size: int = 50,
    evidence_type: str | None = Query(default=None, max_length=128),
    evidence_types: str | None = Query(default=None, max_length=512),
    provider_name: str | None = Query(default=None, max_length=256),
    lifecycle: str | None = Query(default=None, max_length=64),
    evidence_class: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    parsed_evidence_types = (
        [
            value.strip().upper()
            for value in evidence_types.split(",")
            if value.strip()
        ]
        if evidence_types
        else None
    )

    result = get_v2_evidence_registry_page(
        workspace_id,
        page=page,
        page_size=page_size,
        evidence_type=evidence_type,
        evidence_types=parsed_evidence_types,
        provider_name=provider_name,
        lifecycle=lifecycle,
        evidence_class=evidence_class,
        include_advanced_lineage=has_advanced_lineage_access(
            db,
            workspace_id=workspace_id,
        ),
    )
    result["data_governance"] = _evidence_registry_governance_context(
        db, workspace_id
    )
    return result


@router.get(
    "/packages",
    summary="V2 Evidence Package Registry",
)
@with_workspace_rls_context
def evidence_packages_v2(
    workspace_id: int,
    page: int = 1,
    page_size: int = 25,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    return get_v2_evidence_packages_page(
        workspace_id,
        page=page,
        page_size=page_size,
    )


# ------------------------------------------------------------------
# Summary
# ------------------------------------------------------------------

@router.get(
    "/summary",
    summary="V2 Evidence Registry Summary",
)
@with_workspace_rls_context
def evidence_registry_v2_summary(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    result = get_v2_evidence_registry_summary(
        workspace_id,
    )
    result["data_governance"] = _evidence_registry_governance_context(
        db, workspace_id
    )
    return result


# ------------------------------------------------------------------
# Search
# ------------------------------------------------------------------

@router.get(
    "/search",
    summary="Search V2 Evidence Registry",
)
@with_workspace_rls_context
def evidence_registry_v2_search(
    workspace_id: int,
    query: str = Query(default="", max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=50),
    evidence_type: str | None = Query(default=None, max_length=128),
    provider_name: str | None = Query(default=None, max_length=256),
    lifecycle: str | None = Query(default=None, max_length=64),
    evidence_class: str | None = Query(default=None, max_length=64),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    result = search_v2_evidence_registry_page(
        workspace_id,
        query,
        page=page,
        page_size=page_size,
        evidence_type=evidence_type,
        provider_name=provider_name,
        lifecycle=lifecycle,
        evidence_class=evidence_class,
        include_advanced_lineage=has_advanced_lineage_access(
            db,
            workspace_id=workspace_id,
        ),
    )
    result["data_governance"] = _evidence_registry_governance_context(db, workspace_id)
    return result


# ------------------------------------------------------------------
# Single record
# ------------------------------------------------------------------

@router.get(
    "/{canonical_evidence_id}",
    summary="Get V2 Evidence Registry Record",
)
@with_workspace_rls_context
def evidence_registry_v2_record(
    workspace_id: int,
    canonical_evidence_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorize_workspace(
        workspace_id,
        db,
        current_user,
    )

    advanced_lineage_available = has_advanced_lineage_access(
        db,
        workspace_id=workspace_id,
    )
    record = get_v2_evidence_record(
        workspace_id,
        canonical_evidence_id,
        include_advanced_lineage=advanced_lineage_available,
    )

    if record is None:
        raise HTTPException(
            status_code=404,
            detail="V2 evidence record not found.",
        )

    record["advanced_lineage_available"] = advanced_lineage_available
    record["data_governance"] = _evidence_registry_governance_context(
        db, workspace_id
    )
    return record
