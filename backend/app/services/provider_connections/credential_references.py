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

from cryptography.fernet import Fernet, InvalidToken


class CredentialReferenceError(ValueError):
    """A provider credential reference is missing, unsupported or invalid."""


_ENV_REFERENCE = re.compile(r"^env://([A-Za-z_][A-Za-z0-9_]*)$")
_MT5_KEYS = {"login", "password", "server"}
_DESKTOP_REFERENCE_REQUIRED_PROVIDERS = {
    "trading technologies",
    "tradingtechnologies",
    "tt",
}
_PROVIDER_CREDENTIAL_OVERRIDE_KEY = "provider_credential_override_v1"
_PROVIDER_CREDENTIAL_OVERRIDE_ALLOWED = {"refresh_token"}


def _provider_credential_fernet() -> Fernet:
    """Build the dedicated at-rest encryption key for rotated provider secrets."""
    raw_key = os.getenv("TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY")
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise CredentialReferenceError(
            "Rotated provider credentials cannot be persisted until TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY is configured on the backend."
        )
    try:
        return Fernet(raw_key.strip().encode("ascii"))
    except (ValueError, TypeError, UnicodeEncodeError) as exc:
        raise CredentialReferenceError(
            "TTL_PROVIDER_CREDENTIAL_ENCRYPTION_KEY must be a valid Fernet key."
        ) from exc


_MT4_BRIDGE_PAIRING_ALGORITHM = "fernet"


def seal_mt4_bridge_pairing_token(token: str) -> dict[str, str]:
    """Encrypt an MT4 connection-scoped bridge token for durable storage."""
    normalized = str(token or "").strip()
    if len(normalized) < 32:
        raise CredentialReferenceError("The MT4 pairing token is invalid.")
    ciphertext = _provider_credential_fernet().encrypt(normalized.encode("utf-8")).decode("ascii")
    return {"algorithm": _MT4_BRIDGE_PAIRING_ALGORITHM, "ciphertext": ciphertext}


def open_mt4_bridge_pairing_token(envelope: Mapping[str, Any]) -> str:
    """Decrypt an MT4 pairing token only inside the backend process."""
    if not isinstance(envelope, Mapping) or envelope.get("algorithm") != _MT4_BRIDGE_PAIRING_ALGORITHM:
        raise CredentialReferenceError("The encrypted MT4 pairing token envelope is invalid.")
    ciphertext = envelope.get("ciphertext")
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise CredentialReferenceError("The encrypted MT4 pairing token is missing.")
    try:
        token = _provider_credential_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError) as exc:
        raise CredentialReferenceError("The encrypted MT4 pairing token could not be decrypted.") from exc
    if len(token) < 32:
        raise CredentialReferenceError("The decrypted MT4 pairing token is invalid.")
    return token



_MT5_BRIDGE_PAIRING_ALGORITHM = "fernet-v1-mt5"


def seal_mt5_bridge_pairing_token(token: str) -> dict[str, str]:
    """Encrypt an MT5 connection-scoped bridge token for durable storage."""
    normalized = str(token or "").strip()
    if len(normalized) < 32:
        raise CredentialReferenceError("The MT5 pairing token is invalid.")
    ciphertext = _provider_credential_fernet().encrypt(normalized.encode("utf-8")).decode("ascii")
    return {"algorithm": _MT5_BRIDGE_PAIRING_ALGORITHM, "ciphertext": ciphertext}


def open_mt5_bridge_pairing_token(envelope: Mapping[str, Any]) -> str:
    """Decrypt an MT5 pairing token only inside the backend process."""
    if not isinstance(envelope, Mapping) or envelope.get("algorithm") != _MT5_BRIDGE_PAIRING_ALGORITHM:
        raise CredentialReferenceError("The encrypted MT5 pairing token envelope is invalid.")
    ciphertext = envelope.get("ciphertext")
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise CredentialReferenceError("The encrypted MT5 pairing token is missing.")
    try:
        token = _provider_credential_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError) as exc:
        raise CredentialReferenceError("The encrypted MT5 pairing token could not be decrypted.") from exc
    if len(token) < 32:
        raise CredentialReferenceError("The decrypted MT5 pairing token is invalid.")
    return token


_IBKR_BRIDGE_PAIRING_ALGORITHM = "fernet-v1-ibkr"


def seal_ibkr_bridge_pairing_token(token: str) -> dict[str, str]:
    """Encrypt an IBKR connection-scoped bridge token for durable storage."""
    normalized = str(token or "").strip()
    if len(normalized) < 32:
        raise CredentialReferenceError("The IBKR pairing token is invalid.")
    ciphertext = _provider_credential_fernet().encrypt(normalized.encode("utf-8")).decode("ascii")
    return {"algorithm": _IBKR_BRIDGE_PAIRING_ALGORITHM, "ciphertext": ciphertext}


def open_ibkr_bridge_pairing_token(envelope: Mapping[str, Any]) -> str:
    """Decrypt an IBKR pairing token only inside the backend process."""
    if not isinstance(envelope, Mapping) or envelope.get("algorithm") != _IBKR_BRIDGE_PAIRING_ALGORITHM:
        raise CredentialReferenceError("The encrypted IBKR pairing token envelope is invalid.")
    ciphertext = envelope.get("ciphertext")
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise CredentialReferenceError("The encrypted IBKR pairing token is missing.")
    try:
        token = _provider_credential_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError) as exc:
        raise CredentialReferenceError("The encrypted IBKR pairing token could not be decrypted.") from exc
    if len(token) < 32:
        raise CredentialReferenceError("The decrypted IBKR pairing token is invalid.")
    return token


def ensure_provider_credential_override_encryption_ready() -> None:
    """Fail before OAuth/network activity when refresh-token persistence is unavailable."""
    _provider_credential_fernet()


def _open_provider_credential_override(configuration: Mapping[str, Any]) -> dict[str, Any]:
    envelope = configuration.get(_PROVIDER_CREDENTIAL_OVERRIDE_KEY)
    if envelope is None:
        return {}
    if not isinstance(envelope, Mapping) or envelope.get("version") != 1:
        raise CredentialReferenceError("Persisted provider credential override envelope is invalid.")
    ciphertext = envelope.get("ciphertext")
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise CredentialReferenceError("Persisted provider credential override ciphertext is missing.")
    try:
        raw = _provider_credential_fernet().decrypt(ciphertext.encode("ascii"))
        values = json.loads(raw.decode("utf-8"))
    except (InvalidToken, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CredentialReferenceError("Persisted provider credential override could not be decrypted.") from exc
    if not isinstance(values, dict) or any(
        not isinstance(key, str) or not isinstance(value, (str, int, float, bool))
        for key, value in values.items()
    ):
        raise CredentialReferenceError("Persisted provider credential override payload is invalid.")
    return values


def persist_provider_credential_overrides(
    configuration: Mapping[str, Any],
    updates: Mapping[str, Any],
) -> dict[str, Any]:
    """Encrypt provider-issued rotating secrets before they enter durable config.

    The current allowlist is intentionally narrow: only an OAuth refresh token
    may be written back. API keys, passwords and other credential values remain
    immutable environment-backed inputs.
    """
    values = dict(updates)
    unsupported = sorted(set(values) - _PROVIDER_CREDENTIAL_OVERRIDE_ALLOWED)
    if unsupported:
        raise CredentialReferenceError(
            "Only provider-issued refresh-token rotation is supported for encrypted credential write-back."
        )
    if any(value in (None, "") for value in values.values()):
        raise CredentialReferenceError("Provider credential override values must be non-empty.")
    merged = _open_provider_credential_override(configuration)
    merged.update({key: str(value) for key, value in values.items()})
    ciphertext = _provider_credential_fernet().encrypt(
        json.dumps(merged, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    result = dict(configuration)
    # When upgrading a legacy inline record, remove the rotated value from
    # its old plaintext location. Other legacy fields remain readable until
    # the connection is migrated to a reference-backed credential bundle.
    legacy_credentials = result.get("credentials")
    if isinstance(legacy_credentials, Mapping):
        safe_legacy_credentials = dict(legacy_credentials)
        for key in values:
            safe_legacy_credentials.pop(key, None)
        if safe_legacy_credentials:
            result["credentials"] = safe_legacy_credentials
        else:
            result.pop("credentials", None)

    result[_PROVIDER_CREDENTIAL_OVERRIDE_KEY] = {
        "version": 1,
        "algorithm": "fernet",
        "ciphertext": ciphertext,
    }
    return result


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


def _sensitive_credential_fields(credentials: Mapping[str, Any]) -> list[str]:
    """Return credential keys that must never arrive in a new browser/API request."""
    sensitive_fragments = (
        "password", "passwd", "username", "user_name", "login",
        "api_key", "apikey", "api_secret", "client_secret",
        "access_token", "refresh_token", "auth_token", "bearer_token",
        "authorization", "private_key", "passphrase", "flex_token",
        "bridge_token", "pairing_token", "secret",
    )
    rejected: list[str] = []
    for key in credentials:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")
        if any(fragment in normalized for fragment in sensitive_fragments):
            rejected.append(str(key))
    return sorted(set(rejected))


def prepare_provider_connection_credentials(
    *,
    credentials: Mapping[str, Any] | None,
    credential_reference: str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve secrets server-side and return a persistence-safe configuration fragment.

    Browser/API-submitted provider settings may contain endpoint and other
    non-secret configuration only. Authentication material must come from a
    server-side environment-backed reference. Persistence receives either
    non-secret settings or a reference plus separate non-secret settings.
    """
    settings = dict(credentials or {})
    rejected = _sensitive_credential_fields(settings)
    if rejected:
        raise CredentialReferenceError(
            "Inline secret credential fields are not accepted. Configure the provider credential bundle on the backend and supply its env:// reference."
        )

    if not credential_reference:
        return settings, ({"credentials": settings} if settings else {})

    reference = validate_credential_reference(credential_reference)
    resolved = resolve_credential_reference(reference)
    overlaps = sorted(set(settings).intersection(resolved))
    if overlaps:
        raise CredentialReferenceError(
            "Provider settings and the referenced credential bundle contain overlapping keys; remove the duplicate settings or bundle entries."
        )
    persisted = {"credential_reference": reference}
    if settings:
        persisted["provider_settings"] = settings
    return {**resolved, **settings}, persisted


def resolve_connection_credentials(configuration: Mapping[str, Any]) -> dict[str, Any]:
    """Resolve persisted credentials, keeping references authoritative.

    New records may store credential_reference plus provider_settings.
    Legacy inline credential records remain readable for backward
    compatibility. A reference may never coexist with legacy inline secrets.
    """
    reference = configuration.get("credential_reference")
    inline = configuration.get("credentials")
    inline_credentials = dict(inline) if isinstance(inline, Mapping) else {}
    settings = configuration.get("provider_settings")
    provider_settings = dict(settings) if isinstance(settings, Mapping) else {}

    if reference:
        if inline_credentials:
            raise CredentialReferenceError(
                "Provider Connection contains both credential_reference and inline credentials; reconcile it before use."
            )
        resolved = resolve_credential_reference(str(reference))
        overlaps = sorted(set(provider_settings).intersection(resolved))
        if overlaps:
            raise CredentialReferenceError(
                "Provider settings and the referenced credential bundle contain overlapping keys."
            )
        # Provider-issued token rotations are stored as a Fernet envelope,
        # never as plaintext inside ProviderConnection.configuration.
        encrypted_overrides = _open_provider_credential_override(configuration)
        return {**resolved, **provider_settings, **encrypted_overrides}

    if inline_credentials:
        # Preserve backward compatibility for existing inline credential
        # records, but prefer an encrypted provider-issued rotation override.
        encrypted_overrides = _open_provider_credential_override(configuration)
        return {**inline_credentials, **encrypted_overrides}

    encrypted_overrides = _open_provider_credential_override(configuration)
    return {**provider_settings, **encrypted_overrides}


def prepare_desktop_connection_credentials(
    *,
    provider: str,
    credentials: Mapping[str, Any] | None,
    credential_reference: str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return runtime credentials and a persistence-safe config fragment.

    New desktop onboarding rejects inline usernames, passwords, tokens, API
    keys and other secret material. Provider-issued secret bundles are resolved
    only on the backend. Existing non-secret settings and legacy persisted
    credentials remain compatible.
    """
    provider_key = " ".join(str(provider or "").strip().lower().split())
    if provider_key in _DESKTOP_REFERENCE_REQUIRED_PROVIDERS and not credential_reference:
        raise CredentialReferenceError(
            f"New {provider} connections must use a server-side credential_reference; inline provider secrets are not accepted."
        )
    runtime_credentials, persisted_config = prepare_provider_connection_credentials(
        credentials=credentials,
        credential_reference=credential_reference,
    )

    if provider_key in {"mt5", "metatrader 5", "metatrader5"} and credential_reference:
        # Legacy reference-backed connections remain readable and can still be
        # created through the compatibility API. New Agent-native MT5 records
        # contain no broker credential reference and authenticate only by
        # attaching read-only to the customer's explicitly consented session.
        missing = sorted(key for key in _MT5_KEYS if runtime_credentials.get(key) in (None, ""))
        if missing:
            raise CredentialReferenceError(
                "Legacy MT5 credential bundle is missing required keys: " + ", ".join(missing)
            )
        try:
            int(runtime_credentials["login"])
        except (TypeError, ValueError) as exc:
            raise CredentialReferenceError("MT5 credential field 'login' must be an integer account ID.") from exc

    return runtime_credentials, persisted_config


_PROVIDER_ENROLLMENT_CREDENTIAL_ALLOWED = {"access_token", "refresh_token"}


def seal_provider_enrollment_credentials(credentials: Mapping[str, Any]) -> str:
    """Encrypt a provider OAuth credential bundle before connection finalization.

    A complete access/refresh pair is stored only inside authenticated
    ciphertext. No token value is returned by any enrollment API.
    """
    values = dict(credentials or {})
    if set(values) != _PROVIDER_ENROLLMENT_CREDENTIAL_ALLOWED:
        raise CredentialReferenceError(
            "A provider enrollment must store exactly one access/refresh token pair."
        )
    access_token = values.get("access_token")
    refresh_token = values.get("refresh_token")
    if not isinstance(access_token, str) or not access_token.strip():
        raise CredentialReferenceError("The provider enrollment access token is missing.")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        raise CredentialReferenceError("The provider enrollment refresh token is missing.")
    plaintext = json.dumps(
        {"access_token": access_token.strip(), "refresh_token": refresh_token.strip()},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _provider_credential_fernet().encrypt(plaintext).decode("ascii")


def open_provider_enrollment_credentials(ciphertext: str) -> dict[str, str]:
    """Decrypt a validated enrollment credential bundle without returning it to API clients."""
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise CredentialReferenceError("The provider enrollment credential ciphertext is missing.")
    try:
        payload = json.loads(
            _provider_credential_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        )
    except (InvalidToken, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CredentialReferenceError("The provider enrollment credential bundle could not be decrypted.") from exc
    if not isinstance(payload, dict) or set(payload) != _PROVIDER_ENROLLMENT_CREDENTIAL_ALLOWED:
        raise CredentialReferenceError("The provider enrollment credential bundle is invalid.")
    access_token = payload.get("access_token")
    refresh_token = payload.get("refresh_token")
    if not isinstance(access_token, str) or not access_token.strip():
        raise CredentialReferenceError("The provider enrollment access token is invalid.")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        raise CredentialReferenceError("The provider enrollment refresh token is invalid.")
    return {"access_token": access_token, "refresh_token": refresh_token}


def seal_provider_account_identity(account_id: str) -> str:
    """Encrypt an exact provider account identifier for server-side binding only."""
    value = str(account_id or "").strip()
    if not value or len(value) > 256:
        raise CredentialReferenceError("The provider account identity is invalid.")
    return _provider_credential_fernet().encrypt(
        json.dumps({"account_id": value}, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")


def open_provider_account_identity(ciphertext: str) -> str:
    """Decrypt one provider account identity at the server-side finalization boundary."""
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise CredentialReferenceError("The provider account identity ciphertext is missing.")
    try:
        payload = json.loads(
            _provider_credential_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        )
    except (InvalidToken, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CredentialReferenceError("The provider account identity could not be decrypted.") from exc
    if not isinstance(payload, dict) or set(payload) != {"account_id"}:
        raise CredentialReferenceError("The provider account identity ciphertext is invalid.")
    value = payload.get("account_id")
    if not isinstance(value, str) or not value or len(value) > 256:
        raise CredentialReferenceError("The provider account identity is invalid.")
    return value
