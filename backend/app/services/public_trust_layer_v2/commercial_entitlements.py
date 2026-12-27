"""Staged commercial entitlement enforcement for Public Trust Layer V2.

Authorization V2 remains the independent actor-authority layer. This module
checks only the workspace's commercial grant and the exact expected mapping.
No plan values or mappings are seeded here. When the rollout flag is disabled,
these guards are compatibility no-ops; once enabled they fail closed unless
catalogue mapping and effective feature grants are valid.

External recipient-token reads are intentionally excluded: recipient access is
governed by the publication snapshot, audience, purpose, recipient grant,
expiry and revocation contract, not the publisher's subscription.
"""
from __future__ import annotations

from functools import wraps
import inspect
from typing import Callable, TypeVar, Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.entitlements_v2.contracts import EntitlementError
from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement
from app.services.entitlements_v2.resource_mappings import (
    PTL_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)

PTL_PROFILE_PAGE_KEY = "feature.public_trust.page.fund_institution_strategy_profile.access"
PTL_CLAIMS_PAGE_KEY = "feature.public_trust.page.public_claims_verification_records.access"
PTL_EVIDENCE_PAGE_KEY = "feature.public_trust.page.evidence_transparency_provenance.access"
PTL_TRUST_PAGE_KEY = "feature.public_trust.page.trust_intelligence_disclosure.access"
PTL_REPORTS_PAGE_KEY = "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access"
PTL_GOVERNANCE_PAGE_KEY = "feature.public_trust.page.publication_sharing_disclosure_governance.access"
PTL_PROFILE_PUBLISH_KEY = "feature.public_trust.profile.publish"
PTL_CLAIMS_PUBLISH_KEY = "feature.public_trust.claims.publish"
PTL_PROVENANCE_READ_KEY = "feature.public_trust.provenance.read"
PTL_TRUST_DISCLOSURE_READ_KEY = "feature.public_trust.trust_disclosure.read"
PTL_REPORTS_PUBLISH_KEY = "feature.public_trust.institutional_reports.publish"
PTL_DISCLOSURE_MANAGE_KEY = "feature.public_trust.disclosure.manage"
PTL_ACCOUNT_SUBJECT_MANAGE_KEY = "feature.public_trust.account_subject.manage"
# PTL API access and PTL-specific quotas remain deliberately unmapped until
# the D06 API-client, route allowlist and idempotent request-ledger contract is
# independently accepted.

F = TypeVar("F", bound=Callable[..., Any])


def entitlements_v2_enabled() -> bool:
    return bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))


def require_ptl_feature_entitlement(
    db: Session,
    *,
    workspace_id: int,
    entitlement_key: str,
) -> None:
    """Require a true PTL feature and its exact validated resource mapping."""
    if not entitlements_v2_enabled():
        return
    normalized = str(entitlement_key or "").strip().lower()
    mapping = PTL_ENTITLEMENT_RESOURCE_MAPPINGS.get(normalized)
    if mapping is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "ptl_entitlement_mapping_contract_missing", "entitlement_key": normalized},
        )
    try:
        require_validated_resource_mapping(
            db,
            entitlement_key=normalized,
            resource_type=mapping[0],
            resource_key=mapping[1],
        )
        decision = evaluate_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key=normalized,
        )
    except EntitlementError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    if not decision.allowed:
        raise HTTPException(
            status_code=403,
            detail={"code": "workspace_entitlement_denied", "entitlement_key": normalized},
        )


def ptl_features_required(*entitlement_keys: str):
    """Decorate a service entrypoint with one or more workspace feature checks.

    The wrapper preserves the service signature and accepts both positional
    and keyword invocation. Missing `db` or `workspace_id` is treated as a
    programming error rather than silently skipping a commercial check.
    """
    normalized = tuple(str(key or "").strip().lower() for key in entitlement_keys)
    if not normalized or any(not key for key in normalized):
        raise ValueError("At least one non-empty PTL entitlement key is required")
    if len(normalized) != len(set(normalized)):
        raise ValueError("Duplicate PTL entitlement keys are not allowed")
    for key in normalized:
        if key not in PTL_ENTITLEMENT_RESOURCE_MAPPINGS:
            raise ValueError(f"No PTL resource mapping contract is registered for {key!r}")

    def decorate(function: F) -> F:
        signature = inspect.signature(function)

        @wraps(function)
        def wrapped(*args: Any, **kwargs: Any):
            if entitlements_v2_enabled():
                bound = signature.bind_partial(*args, **kwargs)
                db = bound.arguments.get("db")
                workspace_id = bound.arguments.get("workspace_id")
                if db is None or workspace_id is None:
                    raise HTTPException(
                        status_code=503,
                        detail={"code": "ptl_entitlement_context_missing"},
                    )
                for key in normalized:
                    require_ptl_feature_entitlement(
                        db,
                        workspace_id=int(workspace_id),
                        entitlement_key=key,
                    )
            return function(*args, **kwargs)

        return wrapped  # type: ignore[return-value]

    return decorate


def ptl_operation_entitlement_pending(operation_id: str):
    """Fail closed for a PTL operation without an approved D05 capability map.

    Compatibility behavior is preserved while Entitlements V2 is disabled.
    Once enabled, no invented or broad substitute entitlement is accepted.
    """
    operation = str(operation_id or "").strip()
    if not operation:
        raise ValueError("operation_id is required")

    def decorate(function: F) -> F:
        @wraps(function)
        def wrapped(*args: Any, **kwargs: Any):
            if entitlements_v2_enabled():
                raise HTTPException(
                    status_code=503,
                    detail={
                        "code": "ptl_operation_entitlement_mapping_pending",
                        "operation_id": operation,
                    },
                )
            return function(*args, **kwargs)
        return wrapped  # type: ignore[return-value]
    return decorate


__all__ = [
    "PTL_PROFILE_PAGE_KEY", "PTL_CLAIMS_PAGE_KEY", "PTL_EVIDENCE_PAGE_KEY",
    "PTL_TRUST_PAGE_KEY", "PTL_REPORTS_PAGE_KEY", "PTL_GOVERNANCE_PAGE_KEY",
    "PTL_PROFILE_PUBLISH_KEY", "PTL_CLAIMS_PUBLISH_KEY", "PTL_PROVENANCE_READ_KEY",
    "PTL_TRUST_DISCLOSURE_READ_KEY", "PTL_REPORTS_PUBLISH_KEY", "PTL_DISCLOSURE_MANAGE_KEY",
    "PTL_ACCOUNT_SUBJECT_MANAGE_KEY",
    "entitlements_v2_enabled",
    "require_ptl_feature_entitlement",
    "ptl_features_required",
    "ptl_operation_entitlement_pending",
]
