"""Fail-closed Windows Credential Manager / macOS Keychain storage."""

from __future__ import annotations

import platform
import re
from typing import Any, Protocol


class CredentialStoreError(RuntimeError):
    """The requested OS credential-store operation could not be completed."""


class CredentialStore(Protocol):
    def set_secret(self, reference: str, value: str) -> None: ...
    def get_secret(self, reference: str) -> str | None: ...
    def delete_secret(self, reference: str) -> bool: ...


class OSCredentialStore:
    """Store opaque secrets only in an explicitly supported OS keyring.

    The backend is selected explicitly rather than accepting keyring's
    automatic backend search, which could silently select a plaintext or
    third-party fallback.
    """

    DEFAULT_SERVICE_NAME = "com.tradingtruthlayer.local-provider-connector"
    _REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
    _MAX_SECRET_LENGTH = 16_384

    def __init__(
        self,
        *,
        service_name: str = DEFAULT_SERVICE_NAME,
        system: str | None = None,
        keyring_module: Any | None = None,
        backend: Any | None = None,
    ) -> None:
        if not isinstance(service_name, str) or not service_name.strip() or len(service_name) > 128:
            raise CredentialStoreError("The credential-store service name is invalid.")

        self.service_name = service_name
        self.system = (system or platform.system()).strip().casefold()

        try:
            if keyring_module is None:
                import keyring as keyring_module
            selected_backend = backend or self._create_os_backend()
            self._validate_backend(selected_backend)
            keyring_module.set_keyring(selected_backend)
        except CredentialStoreError:
            raise
        except Exception as exc:
            raise CredentialStoreError(
                "The supported operating-system credential store is unavailable."
            ) from exc

        self._keyring = keyring_module

    def _create_os_backend(self) -> Any:
        if self.system in {"windows", "win32", "win"}:
            from keyring.backends.Windows import WinVaultKeyring
            return WinVaultKeyring()
        if self.system in {"darwin", "mac", "macos"}:
            from keyring.backends.macOS import Keyring
            return Keyring()
        raise CredentialStoreError(
            "LPC credential storage is supported on Windows Credential Manager and macOS Keychain only."
        )

    def _validate_backend(self, backend: Any) -> None:
        module = backend.__class__.__module__.casefold()
        name = backend.__class__.__name__.casefold()
        try:
            priority = float(getattr(backend, "priority", 0))
        except (TypeError, ValueError):
            priority = 0.0

        if priority <= 0:
            raise CredentialStoreError("The operating-system credential store is unavailable.")

        if self.system in {"windows", "win32", "win"}:
            supported = module == "keyring.backends.windows" and name in {"windowsbackend", "winvaultkeyring"}
        elif self.system in {"darwin", "mac", "macos"}:
            supported = module == "keyring.backends.macos" and name in {"macosbackend", "keyring"}
        else:
            supported = False

        if not supported:
            raise CredentialStoreError(
                "The selected credential backend is not the required operating-system store."
            )

    @classmethod
    def _validate_reference(cls, reference: str) -> str:
        value = str(reference or "").strip()
        if not cls._REFERENCE_PATTERN.fullmatch(value):
            raise CredentialStoreError("The credential reference is invalid.")
        return value

    def set_secret(self, reference: str, value: str) -> None:
        key = self._validate_reference(reference)
        if not isinstance(value, str) or not value or len(value) > self._MAX_SECRET_LENGTH:
            raise CredentialStoreError("The secret value is empty or exceeds the supported size.")
        try:
            self._keyring.set_password(self.service_name, key, value)
        except Exception as exc:
            raise CredentialStoreError("The operating-system credential could not be stored.") from exc

    def get_secret(self, reference: str) -> str | None:
        key = self._validate_reference(reference)
        try:
            value = self._keyring.get_password(self.service_name, key)
        except Exception as exc:
            raise CredentialStoreError("The operating-system credential could not be retrieved.") from exc
        if value is None:
            return None
        if not isinstance(value, str):
            raise CredentialStoreError("The operating-system credential has an invalid value type.")
        return value

    def delete_secret(self, reference: str) -> bool:
        key = self._validate_reference(reference)
        try:
            existing = self._keyring.get_password(self.service_name, key)
            if existing is None:
                return False
            self._keyring.delete_password(self.service_name, key)
        except Exception as exc:
            raise CredentialStoreError("The operating-system credential could not be deleted.") from exc
        return True
