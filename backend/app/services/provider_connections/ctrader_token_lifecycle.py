"""Secure, workspace-scoped cTrader OAuth token lifecycle helpers.

The access and refresh tokens are stored together in an authenticated Fernet
ciphertext. The encryption key is deployment-managed and must be identical on
all API instances. No token value is intended for logs or API responses.
"""
from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping

import requests
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

TOKEN_ENDPOINT = "https://openapi.ctrader.com/apps/token"
DEFAULT_EXPIRES_IN_SECONDS = 2_628_000
REFRESH_SKEW_SECONDS = 300
REQUEST_TIMEOUT_SECONDS = 15
VAULT_KEY = "ctrader_oauth"
VAULT_VERSION = 1


class CTraderTokenLifecycleError(RuntimeError):
    """Base class for safe, non-secret cTrader token lifecycle errors."""

    error_code = "CTRADER_TOKEN_LIFECYCLE_ERROR"


class CTraderReauthorizationRequired(CTraderTokenLifecycleError):
    """A new user authorization is required before cTrader can be used."""

    error_code = "CTRADER_REAUTHORIZATION_REQUIRED"


class CTraderTokenRefreshUnavailable(CTraderTokenLifecycleError):
    """Token refresh could not complete; no provider data was acquired."""

    error_code = "CTRADER_TOKEN_REFRESH_UNAVAILABLE"


def utc_now() -> datetime:
    return datetime.now(UTC)


def _key_material(encryption_key: str | None, workspace_id: int, connection_id: str) -> bytes:
    if not isinstance(encryption_key, str) or not encryption_key.strip():
        raise CTraderTokenLifecycleError(
            "CTRADER_TOKEN_ENCRYPTION_KEY is not configured; cTrader tokens remain unavailable."
        )
    try:
        root = base64.urlsafe_b64decode(encryption_key.strip().encode("ascii"))
    except Exception as exc:
        raise CTraderTokenLifecycleError(
            "CTRADER_TOKEN_ENCRYPTION_KEY must be a valid Fernet key."
        ) from exc
    if len(root) != 32:
        raise CTraderTokenLifecycleError(
            "CTRADER_TOKEN_ENCRYPTION_KEY must decode to exactly 32 bytes."
        )
    info = (
        f"ttl:provider-connections:ctrader-oauth:v{VAULT_VERSION}:"
        f"workspace:{int(workspace_id)}:connection:{connection_id}"
    ).encode("utf-8")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"TTL-CTRADER-OAUTH-VAULT-2026-01",
        info=info,
    ).derive(root)


def _fernet(encryption_key: str | None, workspace_id: int, connection_id: str) -> Fernet:
    derived = _key_material(encryption_key, workspace_id, connection_id)
    return Fernet(base64.urlsafe_b64encode(derived))


def _parse_aware_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def token_bundle_due_for_refresh(
    expires_at: Any,
    *,
    now: datetime | None = None,
    skew_seconds: int = REFRESH_SKEW_SECONDS,
) -> bool:
    expiry = _parse_aware_datetime(expires_at)
    if expiry is None:
        # Unknown expiry is treated conservatively: refresh before using a
        # legacy token pair rather than guessing that the token is still valid.
        return True
    current = (now or utc_now()).astimezone(UTC)
    return expiry <= current + timedelta(seconds=max(0, int(skew_seconds)))


def seal_token_bundle(
    *,
    encryption_key: str | None,
    workspace_id: int,
    connection_id: str,
    access_token: str,
    refresh_token: str,
    expires_in: int,
    now: datetime | None = None,
    status: str = "ACTIVE",
) -> dict[str, Any]:
    if not access_token or not refresh_token:
        raise CTraderTokenLifecycleError("Both cTrader access and refresh tokens are required.")
    try:
        lifetime = int(expires_in)
    except (TypeError, ValueError) as exc:
        raise CTraderTokenLifecycleError("cTrader expiresIn must be a positive integer.") from exc
    if lifetime <= 0 or lifetime > 2_700_000:
        raise CTraderTokenLifecycleError("cTrader expiresIn is outside the supported range.")
    issued = (now or utc_now()).astimezone(UTC)
    expires = issued + timedelta(seconds=lifetime)
    payload = {
        "access_token": str(access_token),
        "refresh_token": str(refresh_token),
        "issued_at": issued.isoformat(),
    }
    ciphertext = _fernet(encryption_key, workspace_id, connection_id).encrypt(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    return {
        "version": VAULT_VERSION,
        "status": status,
        "ciphertext": ciphertext,
        "expires_at": expires.isoformat(),
        "updated_at": issued.isoformat(),
    }


def seal_legacy_access_token(
    *,
    encryption_key: str | None,
    workspace_id: int,
    connection_id: str,
    access_token: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Preserve an access-only legacy token encrypted while requiring reauth.

    The old token cannot refresh itself. Keeping it as encrypted historical
    material avoids silently destroying the existing credential while ensuring
    it is never used as an active authorization or stored in plaintext.
    """
    if not isinstance(access_token, str) or not access_token:
        raise CTraderTokenLifecycleError("A legacy cTrader access token is required.")
    issued = (now or utc_now()).astimezone(UTC)
    ciphertext = _fernet(encryption_key, workspace_id, connection_id).encrypt(
        json.dumps({"legacy_access_token": access_token}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    return {
        "version": VAULT_VERSION,
        "status": "REAUTHORIZATION_REQUIRED",
        "legacy_ciphertext": ciphertext,
        "ciphertext": None,
        "expires_at": None,
        "updated_at": issued.isoformat(),
    }


def open_token_bundle(
    *,
    encryption_key: str | None,
    workspace_id: int,
    connection_id: str,
    envelope: Mapping[str, Any],
) -> dict[str, str]:
    if not isinstance(envelope, Mapping) or int(envelope.get("version", 0) or 0) != VAULT_VERSION:
        raise CTraderTokenLifecycleError("Stored cTrader token envelope has an unsupported version.")
    ciphertext = envelope.get("ciphertext")
    if not isinstance(ciphertext, str) or not ciphertext:
        raise CTraderTokenLifecycleError("Stored cTrader token envelope is incomplete.")
    try:
        raw = _fernet(encryption_key, workspace_id, connection_id).decrypt(ciphertext.encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
    except (InvalidToken, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise CTraderTokenLifecycleError(
            "Stored cTrader tokens could not be decrypted. Check the stable encryption key and connection identity."
        ) from exc
    access_token = payload.get("access_token") if isinstance(payload, dict) else None
    refresh_token = payload.get("refresh_token") if isinstance(payload, dict) else None
    if not isinstance(access_token, str) or not access_token or not isinstance(refresh_token, str) or not refresh_token:
        raise CTraderTokenLifecycleError("Stored cTrader token bundle is incomplete.")
    return {"access_token": access_token, "refresh_token": refresh_token}


def strip_inline_ctrader_tokens(credentials: Mapping[str, Any] | None) -> dict[str, Any]:
    """Copy ordinary connection metadata while removing every token alias."""
    values = dict(credentials or {})
    sensitive = {
        "access_token", "accessToken", "token",
        "refresh_token", "refreshToken",
        "expires_in", "expiresIn", "expires_at", "expiresAt",
        "token_expires_at", "tokenExpiresAt",
        "client_id", "clientId", "client_secret", "clientSecret",
    }
    return {key: value for key, value in values.items() if key not in sensitive}


def refresh_token_bundle(
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
    post: Any = requests.post,
) -> dict[str, Any]:
    """Exchange a single-use refresh token and return the replacement pair.

    The raw URL, query parameters, HTTP response body and token values are
    deliberately excluded from raised errors and log output.
    """
    if not all(isinstance(value, str) and value.strip() for value in (client_id, client_secret, refresh_token)):
        raise CTraderReauthorizationRequired("cTrader application credentials or refresh token are missing.")
    params = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
    }
    try:
        response = post(
            TOKEN_ENDPOINT,
            params=params,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=max(3, min(int(timeout_seconds), 30)),
            allow_redirects=False,
        )
    except requests.RequestException:
        # The provider may have rotated the refresh token before the network
        # response was lost. Reusing the old one would be unsafe.
        raise CTraderReauthorizationRequired(
            "The cTrader refresh outcome could not be confirmed. Reauthorize the cTrader account."
        ) from None

    status = int(getattr(response, "status_code", 0) or 0)
    if status == 429:
        raise CTraderTokenRefreshUnavailable(
            "cTrader temporarily rate-limited token refresh. Retry later."
        )
    if status >= 500 or status in {0, 301, 302, 303, 307, 308}:
        raise CTraderReauthorizationRequired(
            "The cTrader token refresh outcome could not be confirmed. Reauthorize the cTrader account."
        )
    if status < 200 or status >= 300:
        raise CTraderReauthorizationRequired(
            "cTrader rejected the refresh token. Reauthorize the cTrader account."
        )
    try:
        data = response.json()
    except (ValueError, json.JSONDecodeError):
        raise CTraderReauthorizationRequired(
            "cTrader returned an invalid token response. Reauthorize the cTrader account."
        ) from None
    if not isinstance(data, dict):
        raise CTraderReauthorizationRequired(
            "cTrader returned an invalid token response. Reauthorize the cTrader account."
        )
    if data.get("errorCode"):
        code = str(data.get("errorCode")).strip().lower()
        if code in {"temporarily_unavailable", "rate_limited", "too_many_requests"}:
            raise CTraderTokenRefreshUnavailable("cTrader temporarily cannot refresh the access token.")
        raise CTraderReauthorizationRequired("cTrader rejected the refresh token. Reauthorize the cTrader account.")

    access_token = data.get("accessToken")
    rotated_refresh_token = data.get("refreshToken")
    expires_in = data.get("expiresIn")
    if not isinstance(access_token, str) or not access_token.strip():
        raise CTraderReauthorizationRequired("cTrader returned no replacement access token. Reauthorize the account.")
    if not isinstance(rotated_refresh_token, str) or not rotated_refresh_token.strip():
        raise CTraderReauthorizationRequired("cTrader returned no replacement refresh token. Reauthorize the account.")
    try:
        lifetime = int(expires_in)
    except (TypeError, ValueError):
        raise CTraderReauthorizationRequired("cTrader returned an invalid token lifetime. Reauthorize the account.") from None
    if lifetime <= 0 or lifetime > 2_700_000:
        raise CTraderReauthorizationRequired("cTrader returned an unsupported token lifetime. Reauthorize the account.")
    now = utc_now()
    return {
        "access_token": access_token,
        "refresh_token": rotated_refresh_token,
        "expires_in": lifetime,
        "expires_at": (now + timedelta(seconds=lifetime)).isoformat(),
        "issued_at": now.isoformat(),
    }


__all__ = [
    "CTraderTokenLifecycleError",
    "CTraderReauthorizationRequired",
    "CTraderTokenRefreshUnavailable",
    "DEFAULT_EXPIRES_IN_SECONDS",
    "REFRESH_SKEW_SECONDS",
    "VAULT_KEY",
    "utc_now",
    "token_bundle_due_for_refresh",
    "seal_token_bundle",
    "seal_legacy_access_token",
    "open_token_bundle",
    "strip_inline_ctrader_tokens",
    "refresh_token_bundle",
]
