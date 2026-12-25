"""Enrollment-specific Ed25519 connector identities protected by Windows DPAPI."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .data_protection import DataProtector, WindowsDPAPIProtector
from .device_identity import DeviceIdentity, normalize_api_base_url


class ProviderConnectorIdentityError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.error_code = error_code


@dataclass(frozen=True, slots=True)
class ProviderConnectorIdentity:
    workspace_id: int
    enrollment_id: str
    provider_key: str
    private_key: bytes
    api_base_url: str
    connector_id: str | None = None
    credential_token: str | None = None
    pairing_challenge: str | None = None
    pairing_proof_message: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or self.workspace_id <= 0:
            raise ProviderConnectorIdentityError("Workspace ID is invalid.")
        if len(self.private_key) != 32:
            raise ProviderConnectorIdentityError("Provider connector Ed25519 private key is invalid.")
        if not self.provider_key or len(self.provider_key) > 48:
            raise ProviderConnectorIdentityError("Provider key is invalid.")
        object.__setattr__(self, "api_base_url", normalize_api_base_url(self.api_base_url))

    @property
    def public_key_pem(self) -> str:
        public_key = Ed25519PrivateKey.from_private_bytes(self.private_key).public_key()
        return public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")

    @property
    def public_key_fingerprint(self) -> str:
        public_key = Ed25519PrivateKey.from_private_bytes(self.private_key).public_key()
        raw = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return hashlib.sha256(raw).hexdigest()

    def sign_pairing_proof(self, proof_message: str) -> str:
        value = str(proof_message or "").strip()
        if not value or len(value) > 4096:
            raise ProviderConnectorIdentityError("Connector pairing proof message is invalid.")
        try:
            message = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        except (ValueError, TypeError) as exc:
            raise ProviderConnectorIdentityError("Connector pairing proof message is not valid base64url.") from exc
        if not message or len(message) > 2048:
            raise ProviderConnectorIdentityError("Connector pairing proof message has an invalid length.")
        signature = Ed25519PrivateKey.from_private_bytes(self.private_key).sign(message)
        return base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")


class ProviderConnectorIdentityStore:
    """Store one independent connector key/token per provider enrollment."""

    def __init__(self, root: Path, protector: DataProtector | None = None) -> None:
        self.root = Path(root)
        self.protector = protector or WindowsDPAPIProtector()

    def path_for(self, enrollment_id: str) -> Path:
        import uuid

        try:
            normalized = str(uuid.UUID(str(enrollment_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProviderConnectorIdentityError("Provider enrollment ID must be a UUID.") from exc
        return self.root / "provider-connectors" / f"{normalized}.dpapi.json"

    def save(self, identity: ProviderConnectorIdentity) -> None:
        if identity.connector_id is not None:
            import uuid
            try:
                normalized_connector_id = str(uuid.UUID(identity.connector_id))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ProviderConnectorIdentityError("Connector ID must be a UUID.") from exc
        else:
            normalized_connector_id = None
        if identity.credential_token is not None and not 40 <= len(identity.credential_token) <= 256:
            raise ProviderConnectorIdentityError("Connector bearer credential has an invalid length.")
        payload = {
            "schema_version": 1,
            "workspace_id": int(identity.workspace_id),
            "enrollment_id": str(identity.enrollment_id),
            "provider_key": str(identity.provider_key),
            "private_key": base64.urlsafe_b64encode(identity.private_key).decode("ascii"),
            "api_base_url": normalize_api_base_url(identity.api_base_url),
            "connector_id": normalized_connector_id,
            "credential_token": identity.credential_token,
            "pairing_challenge": identity.pairing_challenge,
            "pairing_proof_message": identity.pairing_proof_message,
        }
        plaintext = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ciphertext = self.protector.protect(plaintext)
        envelope = {
            "schema_version": 1,
            "protection": "windows-dpapi-current-user",
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        self._write_atomic(self.path_for(identity.enrollment_id), json.dumps(envelope, sort_keys=True, indent=2).encode("utf-8"))

    def load(self, enrollment_id: str) -> ProviderConnectorIdentity | None:
        path = self.path_for(enrollment_id)
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError) as exc:
            raise ProviderConnectorIdentityError("Stored provider connector identity is unreadable.") from exc
        if (
            not isinstance(envelope, dict)
            or envelope.get("schema_version") != 1
            or envelope.get("protection") != "windows-dpapi-current-user"
            or not isinstance(envelope.get("ciphertext"), str)
        ):
            raise ProviderConnectorIdentityError("Stored provider connector identity envelope is invalid.")
        try:
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            payload = json.loads(self.protector.unprotect(ciphertext).decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("schema_version") != 1:
                raise ValueError("unsupported identity payload")
            private_key = base64.urlsafe_b64decode(str(payload["private_key"]).encode("ascii"))
            identity = ProviderConnectorIdentity(
                workspace_id=int(payload["workspace_id"]),
                enrollment_id=str(payload["enrollment_id"]),
                provider_key=str(payload["provider_key"]),
                private_key=private_key,
                api_base_url=str(payload["api_base_url"]),
                connector_id=str(payload["connector_id"]) if payload.get("connector_id") else None,
                credential_token=str(payload["credential_token"]) if payload.get("credential_token") else None,
                pairing_challenge=str(payload["pairing_challenge"]) if payload.get("pairing_challenge") else None,
                pairing_proof_message=str(payload["pairing_proof_message"]) if payload.get("pairing_proof_message") else None,
            )
        except Exception as exc:
            raise ProviderConnectorIdentityError("Stored provider connector identity could not be decrypted or validated.") from exc
        if identity.enrollment_id != str(enrollment_id):
            raise ProviderConnectorIdentityError("Stored provider connector identity belongs to a different enrollment.")
        return identity

    def delete(self, enrollment_id: str) -> bool:
        try:
            self.path_for(enrollment_id).unlink()
            return True
        except FileNotFoundError:
            return False

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_path = tempfile.mkstemp(prefix=".provider-connector-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, path)
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise


class ProviderConnectorCommandClient:
    """Authenticated heartbeat and bounded command client for one enrollment identity.

    This client never falls back to the Agent bearer. It uses only the
    enrollment-specific connector token stored under Windows DPAPI.
    """

    def __init__(
        self,
        *,
        identity_store: ProviderConnectorIdentityStore,
        timeout_seconds: float = 20.0,
        client_factory: Any = httpx.AsyncClient,
    ) -> None:
        self.identity_store = identity_store
        self.timeout_seconds = max(3.0, min(float(timeout_seconds), 45.0))
        self.client_factory = client_factory

    def _load_authenticated_identity(self, enrollment_id: str) -> ProviderConnectorIdentity:
        identity = self.identity_store.load(enrollment_id)
        if identity is None or not identity.connector_id or not identity.credential_token:
            raise ProviderConnectorIdentityError(
                "The provider connector has not completed pairing for this enrollment."
            )
        if not 40 <= len(identity.credential_token) <= 256:
            raise ProviderConnectorIdentityError("The stored provider connector credential is invalid.")
        return identity

    async def _post_json(
        self,
        identity: ProviderConnectorIdentity,
        path: str,
        *,
        payload: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{identity.api_base_url}/api/provider-connectors/{identity.connector_id}/{path.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {identity.credential_token}",
            "Accept": "application/json",
        }
        try:
            async with self.client_factory(
                verify=True,
                timeout=httpx.Timeout(self.timeout_seconds, connect=8.0),
                follow_redirects=False,
            ) as client:
                kwargs: dict[str, Any] = {"headers": headers}
                if payload is not None:
                    kwargs["json"] = dict(payload)
                if params is not None:
                    kwargs["params"] = dict(params)
                response = await client.post(url, **kwargs)
        except httpx.HTTPError as exc:
            raise ProviderConnectorIdentityError(
                f"Provider connector request failed ({type(exc).__name__})."
            ) from exc

        status_code = int(getattr(response, "status_code", 0) or 0)
        if status_code < 200 or status_code >= 300:
            error_code = None
            try:
                error_body = response.json()
                detail = error_body.get("detail") if isinstance(error_body, dict) else None
                if isinstance(detail, dict):
                    error_code = str(detail.get("code") or "") or None
            except (ValueError, TypeError, AttributeError):
                pass
            message = (
                "The provider connector credential or command is no longer authorized."
                if status_code in {401, 403, 404, 410}
                else f"Provider connector request was rejected (HTTP {status_code})."
            )
            raise ProviderConnectorIdentityError(
                message,
                http_status=status_code,
                error_code=error_code,
            )
        try:
            result = response.json()
        except (ValueError, TypeError) as exc:
            raise ProviderConnectorIdentityError(
                "TTL returned an invalid provider connector response."
            ) from exc
        if not isinstance(result, dict):
            raise ProviderConnectorIdentityError("TTL returned an invalid provider connector response.")
        return result

    async def heartbeat(self, *, enrollment_id: str) -> dict[str, Any]:
        identity = self._load_authenticated_identity(enrollment_id)
        result = await self._post_json(identity, "heartbeat")
        if str(result.get("connector_id") or "") != str(identity.connector_id):
            raise ProviderConnectorIdentityError("The heartbeat response belongs to a different connector.")
        if str(result.get("status") or "") not in {"connected", "paired", "degraded"}:
            raise ProviderConnectorIdentityError("TTL returned an invalid connector heartbeat state.")
        return result

    async def claim_commands(
        self,
        *,
        enrollment_id: str,
        limit: int = 10,
    ) -> dict[str, Any]:
        identity = self._load_authenticated_identity(enrollment_id)
        bounded = max(1, min(int(limit), 50))
        result = await self._post_json(
            identity,
            "commands/claim",
            params={"limit": bounded},
        )
        if str(result.get("connector_id") or "") != str(identity.connector_id):
            raise ProviderConnectorIdentityError("The claim response belongs to a different connector.")
        commands = result.get("commands")
        if not isinstance(commands, list) or len(commands) > bounded:
            raise ProviderConnectorIdentityError("TTL returned an invalid connector command batch.")
        for command in commands:
            if not isinstance(command, dict) or not isinstance(command.get("command_id"), str):
                raise ProviderConnectorIdentityError("TTL returned a malformed connector command.")
            if not isinstance(command.get("payload"), dict):
                raise ProviderConnectorIdentityError("TTL returned a malformed connector command payload.")
        return result

    async def complete_command(
        self,
        *,
        enrollment_id: str,
        command_id: str,
        response: Mapping[str, Any] | None = None,
        failed: bool = False,
    ) -> dict[str, Any]:
        import uuid
        from collections.abc import Mapping as MappingABC

        identity = self._load_authenticated_identity(enrollment_id)
        try:
            normalized_command_id = str(uuid.UUID(str(command_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProviderConnectorIdentityError("The provider connector command ID is invalid.") from exc
        if response is not None and not isinstance(response, MappingABC):
            raise ProviderConnectorIdentityError("The command response must be a JSON object.")
        safe_response = dict(response or {})
        encoded = json.dumps(safe_response, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) > 256_000:
            raise ProviderConnectorIdentityError("The provider connector command response exceeds the 256 KB limit.")
        result = await self._post_json(
            identity,
            f"commands/{normalized_command_id}/complete",
            payload={"response": safe_response, "failed": bool(failed)},
        )
        if str(result.get("command_id") or "") != normalized_command_id:
            raise ProviderConnectorIdentityError("The completion response belongs to a different command.")
        return result


class ProviderConnectorPairingClient:
    """Use the established Agent credential to register, then pair a new connector key."""

    def __init__(
        self,
        *,
        identity_store: ProviderConnectorIdentityStore,
        timeout_seconds: float = 15.0,
        client_factory: Any = httpx.AsyncClient,
    ) -> None:
        self.identity_store = identity_store
        self.timeout_seconds = max(3.0, min(float(timeout_seconds), 45.0))
        self.client_factory = client_factory

    async def pair_enrollment(
        self,
        *,
        device_identity: DeviceIdentity,
        workspace_id: int,
        enrollment_id: str,
        provider_key: str,
        force_repair: bool = False,
        software_name: str = "TTL Windows Agent",
        software_version: str = "unknown",
        device_label: str = "Customer Windows computer",
    ) -> ProviderConnectorIdentity:
        pending = self.identity_store.load(enrollment_id)
        if pending and pending.credential_token and pending.connector_id and not force_repair:
            if pending.workspace_id != int(workspace_id) or pending.provider_key != provider_key:
                raise ProviderConnectorIdentityError("The saved connector identity does not match this workspace/provider.")
            return pending
        if pending is None:
            pending = self._new_pending(
                workspace_id=workspace_id,
                enrollment_id=enrollment_id,
                provider_key=provider_key,
                api_base_url=device_identity.api_base_url,
            )
            self.identity_store.save(pending)
        elif pending.workspace_id != int(workspace_id) or pending.provider_key != provider_key:
            raise ProviderConnectorIdentityError("The pending connector identity does not match this workspace/provider.")

        if force_repair:
            # Clear the stale bearer before network I/O. If the server accepts
            # the new challenge registration but its response is lost, the
            # next Agent cycle will request another challenge instead of
            # incorrectly returning the now-invalid old credential.
            pending = replace(
                pending,
                credential_token=None,
                pairing_challenge=None,
                pairing_proof_message=None,
            )
            self.identity_store.save(pending)

        base = normalize_api_base_url(device_identity.api_base_url)
        headers = {"Authorization": f"Bearer {device_identity.access_token}"}
        # Always request a fresh challenge when no connector bearer is stored.
        # This makes retries safe after the server completed pairing but the
        # response containing the one-time bearer was lost in transit. The same
        # public key resolves to the same enrollment connector; attach_connector
        # rotates the challenge and invalidates any unreturned token.
        register_url = (
            f"{base}/api/ttl-windows-agent/v1/agents/{device_identity.agent_id}"
            f"/provider-enrollments/{enrollment_id}/connector"
        )
        body = {
            "public_key": pending.public_key_pem,
            "software_name": software_name,
            "software_version": software_version,
            "device_label": device_label,
        }
        async with self.client_factory(timeout=self.timeout_seconds) as client:
            response = await client.post(register_url, headers=headers, json=body)
        if response.status_code >= 400:
            raise ProviderConnectorIdentityError("TTL could not register the provider connector for this enrollment.")
        try:
            registered = response.json()
        except ValueError as exc:
            raise ProviderConnectorIdentityError("TTL returned an invalid provider connector registration response.") from exc
        connector_id = str(registered.get("connector_id") or "")
        challenge = str(registered.get("challenge") or "")
        proof_message = str(registered.get("proof_message") or "")
        if not connector_id or not challenge or not proof_message:
            raise ProviderConnectorIdentityError("TTL returned an incomplete provider connector pairing challenge.")
        pending = replace(
            pending,
            connector_id=connector_id,
            pairing_challenge=challenge,
            pairing_proof_message=proof_message,
        )
        self.identity_store.save(pending)

        signature = pending.sign_pairing_proof(str(registered["proof_message"]))
        pair_url = f"{base}/api/provider-connectors/{pending.connector_id}/pair"
        async with self.client_factory(timeout=self.timeout_seconds) as client:
            response = await client.post(
                pair_url,
                json={"challenge": registered["challenge"], "signature": signature},
            )
        if response.status_code >= 400:
            raise ProviderConnectorIdentityError("TTL rejected the provider connector proof-of-possession.")
        try:
            pair_result = response.json()
        except ValueError as exc:
            raise ProviderConnectorIdentityError("TTL returned an invalid provider connector pairing response.") from exc
        token = str(pair_result.get("credential_token") or "")
        if not token:
            raise ProviderConnectorIdentityError("TTL did not issue a provider connector bearer credential.")
        paired = replace(
            pending,
            credential_token=token,
            pairing_challenge=None,
            pairing_proof_message=None,
        )
        self.identity_store.save(paired)
        return paired

    @staticmethod
    def _new_pending(
        *,
        workspace_id: int,
        enrollment_id: str,
        provider_key: str,
        api_base_url: str,
    ) -> ProviderConnectorIdentity:
        import uuid

        private_key = Ed25519PrivateKey.generate().private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        try:
            normalized_enrollment = str(uuid.UUID(str(enrollment_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProviderConnectorIdentityError("Provider enrollment ID must be a UUID.") from exc
        return ProviderConnectorIdentity(
            workspace_id=int(workspace_id),
            enrollment_id=normalized_enrollment,
            provider_key=str(provider_key),
            private_key=private_key,
            api_base_url=api_base_url,
        )
