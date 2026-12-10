from __future__ import annotations

"""IIS V2 commercial access enforcement.

Entitlements V2 remains the sole source of commercial truth. This module does
not resolve plans or grants itself; it delegates every decision to the shared
Entitlements V2 evaluator. Authorization V2 and IIS case access remain
independent, mandatory checks.
"""

from typing import Iterable

from app.core.config import settings
from app.services.entitlements_v2.contracts import (
    EntitlementError,
    EntitlementIntegrityError,
    EntitlementNotGranted,
)
from app.services.entitlements_v2.evaluator import evaluate_feature_entitlement
from app.services.entitlements_v2.resource_mappings import require_validated_resource_mapping

FEATURE_IIS_ACCESS = "feature.iis.access"
FEATURE_IIS_CASE_CREATE = "feature.iis.case.create"
FEATURE_IIS_CASE_REVIEW = "feature.iis.case.review"
FEATURE_IIS_ADVANCED_ANALYSIS = "feature.iis.case.advanced_analysis"
FEATURE_IIS_INSTITUTIONAL_GOVERNANCE = "feature.iis.institutional_governance"

# The catalogue contains only these operation-level feature classes. They are
# intentionally layered on top of the parent IIS access grant; none grants an
# actor permission or bypasses case-level assignment, clearance or purpose.
_CASE_REVIEW_ACTIONS = frozenset({
    "REVIEW",
    "REVIEW_WORKPLAN",
    "REVIEW_CONFLICT",
    "APPROVE",
    "VERIFY_PRESERVATION",
    "APPROVE_DERIVED_EVIDENCE",
    "REVIEW_TEMPORAL",
    "REVIEW_ANALYSIS",
    "VALIDATE_ACTION_COMPLETION",
    "ASSESS_ISSUE_RESOLUTION",
    "REVIEW_REPORTS",
    "APPROVE_REPORTS",
})

_ADVANCED_ANALYSIS_ACTIONS = frozenset({
    "READ_TEMPORAL",
    "MANAGE_TEMPORAL",
    "RECONSTRUCT_TEMPORAL",
    "REVIEW_TEMPORAL",
    "READ_ANALYSIS",
    "MANAGE_ANALYSIS",
    "REVIEW_ANALYSIS",
})

_INSTITUTIONAL_GOVERNANCE_ACTIONS = frozenset({
    "MANAGE_CASE",
    "COMMENCE_INVESTIGATION",
    "ASSIGN",
    "DECLARE_CONFLICT",
    "REVIEW_CONFLICT",
    "UPDATE",
    "REVIEW_WORKPLAN",
    "APPROVE",
    "READ_REPORTS",
    "MANAGE_REPORTS",
    "REVIEW_REPORTS",
    "APPROVE_REPORTS",
})


def normalize_iis_entitlement_keys(entitlement_keys: Iterable[str]) -> tuple[str, ...]:
    """Normalize and de-duplicate entitlement keys without changing their order."""
    normalized = (
        str(item).strip().lower()
        for item in entitlement_keys
        if str(item).strip()
    )
    return tuple(dict.fromkeys(normalized))


def required_iis_entitlements_for_case_action(action: str) -> tuple[str, ...]:
    """Return the commercial controls required for an already actor-authorized case action."""
    normalized = str(action or "").strip().upper()
    required = [FEATURE_IIS_ACCESS]
    if normalized in _CASE_REVIEW_ACTIONS:
        required.append(FEATURE_IIS_CASE_REVIEW)
    if normalized in _ADVANCED_ANALYSIS_ACTIONS:
        required.append(FEATURE_IIS_ADVANCED_ANALYSIS)
    if normalized in _INSTITUTIONAL_GOVERNANCE_ACTIONS:
        required.append(FEATURE_IIS_INSTITUTIONAL_GOVERNANCE)
    return normalize_iis_entitlement_keys(required)


def required_iis_entitlements_for_intake_triage(disposition: str) -> tuple[str, ...]:
    """Only accepting an intake into an investigation consumes the case-create feature."""
    required = [FEATURE_IIS_ACCESS]
    if str(disposition or "").strip().upper() == "ACCEPTED_FOR_AUTHORITY":
        required.append(FEATURE_IIS_CASE_CREATE)
    return tuple(required)


def require_iis_entitlements(
    db,
    *,
    workspace_id: int,
    entitlement_keys: Iterable[str],
) -> None:
    """Require each listed feature when Entitlements V2 rollout is enabled.

    The flag-disabled behavior is deliberately a no-op so Authorization V2 and
    IIS case controls remain active during the staged rollout. When enabled,
    missing, proposed, inactive, unverified or false grants fail closed through
    the canonical evaluator. Investigation quota reservations are intentionally
    not implemented here; they belong to Batch 2.4.4.
    """
    if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
        return

    for key in normalize_iis_entitlement_keys(entitlement_keys):
        try:
            if key == FEATURE_IIS_ACCESS:
                require_validated_resource_mapping(
                    db,
                    entitlement_key=key,
                    resource_type="subdomain",
                    resource_key="investigation_centre:case_portfolio",
                )
            else:
                require_validated_resource_mapping(
                    db,
                    entitlement_key=key,
                    resource_type="operation",
                    resource_key=key,
                )
            decision = evaluate_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=key,
            )
        except EntitlementError:
            raise
        except Exception as exc:
            # Infrastructure/evaluator failures are not ordinary denials. They
            # must fail closed with the entitlement subsystem's unavailable
            # classification rather than escape as an unhandled 500.
            raise EntitlementIntegrityError(
                f"iis_entitlement_evaluation_unavailable:{key}"
            ) from exc
        if not bool(getattr(decision, "allowed", False)):
            raise EntitlementNotGranted(f"feature_not_in_plan:{key}")


def require_iis_case_action_entitlements(db, *, workspace_id: int, action: str) -> None:
    require_iis_entitlements(
        db,
        workspace_id=workspace_id,
        entitlement_keys=required_iis_entitlements_for_case_action(action),
    )


def require_iis_intake_triage_entitlements(db, *, workspace_id: int, disposition: str) -> None:
    require_iis_entitlements(
        db,
        workspace_id=workspace_id,
        entitlement_keys=required_iis_entitlements_for_intake_triage(disposition),
    )
