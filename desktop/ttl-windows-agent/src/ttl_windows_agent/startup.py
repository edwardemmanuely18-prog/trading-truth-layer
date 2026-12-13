"""Opt-in per-user Windows logon startup registration."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any


_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "TTLWindowsAgent"


class StartupRegistrationError(RuntimeError):
    pass


def _load_winreg(platform_name: str | None, winreg_module: Any | None) -> Any:
    if (platform_name or os.name).casefold() not in {"nt", "windows"}:
        raise StartupRegistrationError("Windows startup registration is available only on Windows.")
    if winreg_module is not None:
        return winreg_module
    try:
        import winreg
    except ImportError as exc:
        raise StartupRegistrationError("Windows registry APIs are unavailable.") from exc
    return winreg


def _packaged_executable(executable: str | Path | None) -> Path:
    if executable is not None:
        candidate = Path(executable)
    else:
        if not getattr(sys, "frozen", False):
            raise StartupRegistrationError(
                "Startup registration is disabled for source/development runs. "
                "Install the packaged TTL Windows Agent executables first."
            )
        candidate = Path(sys.executable).expanduser().resolve()
        if candidate.stem.casefold() == "ttlwindowsagentcli":
            candidate = candidate.with_name("TTLWindowsAgent.exe")

    candidate = candidate.expanduser().resolve()
    if not candidate.is_file():
        raise StartupRegistrationError("The packaged TTL Windows Agent tray executable does not exist.")
    return candidate


def install_startup(
    *,
    executable: str | Path | None = None,
    platform_name: str | None = None,
    winreg_module: Any | None = None,
) -> str:
    winreg = _load_winreg(platform_name, winreg_module)
    binary = _packaged_executable(executable)
    command = subprocess.list2cmdline([str(binary), "run", "--tray", "--background"])

    key = winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER,
        _RUN_KEY,
        0,
        winreg.KEY_SET_VALUE,
    )
    try:
        winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, command)
    finally:
        winreg.CloseKey(key)
    return command


def remove_startup(
    *,
    platform_name: str | None = None,
    winreg_module: Any | None = None,
) -> bool:
    winreg = _load_winreg(platform_name, winreg_module)
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            _RUN_KEY,
            0,
            winreg.KEY_SET_VALUE,
        )
    except FileNotFoundError:
        return False

    try:
        try:
            winreg.DeleteValue(key, _VALUE_NAME)
        except FileNotFoundError:
            return False
    finally:
        winreg.CloseKey(key)
    return True
