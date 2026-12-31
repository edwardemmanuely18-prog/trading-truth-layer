"""Cross-platform paths and discovery helpers for TTL IBKR Bridge."""
from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Iterable

APP_VENDOR = "Trading Truth Layer"
APP_NAME = "IBKR Bridge"


def get_user_data_dir(*, system: str | None = None, home: Path | None = None,
                      environ: dict[str, str] | None = None) -> Path:
    """Return the per-user application data directory without requiring admin access."""
    system_name = (system or platform.system()).lower()
    user_home = Path(home or Path.home())
    env = os.environ if environ is None else environ
    if system_name.startswith("win"):
        root = Path(env.get("LOCALAPPDATA") or (user_home / "AppData" / "Local"))
    elif system_name in {"darwin", "mac", "macos"}:
        root = user_home / "Library" / "Application Support"
    else:
        root = Path(env.get("XDG_CONFIG_HOME") or (user_home / ".config"))
    return root / APP_VENDOR / APP_NAME


def get_profile_path() -> Path:
    """Path of the installed, non-secret connection profile."""
    return get_user_data_dir() / "connection-profile.json"


def _sdk_candidates(
    configured_path: str | Path | None = None,
    *,
    system: str | None = None,
    home: Path | None = None,
    windows_install_root: Path | None = None,
) -> Iterable[Path]:
    if configured_path:
        yield Path(configured_path).expanduser()
    env_path = os.environ.get("TTL_IBKR_TWS_API_PATH")
    if env_path:
        yield Path(env_path).expanduser()
    system_name = (system or platform.system()).lower()
    user_home = Path(home or Path.home())
    if system_name == "windows":
        # The official IBKR Windows installer may append its version to the
        # default "TWS API" directory (for example, "TWS API 10xx.xx").
        # Search those installation roots as well as common per-user layouts.
        root = Path(windows_install_root or "C:/")
        yield root / "TWS API" / "source" / "pythonclient"
        for install_root in root.glob("TWS API*"):
            yield install_root / "source" / "pythonclient"
        yield user_home / "TWS API" / "source" / "pythonclient"
        yield user_home / "Documents" / "TWS API" / "source" / "pythonclient"
        yield user_home / "Downloads" / "TWS API" / "source" / "pythonclient"
    elif system_name == "darwin":
        yield user_home / "IBJts" / "source" / "pythonclient"
        yield user_home / "TWS API" / "source" / "pythonclient"
        yield user_home / "Downloads" / "IBJts" / "source" / "pythonclient"
        yield user_home / "Downloads" / "TWS API" / "source" / "pythonclient"


def _is_ibkr_python_client(package_dir: Path) -> bool:
    """Require the core official SDK modules before accepting a candidate."""
    required_modules = ("client.py", "contract.py", "wrapper.py")
    return package_dir.is_dir() and all((package_dir / name).is_file() for name in required_modules)


def find_ibkr_python_client(configured_path: str | Path | None = None) -> Path | None:
    """Find the official IBKR Python client source folder, without downloading code."""
    for candidate in _sdk_candidates(configured_path):
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if _is_ibkr_python_client(resolved / "ibapi"):
            return resolved
        if resolved.name.lower() == "ibapi" and _is_ibkr_python_client(resolved):
            return resolved.parent
    return None
