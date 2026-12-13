"""Create a privacy-minimized local diagnostic bundle."""

from __future__ import annotations

import json
import platform
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .paths import AgentPaths
from .state import AgentStateStore


def create_support_bundle(
    paths: AgentPaths,
    output_file: Path | None = None,
) -> Path:
    paths.ensure_directories()
    created_at = datetime.now(timezone.utc)
    destination = output_file or (
        paths.support_dir / f"ttl-agent-support-{created_at:%Y%m%dT%H%M%SZ}.zip"
    )
    destination = Path(destination).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)

    state = AgentStateStore(paths.state_file).read() or {}
    safe_state = {
        key: state.get(key)
        for key in (
            "schema_version",
            "agent_version",
            "status",
            "started_at",
            "heartbeat_at",
            "last_scan_at",
            "last_scan_summary",
            "last_error_code",
            "cloud_connection_state",
            "cloud_last_error_code",
            "cloud_connected_at",
            "cloud_disconnected_at",
            "updated_at",
        )
        if key in state
    }
    diagnostics = {
        "agent_version": __version__,
        "platform": platform.system(),
        "platform_release": platform.release(),
        "architecture": platform.machine(),
        "generated_at": created_at.isoformat(),
        "state": safe_state,
    }

    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "diagnostics.json",
            json.dumps(diagnostics, ensure_ascii=False, indent=2, sort_keys=True),
        )
        for log_path in sorted(paths.log_dir.glob("agent.log*")):
            if log_path.is_file():
                archive.write(log_path, arcname=f"logs/{log_path.name}")

    return destination
