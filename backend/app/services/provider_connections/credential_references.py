"""Server-side credential references for Provider Connections.

The first supported resolver is ``env://VARIABLE_NAME``. The referenced
variable contains a JSON object of provider credentials injected by the host
runtime. Secrets are resolved in memory and must never be copied into a
ProviderConnection.configuration JSON field.

Other secret-manager schemes are rejected until a concrete resolver is wired.
Legacy inline credential records remain readable for backward compatibility,
but new MT5 connection creation requires a reference.
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from typing import Any


class CredentialReferenceError(ValueError):
    """A provider credential reference is missing, unsupported or invalid."""


_ENV_REFERENCE = re.compile(r"^env://([A-Za-z_][A-Za-z0-9_]*)$")
_MT5_KEYS = {"login", "password", "server"}


def validate_credential_reference(reference: str) -> str:
    if not isinstance(reference, str) or not reference.strip():
        raise CredentialReferenceError("credential_reference is required")
    value = reference.strip()
    if not _ENV_REFERENCE.fullmatch(value):
        raise CredentialReferenceError(
            "Unsupported credential reference. This runtime currently supports env://VARIABLE_NAME only."
        )
    return value


def resolve_credential_reference(
    reference: str,
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Resolve an environment-backed JSON credential bundle without logging it."""
    reference = validate_credential_reference(reference)
    match = _ENV_REFERENCE.fullmatch(reference)
    assert match is not None  # established by validator
    variable_name = match.group(1)
    source_env = os.environ if environ is None else environ
    raw = source_env.get(variable_name)
    if not isinstance(raw, str) or not raw.strip():
        raise CredentialReferenceError(
            f"Credential reference environment variable '{variable_name}' is not configured."
        )
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise CredentialReferenceError(
            f"Credential reference environment variable '{variable_name}' must contain a JSON object."
        ) from exc
    if not isinstance(value, dict) or not value:
        raise CredentialReferenceError(
            f"Credential reference environment variable '{variable_name}' must contain a non-empty JSON object."
        )
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise CredentialReferenceError("Credential object keys must be non-empty strings.")
        if item is None or isinstance(item, (dict, list, tuple, set)):
            raise CredentialReferenceError(
                "Credential object values must be scalar strings, numbers or booleans."
            )
        if not isinstance(item, (str, int, float, bool)):
            raise CredentialReferenceError("Credential object contains an unsupported value type.")
    return dict(value)


def resolve_connection_credentials(configuration: Mapping[str, Any]) -> dict[str, Any]:
    """Resolve persisted configuration, preferring reference-only storage.

    A record that contains both a reference and non-empty inline credentials is
    rejected rather than guessing which source is authoritative.
    """
    reference = configuration.get("credential_reference")
    inline = configuration.get("credentials")
    inline_credentials = dict(inline) if isinstance(inline, Mapping) else {}
    if reference:
        if inline_credentials:
            raise CredentialReferenceError(
                "Provider Connection contains both credential_reference and inline credentials; reconcile it before use."
            )
        return resolve_credential_reference(str(reference))
    # Read legacy records for compatibility. The creation path for new MT5
    # connections below no longer persists inline credentials.
    return inline_credentials


def prepare_desktop_connection_credentials(
    *,
    provider: str,
    credentials: Mapping[str, Any] | None,
    credential_reference: str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return runtime credentials and a persistence-safe config fragment.

    MT5 creation is reference-only. Other providers retain the existing inline
    credential flow for compatibility until their onboarding contracts are
    migrated; callers can opt into a reference for those providers as well.
    """
    provider_key = " ".join(str(provider or "").strip().lower().split())
    raw = dict(credentials or {})
    if credential_reference:
        if raw:
            raise CredentialReferenceError(
                "Supply credential_reference or inline credentials, not both."
            )
        reference = validate_credential_reference(credential_reference)
        resolved = resolve_credential_reference(reference)
        if provider_key in {"mt5", "metatrader 5"}:
            missing = sorted(key for key in _MT5_KEYS if resolved.get(key) in (None, ""))
            if missing:
                raise CredentialReferenceError(
                    "MT5 credential bundle is missing required keys: " + ", ".join(missing)
                )
            try:
                int(resolved["login"])
            except (TypeError, ValueError) as exc:
                raise CredentialReferenceError("MT5 credential field 'login' must be an integer account ID.") from exc
        return resolved, {"credential_reference": reference}

    if provider_key in {"mt5", "metatrader 5"}:
        raise CredentialReferenceError(
            "New MT5 connections must use a server-side credential_reference; inline MT5 credentials are not accepted."
        )
    return raw, {"credentials": raw}
