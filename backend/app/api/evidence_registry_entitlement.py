from __future__ import annotations

"""Fail-closed commercial controls for the V2 Evidence Registry API.

Authorization V2 actor/domain access remains mandatory independently of this
commercial rollout switch. Draft, proposed, missing, unmapped or false grants
must not be treated as effective once Entitlements V2 is enabled.
"""

import logging

from fastapi import Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.services.entitlements_v2.contracts import EntitlementError, EntitlementIntegrityError
from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement

logger = logging.getLogger(__name__)

REGISTRY_CORE_ENTITLEMENT = "feature.evidence.registry.core"
REGISTRY_ADVANCED_LINEAGE_ENTITLEMENT = "feature.evidence.registry.lineage.advanced"

_REGISTRY_MAPPING_SQL = text(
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


def _has_validated_registry_resource_mapping(
    db: Session,
    *,
    entitlement_key: str,
    enforcement_class: str,
    resource_type: str,
    resource_key: str,
) -> bool:
    """Check the exact approved Registry crosswalk, not just any mapped row."""
    try:
        result = db.execute(
            _REGISTRY_MAPPING_SQL,
            {
                "entitlement_key": entitlement_key,
                "enforcement_class": enforcement_class,
                "resource_type": resource_type,
                "resource_key": resource_key,
            },
        )
        return bool(result.scalar())
    except Exception as exc:
        logger.exception("Evidence Registry entitlement resource mapping lookup failed.")
        raise EntitlementIntegrityError("evidence_registry_resource_mapping_unavailable") from exc


def entitlements_v2_enabled() -> bool:
    return bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))


def _entitlement_error(exc: EntitlementError, *, entitlement_key: str) -> HTTPException:
    return HTTPException(
        status_code=exc.http_status,
        detail={
            "code": exc.code,
            "message": exc.message,
            "entitlement_key": entitlement_key,
        },
    )


def require_registry_core_access(
    workspace_id: int,
    db: Session = Depends(get_db),
) -> None:
    """Require the published, time-effective core registry grant when enabled."""
    if not entitlements_v2_enabled():
        return

    if not _has_validated_registry_resource_mapping(
        db,
        entitlement_key=REGISTRY_CORE_ENTITLEMENT,
        enforcement_class="page_access",
        resource_type="domain",
        resource_key="evidence_registry",
    ):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "evidence_registry_resource_mapping_unvalidated",
                "entitlement_key": REGISTRY_CORE_ENTITLEMENT,
            },
        )

    try:
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key=REGISTRY_CORE_ENTITLEMENT,
        )
    except EntitlementError as exc:
        raise _entitlement_error(
            exc,
            entitlement_key=REGISTRY_CORE_ENTITLEMENT,
        ) from exc

    if not decision.allowed:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "workspace_entitlement_denied",
                "entitlement_key": REGISTRY_CORE_ENTITLEMENT,
            },
        )


def has_advanced_lineage_access(
    db: Session,
    *,
    workspace_id: int,
) -> bool:
    """Return whether detailed provenance/lineage may be disclosed.

    Base registry reads remain available when the advanced operation is not
    granted. Entitlement integrity errors and evaluator failures redact the
    advanced payload rather than failing the base evidence read open.
    """
    if not entitlements_v2_enabled():
        return True

    if not _has_validated_registry_resource_mapping(
        db,
        entitlement_key=REGISTRY_ADVANCED_LINEAGE_ENTITLEMENT,
        enforcement_class="operation",
        resource_type="operation",
        resource_key=REGISTRY_ADVANCED_LINEAGE_ENTITLEMENT,
    ):
        return False

    try:
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key=REGISTRY_ADVANCED_LINEAGE_ENTITLEMENT,
        )
        return bool(decision.allowed)
    except EntitlementError:
        return False
    except Exception:
        logger.exception(
            "Advanced Evidence Registry lineage entitlement evaluation failed; redacting lineage."
        )
        return False
