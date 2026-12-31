"""Fail-closed access to the supported operating-system credential stores."""
from __future__ import annotations

import platform
from typing import Any


def get_secure_keyring(*, system: str | None = None, keyring_module: Any | None = None) -> Any:
    """Return Windows Credential Manager or macOS Keychain only."""
    if keyring_module is None:
        import keyring as keyring_module

    system_name = (system or platform.system()).lower()
    backend = keyring_module.get_keyring()
    module = backend.__class__.__module__.lower()
    name = backend.__class__.__name__.lower()
    try:
        priority = float(getattr(backend, "priority", 0))
    except (TypeError, ValueError):
        priority = 0

    if priority <= 0:
        raise RuntimeError("No supported operating-system credential store is available.")

    if system_name.startswith("win"):
        if not ("windows" in module or "winvault" in name or "win32" in name):
            raise RuntimeError("Windows Credential Manager is not the active keyring backend.")
        return keyring_module

    if system_name in {"darwin", "mac", "macos"}:
        if not ("macos" in module or "keychain" in module):
            raise RuntimeError("macOS Keychain is not the active keyring backend.")
        return keyring_module

    raise RuntimeError("TTL IBKR Bridge secure profile storage is supported on Windows and macOS only.")
