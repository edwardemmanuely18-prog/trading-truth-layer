"""Explicit rollout gate for V2 producer registration.

The shared engine defaults to DISABLED until a production retention-lock store
and one active, approved Ed25519 key are configured. ENFORCE never silently
falls back to a legacy storage/registration path.
"""
from __future__ import annotations

import os
from enum import Enum
from typing import Any, Mapping


class ArtifactIntegrityMode(str, Enum):
    DISABLED = "DISABLED"
    ENFORCE = "ENFORCE"


class ArtifactIntegrityConfigurationError(RuntimeError):
    """Runtime flag or required integration wiring is invalid."""


class ArtifactIntegrityCoordinator:
    def __init__(self, mode: ArtifactIntegrityMode | str, registrar: Any | None = None) -> None:
        try:
            self.mode = mode if isinstance(mode, ArtifactIntegrityMode) else ArtifactIntegrityMode(str(mode).strip().upper())
        except ValueError as exc:
            raise ArtifactIntegrityConfigurationError("TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE") from exc
        if self.mode is ArtifactIntegrityMode.ENFORCE and not callable(getattr(registrar, "register", None)):
            raise ArtifactIntegrityConfigurationError(
                "ENFORCE mode requires a configured ArtifactIntegrityRegistrationService; fail-open bypass is prohibited"
            )
        self._registrar = registrar

    @classmethod
    def from_environment(
        cls,
        registrar: Any | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> "ArtifactIntegrityCoordinator":
        source = os.environ if environ is None else environ
        raw = source.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
        return cls(raw, registrar)

    @property
    def enabled(self) -> bool:
        return self.mode is ArtifactIntegrityMode.ENFORCE

    def register(self, request: Any):
        if self.mode is ArtifactIntegrityMode.DISABLED:
            return None
        # Constructor guarantees a registrar exists in ENFORCE mode.
        return self._registrar.register(request)


__all__ = [
    "ArtifactIntegrityConfigurationError", "ArtifactIntegrityCoordinator", "ArtifactIntegrityMode",
]
