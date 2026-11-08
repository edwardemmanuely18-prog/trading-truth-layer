from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from .capabilities import (
    ADMIN_AUDIT_READ,
    DELEGATION_MANAGE,
    DELEGATION_READ,
    IDENTITY_MANAGE,
    IDENTITY_READ,
    IEAN_INVITATION_CREATE,
    IEAN_INVITATION_REVOKE,
    IEAN_PARTICIPANT_MANAGE,
    IEAN_PARTICIPANT_READ,
    IEAN_REQUEST_CREATE,
    IEAN_REQUEST_MANAGE,
    IEAN_REQUEST_READ,
    IEAN_REQUEST_REVOKE,
    IEAN_SUBMISSION_READ,
    IEAN_SUBMISSION_REVIEW,
    MEMBERSHIP_MANAGE,
    MEMBERSHIP_READ,
    ROLE_MANAGE,
    ROLE_READ,
    WORKSPACE_ADMIN_READ,
    INTELLIGENCE_READ,
)


V2_ROLE_INSTITUTIONAL_GOVERNOR: Final[str] = "institutional_governor"
V2_ROLE_EVIDENCE_OFFICER: Final[str] = "evidence_officer"
V2_ROLE_CLAIM_OPERATIONS_OFFICER: Final[str] = "claim_operations_officer"
V2_ROLE_VERIFICATION_OFFICER: Final[str] = "verification_officer"
V2_ROLE_INTELLIGENCE_ANALYST: Final[str] = "intelligence_analyst"
V2_ROLE_INDEPENDENT_REVIEWER: Final[str] = "independent_reviewer"
V2_ROLE_OBSERVER: Final[str] = "observer"

EXTERNAL_ROLE_REVIEWER: Final[str] = "external_reviewer"
EXTERNAL_ROLE_REFERENCE_PROVIDER: Final[str] = "reference_provider"
EXTERNAL_ROLE_COUNTERPARTY_REPRESENTATIVE: Final[str] = (
    "counterparty_representative"
)
EXTERNAL_ROLE_VALIDATOR: Final[str] = "external_validator"


# V1 compatibility mapping is intentionally narrow. It lets the current
# workspace owner/auditor participate in IEAN without importing V1
# capability constants into authorization_v2.
LEGACY_ROLE_TO_V2_RESPONSIBILITIES: Final[dict[str, frozenset[str]]] = {
    "owner": frozenset(
        {
            V2_ROLE_INSTITUTIONAL_GOVERNOR,
        }
    ),
    "operator": frozenset(
        {
            V2_ROLE_CLAIM_OPERATIONS_OFFICER,
        }
    ),
    "auditor": frozenset(
        {
            V2_ROLE_INDEPENDENT_REVIEWER,
        }
    ),
    "member": frozenset(
        {
            V2_ROLE_OBSERVER,
        }
    ),
}


ROLE_CAPABILITIES: Final[dict[str, frozenset[str]]] = {
    V2_ROLE_INSTITUTIONAL_GOVERNOR: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IDENTITY_READ,
            IDENTITY_MANAGE,
            MEMBERSHIP_READ,
            MEMBERSHIP_MANAGE,
            ROLE_READ,
            ROLE_MANAGE,
            DELEGATION_READ,
            DELEGATION_MANAGE,
            IEAN_PARTICIPANT_READ,
            IEAN_PARTICIPANT_MANAGE,
            IEAN_REQUEST_CREATE,
            IEAN_REQUEST_READ,
            IEAN_REQUEST_MANAGE,
            IEAN_REQUEST_REVOKE,
            IEAN_INVITATION_CREATE,
            IEAN_INVITATION_REVOKE,
            IEAN_SUBMISSION_READ,
            ADMIN_AUDIT_READ,
        }
    ),
    V2_ROLE_EVIDENCE_OFFICER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_PARTICIPANT_MANAGE,
            IEAN_REQUEST_CREATE,
            IEAN_REQUEST_READ,
            IEAN_REQUEST_MANAGE,
            IEAN_REQUEST_REVOKE,
            IEAN_INVITATION_CREATE,
            IEAN_INVITATION_REVOKE,
            IEAN_SUBMISSION_READ,
            IEAN_SUBMISSION_REVIEW,
            ADMIN_AUDIT_READ,
        }
    ),
    V2_ROLE_CLAIM_OPERATIONS_OFFICER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_REQUEST_CREATE,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
        }
    ),
    V2_ROLE_VERIFICATION_OFFICER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
            IEAN_SUBMISSION_REVIEW,
        }
    ),
    V2_ROLE_INTELLIGENCE_ANALYST: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
        }
    ),
    V2_ROLE_INDEPENDENT_REVIEWER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_REQUEST_READ,
            IEAN_SUBMISSION_READ,
            IEAN_SUBMISSION_REVIEW,
        }
    ),
    V2_ROLE_OBSERVER: frozenset(
        {
            INTELLIGENCE_READ,
            WORKSPACE_ADMIN_READ,
            IEAN_PARTICIPANT_READ,
        }
    ),
    EXTERNAL_ROLE_REVIEWER: frozenset({}),
    EXTERNAL_ROLE_REFERENCE_PROVIDER: frozenset({}),
    EXTERNAL_ROLE_COUNTERPARTY_REPRESENTATIVE: frozenset({}),
    EXTERNAL_ROLE_VALIDATOR: frozenset({}),
}


@dataclass(frozen=True, slots=True)
class PolicyDefinition:
    name: str
    required_capabilities: frozenset[str]


POLICY_REGISTRY: Final[dict[str, PolicyDefinition]] = {
    "intelligence.read": PolicyDefinition(
        name="intelligence.read",
        required_capabilities=frozenset({INTELLIGENCE_READ}),
    ),
    "iean.participant.read": PolicyDefinition(
        name="iean.participant.read",
        required_capabilities=frozenset({IEAN_PARTICIPANT_READ}),
    ),
    "iean.participant.manage": PolicyDefinition(
        name="iean.participant.manage",
        required_capabilities=frozenset({IEAN_PARTICIPANT_MANAGE}),
    ),
    "iean.request.create": PolicyDefinition(
        name="iean.request.create",
        required_capabilities=frozenset({IEAN_REQUEST_CREATE}),
    ),
    "iean.request.read": PolicyDefinition(
        name="iean.request.read",
        required_capabilities=frozenset({IEAN_REQUEST_READ}),
    ),
    "iean.request.manage": PolicyDefinition(
        name="iean.request.manage",
        required_capabilities=frozenset({IEAN_REQUEST_MANAGE}),
    ),
    "iean.request.revoke": PolicyDefinition(
        name="iean.request.revoke",
        required_capabilities=frozenset({IEAN_REQUEST_REVOKE}),
    ),
    "iean.invitation.create": PolicyDefinition(
        name="iean.invitation.create",
        required_capabilities=frozenset({IEAN_INVITATION_CREATE}),
    ),
    "iean.invitation.revoke": PolicyDefinition(
        name="iean.invitation.revoke",
        required_capabilities=frozenset({IEAN_INVITATION_REVOKE}),
    ),
    "iean.submission.read": PolicyDefinition(
        name="iean.submission.read",
        required_capabilities=frozenset({IEAN_SUBMISSION_READ}),
    ),
    "iean.submission.review": PolicyDefinition(
        name="iean.submission.review",
        required_capabilities=frozenset({IEAN_SUBMISSION_REVIEW}),
    ),
    "identity.read": PolicyDefinition(
        name="identity.read",
        required_capabilities=frozenset({IDENTITY_READ}),
    ),
    "identity.manage": PolicyDefinition(
        name="identity.manage",
        required_capabilities=frozenset({IDENTITY_MANAGE}),
    ),
    "membership.read": PolicyDefinition(
        name="membership.read",
        required_capabilities=frozenset({MEMBERSHIP_READ}),
    ),
    "membership.manage": PolicyDefinition(
        name="membership.manage",
        required_capabilities=frozenset({MEMBERSHIP_MANAGE}),
    ),
    "role.read": PolicyDefinition(
        name="role.read",
        required_capabilities=frozenset({ROLE_READ}),
    ),
    "role.manage": PolicyDefinition(
        name="role.manage",
        required_capabilities=frozenset({ROLE_MANAGE}),
    ),
    "delegation.read": PolicyDefinition(
        name="delegation.read",
        required_capabilities=frozenset({DELEGATION_READ}),
    ),
    "delegation.manage": PolicyDefinition(
        name="delegation.manage",
        required_capabilities=frozenset({DELEGATION_MANAGE}),
    ),
    "admin.audit.read": PolicyDefinition(
        name="admin.audit.read",
        required_capabilities=frozenset({ADMIN_AUDIT_READ}),
    ),
}


def responsibilities_for_legacy_role(role: str) -> frozenset[str]:
    return LEGACY_ROLE_TO_V2_RESPONSIBILITIES.get(
        str(role).strip().lower(),
        frozenset(),
    )


def capabilities_for_responsibilities(
    responsibilities: frozenset[str],
) -> frozenset[str]:
    combined: set[str] = set()
    for responsibility in responsibilities:
        combined.update(ROLE_CAPABILITIES.get(responsibility, frozenset()))
    return frozenset(combined)
