"""Atomic local Agent health-state persistence."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Mapping

from . import __version__


def utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgentStateStore:
    """Persist operational health and replay sequence; never persist secrets."""

    def __init__(self, state_file: Path) -> None:
        self.state_file = Path(state_file)
        self._lock = RLock()

    def update(self, **changes: Any) -> dict[str, Any]:
        with self._lock:
            current = self.read() or {}
            current.update(changes)
            current["schema_version"] = 1
            current["agent_version"] = __version__
            current["updated_at"] = utc_iso_now()
            self._write_atomic(current)
            return current

    def initialize(self, *, pid: int) -> dict[str, Any]:
        current = self.read() or {}
        return self.update(
            status="starting",
            pid=int(pid),
            started_at=utc_iso_now(),
            heartbeat_at=utc_iso_now(),
            last_scan_at=current.get("last_scan_at"),
            last_scan_summary=current.get("last_scan_summary"),
            last_error_code=None,
            transport_sequence=int(current.get("transport_sequence") or 0),
        )

    def heartbeat(self, *, status: str, last_error_code: str | None = None) -> dict[str, Any]:
        return self.update(
            status=status,
            heartbeat_at=utc_iso_now(),
            last_error_code=last_error_code,
        )

    def record_scan(self, *, summary: Mapping[str, Any]) -> dict[str, Any]:
        return self.update(
            last_scan_at=utc_iso_now(),
            last_scan_summary=dict(summary),
            last_error_code=None,
            status="running",
        )

    def set_mt5_read_only_consent(self, enabled: bool) -> dict[str, Any]:
        """Atomically persist consent epoch and invalidate any old account preview."""
        if not isinstance(enabled, bool):
            raise TypeError("MT5 consent must be an explicit boolean value.")

        with self._lock:
            current = self.read() or {}
            previous_enabled = current.get("mt5_read_only_session_discovery_enabled") is True
            try:
                epoch = max(0, int(current.get("mt5_consent_epoch") or 0))
            except (TypeError, ValueError):
                epoch = 0

            if previous_enabled != enabled:
                epoch += 1
                projection = current.get("last_inventory_projection")
                if isinstance(projection, dict):
                    projection = copy.deepcopy(projection)
                    providers = projection.get("providers")
                    if isinstance(providers, list):
                        for provider in providers:
                            if not isinstance(provider, dict) or provider.get("provider_key") != "mt5":
                                continue
                            provider["accounts"] = []
                            provider["readiness"] = {
                                "status": (
                                    "native_session_refresh_required"
                                    if enabled
                                    else "native_session_consent_required"
                                ),
                                "reason_code": (
                                    "mt5_consent_changed_refresh_required"
                                    if enabled
                                    else "mt5_local_session_discovery_not_enabled"
                                ),
                                "checked_at": utc_iso_now(),
                            }
                    current["last_inventory_projection"] = projection

            current["mt5_read_only_session_discovery_enabled"] = enabled
            current["mt5_consent_epoch"] = epoch
            current["schema_version"] = 1
            current["agent_version"] = __version__
            current["updated_at"] = utc_iso_now()
            self._write_atomic(current)
            return current

    def commit_inventory_projection(
        self,
        projection: Mapping[str, Any],
        *,
        expected_mt5_consent_epoch: int,
    ) -> dict[str, Any]:
        """Atomically commit inventory only if MT5 consent is still current.

        A discovery scan may overlap a user revoking or re-enabling MT5 access.
        In that case the scan's account preview is discarded so stale results
        cannot overwrite the cleared projection or be sent by the transport.
        """
        if expected_mt5_consent_epoch < 0:
            raise ValueError("expected MT5 consent epoch cannot be negative")

        with self._lock:
            current = self.read() or {}
            committed = copy.deepcopy(dict(projection))
            try:
                current_epoch = max(0, int(current.get("mt5_consent_epoch") or 0))
            except (TypeError, ValueError):
                current_epoch = 0
            consent_enabled = current.get("mt5_read_only_session_discovery_enabled") is True
            consent_unchanged = current_epoch == expected_mt5_consent_epoch

            if not consent_enabled or not consent_unchanged:
                providers = committed.get("providers")
                if isinstance(providers, list):
                    for provider in providers:
                        if not isinstance(provider, dict) or provider.get("provider_key") != "mt5":
                            continue
                        provider["accounts"] = []
                        if consent_enabled and not consent_unchanged:
                            provider["readiness"] = {
                                "status": "native_session_refresh_required",
                                "reason_code": "mt5_consent_changed_during_scan",
                                "checked_at": utc_iso_now(),
                            }
                        else:
                            provider["readiness"] = {
                                "status": "native_session_consent_required",
                                "reason_code": "mt5_local_session_discovery_not_enabled",
                                "checked_at": utc_iso_now(),
                            }

            current["last_inventory_projection"] = committed
            current["schema_version"] = 1
            current["agent_version"] = __version__
            current["updated_at"] = utc_iso_now()
            self._write_atomic(current)
            return current

    def ensure_transport_sequence(self, minimum: int) -> int:
        """Advance local sequence to at least the server's last accepted value."""
        if minimum < 0:
            raise ValueError("minimum transport sequence cannot be negative")
        with self._lock:
            current = self.read() or {}
            value = max(int(current.get("transport_sequence") or 0), int(minimum))
            current["transport_sequence"] = value
            current["schema_version"] = 1
            current["agent_version"] = __version__
            current["updated_at"] = utc_iso_now()
            self._write_atomic(current)
            return value

    def next_transport_sequence(self) -> int:
        with self._lock:
            current = self.read() or {}
            value = int(current.get("transport_sequence") or 0) + 1
            current["transport_sequence"] = value
            current["schema_version"] = 1
            current["agent_version"] = __version__
            current["updated_at"] = utc_iso_now()
            self._write_atomic(current)
            return value

    def read(self) -> dict[str, Any] | None:
        with self._lock:
            try:
                raw = self.state_file.read_text(encoding="utf-8")
                value = json.loads(raw)
            except FileNotFoundError:
                return None
            except (OSError, json.JSONDecodeError):
                return None
            if not isinstance(value, dict):
                return None
            return value

    def _write_atomic(self, value: Mapping[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=".agent-state-",
            suffix=".tmp",
            dir=self.state_file.parent,
            text=True,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self.state_file)
        except Exception:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass
            raise
