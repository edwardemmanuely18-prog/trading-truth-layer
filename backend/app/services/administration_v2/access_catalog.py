"""Canonical Administration V2 domain and access-level vocabulary.

These stable identifiers are shared by Members V2, Roles V2 and
Authorization V2. Display labels are presentation-only. Registration here does
not issue a capability or grant access to any principal.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TTLDomain(StrEnum):
    DASHBOARD = "dashboard"
    EVIDENCE_ACQUISITION = "evidence_acquisition"
    EVIDENCE_REGISTRY = "evidence_registry"
    CLAIM_OPERATIONS = "claim_operations"
    MARKET_ENVIRONMENT = "market_environment"
    TRUST_INTELLIGENCE = "trust_intelligence"
    IIS = "iis"
    PUBLIC_TRUST_LAYER = "public_trust_layer"
    ADMINISTRATION = "administration"


class DomainAccessLevel(StrEnum):
    NO_ACCESS = "no_access"
    READ_ONLY = "read_only"
    OPERATING = "operating"


class ElevatedPermissionAction(StrEnum):
    APPROVE = "approve"
    VERIFY = "verify"
    PUBLISH = "publish"
    LOCK = "lock"
    EXPORT = "export"
    ADMINISTER = "administer"


@dataclass(frozen=True, slots=True)
class DomainDefinition:
    key: TTLDomain
    label: str
    description: str


TTL_DOMAINS: tuple[DomainDefinition, ...] = (
    DomainDefinition(TTLDomain.DASHBOARD, "Dashboard", "Authorized workspace dashboard and summary access."),
    DomainDefinition(TTLDomain.EVIDENCE_ACQUISITION, "Evidence Acquisition", "Authorized evidence acquisition and source operations."),
    DomainDefinition(TTLDomain.EVIDENCE_REGISTRY, "Evidence Registry", "Canonical evidence records, metadata and relationships."),
    DomainDefinition(TTLDomain.CLAIM_OPERATIONS, "Claim Operations", "Claim preparation, submission and permitted workflow actions."),
    DomainDefinition(TTLDomain.MARKET_ENVIRONMENT, "Market Environment", "Market observations, context and governed source workflows."),
    DomainDefinition(TTLDomain.TRUST_INTELLIGENCE, "Trust Intelligence", "Institutional assessments, signals and governed review workflows."),
    DomainDefinition(TTLDomain.IIS, "Institutional Investigation Centre", "Assigned investigations, workpapers, findings and authorized reviews."),
    DomainDefinition(TTLDomain.PUBLIC_TRUST_LAYER, "Public Trust Layer", "Public profile preparation, review and disclosure workflows."),
    DomainDefinition(TTLDomain.ADMINISTRATION, "Administration", "Workspace identity, membership, access and permitted administration."),
)

# Versioned canonical workspace-owner baselines.
#
# V1 is retained strictly for historical assignment interpretation. New
# provisioning and the global Workspace Owner system profile use V2, which
# grants Operating access across all nine workspace domains. Commercial
# entitlements, object/resource scope, domain controls and mandatory workflow
# governance remain independent authorization layers.
WORKSPACE_OWNER_BASELINE_CODE_V1 = "workspace_owner_v1"
WORKSPACE_OWNER_BASELINE_CODE = "workspace_owner_v2"
WORKSPACE_OWNER_BASELINE_CODES = frozenset({
    WORKSPACE_OWNER_BASELINE_CODE_V1,
    WORKSPACE_OWNER_BASELINE_CODE,
})

WORKSPACE_OWNER_V1_DOMAIN_ACCESS: dict[str, str] = {
    "dashboard": "read_only",
    "evidence_acquisition": "read_only",
    "evidence_registry": "read_only",
    "claim_operations": "read_only",
    "market_environment": "read_only",
    "trust_intelligence": "read_only",
    "iis": "read_only",
    "public_trust_layer": "read_only",
    "administration": "operating",
}

WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS: dict[str, str] = {
    definition.key.value: "operating" for definition in TTL_DOMAINS
}

WORKSPACE_OWNER_DOMAIN_ACCESS_BY_BASELINE: dict[str, dict[str, str]] = {
    WORKSPACE_OWNER_BASELINE_CODE_V1: WORKSPACE_OWNER_V1_DOMAIN_ACCESS,
    WORKSPACE_OWNER_BASELINE_CODE: WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS,
}

# New customer onboarding has a separate V2 assignment identity. Its access
# values intentionally match the historical V1 matrix, but it is not a
# Workspace Owner V1/V2 profile. It is included only in the explicit owner
# governance eligibility set below; it does not receive the full owner matrix
# or the owner-only workspace-settings capability.
CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE = "customer_pre_subscription_v2"

# These are the canonical, system-issued assignment baselines for active
# workspace owners. The pre-subscription baseline remains narrower in its
# domain matrix, but its designated owner still needs Administration governance
# authority to manage membership and submit independently approved requests.
WORKSPACE_OWNER_GOVERNANCE_BASELINE_CODES = frozenset({
    *WORKSPACE_OWNER_BASELINE_CODES,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
})

CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS: dict[str, str] = {
    definition.key.value: (
        "operating" if definition.key == TTLDomain.ADMINISTRATION else "read_only"
    )
    for definition in TTL_DOMAINS
}

SYSTEM_ACCESS_BASELINE_DOMAIN_ACCESS: dict[str, dict[str, str]] = {
    **WORKSPACE_OWNER_DOMAIN_ACCESS_BY_BASELINE,
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE: CUSTOMER_PRE_SUBSCRIPTION_BASELINE_DOMAIN_ACCESS,
}
SYSTEM_ACCESS_BASELINE_CODES = frozenset(SYSTEM_ACCESS_BASELINE_DOMAIN_ACCESS)

DOMAIN_KEYS: tuple[str, ...] = tuple(item.key.value for item in TTL_DOMAINS)
ACCESS_LEVELS: tuple[str, ...] = tuple(item.value for item in DomainAccessLevel)
ELEVATED_PERMISSION_ACTIONS: tuple[str, ...] = tuple(item.value for item in ElevatedPermissionAction)

# Conservative, versioned domain/action contract. A registered action is not
# automatically valid in every TTL domain. Unsupported combinations fail
# closed at request creation, approval and effective-access resolution.
# This initial matrix intentionally does not treat verification as generic
# evidence approval, does not let TI users override computed assessments, and
# does not create a broad PTL publication route (PTL publication remains a
# separate domain boundary from Claim Operations lifecycle publication).
ELEVATED_PERMISSION_DOMAIN_ACTIONS: dict[str, frozenset[str]] = {
    "dashboard": frozenset({"export"}),
    "evidence_acquisition": frozenset({"export", "administer"}),
    "evidence_registry": frozenset({"export", "administer"}),
    "claim_operations": frozenset({"verify", "publish", "lock", "export"}),
    "market_environment": frozenset({"export", "administer"}),
    "trust_intelligence": frozenset({"export"}),
    "iis": frozenset({"approve", "export", "administer"}),
    "public_trust_layer": frozenset({"approve", "publish", "export", "administer"}),
    "administration": frozenset({"approve", "export", "administer"}),
}


def is_valid_elevated_permission(domain: str, action: str) -> bool:
    """Return whether this domain/action pair is explicitly supported."""
    normalized_domain = str(domain or "").strip().lower()
    normalized_action = str(action or "").strip().lower()
    return normalized_action in ELEVATED_PERMISSION_DOMAIN_ACTIONS.get(
        normalized_domain, frozenset()
    )


def is_legacy_claim_verify_permission(domain: str, action: str) -> bool:
    """Identify the historical Claim Operations Approve key used for Verify."""
    return (
        str(domain or "").strip().lower() == "claim_operations"
        and str(action or "").strip().lower() == "approve"
    )


def is_supported_stored_elevated_permission(domain: str, action: str) -> bool:
    """Accept current catalogue pairs plus the one retained historical alias."""
    return is_valid_elevated_permission(domain, action) or is_legacy_claim_verify_permission(domain, action)


def effective_elevated_action(domain: str, action: str) -> str:
    """Project a historical action key onto its current lifecycle meaning."""
    normalized_domain = str(domain or "").strip().lower()
    normalized_action = str(action or "").strip().lower()
    if is_legacy_claim_verify_permission(normalized_domain, normalized_action):
        return "verify"
    return normalized_action


def require_supported_stored_elevated_permission(domain: str, action: str) -> tuple[str, str]:
    """Validate a persisted request/grant, including supported historical aliases."""
    normalized_domain = require_domain(domain).value
    normalized_action = require_elevated_action(action).value
    if not is_supported_stored_elevated_permission(normalized_domain, normalized_action):
        allowed = sorted(ELEVATED_PERMISSION_DOMAIN_ACTIONS.get(normalized_domain, ()))
        if is_legacy_claim_verify_permission(normalized_domain, normalized_action):
            allowed.append("approve (legacy Verify alias)")
        raise ValueError(
            f"Stored elevated action '{normalized_action}' is not supported for domain "
            f"'{normalized_domain}'. Allowed actions: {', '.join(allowed) or 'none'}."
        )
    return normalized_domain, normalized_action


def require_valid_elevated_permission(domain: str, action: str) -> tuple[str, str]:
    """Normalize and validate one domain/action pair; unsupported pairs deny."""
    normalized_domain = require_domain(domain).value
    normalized_action = require_elevated_action(action).value
    if not is_valid_elevated_permission(normalized_domain, normalized_action):
        allowed = sorted(ELEVATED_PERMISSION_DOMAIN_ACTIONS.get(normalized_domain, ()))
        raise ValueError(
            f"Elevated action '{normalized_action}' is not valid for domain "
            f"'{normalized_domain}'. Allowed actions: {', '.join(allowed) or 'none'}."
        )
    return normalized_domain, normalized_action


def require_domain(value: str | TTLDomain) -> TTLDomain:
    try:
        return value if isinstance(value, TTLDomain) else TTLDomain(str(value).strip().lower())
    except ValueError as exc:
        raise ValueError(f"Unknown TTL domain: {value!r}") from exc


def require_access_level(value: str | DomainAccessLevel) -> DomainAccessLevel:
    try:
        return value if isinstance(value, DomainAccessLevel) else DomainAccessLevel(str(value).strip().lower())
    except ValueError as exc:
        raise ValueError(f"Unknown domain access level: {value!r}") from exc


def require_elevated_action(value: str | ElevatedPermissionAction) -> ElevatedPermissionAction:
    try:
        return value if isinstance(value, ElevatedPermissionAction) else ElevatedPermissionAction(str(value).strip().lower())
    except ValueError as exc:
        raise ValueError(f"Unknown elevated permission action: {value!r}") from exc
