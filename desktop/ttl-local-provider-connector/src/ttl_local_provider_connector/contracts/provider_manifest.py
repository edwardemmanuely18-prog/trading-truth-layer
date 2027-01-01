"""Structural validation for signed provider-pack manifests.

This module validates manifest metadata only. It does not verify signatures,
install packages, import code or authorize a provider connection.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Any, Mapping


class ProviderManifestError(ValueError):
    """A provider-pack manifest is malformed or violates the LPC contract."""


ENGINE_TO_PACK = {
    "desktop_trading": "desktop",
    "gateway": "gateway",
    "financial": "financial",
}
INTEGRATION_MODES = frozenset({
    "cloud_api", "cloud_stream", "local_socket", "native_desktop_plugin",
    "local_sdk_worker", "private_network_relay", "file_exchange", "hybrid",
})
READ_ONLY_OPERATIONS = frozenset({
    "discover", "health_check", "connect", "verify", "acquire", "disconnect",
})
SUPPORTED_PLATFORM_IDS = frozenset({
    "windows-x64", "macos-x64", "macos-arm64",
})
_PERMISSION_PATTERN = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
_PROVIDER_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_PLUGIN_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,95}$")
_VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
_SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
_SIGNATURE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{80,128}$")


def _required_string(data: Mapping[str, Any], key: str, *, limit: int = 128) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ProviderManifestError(f"Manifest field {key!r} must be a string.")
    normalized = value.strip()
    if not normalized or len(normalized) > limit:
        raise ProviderManifestError(f"Manifest field {key!r} is empty or too long.")
    return normalized


def _string_list(
    data: Mapping[str, Any],
    key: str,
    *,
    allowed: frozenset[str] | None = None,
    pattern: re.Pattern[str] | None = None,
    maximum: int = 32,
) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list) or not 1 <= len(value) <= maximum:
        raise ProviderManifestError(f"Manifest field {key!r} must contain 1 to {maximum} values.")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item or item != item.strip():
            raise ProviderManifestError(f"Manifest field {key!r} contains an invalid value.")
        if allowed is not None and item not in allowed:
            raise ProviderManifestError(f"Manifest field {key!r} contains an unsupported value.")
        if pattern is not None and not pattern.fullmatch(item):
            raise ProviderManifestError(f"Manifest field {key!r} contains an invalid identifier.")
        if item in result:
            raise ProviderManifestError(f"Manifest field {key!r} contains duplicate values.")
        result.append(item)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class ProviderManifest:
    manifest_id: str
    pack_id: str
    provider_id: str
    engine_id: str
    plugin_id: str
    plugin_version: str
    connector_protocol_version: str
    supported_platforms: tuple[str, ...]
    integration_modes: tuple[str, ...]
    operations: tuple[str, ...]
    evidence_categories: tuple[str, ...]
    required_permissions: tuple[str, ...]
    user_consent_required: bool
    access_mode: str
    worker_isolation: str
    package_sha256: str
    signature_key_id: str
    signature_algorithm: str
    signature_value: str

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "ProviderManifest":
        if not isinstance(data, Mapping):
            raise ProviderManifestError("Provider manifest must be a JSON object.")
        if isinstance(data.get("schema_version"), bool) or data.get("schema_version") != 1:
            raise ProviderManifestError("Unsupported provider manifest schema version.")
        allowed_fields = {
            "schema_version", "manifest_id", "pack_id", "provider_id", "engine_id",
            "plugin_id", "plugin_version", "connector_protocol_version",
            "supported_platforms", "integration_modes", "operations",
            "evidence_categories", "required_permissions", "user_consent_required",
            "access_mode", "worker_isolation", "artifact",
        }
        unknown_fields = set(data) - allowed_fields
        if unknown_fields:
            raise ProviderManifestError(
                f"Provider manifest contains unsupported fields: {sorted(unknown_fields)}"
            )
        manifest_id = _required_string(data, "manifest_id")
        if manifest_id != "ttl.provider-pack-plugin":
            raise ProviderManifestError("Unsupported provider manifest identifier.")

        pack_id = _required_string(data, "pack_id")
        provider_id = _required_string(data, "provider_id")
        engine_id = _required_string(data, "engine_id")
        plugin_id = _required_string(data, "plugin_id")
        plugin_version = _required_string(data, "plugin_version", limit=64)
        protocol_version = _required_string(data, "connector_protocol_version", limit=64)

        if pack_id not in {"desktop", "gateway", "financial"}:
            raise ProviderManifestError("Provider manifest pack_id is not supported.")
        if ENGINE_TO_PACK.get(engine_id) != pack_id:
            raise ProviderManifestError("Provider manifest pack and engine ownership do not match.")
        if not _PROVIDER_PATTERN.fullmatch(provider_id):
            raise ProviderManifestError("Provider manifest provider_id is invalid.")
        if not _PLUGIN_PATTERN.fullmatch(plugin_id):
            raise ProviderManifestError("Provider manifest plugin_id is invalid.")
        if not _VERSION_PATTERN.fullmatch(plugin_version):
            raise ProviderManifestError("Provider manifest plugin_version is invalid.")
        if not _VERSION_PATTERN.fullmatch(protocol_version):
            raise ProviderManifestError("Provider manifest connector_protocol_version is invalid.")

        platforms = _string_list(data, "supported_platforms", allowed=SUPPORTED_PLATFORM_IDS, maximum=4)
        modes = _string_list(data, "integration_modes", allowed=INTEGRATION_MODES, maximum=len(INTEGRATION_MODES))
        operations = _string_list(data, "operations", allowed=READ_ONLY_OPERATIONS, maximum=len(READ_ONLY_OPERATIONS))
        categories = _string_list(data, "evidence_categories", pattern=_PERMISSION_PATTERN, maximum=64)
        permissions = _string_list(data, "required_permissions", pattern=_PERMISSION_PATTERN, maximum=32)

        if data.get("access_mode") != "read_only":
            raise ProviderManifestError("Provider packs must declare read_only access.")
        if data.get("worker_isolation") not in {"required", "optional"}:
            raise ProviderManifestError("Provider manifest worker_isolation is invalid.")
        if not isinstance(data.get("user_consent_required"), bool):
            raise ProviderManifestError("Provider manifest user_consent_required must be boolean.")

        artifact = data.get("artifact")
        if not isinstance(artifact, Mapping):
            raise ProviderManifestError("Provider manifest artifact metadata is missing.")
        if "signature" not in artifact:
            raise ProviderManifestError("Provider manifest detached signature metadata is missing.")
        if set(artifact) != {"sha256", "signature"}:
            raise ProviderManifestError("Provider manifest artifact metadata has unsupported fields.")
        digest = _required_string(artifact, "sha256", limit=64).lower()
        if not _SHA256_PATTERN.fullmatch(digest):
            raise ProviderManifestError("Provider manifest artifact SHA-256 is invalid.")

        signature = artifact.get("signature")
        if not isinstance(signature, Mapping):
            raise ProviderManifestError("Provider manifest detached signature metadata is missing.")
        if set(signature) != {"key_id", "algorithm", "value"}:
            raise ProviderManifestError("Provider manifest signature metadata has unsupported fields.")
        key_id = _required_string(signature, "key_id", limit=96)
        algorithm = _required_string(signature, "algorithm", limit=32)
        signature_value = _required_string(signature, "value", limit=128)
        if algorithm != "ed25519" or not _SIGNATURE_PATTERN.fullmatch(signature_value):
            raise ProviderManifestError("Provider manifest signature metadata is invalid.")
        try:
            decoded_signature = base64.b64decode(\n                signature_value + "=" * (-len(signature_value) % 4),\n                altchars=b"-_",\n                validate=True,\n            )
        except (ValueError, binascii.Error) as exc:
            raise ProviderManifestError("Provider manifest signature encoding is invalid.") from exc
        if len(decoded_signature) != 64:
            raise ProviderManifestError("An Ed25519 signature must encode exactly 64 bytes.")

        return cls(
            manifest_id=manifest_id,
            pack_id=pack_id,
            provider_id=provider_id,
            engine_id=engine_id,
            plugin_id=plugin_id,
            plugin_version=plugin_version,
            connector_protocol_version=protocol_version,
            supported_platforms=platforms,
            integration_modes=modes,
            operations=operations,
            evidence_categories=categories,
            required_permissions=permissions,
            user_consent_required=data["user_consent_required"],
            access_mode="read_only",
            worker_isolation=str(data["worker_isolation"]),
            package_sha256=digest,
            signature_key_id=key_id,
            signature_algorithm=algorithm,
            signature_value=signature_value,
        )
