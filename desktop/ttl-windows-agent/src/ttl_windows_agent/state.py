"""Atomic local Agent health-state persistence."""

from __future__ import annotations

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
