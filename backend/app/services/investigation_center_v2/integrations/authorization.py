from __future__ import annotations

"""Narrow bridge to the platform's Authorization V2 layer.

Authorization V2 remains the canonical identity, membership and capability
engine. IIS adds mandatory case-level assignment and conflict checks in
policies.access_policy; workspace capabilities never bypass those checks.
"""

from app.services.investigation_center_v2.policies.access_policy import (
    CaseAccessDenied,
    require_case_access,
)


class IISAuthorizationBridge:
    def __init__(self, db) -> None:
        self.db = db

    def require_case_action(self, *, workspace_id: int, investigation_id: str, principal_id: str, action: str, purpose: str):
        return require_case_access(
            self.db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=principal_id,
            action=action,
            purpose=purpose,
        )


__all__ = ["IISAuthorizationBridge", "CaseAccessDenied"]
