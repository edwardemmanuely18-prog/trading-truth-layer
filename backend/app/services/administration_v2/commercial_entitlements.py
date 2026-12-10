"""Administration-specific Entitlements V2 policy helpers.

These helpers do not grant actor permissions. Authorization V2 remains the
actor authority source; this module enforces the separate workspace plan
entitlement and role-model configuration.
"""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session
from fastapi import HTTPException

from app.core.config import settings
from app.models.workspace_access_profile import WorkspaceAccessProfile
from app.models.workspace_access_profile_version import WorkspaceAccessProfileVersion
from app.services.entitlements_v2.contracts import (
    EntitlementError,
    EntitlementIntegrityError,
)
from app.services.entitlements_v2.evaluator import (
    evaluate_feature_entitlement,
    get_entitlement_value,
)
from app.services.entitlements_v2.resource_mappings import (
    ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)

ROLE_MODEL_ENTITLEMENT_KEY = "configuration.administration.role_model"
VALID_ROLE_MODELS = frozenset({
    "owner_only",
    "standard_profiles",
    "governed_roles",
    "institutional_governance",
})
CUSTOM_ROLE_MODELS = frozenset({"governed_roles", "institutional_governance"})


def entitlements_v2_enabled() -> bool:
    return bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))


def _raise_entitlement_error(exc: EntitlementError) -> None:
    raise HTTPException(
        status_code=exc.http_status,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


def require_administration_feature(
    db: Session,
    *,
    workspace_id: int,
    entitlement_key: str,
) -> None:
    """Require a true feature and its exact validated Administration mapping."""
    if not entitlements_v2_enabled():
        return
    mapping = ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS.get(entitlement_key)
    if mapping is None:
        raise ValueError(f"No exact Administration mapping is registered for {entitlement_key!r}")
    try:
        require_validated_resource_mapping(
            db,
            entitlement_key=entitlement_key,
            resource_type=mapping[0],
            resource_key=mapping[1],
        )
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=workspace_id,
            entitlement_key=entitlement_key,
        )
    except EntitlementError as exc:
        _raise_entitlement_error(exc)
    if not decision.allowed:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "workspace_entitlement_denied",
                "entitlement_key": entitlement_key,
            },
        )


def get_administration_role_model(db: Session, *, workspace_id: int) -> str | None:
    """Resolve the role model from the effective commercial configuration.

    Returns None while the V2 entitlement rollout is disabled so the existing
    pre-activation UI behavior remains unchanged. When enabled, missing, mistyped
    or unknown configuration fails closed.
    """
    if not entitlements_v2_enabled():
        return None
    try:
        row = get_entitlement_value(
            db,
            workspace_id=workspace_id,
            entitlement_key=ROLE_MODEL_ENTITLEMENT_KEY,
            expected_type="configuration",
        )
    except EntitlementError as exc:
        _raise_entitlement_error(exc)
    if row.get("value_type") != "text" or row.get("entitlement_type") != "configuration":
        raise HTTPException(
            status_code=503,
            detail={"code": "administration_role_model_contract_invalid"},
        )
    value = row.get("value")
    if not isinstance(value, str) or value not in VALID_ROLE_MODELS:
        raise HTTPException(
            status_code=503,
            detail={"code": "administration_role_model_unknown"},
        )
    return value


def role_model_allows_custom_profiles(role_model: str | None) -> bool:
    """Pure policy predicate shared by routes and regression tests."""
    return role_model is None or role_model in CUSTOM_ROLE_MODELS


def require_custom_role_governance(db: Session, *, workspace_id: int) -> None:
    role_model = get_administration_role_model(db, workspace_id=workspace_id)
    if not role_model_allows_custom_profiles(role_model):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "administration_custom_roles_not_in_plan",
                "role_model": role_model,
            },
        )


def require_standard_role_profiles(db: Session, *, workspace_id: int) -> None:
    require_administration_feature(
        db,
        workspace_id=workspace_id,
        entitlement_key="feature.administration.roles.standard_profiles",
    )


def require_profile_type_entitlement(
    db: Session,
    *,
    workspace_id: int,
    profile_type: str,
) -> None:
    normalized = str(profile_type or "").strip().lower()
    if normalized == "system":
        require_standard_role_profiles(db, workspace_id=workspace_id)
    elif normalized == "custom":
        require_custom_role_governance(db, workspace_id=workspace_id)
    else:
        raise HTTPException(
            status_code=503,
            detail={"code": "administration_profile_type_invalid"},
        )


def require_profile_version_entitlement(
    db: Session,
    *,
    workspace_id: int,
    profile_version_id: int,
) -> str:
    """Resolve and authorize a published-profile candidate before assignment.

    The follow-on profile service still validates publication and lifecycle.
    This check adds the commercial restriction without changing those rules.
    """
    row = (
        db.query(WorkspaceAccessProfile.profile_type)
        .join(
            WorkspaceAccessProfileVersion,
            WorkspaceAccessProfileVersion.profile_id == WorkspaceAccessProfile.id,
        )
        .filter(
            WorkspaceAccessProfileVersion.id == int(profile_version_id),
            or_(
                WorkspaceAccessProfile.profile_type == "system",
                (
                    WorkspaceAccessProfile.profile_type == "custom"
                ) & (WorkspaceAccessProfile.workspace_id == int(workspace_id)),
            ),
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Published access profile version not found.")
    profile_type = str(row[0])
    require_profile_type_entitlement(
        db,
        workspace_id=workspace_id,
        profile_type=profile_type,
    )
    return profile_type


__all__ = [
    "ROLE_MODEL_ENTITLEMENT_KEY",
    "entitlements_v2_enabled",
    "get_administration_role_model",
    "role_model_allows_custom_profiles",
    "require_administration_feature",
    "require_custom_role_governance",
    "require_standard_role_profiles",
    "require_profile_type_entitlement",
    "require_profile_version_entitlement",
]
