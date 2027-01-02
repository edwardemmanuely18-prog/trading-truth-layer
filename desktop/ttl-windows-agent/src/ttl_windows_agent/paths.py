"""Per-user storage paths for the TTL Windows Agent."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True, slots=True)
class AgentPaths:
    root: Path

    @property
    def state_file(self) -> Path:
        return self.root / "agent-state.json"

    @property
    def open_request_file(self) -> Path:
        """Local marker used by a second shortcut launch to reveal the live UI."""
        return self.root / "open-dashboard.request"

    @property
    def identity_file(self) -> Path:
        return self.root / "device-identity.dpapi.json"

    @property
    def lock_file(self) -> Path:
        return self.root / "agent.lock"

    @property
    def ninjatrader_bridge_key_file(self) -> Path:
        """DPAPI-protected, per-user key shared with the local NinjaTrader AddOn."""
        return self.root / "ninjatrader-bridge-key.dpapi.json"

    def provider_connector_identity_file(self, enrollment_id: str) -> Path:
        """Return an enrollment-specific identity path without accepting path fragments."""
        import uuid

        try:
            normalized = str(uuid.UUID(str(enrollment_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Provider enrollment ID must be a UUID.") from exc
        return self.root / "provider-connectors" / f"{normalized}.dpapi.json"

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"

    @property
    def log_file(self) -> Path:
        return self.log_dir / "agent.log"

    @property
    def support_dir(self) -> Path:
        return self.root / "support"

    def ensure_directories(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.support_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        home: Path | None = None,
        system: str | None = None,
    ) -> "AgentPaths":
        env = environ if environ is not None else os.environ
        os_name = (system or platform.system()).casefold()

        if os_name == "windows":
            base = env.get("LOCALAPPDATA")
            if not base:
                base = str((home or Path.home()) / "AppData" / "Local")
        else:
            base = env.get("XDG_STATE_HOME")
            if not base:
                base = str((home or Path.home()) / ".local" / "state")

        return cls(Path(base) / "Trading Truth Layer" / "Windows Agent")
