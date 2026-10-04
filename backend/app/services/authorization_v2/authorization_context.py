from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import FrozenSet, Mapping

from .contracts import PrincipalRef


@dataclass(frozen=True, slots=True)
class AuthorizationContext:
    principal: PrincipalRef
    responsibilities: FrozenSet[str]
    capabilities: FrozenSet[str]
    attributes: Mapping[str, object]
    evaluated_at: datetime

    @classmethod
    def build(
        cls,
        *,
        principal: PrincipalRef,
        responsibilities: FrozenSet[str],
        capabilities: FrozenSet[str],
        attributes: Mapping[str, object] | None = None,
        evaluated_at: datetime | None = None,
    ) -> "AuthorizationContext":
        return cls(
            principal=principal,
            responsibilities=frozenset(responsibilities),
            capabilities=frozenset(capabilities),
            attributes=dict(attributes or {}),
            evaluated_at=evaluated_at
            or datetime.now(timezone.utc),
        )

    def has_capability(self, capability: str) -> bool:
        return capability in self.capabilities
