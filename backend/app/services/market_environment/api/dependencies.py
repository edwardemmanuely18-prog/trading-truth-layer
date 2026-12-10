from __future__ import annotations

"""Matrix-aligned authorization and commercial controls for Market Environment V2.

Actor/domain authorization is mandatory regardless of the commercial rollout flag.
When Entitlements V2 is enabled, page and operation checks require an exact
validated resource mapping and a time-effective published entitlement projection.
Sample mode remains fail-closed until a canonical sample-data catalogue exists.
"""

import logging
from collections.abc import Iterable
from typing import Any

from fastapi import Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_domain_access,
)
from app.api.deps import require_platform_owner
from app.api.v2_workspace_access import (
    require_v2_workspace_auditor_operator_or_owner,
)
from app.core.config import settings
from app.core.db import get_db
from app.core.rls_context import set_rls_platform_audit_context
from app.models.user import User
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.entitlements_v2.evaluator import (
    evaluate_feature_entitlement,
    get_effective_entitlement_projection,
)

logger = logging.getLogger(__name__)

MARKET_ENVIRONMENT_DOMAIN = "market_environment"

ACCESS_MODE_ENTITLEMENT = "configuration.market_environment.access_mode"
LIVE_DATA_ENTITLEMENT = "feature.market_environment.live_data.read"
SAMPLE_DATA_ENTITLEMENT = "feature.market_environment.sample_data.read"
ANALYTICS_CORE_ENTITLEMENT = "feature.market_environment.analytics.core"
ANALYTICS_ADVANCED_ENTITLEMENT = "feature.market_environment.analytics.advanced"
CLAIM_CONTEXT_READ_ENTITLEMENT = "feature.market_environment.claim_context.read"

OPERATION_ENTITLEMENTS = frozenset({
    LIVE_DATA_ENTITLEMENT,
    SAMPLE_DATA_ENTITLEMENT,
    ANALYTICS_CORE_ENTITLEMENT,
    ANALYTICS_ADVANCED_ENTITLEMENT,
    CLAIM_CONTEXT_READ_ENTITLEMENT,
})

ACCESS_MODES = frozenset({"sample_read_only", "core", "advanced", "full"})

PAGE_ENTITLEMENTS = {
    "overview": "feature.market_environment.page.overview.access",
    "sources": "feature.market_environment.page.sources.access",
    "connectors": "feature.market_environment.page.connectors.access",
    "datasets": "feature.market_environment.page.datasets.access",
    "series": "feature.market_environment.page.series.access",
    "observation": "feature.market_environment.page.observation.access",
    "releases": "feature.market_environment.page.releases.access",
    "analytics": "feature.market_environment.page.analytics.access",
    "dimension_states": "feature.market_environment.page.dimension_states.access",
    "acquisition": "feature.market_environment.page.acquisition.access",
    "claim_context": "feature.market_environment.page.claim_context.access",
    "audit_events": "feature.market_environment.page.audit_events.access",
}

# Exact crosswalk approved by the route/service inventory. A merely present,
# proposed or unverified catalogue row is not an effective authorization rule.
_MAPPING_SQL = text(
    """
    SELECT EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_definitions_v2 d
        JOIN public.ttl_entitlement_resource_mappings_v2 rm
          ON rm.entitlement_id = d.entitlement_id
        WHERE d.entitlement_key = :entitlement_key
          AND d.enforcement_class = :enforcement_class
          AND rm.resource_type = :resource_type
          AND rm.resource_key = :resource_key
          AND rm.mapping_status = 'validated'
    ) AS mapping_validated
    """
)


def entitlements_v2_enabled() -> bool:
    return bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))


def _entitlement_http_error(exc: EntitlementError, entitlement_key: str) -> HTTPException:
    return HTTPException(
        status_code=exc.http_status,
        detail={
            "code": exc.code,
            "message": exc.message,
            "entitlement_key": entitlement_key,
        },
    )


def _require_validated_mapping(
    db: Session,
    *,
    entitlement_key: str,
    enforcement_class: str,
    resource_type: str,
    resource_key: str,
) -> None:
    try:
        found = db.execute(
            _MAPPING_SQL,
            {
                "entitlement_key": entitlement_key,
                "enforcement_class": enforcement_class,
                "resource_type": resource_type,
                "resource_key": resource_key,
            },
        ).scalar()
    except Exception as exc:
        logger.exception("Market Environment entitlement mapping lookup failed.")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_entitlement_mapping_unavailable",
                "entitlement_key": entitlement_key,
            },
        ) from exc

    if not bool(found):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_entitlement_mapping_unvalidated",
                "entitlement_key": entitlement_key,
            },
        )


def _require_feature(
    db: Session,
    *,
    workspace_id: int,
    entitlement_key: str,
    enforcement_class: str = "operation",
) -> None:
    """Require a boolean feature and its exact validated operation/page mapping."""
    resource_type = "subdomain" if enforcement_class == "page_access" else "operation"
    resource_key = (
        f"{MARKET_ENVIRONMENT_DOMAIN}:{_page_subdomain_for_key(entitlement_key)}"
        if enforcement_class == "page_access"
        else entitlement_key
    )
    _require_validated_mapping(
        db,
        entitlement_key=entitlement_key,
        enforcement_class=enforcement_class,
        resource_type=resource_type,
        resource_key=resource_key,
    )
    try:
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key=entitlement_key,
        )
    except EntitlementError as exc:
        raise _entitlement_http_error(exc, entitlement_key) from exc
    except Exception as exc:
        logger.exception("Market Environment entitlement evaluation failed.")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_entitlement_evaluation_unavailable",
                "entitlement_key": entitlement_key,
            },
        ) from exc

    if not bool(getattr(decision, "allowed", False)):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "workspace_entitlement_denied",
                "entitlement_key": entitlement_key,
            },
        )


def _page_subdomain_for_key(entitlement_key: str) -> str:
    for subdomain, key in PAGE_ENTITLEMENTS.items():
        if key == entitlement_key:
            return subdomain
    raise ValueError(f"Unknown Market Environment page entitlement: {entitlement_key}")


def _effective_access_mode(db: Session, *, workspace_id: int) -> str:
    try:
        projection = get_effective_entitlement_projection(db, workspace_id=int(workspace_id))
    except EntitlementError as exc:
        raise _entitlement_http_error(exc, ACCESS_MODE_ENTITLEMENT) from exc
    except Exception as exc:
        logger.exception("Market Environment access-mode projection failed.")
        raise HTTPException(
            status_code=503,
            detail={"code": "market_environment_access_mode_unavailable"},
        ) from exc

    row = (projection or {}).get("entitlements", {}).get(ACCESS_MODE_ENTITLEMENT)
    if not isinstance(row, dict):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_access_mode_unavailable",
                "entitlement_key": ACCESS_MODE_ENTITLEMENT,
            },
        )

    if (
        row.get("entitlement_type") != "configuration"
        or row.get("value_type") != "text"
        or row.get("enforcement_class") != "configuration"
        or not isinstance(row.get("value"), str)
    ):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_access_mode_contract_mismatch",
                "entitlement_key": ACCESS_MODE_ENTITLEMENT,
            },
        )

    mode = row["value"].strip().lower()
    if mode not in ACCESS_MODES:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_access_mode_invalid",
                "entitlement_key": ACCESS_MODE_ENTITLEMENT,
            },
        )
    return mode


def _require_market_data(
    db: Session,
    *,
    workspace_id: int,
    mode: str | None = None,
) -> None:
    mode = mode or _effective_access_mode(db, workspace_id=workspace_id)
    if mode == "sample_read_only":
        _require_feature(
            db,
            workspace_id=workspace_id,
            entitlement_key=SAMPLE_DATA_ENTITLEMENT,
            enforcement_class="operation",
        )
        # The current canonical dataset model has no trusted sample/live
        # classifier. Do not let Sandbox read the shared live observations.
        raise HTTPException(
            status_code=503,
            detail={
                "code": "market_environment_sample_catalog_unavailable",
                "message": "Sandbox sample data is not available until the canonical sample catalogue is implemented.",
            },
        )

    _require_feature(
        db,
        workspace_id=workspace_id,
        entitlement_key=LIVE_DATA_ENTITLEMENT,
        enforcement_class="operation",
    )


def _require_advanced_mode(
    db: Session,
    *,
    workspace_id: int,
    mode: str | None = None,
) -> None:
    mode = mode or _effective_access_mode(db, workspace_id=workspace_id)
    if mode not in {"advanced", "full"}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "market_environment_advanced_mode_required",
                "required_modes": ["advanced", "full"],
            },
        )


def require_market_environment_page_access(
    subdomain: str,
    *,
    minimum_level: str = "read_only",
    operation_entitlements: Iterable[str] = (),
    requires_market_data: bool = False,
    requires_advanced_mode: bool = False,
):
    """Require an actor's V2 domain level plus page and operation entitlements."""
    normalized_subdomain = str(subdomain or "").strip().lower()
    page_entitlement = PAGE_ENTITLEMENTS.get(normalized_subdomain)
    if page_entitlement is None:
        raise ValueError(f"Unknown Market Environment page subdomain: {subdomain!r}")

    normalized_level = str(minimum_level or "").strip().lower()
    if normalized_level not in {"read_only", "operating"}:
        raise ValueError("minimum_level must be 'read_only' or 'operating'.")

    operations = tuple(dict.fromkeys(str(key).strip() for key in operation_entitlements if str(key).strip()))
    unknown_operations = sorted(set(operations) - OPERATION_ENTITLEMENTS)
    if unknown_operations:
        raise ValueError(
            "Unknown Market Environment operation entitlement(s): "
            + ", ".join(unknown_operations)
        )
    actor_dependency = require_v2_domain_access(MARKET_ENVIRONMENT_DOMAIN, normalized_level)

    def dependency(
        access: V2WorkspaceAuthorization = Depends(actor_dependency),
        db: Session = Depends(get_db),
    ) -> V2WorkspaceAuthorization:
        # Actor and domain authorization is mandatory, even during staged
        # commercial rollout. Only the commercial checks are flag-controlled.
        if not entitlements_v2_enabled():
            return access

        _require_feature(
            db,
            workspace_id=access.workspace_id,
            entitlement_key=page_entitlement,
            enforcement_class="page_access",
        )

        for entitlement_key in operations:
            _require_feature(
                db,
                workspace_id=access.workspace_id,
                entitlement_key=entitlement_key,
                enforcement_class="operation",
            )

        access_mode = None
        if requires_advanced_mode or requires_market_data:
            access_mode = _effective_access_mode(db, workspace_id=access.workspace_id)

        if requires_advanced_mode:
            _require_advanced_mode(
                db,
                workspace_id=access.workspace_id,
                mode=access_mode,
            )

        if requires_market_data:
            _require_market_data(
                db,
                workspace_id=access.workspace_id,
                mode=access_mode,
            )

        return access

    dependency.__name__ = (
        f"require_market_environment_{normalized_subdomain}_{normalized_level}"
    )
    return dependency


def require_market_environment_operating_user(
    access: V2WorkspaceAuthorization = Depends(
        require_v2_domain_access(MARKET_ENVIRONMENT_DOMAIN, "operating")
    ),
) -> User:
    """Return the authenticated user only after V2 operating-domain authorization."""
    return access.user


def require_market_environment_audit_access(
    access: V2WorkspaceAuthorization = Depends(
        require_v2_domain_access(MARKET_ENVIRONMENT_DOMAIN, "read_only")
    ),
    _legacy_audit_actor: User = Depends(require_v2_workspace_auditor_operator_or_owner),
) -> V2WorkspaceAuthorization:
    """Preserve the existing auditor/operator/owner restriction and require V2 domain read."""
    return access


def require_market_environment_platform_admin(
    user: User = Depends(require_platform_owner),
    db: Session = Depends(get_db),
) -> User:
    """Require the canonical platform-owner guard and enable platform audit reads."""
    set_rls_platform_audit_context(db)
    return user


__all__ = [
    "ACCESS_MODE_ENTITLEMENT",
    "LIVE_DATA_ENTITLEMENT",
    "SAMPLE_DATA_ENTITLEMENT",
    "ANALYTICS_CORE_ENTITLEMENT",
    "ANALYTICS_ADVANCED_ENTITLEMENT",
    "CLAIM_CONTEXT_READ_ENTITLEMENT",
    "PAGE_ENTITLEMENTS",
    "entitlements_v2_enabled",
    "require_market_environment_page_access",
    "require_market_environment_operating_user",
    "require_market_environment_audit_access",
    "require_market_environment_platform_admin",
]
