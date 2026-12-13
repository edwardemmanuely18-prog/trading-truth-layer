"""Locally generated Agent identity stored as a DPAPI-protected envelope."""

from __future__ import annotations

import base64
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .data_protection import DataProtector, WindowsDPAPIProtector


class DeviceIdentityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    agent_id: str
    access_token: str
    private_key: bytes
    api_base_url: str

    @property
    def public_key_hex(self) -> str:
        public_key = Ed25519PrivateKey.from_private_bytes(self.private_key).public_key()
        public_bytes = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return public_bytes.hex()

    def sign(self, message: bytes) -> bytes:
        return Ed25519PrivateKey.from_private_bytes(self.private_key).sign(message)


def normalize_api_base_url(value: str) -> str:
    normalized = str(value or "").strip()
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise DeviceIdentityError("API base URL must be an absolute HTTPS URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise DeviceIdentityError("API base URL must not contain user info, query, or fragment.")
    local_http = parsed.scheme == "http" and parsed.hostname.casefold() in {
        "localhost", "127.0.0.1", "::1",
    }
    if parsed.scheme != "https" and not local_http:
        raise DeviceIdentityError("HTTP is permitted only for localhost development.")
    if parsed.port not in (None, 80, 443, 8000, 8001, 8080):
        raise DeviceIdentityError("API base URL uses an unsupported port.")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


class DeviceIdentityStore:
    """Persist identity only as a DPAPI-protected ciphertext envelope."""

    def __init__(self, path: Path, protector: DataProtector | None = None) -> None:
        self.path = Path(path)
        self.protector = protector or WindowsDPAPIProtector()

    def exists(self) -> bool:
        return self.path.is_file()

    def save(self, identity: DeviceIdentity) -> None:
        if not identity.agent_id or not identity.access_token or len(identity.private_key) != 32:
            raise DeviceIdentityError("Device identity fields are invalid.")
        payload = {
            "schema_version": 1,
            "agent_id": identity.agent_id,
            "access_token": identity.access_token,
            "private_key": base64.urlsafe_b64encode(identity.private_key).decode("ascii"),
            "api_base_url": normalize_api_base_url(identity.api_base_url),
        }
        plaintext = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ciphertext = self.protector.protect(plaintext)
        envelope = {
            "schema_version": 1,
            "protection": "windows-dpapi-current-user",
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        self._write_atomic(json.dumps(envelope, sort_keys=True, indent=2).encode("utf-8"))

    def load(self) -> DeviceIdentity | None:
        try:
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError) as exc:
            raise DeviceIdentityError("Stored Agent identity envelope is unreadable.") from exc

        if (
            not isinstance(envelope, dict)
            or envelope.get("schema_version") != 1
            or envelope.get("protection") != "windows-dpapi-current-user"
            or not isinstance(envelope.get("ciphertext"), str)
        ):
            raise DeviceIdentityError("Stored Agent identity envelope has an unsupported format.")

        try:
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            plaintext = self.protector.unprotect(ciphertext)
            payload = json.loads(plaintext.decode("utf-8"))
            private_key = base64.urlsafe_b64decode(payload["private_key"].encode("ascii"))
            identity = DeviceIdentity(
                agent_id=str(payload["agent_id"]),
                access_token=str(payload["access_token"]),
                private_key=private_key,
                api_base_url=normalize_api_base_url(payload["api_base_url"]),
            )
        except Exception as exc:
            raise DeviceIdentityError("Stored Agent identity could not be decrypted or validated.") from exc

        if len(identity.private_key) != 32 or not identity.access_token:
            raise DeviceIdentityError("Stored Agent key material is invalid.")
        return identity

    def delete(self) -> bool:
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False

    def _write_atomic(self, data: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(
            prefix=".agent-identity-",
            suffix=".tmp",
            dir=self.path.parent,
        )
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise


def generate_device_keypair() -> tuple[bytes, str]:
    private_key = Ed25519PrivateKey.generate()
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return private_bytes, public_bytes.hex()
