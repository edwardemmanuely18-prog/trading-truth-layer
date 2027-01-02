"""Per-user application-data paths for supported desktop platforms."""

from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Mapping


class UnsupportedPlatformError(RuntimeError):
    """Raised when no explicitly supported desktop profile exists."""


APP_VENDOR = "Trading Truth Layer"
APP_NAME = "Local Provider Connector"


def application_data_dir(
    *,
    system: str | None = None,
    home: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
    app_name: str = APP_NAME,
) -> Path:
    """Return the current user's LPC data directory.

    Windows uses LOCALAPPDATA (with a conventional per-user fallback); macOS
    uses ~/Library/Application Support. Linux is intentionally rejected until
    its institutional-service profile is separately specified and accepted.
    """
    system_name = (platform.system() if system is None else system).strip().casefold()
    user_home = Path(home) if home is not None else Path.home()
    env = os.environ if environ is None else environ

    if system_name in {"windows", "win32", "win"}:
        root_value = env.get("LOCALAPPDATA")
        root = Path(root_value) if root_value else user_home / "AppData" / "Local"
    elif system_name in {"darwin", "mac", "macos"}:
        root = user_home / "Library" / "Application Support"
    else:
        raise UnsupportedPlatformError(
            "The LPC desktop runtime currently supports Windows and macOS only."
        )

    if (
        not isinstance(app_name, str)
        or not app_name.strip()
        or app_name.strip() in {".", ".."}
        or "/" in app_name
        or "\\" in app_name
        or "\\x00" in app_name
        or Path(app_name).name != app_name
    ):
        raise ValueError("Application data directory name is invalid.")
    return root / APP_VENDOR / app_name.strip()
