from __future__ import annotations

from typing import Final


# Canonical V2 capability vocabulary.
# Values are stable machine identifiers; display labels belong to the UI.
WORKSPACE_ADMIN_READ: Final[str] = "workspace.admin.read"

IDENTITY_READ: Final[str] = "identity.read"
IDENTITY_MANAGE: Final[str] = "identity.manage"

MEMBERSHIP_READ: Final[str] = "membership.read"
MEMBERSHIP_MANAGE: Final[str] = "membership.manage"

ROLE_READ: Final[str] = "role.read"
ROLE_MANAGE: Final[str] = "role.manage"

DELEGATION_READ: Final[str] = "delegation.read"
DELEGATION_MANAGE: Final[str] = "delegation.manage"

# IEAN: governed external evidence participation.
IEAN_PARTICIPANT_READ: Final[str] = "iean.participant.read"
IEAN_PARTICIPANT_MANAGE: Final[str] = "iean.participant.manage"

IEAN_REQUEST_CREATE: Final[str] = "iean.request.create"
IEAN_REQUEST_READ: Final[str] = "iean.request.read"
IEAN_REQUEST_MANAGE: Final[str] = "iean.request.manage"
IEAN_REQUEST_REVOKE: Final[str] = "iean.request.revoke"

IEAN_INVITATION_CREATE: Final[str] = "iean.invitation.create"
IEAN_INVITATION_REVOKE: Final[str] = "iean.invitation.revoke"

IEAN_SUBMISSION_CREATE: Final[str] = "iean.submission.create"
IEAN_SUBMISSION_READ: Final[str] = "iean.submission.read"
IEAN_SUBMISSION_REVIEW: Final[str] = "iean.submission.review"

# Administrative audit visibility.
ADMIN_AUDIT_READ: Final[str] = "admin.audit.read"

# Future V2 surfaces reserve capability identifiers without assigning them
# to legacy roles during the IEAN foundation phase.
CLAIMS_READ: Final[str] = "claims.read"
CLAIMS_MANAGE: Final[str] = "claims.manage"
VERIFICATION_READ: Final[str] = "verification.read"
VERIFICATION_EXECUTE: Final[str] = "verification.execute"
INTELLIGENCE_READ: Final[str] = "intelligence.read"

ALL_CAPABILITIES: Final[frozenset[str]] = frozenset(
    {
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
        IEAN_SUBMISSION_CREATE,
        IEAN_SUBMISSION_READ,
        IEAN_SUBMISSION_REVIEW,
        ADMIN_AUDIT_READ,
        CLAIMS_READ,
        CLAIMS_MANAGE,
        VERIFICATION_READ,
        VERIFICATION_EXECUTE,
        INTELLIGENCE_READ,
    }
)


def normalize_capability(value: str) -> str:
    capability = str(value).strip().lower()
    if capability not in ALL_CAPABILITIES:
        raise ValueError(f"Unknown V2 capability: {value!r}")
    return capability
