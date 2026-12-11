from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .authorization_context import AuthorizationContext
from .contracts import PrincipalKind, PrincipalRef
from .capabilities import (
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
)
from .policies import (
    LEGACY_ROLE_TO_V2_RESPONSIBILITIES,
    capabilities_for_responsibilities,
)


def build_internal_context(
    *,
    user_id: int,
    workspace_id: int,
    membership_role: str,
    attributes: Mapping[str, Any] | None = None,
) -> AuthorizationContext:
    role = str(membership_role).strip().lower()
    responsibilities = LEGACY_ROLE_TO_V2_RESPONSIBILITIES.get(
        role,
        frozenset(),
    )
    # The legacy role adapter remains only for IEAN internal control-plane
    # compatibility. It must never mint broad Workspace Administration,
    # Claims, IIS, Billing or other cross-domain V2 capabilities.
    iean_capability_allowlist = frozenset({
        IEAN_INVITATION_CREATE, IEAN_INVITATION_REVOKE,
        IEAN_PARTICIPANT_MANAGE, IEAN_PARTICIPANT_READ,
        IEAN_REQUEST_CREATE, IEAN_REQUEST_MANAGE, IEAN_REQUEST_READ,
        IEAN_REQUEST_REVOKE, IEAN_SUBMISSION_READ, IEAN_SUBMISSION_REVIEW,
    })
    capabilities = capabilities_for_responsibilities(responsibilities).intersection(iean_capability_allowlist)

    return AuthorizationContext.build(
        principal=PrincipalRef(
            kind=PrincipalKind.INTERNAL_USER,
            principal_id=str(user_id),
            workspace_id=workspace_id,
        ),
        responsibilities=responsibilities,
        capabilities=capabilities,
        attributes={
            "legacy_workspace_role": role,
            **dict(attributes or {}),
        },
    )
