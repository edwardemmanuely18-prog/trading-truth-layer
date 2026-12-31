"""Fail-closed access to supported operating-system credential stores."""
from __future__ import annotations

import platform
from typing import Any


def get_secure_keyring(*, system: str | None = None, keyring_module: Any | None = None,
                       backend: Any | None = None) -> Any:
    """Return only Windows Credential Manager or macOS Keychain.

    Explicit backend selection avoids a silent plaintext or third-party fallback.
    """
    if keyring_module is None:
        import keyring as keyring_module

    system_name = (system or platform.system()).lower()

    if backend is None:
        if system_name.startswith("win"):
            from keyring.backends.Windows import WinVaultKeyring
            backend = WinVaultKeyring()
        elif system_name in {"darwin", "mac", "macos"}:
            from keyring.backends.macOS import Keyring as MacOSKeyring
            backend = MacOSKeyring()
        else:
            raise RuntimeError("TTL IBKR Bridge secure profile storage is supported on Windows and macOS only.")

    module = backend.__class__.__module__.lower()
    name = backend.__class__.__name__.lower()
    try:
        priority = float(getattr(backend, "priority", 0))
    except (TypeError, ValueError):
        priority = 0

    if priority <= 0:
        raise RuntimeError("The operating-system credential store is unavailable.")

    if system_name.startswith("win"):
        supported = "keyring.backends.windows" in module and name == "winvaultkeyring"
    elif system_name in {"darwin", "mac", "macos"}:
        supported = "keyring.backends.macos" in module and name == "keyring"
    else:
        supported = False

    if not supported:
        raise RuntimeError("The active credential backend is not the required operating-system credential store.")

    keyring_module.set_keyring(backend)
    return keyring_module
