"""Secure customer OAuth enrollment for TradeStation Provider Connections.

The module handles only authorization code exchange and state/scope validation.
Provider API access and refresh-token rotation remain owned by TTL's existing
TradeStation Gateway/Desktop adapter and encrypted credential override path.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

import requests


AUTHORIZATION_ENDPOINT = "https://signin.tradestation.com/authorize"
TOKEN_ENDPOINT = "https://signin.tradestation.com/oauth/token"
API_AUDIENCE = "https://api.tradestation.com"
DEFAULT_SCOPES = ("openid", "offline_access", "ReadAccount", "MarketData")
STATE_TTL_SECONDS = 600
HTTP_TIMEOUT_SECONDS = 20


class TradeStationOAuthError(RuntimeError):
    """Safe, user-displayable TradeStation OAuth failure."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_b64url(value: str) -> bytes:
    if not value or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for ch in value):
        raise ValueError("non-canonical base64url")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def state_digest(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def create_signed_state(*, signing_secret: str, now: int | None = None) -> str:
    secret = str(signing_secret or "").strip()
    if len(secret) < 32:
        raise TradeStationOAuthError(
            "oauth_state_signing_unavailable",
            "Configure TRADESTATION_OAUTH_STATE_SIGNING_KEY with at least 32 characters on the backend.",
        )
    issued = int(now if now is not None else utc_now().timestamp())
    payload = {"iat": issued, "exp": issued + STATE_TTL_SECONDS, "nonce": secrets.token_urlsafe(24)}
    encoded = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    signature = _b64url(hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest())
    return encoded + "." + signature


def verify_signed_state(*, signing_secret: str, state: str, now: int | None = None) -> dict[str, Any]:
    secret = str(signing_secret or "").strip()
    if len(secret) < 32:
        raise TradeStationOAuthError("oauth_state_signing_unavailable", "TradeStation OAuth state signing is unavailable.")
    try:
        encoded, supplied_signature = str(state).split(".", 1)
        supplied = _decode_b64url(supplied_signature)
        expected = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(supplied, expected) or _b64url(supplied) != supplied_signature:
            raise ValueError("signature")
        payload = json.loads(_decode_b64url(encoded).decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("iat"), int) or not isinstance(payload.get("exp"), int):
            raise ValueError("claims")
        current = int(now if now is not None else utc_now().timestamp())
        if payload["exp"] <= current:
            raise TradeStationOAuthError("oauth_state_expired", "The TradeStation authorization session expired. Start again.")
        if payload["iat"] > current + 60 or payload["exp"] - payload["iat"] != STATE_TTL_SECONDS or not payload.get("nonce"):
            raise ValueError("time")
        return payload
    except TradeStationOAuthError:
        raise
    except Exception:
        raise TradeStationOAuthError("oauth_state_invalid", "The TradeStation authorization state is invalid. Start again.") from None


def select_redirect_uri(
    *,
    redirect_uris: str | None,
    fallback_redirect_uri: str | None,
    browser_origin: str | None,
    environment: str,
) -> str:
    candidates = [part.strip() for part in str(redirect_uris or "").split(",") if part.strip()]
    if not candidates and fallback_redirect_uri:
        candidates = [str(fallback_redirect_uri).strip()]
    if not candidates:
        raise TradeStationOAuthError(
            "oauth_redirect_uri_unconfigured",
            "Configure TRADESTATION_OAUTH_REDIRECT_URI on the backend and allowlist the exact callback in the TradeStation developer portal.",
        )
    origin = str(browser_origin or "").strip().rstrip("/")
    matches: list[str] = []
    for candidate in candidates:
        parsed = urlsplit(candidate)
        if parsed.scheme != "https" and not (
            str(environment).strip().lower() in {"local", "development"}
            and parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1"}
        ):
            continue
        if not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            continue
        if parsed.path != "/tradestation/oauth/callback":
            continue
        candidate_origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin and candidate_origin != origin:
            continue
        matches.append(candidate)
    if len(matches) != 1:
        raise TradeStationOAuthError(
            "oauth_redirect_uri_invalid",
            "TTL could not select exactly one approved TradeStation callback URI for this browser origin.",
        )
    return matches[0]


def _normalize_scopes(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple, set)):
        raw = [str(item).strip() for item in value]
    else:
        raw = str(value or "").replace(",", " ").split()
    seen: set[str] = set()
    result: list[str] = []
    for item in raw:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)


def validate_requested_scopes(scopes: str | tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """Allow only exact, documented identity and read-only API scopes.

    Scope names are case-sensitive in the TradeStation OAuth contract. Keeping
    an allowlist here also rejects future/alternate trading scopes such as
    TradeEquity, TradeOptions or any unrecognized permission.
    """
    values = _normalize_scopes(scopes)
    allowed = {
        "openid": "openid",
        "profile": "profile",
        "offline_access": "offline_access",
        "readaccount": "ReadAccount",
        "marketdata": "MarketData",
    }
    if not values:
        raise TradeStationOAuthError(
            "oauth_read_scope_missing",
            "The TradeStation authorization must return explicit read-only scopes.",
        )
    unknown_or_mis_cased = [item for item in values if allowed.get(item.lower()) != item]
    if unknown_or_mis_cased:
        raise TradeStationOAuthError(
            "oauth_scope_not_readonly",
            "TTL accepts only the exact TradeStation identity/read-only scopes: openid, profile, offline_access, ReadAccount and MarketData. Remove all other permissions from the application grant.",
        )
    lowered = {item.lower() for item in values}
    required = {"openid", "offline_access", "readaccount", "marketdata"}
    if not required.issubset(lowered):
        raise TradeStationOAuthError(
            "oauth_read_scope_missing",
            "The configured TradeStation scopes must include openid, offline_access, ReadAccount and MarketData.",
        )
    return values


def build_authorization_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    scopes: str | tuple[str, ...] | list[str] = DEFAULT_SCOPES,
) -> str:
    if not str(client_id or "").strip():
        raise TradeStationOAuthError("oauth_app_not_configured", "The TradeStation OAuth client ID is not configured on the backend.")
    requested = validate_requested_scopes(scopes)
    parsed = urlsplit(redirect_uri)
    if parsed.scheme not in {"https", "http"} or parsed.hostname is None:
        raise TradeStationOAuthError("oauth_redirect_uri_invalid", "TradeStation OAuth callback URI is invalid.")
    query = urlencode({
        "response_type": "code",
        "client_id": str(client_id).strip(),
        "redirect_uri": redirect_uri,
        "audience": API_AUDIENCE,
        "scope": " ".join(requested),
        "state": state,
    })
    return AUTHORIZATION_ENDPOINT + "?" + query


def exchange_authorization_code(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    expected_scopes: str | tuple[str, ...] | list[str] | None = None,
    http_post: Callable[..., Any] = requests.post,
) -> dict[str, Any]:
    if not str(code or "").strip():
        raise TradeStationOAuthError("oauth_code_missing", "TradeStation did not return an authorization code.")
    try:
        response = http_post(
            TOKEN_ENDPOINT,
            data={
                "grant_type": "authorization_code",
                "client_id": str(client_id),
                "client_secret": str(client_secret),
                "code": str(code),
                "redirect_uri": str(redirect_uri),
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        raise TradeStationOAuthError(
            "oauth_exchange_unavailable",
            "TTL could not reach the TradeStation token service. Retry authorization.",
            retryable=True,
        ) from None
    if not getattr(response, "ok", False):
        status = int(getattr(response, "status_code", 0) or 0)
        raise TradeStationOAuthError(
            "oauth_exchange_rejected",
            "TradeStation rejected the authorization-code exchange. Restart authorization; contact TTL support if this persists.",
            retryable=status >= 500 or status == 429,
        )
    try:
        payload = response.json()
    except Exception:
        raise TradeStationOAuthError("oauth_response_invalid", "TradeStation returned an invalid token response.") from None
    if not isinstance(payload, dict):
        raise TradeStationOAuthError("oauth_response_invalid", "TradeStation returned an invalid token response.")
    access_token = payload.get("access_token")
    refresh_token = payload.get("refresh_token")
    if not isinstance(access_token, str) or not access_token.strip() or not isinstance(refresh_token, str) or not refresh_token.strip():
        raise TradeStationOAuthError(
            "oauth_tokens_incomplete",
            "TradeStation did not return the access and refresh tokens required for account discovery.",
        )
    # Require an explicit scope response: missing scope metadata cannot prove
    # that the resulting grant is constrained to read-account access.
    returned_scope = payload.get("scope")
    if returned_scope in (None, ""):
        if expected_scopes is None:
            raise TradeStationOAuthError(
                "oauth_read_scope_missing",
                "TradeStation omitted the granted scopes and TTL has no stored request to validate against.",
            )
        returned_scope = expected_scopes
    scopes = validate_requested_scopes(returned_scope)
    expires = payload.get("expires_in")
    try:
        expires_in = int(expires)
    except (TypeError, ValueError):
        raise TradeStationOAuthError("oauth_expiry_invalid", "TradeStation returned an invalid access-token expiry.") from None
    if expires_in < 1 or expires_in > 86400:
        raise TradeStationOAuthError("oauth_expiry_invalid", "TradeStation returned an unsupported access-token expiry.")
    return {
        "access_token": access_token.strip(),
        "refresh_token": refresh_token.strip(),
        "expires_in": expires_in,
        "scopes": list(scopes),
    }


__all__ = [
    "AUTHORIZATION_ENDPOINT", "TOKEN_ENDPOINT", "API_AUDIENCE", "DEFAULT_SCOPES",
    "STATE_TTL_SECONDS", "TradeStationOAuthError", "utc_now", "state_digest",
    "create_signed_state", "verify_signed_state", "select_redirect_uri",
    "validate_requested_scopes", "build_authorization_url", "exchange_authorization_code",
]
