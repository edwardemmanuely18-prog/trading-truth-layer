"""Compatibility exports for V2 routes migrated to the canonical dependency.

The canonical implementation lives in ``app.api.authorization_v2_deps``.
This module remains temporarily so existing IIS/TI imports keep working while
all V2 consumers converge on one policy boundary.
"""

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    get_v2_workspace_authorization,
    require_v2_capability,
    require_v2_investigation_capability,
    require_v2_intelligence_access,
    require_v2_workspace_access,
    require_v2_domain_access,
)

__all__ = [
    "V2WorkspaceAuthorization",
    "get_v2_workspace_authorization",
    "require_v2_workspace_access",
    "require_v2_domain_access",
    "require_v2_capability",
    "require_v2_investigation_capability",
    "require_v2_intelligence_access",
]
