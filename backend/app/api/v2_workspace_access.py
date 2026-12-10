from __future__ import annotations

"""V2 compatibility adapters backed exclusively by canonical V2 assignments.

The legacy ``WorkspaceMembership.role`` field is descriptive/migration data;
it is not an authorization source. These adapters retain older function names
for existing routes while evaluating the corresponding V2 domain/capability.
"""

from fastapi import Depends, HTTPException

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    get_v2_workspace_authorization,
    require_v2_domain_access,
)
from app.models.user import User
from app.services.authorization_v2.capabilities import ADMIN_AUDIT_READ


_EVIDENCE_ACQUISITION_OPERATING = require_v2_domain_access(
    "evidence_acquisition", "operating"
)


def require_v2_workspace_operator_or_owner(
    access: V2WorkspaceAuthorization = Depends(_EVIDENCE_ACQUISITION_OPERATING),
) -> User:
    """Compatibility adapter for Import Center: requires Evidence Acquisition Operating."""
    return access.user


def require_v2_workspace_auditor_operator_or_owner(
    access: V2WorkspaceAuthorization = Depends(get_v2_workspace_authorization),
) -> User:
    """Compatibility adapter for audit reads: requires Administration audit-read capability."""
    if ADMIN_AUDIT_READ not in access.effective_access.capabilities:
        raise HTTPException(
            status_code=403,
            detail="Administration audit-read authority is required.",
        )
    return access.user
