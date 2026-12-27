from __future__ import annotations

"""Multi-tenant cTrader OAuth authorization primitives.

The module contains no database access and never logs authorization codes or
provider credentials. Workspace/connection ownership and one-time state
consumption are enforced by ProviderConnectionsService.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode, urlsplit

import requests

CTRADER_AUTHORIZE_URL = "https://id.ctrader.com/my/settings/openapi/grantingaccess/"
CTRADER_TOKEN_URL = "https://openapi.ctrader.com/apps/token"
CTRADER_OAUTH_SCOPE = "accounts"
CTRADER_OAUTH_PRODUCT = "web"
CTRADER_OAUTH_STATE_TTL_SECONDS = 600
CTRADER_OAUTH_HTTP_TIMEOUT_SECONDS = 15
CTRADER_OAUTH_CALLBACK_PATH = "/ctrader/oauth/callback"


class CTraderOAuthAuthorizationError(RuntimeError):
    """A safe, user-actionable cTrader OAuth failure."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def _normalized_host(hostname: str) -> str:
    """Normalize an IP literal or DNS hostname for origin comparison."""
    raw = str(hostname or "").strip()
    if not raw or "%" in raw:
        raise ValueError("invalid hostname")
    try:
        return ipaddress.ip_address(raw).compressed.lower()
    except ValueError:
        try:
            ascii_host = raw.rstrip(".").encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ValueError("invalid hostname") from exc
        if not ascii_host or len(ascii_host) > 253:
            raise ValueError("invalid hostname")
        labels = ascii_host.split(".")
        if any(
            not label
            or len(label) > 63
            or re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) is None
            for label in labels
        ):
            raise ValueError("invalid hostname")
        return ascii_host


def _url_origin_key(value: str, *, origin_header: bool = False) -> tuple[str, str, int]:
    """Parse a callback URL or browser Origin into a normalized origin tuple."""
    raw = str(value or "").strip()
    if not raw or len(raw) > 2048 or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise ValueError("empty or malformed URL")
    if "?" in raw or "#" in raw:
        raise ValueError("query and fragment are not permitted")
    try:
        parsed = urlsplit(raw)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("unsupported or incomplete URL")
        if parsed.username is not None or parsed.password is not None or parsed.netloc.endswith(":"):
            raise ValueError("userinfo or empty port is not permitted")
        hostname = _normalized_host(parsed.hostname or "")
        port = parsed.port
        if port is None:
            port = 443 if scheme == "https" else 80
        if port < 1 or port > 65535:
            raise ValueError("invalid port")
        if origin_header:
            if parsed.path not in {"", "/"}:
                raise ValueError("Origin must not contain a path")
        elif parsed.path != CTRADER_OAUTH_CALLBACK_PATH:
            raise ValueError("callback path is not permitted")
        if parsed.query or parsed.fragment:
            raise ValueError("query and fragment are not permitted")
        return scheme, hostname, port
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError("invalid URL") from exc


def _is_loopback_hostname(hostname: str) -> bool:
    normalized = _normalized_host(hostname)
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def validate_ctrader_redirect_uri(uri: str, *, environment: str) -> tuple[str, str, int] | None:
    """Validate one configured callback; return None for production loopback HTTP entries.

    HTTPS callbacks may use any valid hostname. HTTP is accepted only for loopback
    hosts in local/development environments. A production loopback HTTP entry is
    deliberately ignored so one shared allowlist can include local and hosted URLs.
    """
    raw = str(uri or "").strip()
    try:
        key = _url_origin_key(raw)
    except ValueError:
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_uri_invalid",
            "Every cTrader callback must be an exact URL ending in /ctrader/oauth/callback, without credentials, query strings or fragments.",
        ) from None
    scheme, hostname, _port = key
    normalized_environment = str(environment or "production").strip().lower()
    local_development = normalized_environment in {"local", "development"}
    if scheme == "http":
        if _is_loopback_hostname(hostname) and not local_development:
            return None
        if not (local_development and _is_loopback_hostname(hostname)):
            raise CTraderOAuthAuthorizationError(
                "oauth_redirect_uri_invalid",
                "HTTP cTrader callbacks are permitted only on localhost or a loopback IP in local/development environments.",
            )
    return key


def select_ctrader_redirect_uri(
    *,
    redirect_uris: str | list[str] | tuple[str, ...] | None,
    fallback_redirect_uri: str | None,
    browser_origin: str | None,
    environment: str,
) -> str:
    """Select exactly one callback matching the browser Origin from the allowlist."""
    raw_allowlist = redirect_uris
    if isinstance(raw_allowlist, str):
        configured_items = raw_allowlist.split(",") if raw_allowlist.strip() else []
    elif isinstance(raw_allowlist, (list, tuple)):
        configured_items = list(raw_allowlist)
    else:
        configured_items = []

    if configured_items:
        if any(not str(item or "").strip() for item in configured_items):
            raise CTraderOAuthAuthorizationError(
                "oauth_redirect_uri_invalid",
                "CTRADER_OAUTH_REDIRECT_URIS contains an empty callback entry.",
            )
        candidates = [str(item).strip() for item in configured_items]
    else:
        legacy = str(fallback_redirect_uri or "").strip()
        candidates = [legacy] if legacy else []

    if not candidates:
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_uri_invalid",
            "Configure CTRADER_OAUTH_REDIRECT_URIS or the legacy CTRADER_OAUTH_REDIRECT_URI callback setting.",
        )

    eligible: list[tuple[str, tuple[str, str, int]]] = []
    for candidate in candidates:
        key = validate_ctrader_redirect_uri(candidate, environment=environment)
        if key is not None:
            eligible.append((candidate, key))

    if not eligible:
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_uri_invalid",
            "No callback in the cTrader redirect allowlist is eligible for this environment.",
        )

    origin_value = str(browser_origin or "").strip()
    if not origin_value:
        if len(eligible) == 1:
            return eligible[0][0]
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_origin_required",
            "The browser Origin header is required when multiple cTrader callback URLs are configured.",
        )

    try:
        origin_key = _url_origin_key(origin_value, origin_header=True)
    except ValueError:
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_origin_invalid",
            "The browser Origin header is malformed or is not a valid HTTP(S) origin.",
        ) from None

    matches = [uri for uri, key in eligible if key == origin_key]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_origin_ambiguous",
            "More than one cTrader callback matches this browser Origin. Remove duplicate or same-origin allowlist entries.",
        )
    raise CTraderOAuthAuthorizationError(
        "oauth_redirect_origin_not_allowed",
        "This browser Origin does not match an approved cTrader callback URL.",
    )


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64url_decode(value: str) -> bytes:
    """Decode canonical, unpadded Base64url only.

    Base64 encodings whose final character contains unused pad bits can have
    multiple textual representations for the same bytes. Accepting those
    aliases makes a textual OAuth-state mutation appear valid even though the
    decoded HMAC is unchanged. Re-encoding enforces one canonical form.
    """
    if not isinstance(value, str) or not value or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
        raise ValueError("invalid base64url alphabet")
    if len(value) % 4 == 1:
        raise ValueError("invalid base64url length")
    padding = "=" * (-len(value) % 4)
    decoded = base64.b64decode((value + padding).encode("ascii"), altchars=b"-_", validate=True)
    if _b64url_encode(decoded) != value:
        raise ValueError("non-canonical base64url encoding")
    return decoded


def create_signed_oauth_state(
    *,
    signing_secret: str,
    now: int | None = None,
    ttl_seconds: int = CTRADER_OAUTH_STATE_TTL_SECONDS,
) -> str:
    """Create opaque OAuth state without disclosing tenant/user/connection IDs."""
    secret = str(signing_secret or "").strip()
    if len(secret) < 32:
        raise CTraderOAuthAuthorizationError(
            "oauth_state_signing_unavailable",
            "TTL OAuth state signing is not configured with a sufficiently strong application secret.",
        )
    issued_at = int(time.time() if now is None else now)
    payload = {
        "v": 1,
        "nonce": _b64url_encode(__import__("secrets").token_bytes(32)),
        "iat": issued_at,
        "exp": issued_at + max(60, min(int(ttl_seconds), 900)),
    }
    encoded = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{_b64url_encode(signature)}"


def verify_signed_oauth_state(
    *,
    signing_secret: str,
    state: str,
    now: int | None = None,
) -> dict[str, Any]:
    secret = str(signing_secret or "").strip()
    if len(secret) < 32:
        raise CTraderOAuthAuthorizationError(
            "oauth_state_signing_unavailable",
            "TTL OAuth state signing is not configured.",
        )
    try:
        encoded, signature_encoded = str(state).split(".", 1)
        supplied_signature = _b64url_decode(signature_encoded)
        expected_signature = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError("signature")
        payload = json.loads(_b64url_decode(encoded).decode("utf-8"))
        if not isinstance(payload, dict) or int(payload.get("v", 0)) != 1:
            raise ValueError("payload")
        for key in ("nonce", "iat", "exp"):
            if key not in payload:
                raise ValueError("missing")
        if not str(payload["nonce"]).strip():
            raise ValueError("empty")
        current = int(time.time() if now is None else now)
        issued, expires = int(payload["iat"]), int(payload["exp"])
        if expires <= current or issued > current + 60 or expires - issued > 900:
            raise CTraderOAuthAuthorizationError(
                "oauth_state_expired",
                "The cTrader authorization session has expired. Start Connect cTrader again.",
            )
        return payload
    except CTraderOAuthAuthorizationError:
        raise
    except Exception:
        raise CTraderOAuthAuthorizationError(
            "oauth_state_invalid",
            "The cTrader authorization response could not be validated. Start the connection again.",
        ) from None


def oauth_state_digest(state: str) -> str:
    return hashlib.sha256(str(state).encode("utf-8")).hexdigest()


def oauth_state_cookie_name(connection_id: str) -> str:
    """Use a per-connection cookie name so parallel customer tabs do not overwrite each other."""
    suffix = hashlib.sha256(str(connection_id).encode("utf-8")).hexdigest()[:20]
    return f"ttl_ctrader_oauth_state_{suffix}"


def build_ctrader_authorization_url(
    *, client_id: str, redirect_uri: str, state: str, allow_local_http: bool = False
) -> str:
    if not str(client_id or "").strip():
        raise CTraderOAuthAuthorizationError("oauth_app_not_configured", "The cTrader application ID is not configured.")
    try:
        key = _url_origin_key(str(redirect_uri or "").strip())
        if key[0] != "https" and not (allow_local_http and key[0] == "http" and _is_loopback_hostname(key[1])):
            raise ValueError("insecure callback")
    except ValueError:
        raise CTraderOAuthAuthorizationError(
            "oauth_redirect_uri_invalid",
            "The cTrader callback must be HTTPS, except for an exact localhost/loopback HTTP callback in local development.",
        ) from None
    query = urlencode({
        "client_id": str(client_id).strip(),
        "redirect_uri": str(redirect_uri).strip(),
        "scope": CTRADER_OAUTH_SCOPE,
        "product": CTRADER_OAUTH_PRODUCT,
        "state": str(state),
    })
    return f"{CTRADER_AUTHORIZE_URL}?{query}"


def exchange_ctrader_authorization_code(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    timeout: float = CTRADER_OAUTH_HTTP_TIMEOUT_SECONDS,
    http_get=None,
) -> dict[str, Any]:
    """Exchange the short-lived cTrader authorization code server-side."""
    token_code = str(code or "").strip()
    if not token_code or len(token_code) > 4096:
        raise CTraderOAuthAuthorizationError("oauth_code_invalid", "The cTrader authorization code is missing or invalid.")
    getter = http_get or requests.get
    try:
        response = getter(
            CTRADER_TOKEN_URL,
            params={
                "grant_type": "authorization_code",
                "code": token_code,
                "redirect_uri": str(redirect_uri),
                "client_id": str(client_id),
                "client_secret": str(client_secret),
            },
            timeout=max(5.0, min(float(timeout), 30.0)),
        )
        response.raise_for_status()
        payload = response.json()
    except requests.Timeout:
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_timeout",
            "cTrader token exchange timed out. Start authorization again; the authorization code is short-lived.",
            retryable=True,
        ) from None
    except requests.RequestException:
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_unavailable",
            "TTL could not complete the cTrader token exchange. Start authorization again.",
            retryable=True,
        ) from None
    except (ValueError, TypeError):
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_invalid_response",
            "cTrader returned an invalid token response. Start authorization again.",
        ) from None

    if not isinstance(payload, Mapping):
        raise CTraderOAuthAuthorizationError("oauth_exchange_invalid_response", "cTrader returned an invalid token response.")
    error_code = str(payload.get("errorCode") or payload.get("error") or "").strip()
    if error_code:
        description = str(payload.get("description") or "").strip().lower()
        if error_code.lower() in {"invalid_grant", "invalid_code", "invalid_request"} or "expired" in description:
            raise CTraderOAuthAuthorizationError(
                "oauth_code_expired",
                "The cTrader authorization code is invalid or expired. Start authorization again.",
            )
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_rejected",
            "cTrader rejected the authorization exchange. Check the registered redirect URI and application configuration.",
        )

    access_token = payload.get("accessToken") or payload.get("access_token")
    refresh_token = payload.get("refreshToken") or payload.get("refresh_token")
    try:
        expires_in = int(payload.get("expiresIn") or payload.get("expires_in"))
    except (TypeError, ValueError):
        expires_in = 0
    if not access_token or not refresh_token or expires_in <= 0 or expires_in > 2_700_000:
        raise CTraderOAuthAuthorizationError(
            "oauth_exchange_incomplete",
            "cTrader did not return a complete access-token and refresh-token pair. Reauthorize the account.",
        )
    return {
        "access_token": str(access_token),
        "refresh_token": str(refresh_token),
        "expires_in": expires_in,
        "scope": str(payload.get("scope") or CTRADER_OAUTH_SCOPE),
    }


def normalize_authorized_accounts(accounts: list[Mapping[str, Any]], *, environment: str) -> list[dict[str, Any]]:
    """Return only the minimal account identity and environment selection data."""
    requested_environment = "demo" if str(environment).strip().lower() in {"demo", "sandbox", "paper", "development"} else "live"
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for account in accounts:
        account_id = account.get("account_id") or account.get("ctid_trader_account_id") or account.get("ctidTraderAccountId")
        if account_id in (None, ""):
            continue
        account_id = str(account_id).strip()
        if not account_id or account_id in seen:
            continue
        seen.add(account_id)
        is_live_value = account.get("is_live", account.get("isLive"))
        is_live = bool(is_live_value) if isinstance(is_live_value, bool) else None
        account_environment = "live" if is_live is True else "demo" if is_live is False else None
        normalized.append({
            "account_id": account_id,
            "ctid_trader_account_id": account_id,
            "trader_login": str(account.get("trader_login") or "") or None,
            # Preserve a display name only when cTrader explicitly supplies one;
            # never substitute traderLogin/account_id as a human-readable name.
            "account_name": (
                str(account.get("account_name") or account.get("accountName") or "").strip()
                or None
            ),
            "broker_title_short": str(account.get("broker_title_short") or "") or None,
            "environment": account_environment,
            "eligible": account_environment == requested_environment,
        })
    return normalized
