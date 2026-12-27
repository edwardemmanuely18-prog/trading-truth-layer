"""Durable AIV2 runtime configuration for local DPAPI and hosted secret stores.

Local Windows acceptance reads a current-user DPAPI-encrypted runtime bundle.
Hosted environments continue to use deployment-injected process environment.
No .env file, registry environment variable, database row, or shell profile is
used as the persistence mechanism for provider credentials.
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
from ctypes import wintypes
from pathlib import Path
from typing import MutableMapping


CONFIG_SCHEMA_VERSION = 1
CONFIG_FILE_NAME = "artifact-integrity-v2-runtime-v1.dpapi"
DPAPI_ENTROPY = b"TTL-AIV2-RUNTIME-CONFIG-V1"
PUBLIC_REPORT_VERIFICATION_MODE_ENV = "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE"

RUNTIME_ENVIRONMENT_KEYS = (
    "TTL_ARTIFACT_INTEGRITY_V2_MODE",
    PUBLIC_REPORT_VERIFICATION_MODE_ENV,
    "TTL_ARTIFACT_INTEGRITY_B2_REGION",
    "TTL_ARTIFACT_INTEGRITY_B2_BUCKET",
    "TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL",
    "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID",
    "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY",
    "TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS",
    "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL",
    "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN",
)

_EXPECTED_FIXED_VALUES = {
    "TTL_ARTIFACT_INTEGRITY_V2_MODE": "ENFORCE",
    PUBLIC_REPORT_VERIFICATION_MODE_ENV: "ENABLED",
    "TTL_ARTIFACT_INTEGRITY_B2_REGION": "eu-central-003",
    "TTL_ARTIFACT_INTEGRITY_B2_BUCKET": "ttl-artifact-integrity-v2-20261202-ew18",
    "TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL": "https://s3.eu-central-003.backblazeb2.com",
    "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID": "00361a46deb54660000000005",
    "TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS": "1825",
    "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL": (
        "https://ttl-artifact-integrity-signer.ttl-artifact-integrity-ew18.workers.dev"
    ),
}


class ArtifactIntegrityRuntimeConfigurationError(RuntimeError):
    """Durable AIV2 provider configuration is missing, inconsistent, or unsafe."""


_lock = threading.RLock()
_loaded_source: str | None = None


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _local_config_path() -> Path | None:
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if not local_app_data:
        return None
    return Path(local_app_data) / "TTL" / "config" / CONFIG_FILE_NAME


def _make_blob(value: bytes) -> tuple[_DataBlob, ctypes.Array]:
    if not value:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_DPAPI_INPUT_EMPTY")
    buffer = ctypes.create_string_buffer(value, len(value))
    blob = _DataBlob(
        len(value),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)),
    )
    return blob, buffer


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt a CurrentUser DPAPI blob without spawning PowerShell or a shell."""
    if os.name != "nt":
        raise ArtifactIntegrityRuntimeConfigurationError(
            "AIV2_DPAPI_CONFIGURATION_REQUIRES_WINDOWS_CURRENT_USER_CONTEXT"
        )

    crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
    kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL

    input_blob, input_buffer = _make_blob(ciphertext)
    entropy_blob, entropy_buffer = _make_blob(DPAPI_ENTROPY)
    output_blob = _DataBlob()
    try:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(input_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            0,
            ctypes.byref(output_blob),
        )
        if not ok:
            error_code = ctypes.get_last_error()
            raise ArtifactIntegrityRuntimeConfigurationError(
                f"AIV2_DPAPI_DECRYPTION_FAILED_WINERROR_{error_code}"
            )
        if not output_blob.pbData or output_blob.cbData <= 0:
            raise ArtifactIntegrityRuntimeConfigurationError("AIV2_DPAPI_DECRYPTED_PAYLOAD_EMPTY")
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        if output_blob.pbData:
            kernel32.LocalFree(ctypes.cast(output_blob.pbData, wintypes.HLOCAL))
        # Keep source buffers alive until CryptUnprotectData has returned.
        _ = input_buffer, entropy_buffer


def _validate_payload(payload: object) -> dict[str, str]:
    if not isinstance(payload, dict) or set(payload) != {"schema_version", "environment"}:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_RUNTIME_CONFIG_SCHEMA_INVALID")
    if payload.get("schema_version") != CONFIG_SCHEMA_VERSION:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_RUNTIME_CONFIG_SCHEMA_VERSION_UNSUPPORTED")
    environment = payload.get("environment")
    if not isinstance(environment, dict) or set(environment) != set(RUNTIME_ENVIRONMENT_KEYS):
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_RUNTIME_CONFIG_KEYS_INVALID")
    if any(not isinstance(value, str) for value in environment.values()):
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_RUNTIME_CONFIG_VALUES_MUST_BE_STRINGS")

    for key, expected in _EXPECTED_FIXED_VALUES.items():
        if environment.get(key) != expected:
            raise ArtifactIntegrityRuntimeConfigurationError(f"AIV2_RUNTIME_CONFIG_VALUE_INVALID:{key}")

    b2_secret = environment.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY", "")
    worker_token = environment.get("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN", "")
    if not b2_secret or len(b2_secret) > 4096:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_B2_APPLICATION_KEY_INVALID")
    if not 32 <= len(worker_token) <= 512:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_CLOUDFLARE_SERVICE_TOKEN_INVALID")

    # Explicitly prohibit database URLs/admin credentials from entering this bundle.
    forbidden_fragments = ("DATABASE_URL", "NEON", "PASSWORD", "ADMIN", "PRIVATE_KEY")
    if any(any(fragment in key.upper() for fragment in forbidden_fragments) for key in environment):
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_RUNTIME_CONFIG_CONTAINS_FORBIDDEN_SETTING")

    return dict(environment)


def _read_dpapi_environment(path: Path) -> dict[str, str]:
    try:
        ciphertext = path.read_bytes()
    except OSError as exc:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_DPAPI_CONFIG_UNREADABLE") from exc
    try:
        plaintext = _dpapi_unprotect(ciphertext)
        payload = json.loads(plaintext.decode("utf-8"))
    except ArtifactIntegrityRuntimeConfigurationError:
        raise
    except Exception as exc:
        raise ArtifactIntegrityRuntimeConfigurationError("AIV2_DPAPI_CONFIG_PAYLOAD_INVALID") from exc
    return _validate_payload(payload)


def load_artifact_integrity_runtime_configuration(
    environ: MutableMapping[str, str] | None = None,
    *,
    config_path: Path | None = None,
    force: bool = False,
) -> dict[str, str | bool]:
    """Load the local DPAPI bundle into this backend process exactly once.

    Hosted environments have no local DPAPI bundle and continue to use the
    deployment platform's process environment. Explicit process values are never
    silently overwritten by the local bundle: a mismatch is a hard configuration
    error instead of a quiet downgrade to DISABLED.
    """
    global _loaded_source
    target: MutableMapping[str, str] = os.environ if environ is None else environ

    with _lock:
        if _loaded_source is not None and not force and environ is None and config_path is None:
            return {"source": _loaded_source, "loaded": _loaded_source == "WINDOWS_DPAPI"}

        path = config_path if config_path is not None else _local_config_path()
        has_dpapi_bundle = path is not None and path.is_file()
        target_name = str(target.get("TTL_ARTIFACT_INTEGRITY_DATABASE_TARGET", "")).strip()

        if has_dpapi_bundle:
            values = _read_dpapi_environment(path)
            for name, expected in values.items():
                current = str(target.get(name, "") or "")
                if current and current != expected:
                    raise ArtifactIntegrityRuntimeConfigurationError(
                        f"AIV2_RUNTIME_CONFIGURATION_CONFLICT:{name}"
                    )
            for name, value in values.items():
                target[name] = value
            source = "WINDOWS_DPAPI"
        else:
            # The approved local acceptance target must never quietly start with
            # the provider disabled after the operator has provisioned the runtime.
            if target_name == "notifications_acceptance":
                required = (
                    "TTL_ARTIFACT_INTEGRITY_V2_MODE",
                    "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE",
                    "TTL_ARTIFACT_INTEGRITY_B2_REGION",
                    "TTL_ARTIFACT_INTEGRITY_B2_BUCKET",
                    "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID",
                    "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY",
                    "TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS",
                    "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL",
                    "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN",
                )
                missing = [name for name in required if not str(target.get(name, "") or "").strip()]
                if missing:
                    raise ArtifactIntegrityRuntimeConfigurationError(
                        "AIV2_ACCEPTANCE_RUNTIME_CONFIG_NOT_PROVISIONED:" + ",".join(missing)
                    )
            source = "PROCESS_ENVIRONMENT"

        _loaded_source = source if environ is None and config_path is None else None
        return {
            "source": source,
            "loaded": has_dpapi_bundle,
            "integrity_mode": str(target.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")).upper(),
            "public_verification_mode": str(
                target.get(PUBLIC_REPORT_VERIFICATION_MODE_ENV, "DISABLED")
            ).upper(),
        }


def reset_runtime_configuration_cache_for_tests() -> None:
    """Reset only the in-process test cache; never modifies persisted configuration."""
    global _loaded_source
    with _lock:
        _loaded_source = None


__all__ = [
    "ArtifactIntegrityRuntimeConfigurationError",
    "CONFIG_FILE_NAME",
    "DPAPI_ENTROPY",
    "RUNTIME_ENVIRONMENT_KEYS",
    "PUBLIC_REPORT_VERIFICATION_MODE_ENV",
    "load_artifact_integrity_runtime_configuration",
    "reset_runtime_configuration_cache_for_tests",
]
