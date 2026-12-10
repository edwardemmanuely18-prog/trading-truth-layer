from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .authorization_context import AuthorizationContext
from .contracts import PrincipalKind, PrincipalRef
from .policies import ROLE_CAPABILITIES


def build_external_participant_context(
    *,
    participant_id: str,
    workspace_id: int,
    role: str,
    attributes: Mapping[str, Any] | None = None,
) -> AuthorizationContext:
    normalized_role = str(role).strip().lower()
    if normalized_role not in {
        "external_reviewer",
        "reference_provider",
        "counterparty_representative",
        "external_validator",
    }:
        raise ValueError(f"Unsupported external IEAN role: {role!r}")

    # External participants receive no workspace-wide V2 capabilities.
    # Their effective rights must come from an explicit, scoped grant.
    return AuthorizationContext.build(
        principal=PrincipalRef(
            kind=PrincipalKind.EXTERNAL_PARTICIPANT,
            principal_id=str(participant_id),
            workspace_id=workspace_id,
        ),
        responsibilities=frozenset({normalized_role}),
        capabilities=ROLE_CAPABILITIES[normalized_role],
        attributes={
            "external_role": normalized_role,
            **dict(attributes or {}),
        },
    )
