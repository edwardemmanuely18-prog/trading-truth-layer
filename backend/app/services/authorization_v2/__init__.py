"""Canonical V2 authorization domain.

V2 authorization is capability-, resource-, scope-, and time-aware.
The legacy ``app.services.authorization`` package remains untouched for
V1 compatibility.
"""

from .authorization_service import AuthorizationService
from .sqlalchemy_grant_store import SQLAlchemyAuthorizationGrantStore
from .capabilities import (
    INTELLIGENCE_READ,
    ALL_CAPABILITIES,
    IEAN_INVITATION_CREATE,
    IEAN_INVITATION_REVOKE,
    IEAN_PARTICIPANT_MANAGE,
    IEAN_PARTICIPANT_READ,
    IEAN_REQUEST_CREATE,
    IEAN_REQUEST_MANAGE,
    IEAN_REQUEST_READ,
    IEAN_REQUEST_REVOKE,
    IEAN_SUBMISSION_CREATE,
    IEAN_SUBMISSION_READ,
    IEAN_SUBMISSION_REVIEW,
)
from .contracts import (
    AuthorizationDecision,
    AuthorizationGrant,
    AuthorizationRequest,
    PrincipalRef,
    ResourceRef,
    ResourceScope,
)

__all__ = [
    "AuthorizationService",
    "AuthorizationDecision",
    "AuthorizationGrant",
    "AuthorizationRequest",
    "PrincipalRef",
    "ResourceRef",
    "ResourceScope",
    "ALL_CAPABILITIES",
    "INTELLIGENCE_READ",
    "IEAN_PARTICIPANT_READ",
    "IEAN_PARTICIPANT_MANAGE",
    "IEAN_REQUEST_CREATE",
    "IEAN_REQUEST_READ",
    "IEAN_REQUEST_MANAGE",
    "IEAN_REQUEST_REVOKE",
    "IEAN_INVITATION_CREATE",
    "IEAN_INVITATION_REVOKE",
    "IEAN_SUBMISSION_CREATE",
    "IEAN_SUBMISSION_READ",
    "IEAN_SUBMISSION_REVIEW",
]
