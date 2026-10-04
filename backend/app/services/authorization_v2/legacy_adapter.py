from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .authorization_context import AuthorizationContext
from .contracts import PrincipalKind, PrincipalRef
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
    capabilities = capabilities_for_responsibilities(responsibilities)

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
