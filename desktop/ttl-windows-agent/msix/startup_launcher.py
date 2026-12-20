"""MSIX startup-task bridge.

Windows launches this small packaged executable at sign-in. It starts the
main Agent in the existing non-interactive background mode so an unpaired
device never opens the first-run activation window during sign-in.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable


def build_background_command(launcher_path: str | Path) -> list[str]:
    launcher = Path(launcher_path).expanduser().resolve()
    agent = launcher.with_name("TTLWindowsAgent.exe")
    if not agent.is_file():
        raise FileNotFoundError("TTLWindowsAgent.exe is missing beside the MSIX startup launcher.")
    return [str(agent), "run", "--tray", "--background"]


def launch_background(
    *,
    launcher_path: str | Path | None = None,
    platform_name: str | None = None,
    popen: Callable[..., Any] | None = None,
) -> int:
    current_platform = (platform_name or os.name).casefold()
    if current_platform not in {"nt", "windows"}:
        return 2

    launcher = launcher_path if launcher_path is not None else sys.executable
    try:
        command = build_background_command(launcher)
        (popen or subprocess.Popen)(
            command,
            cwd=str(Path(command[0]).parent),
            close_fds=True,
        )
    except (FileNotFoundError, OSError):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(launch_background())
