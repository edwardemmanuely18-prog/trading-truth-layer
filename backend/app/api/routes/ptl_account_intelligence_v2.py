from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import require_v2_capability_and_optional_entitlement, require_v2_optional_mapped_entitlement
from app.api.deps import get_ucs_service
from app.api.route_policy_dependencies import require_route_policy
from app.api.workspace_rls_scope import with_workspace_rls_context
from app.core.db import get_db
from app.models.public_trust_layer_v2 import PTLSubjectV2
from app.services.authorization_v2.capabilities import CLAIMS_READ
from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountSourceBindingModel,
)
from app.services.public_trust_layer_v2.account_intelligence import (
    ACCOUNT_PILLARS,
    account_pillar_numbers_for_claim_type,
    canonical_account_pillars,
    classify_account_claim_scope,
    safe_account_claim_projection,
)

router = APIRouter(
    prefix="/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/account-intelligence",
    tags=["PTL Account Intelligence"],
)

_PTL_SUBJECT_READ = require_route_policy("ptl.subjects.read")
_PTL_PROFILE_PAGE_KEY = "feature.public_trust.page.fund_institution_strategy_profile.access"
_PTL_PROFILE_PAGE = require_v2_optional_mapped_entitlement(
    _PTL_PROFILE_PAGE_KEY,
    *PTL_ENTITLEMENT_RESOURCE_MAPPINGS[_PTL_PROFILE_PAGE_KEY],
)
_CLAIMS_READ = require_v2_capability_and_optional_entitlement(
    CLAIMS_READ,
    "feature.claim_operations.access",
)
_MAX_ACCOUNT_CLAIM_CANDIDATES = 1000


def _active_account_subject(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID,
) -> tuple[PTLSubjectV2, WorkspaceAccountModel]:
    subject = (
        db.query(PTLSubjectV2)
        .filter(
            PTLSubjectV2.workspace_id == workspace_id,
            PTLSubjectV2.subject_id == subject_id,
        )
        .first()
    )
    if subject is None:
        raise HTTPException(status_code=404, detail={"code": "ptl_subject_not_found"})
    if str(subject.subject_type).upper() != "ACCOUNT":
        raise HTTPException(status_code=422, detail={"code": "account_intelligence_requires_account_subject"})
    if str(subject.profile_status).upper() != "ACTIVE":
        raise HTTPException(status_code=409, detail={"code": "account_profile_not_active"})
    canonical_id = str(subject.workspace_account_id or "").strip()
    if not canonical_id:
        raise HTTPException(status_code=409, detail={"code": "canonical_account_identity_not_linked"})

    account = (
        db.query(WorkspaceAccountModel)
        .filter(
            WorkspaceAccountModel.workspace_id == workspace_id,
            WorkspaceAccountModel.workspace_account_id == canonical_id,
        )
        .first()
    )
    if account is None:
        raise HTTPException(status_code=409, detail={"code": "canonical_account_identity_unavailable"})
    return subject, account


def _masked_account_reference(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if len(raw) <= 4:
        return "••••"
    return f"••••{raw[-4:]}"


@router.get("/claims")
@with_workspace_rls_context
def get_account_subject_claims(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    ucs: Any = Depends(get_ucs_service),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
    _claims_access: Any = Depends(_CLAIMS_READ),
) -> dict[str, Any]:
    """Project exact Account-scoped canonical claim versions without mutation."""
    subject, account = _active_account_subject(
        db,
        workspace_id=workspace_id,
        subject_id=subject_id,
    )
    canonical_account_id = str(account.workspace_account_id)
    native_account_id = str(account.provider_account_id or "").strip() or None

    # Legacy native identifiers are resolvable only when unique within this
    # workspace, across provider and environment identities.
    native_id_is_unique = True
    if native_account_id:
        native_matches = (
            db.query(WorkspaceAccountModel.workspace_account_id)
            .filter(
                WorkspaceAccountModel.workspace_id == workspace_id,
                WorkspaceAccountModel.provider_account_id == native_account_id,
            )
            .limit(2)
            .all()
        )
        native_id_is_unique = len(native_matches) == 1 and str(native_matches[0][0]) == canonical_account_id

    active_binding_count = (
        db.query(WorkspaceAccountSourceBindingModel.binding_id)
        .filter(
            WorkspaceAccountSourceBindingModel.workspace_id == workspace_id,
            WorkspaceAccountSourceBindingModel.workspace_account_id == canonical_account_id,
            WorkspaceAccountSourceBindingModel.state == "ACTIVE",
        )
        .count()
    )

    try:
        claims, claims_truncated = ucs.list_claims_for_account_scope(
            workspace_id=workspace_id,
            workspace_account_id=canonical_account_id,
            native_account_id=native_account_id,
            limit=_MAX_ACCOUNT_CLAIM_CANDIDATES,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "account_claim_inventory_unavailable",
                "message": "The canonical Account-scoped Claim Operations projection is temporarily unavailable.",
            },
        ) from exc

    direct_by_pillar: dict[int, list[dict[str, Any]]] = defaultdict(list)
    contextual_by_pillar: dict[int, list[dict[str, Any]]] = defaultdict(list)
    direct_versions: set[tuple[int, int]] = set()
    contextual_versions: set[tuple[int, int]] = set()

    for claim in claims:
        identity = claim.specification.identity
        if int(getattr(identity, "workspace_id", 0) or 0) != workspace_id:
            continue

        attribution = classify_account_claim_scope(
            claim,
            workspace_account_id=canonical_account_id,
            native_account_id=native_account_id,
            native_account_id_is_unique=native_id_is_unique,
        )
        if attribution is None:
            continue

        pillar_numbers = account_pillar_numbers_for_claim_type(
            claim.specification.claim_type
        )
        if not pillar_numbers:
            continue

        is_direct = attribution in {
            "DIRECT_ACCOUNT_SCOPE",
            "DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE",
        }
        projection_target = direct_by_pillar if is_direct else contextual_by_pillar
        for pillar_number in pillar_numbers:
            projected = safe_account_claim_projection(
                claim,
                attribution=attribution,
                account_pillar_number=pillar_number,
            )
            projection_target[pillar_number].append(projected)

        claim_id = identity.claim_id
        version_number = identity.version_number
        if isinstance(claim_id, int) and claim_id > 0 and isinstance(version_number, int) and version_number > 0:
            (direct_versions if is_direct else contextual_versions).add((claim_id, version_number))

    for grouped in (direct_by_pillar, contextual_by_pillar):
        for rows in grouped.values():
            rows.sort(
                key=lambda row: (
                    row.get("claim_number") or 0,
                    row.get("version_number") or 0,
                    row.get("claim_id") or 0,
                )
            )

    pillars = canonical_account_pillars(direct_by_pillar, contextual_by_pillar)
    generated_at = datetime.now(timezone.utc).isoformat()
    availability = "AVAILABLE" if direct_versions else "NO_DIRECT_MATCHING_RECORDS"

    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "subject_type": "ACCOUNT",
        "account": {
            "workspace_account_id": canonical_account_id,
            "provider_id": account.provider_id,
            "provider_name": account.provider_name,
            "platform": account.platform,
            "environment": account.environment,
            "account_type": account.account_type,
            "currency": account.currency,
            "identity_state": account.identity_state,
            "provider_account_reference_masked": _masked_account_reference(native_account_id),
            "source_binding_count": int(active_binding_count),
        },
        "availability": availability,
        "total_direct_mapped_claim_versions": len(direct_versions),
        "total_contextual_claim_versions": len(contextual_versions),
        "pillar_count": 12,
        "pillars": pillars,
        "trust_intelligence_role": None,
        "trust_intelligence_synthesizes_pillars": [],
        "claim_scan": {
            "candidate_limit": _MAX_ACCOUNT_CLAIM_CANDIDATES,
            "may_have_more": bool(claims_truncated),
        },
        "mapping_notice": (
            "Pillar placement is a relevance crosswalk from canonical Claim Operations claim type. "
            "It is not a pillar assessment, verification, sufficiency decision or trust score."
        ),
        "generated_at": generated_at,
    }


@router.get("/pillars")
@with_workspace_rls_context
def get_account_subject_pillars(
    workspace_id: int,
    subject_id: UUID,
    db: Session = Depends(get_db),
    _ptl_access: Any = Depends(_PTL_SUBJECT_READ),
    _ptl_page_access: Any = Depends(_PTL_PROFILE_PAGE),
) -> dict[str, Any]:
    """Return the twelve subject-specific Account pillar definitions."""
    subject, account = _active_account_subject(
        db,
        workspace_id=workspace_id,
        subject_id=subject_id,
    )
    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject_id),
        "subject_type": "ACCOUNT",
        "workspace_account_id": str(account.workspace_account_id),
        "pillar_count": 12,
        "pillars": canonical_account_pillars(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
