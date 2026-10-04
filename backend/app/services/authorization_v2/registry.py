from __future__ import annotations

from .capabilities import ALL_CAPABILITIES, normalize_capability
from .errors import CapabilityNotRegistered, PolicyNotRegistered
from .policies import POLICY_REGISTRY, PolicyDefinition


class AuthorizationRegistry:
    """Read-only registry of V2 capabilities and policies."""

    def capabilities(self) -> frozenset[str]:
        return ALL_CAPABILITIES

    def require_capability(self, capability: str) -> str:
        try:
            return normalize_capability(capability)
        except ValueError as exc:
            raise CapabilityNotRegistered(str(exc)) from exc

    def policy(self, name: str) -> PolicyDefinition:
        key = str(name).strip().lower()
        try:
            return POLICY_REGISTRY[key]
        except KeyError as exc:
            raise PolicyNotRegistered(
                f"V2 authorization policy is not registered: {name}"
            ) from exc
