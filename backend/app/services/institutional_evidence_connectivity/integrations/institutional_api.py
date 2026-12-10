"""Security and contract helpers for IEC institutional HTTP(S) JSON sources.

This module owns the bounded HTTP(S) JSON transport and response validation for an
institution-specific adapter. Tenant-scoped persisted connections may use legitimate
public HTTPS endpoints without a per-customer deployment hostname entry. Every
connection still undergoes DNS/IP, TLS, redirect, credential and lifecycle checks.
The only HTTP exception is a server-recognized synthetic loopback fixture scoped to
one local development UI request. This module does not canonicalize evidence, persist
metrics, register evidence, map claims or issue verification conclusions.
"""
from __future__ import annotations

import ipaddress
import json
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import os
import re
import socket
import ssl
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterator, Mapping
from urllib.parse import unquote, urlsplit

import httpx
import httpcore
from ..contracts.common import ContractValidationError, assert_no_secret_material
from ..contracts.metrics import SourceInputReference
from ..contracts.scope import PLURAL_SCOPE_KEYS, SCOPE_DIMENSIONS_VERSION, validate_source_scope
from app.services.source_environment import normalize_source_environment

MAX_CAPABILITY_DOCUMENT_BYTES = 512 * 1024
MAX_INSTITUTIONAL_SYSTEM_CATALOG_BYTES = 512 * 1024
MAX_INSTITUTIONAL_SYSTEM_CATALOG_ENTRIES = 100
MAX_HEALTH_RESPONSE_BYTES = 64 * 1024
MAX_ACQUISITION_REQUEST_BYTES = 512 * 1024
MAX_ACQUISITION_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_ACQUISITION_RECORDS = 2_000
MAX_STRING_ITEMS = 300
MAX_METRIC_DECLARATIONS = 100
_TOKEN_KEY_CANDIDATES = ("access_token", "bearer_token", "token")
_ENV_HOSTS_VARIABLE = "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HOSTS"
_HTTP_ENABLE_VARIABLE = "TTL_IEC_INSTITUTIONAL_API_ALLOW_HTTP"
_HTTP_ENDPOINTS_VARIABLE = "TTL_IEC_INSTITUTIONAL_API_ALLOWED_HTTP_ENDPOINTS"
_TEST_LOOPBACK_ENABLE_VARIABLE = "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE"
_TEST_HTTP_ENABLE_VARIABLE = "TTL_IEC_ALLOW_TEST_HTTP_ENDPOINTS"
_TEST_LOOPBACK_BASE_URL = "http://127.0.0.1:8877"
_ENV_REF = re.compile(r"^env://([A-Za-z_][A-Za-z0-9_]*)$")
_TOKENISH_SECRET_KEYS = re.compile(r"(password|secret|token|api.?key|private.?key|authorization)", re.I)
_LOCAL_UI_FIXTURE_REQUEST: ContextVar[bool] = ContextVar("ttl_iec_local_ui_fixture_request", default=False)
_LOCAL_UI_HTTP_API_REQUEST: ContextVar[bool] = ContextVar("ttl_iec_local_http_api_request", default=False)


@contextmanager
def local_ui_fixture_request_scope(*, enabled: bool) -> Iterator[None]:
    """Temporarily authorize the exact fixture URL for one loopback UI request."""
    if not enabled:
        yield
        return
    token = _LOCAL_UI_FIXTURE_REQUEST.set(True)
    try:
        yield
    finally:
        _LOCAL_UI_FIXTURE_REQUEST.reset(token)


@contextmanager
def local_ui_http_api_request_scope(*, enabled: bool) -> Iterator[None]:
    """Permit only the exact server-recognized synthetic HTTP fixture for one request.

    The route must independently verify a local caller/API, TEST environment,
    NONE authentication, no credential reference, and the persisted synthetic source
    identity. URL validation further restricts this scope to 127.0.0.1 ports 8877/8878.
    It does not authorize any customer-supplied loopback or private-network URL.
    """
    if not enabled:
        yield
        return
    token = _LOCAL_UI_HTTP_API_REQUEST.set(True)
    try:
        yield
    finally:
        _LOCAL_UI_HTTP_API_REQUEST.reset(token)


def _test_fixture_env(environ: Mapping[str, str] | None = None) -> Mapping[str, str]:
    if environ is not None:
        return environ

    # Settings are intentionally cached by the FastAPI application, but security
    # policy helpers are also exercised by isolated service tests that use
    # monkeypatch.setenv after module import. Preserve the typed application
    # defaults while allowing the *current process environment* to override them.
    # These variables are process configuration only; no request payload is read.
    app_settings = None
    try:
        from app.core.config import get_iec_runtime_environment, settings as app_settings
        resolved = dict(get_iec_runtime_environment())
    except Exception:
        resolved = {}

    runtime_keys = (
        "ENVIRONMENT",
        "APP_ENV",
        "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
        "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS",
        _HTTP_ENABLE_VARIABLE,
        _HTTP_ENDPOINTS_VARIABLE,
        _ENV_HOSTS_VARIABLE,
        _TEST_HTTP_ENABLE_VARIABLE,
        _TEST_LOOPBACK_ENABLE_VARIABLE,
        "TTL_IEC_LOCAL_UI_LOOPBACK_REQUEST",
    )
    for key in runtime_keys:
        if key in os.environ:
            resolved[key] = os.environ[key]

    # Match Settings' precedence: the legacy ENVIRONMENT override wins when it
    # is explicitly present; otherwise a process-level APP_ENV change is visible.
    if "ENVIRONMENT" not in os.environ and "APP_ENV" in os.environ:
        configured_legacy_environment = getattr(app_settings, "ENVIRONMENT", None)
        if not str(configured_legacy_environment or "").strip():
            resolved["ENVIRONMENT"] = os.environ["APP_ENV"]
    return resolved if resolved else os.environ


def _is_request_scoped_mcc_http_fixture(parsed: Any, *, environ: Mapping[str, str] | None = None) -> bool:
    """Allow only the two exact synthetic loopback fixtures for one local TEST request.

    The route may set this ContextVar only after validating the persisted synthetic
    source identity, TEST environment, NONE authentication and loopback caller. This
    helper additionally pins the target to exact loopback IP and fixture port.
    """
    env = _test_fixture_env(environ)
    runtime = str(env.get("ENVIRONMENT", "")).strip().lower()
    return bool(
        _LOCAL_UI_HTTP_API_REQUEST.get()
        and runtime in {"local", "development"}
        and str(parsed.scheme or "").lower() == "http"
        and str(parsed.hostname or "").lower() == "127.0.0.1"
        and parsed.port in {8877, 8878}
        and parsed.username is None
        and parsed.password is None
        and parsed.path in {"", "/"}
        and not parsed.query
        and not parsed.fragment
    )


def _is_test_fixture_loopback_url(value: str, *, environ: Mapping[str, str] | None = None) -> bool:
    """Allow only the exact Wave 16 fixture URL in a gated local/test context.

    The normal local UI route may set a ContextVar for one request only after
    confirming both the connected client and API host are loopback. Outside that
    context, development/local requires the route's internal request marker and
    test mode requires explicit flags. No arbitrary loopback/private URLs are
    permitted, and staging/production do not qualify.
    """
    env = _test_fixture_env(environ)
    configured_environment = str(env.get("ENVIRONMENT", "")).strip().lower()
    request_scoped_local = bool(
        _LOCAL_UI_FIXTURE_REQUEST.get()
        and configured_environment not in {"staging", "production", "test"}
    )
    # Do not interpret an unset ENVIRONMENT as production while the request-local
    # capability is active. That capability can only be set by application code
    # after checking both the caller and API host are loopback and the persisted
    # connection matches the exact Wave 16 TEST/RISK fixture.
    runtime_environment = configured_environment or ("local" if request_scoped_local else "production")
    local_development = bool(
        runtime_environment in {"development", "local"}
        and str(env.get("TTL_IEC_LOCAL_UI_LOOPBACK_REQUEST", "")).strip().lower() == "true"
    ) or request_scoped_local
    explicit_test = bool(
        runtime_environment == "test"
        and str(env.get(_TEST_LOOPBACK_ENABLE_VARIABLE, "")).strip().lower() == "true"
        and str(env.get("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "")).strip().lower() == "true"
    )
    if not local_development and not explicit_test:
        return False
    try:
        parsed = urlsplit(str(value or "").strip())
        port = parsed.port
    except (TypeError, ValueError):
        return False
    return (
        parsed.scheme.lower() == "http"
        and parsed.netloc == "127.0.0.1:8877"
        and parsed.hostname == "127.0.0.1"
        and port == 8877
        and parsed.username is None
        and parsed.password is None
        and parsed.path in {"", "/"}
        and not parsed.query
        and not parsed.fragment
    )


class InstitutionalApiContractError(ValueError):
    """Source endpoint or capability document violates the IEC contract."""

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        source_error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.source_error_code = source_error_code


@dataclass(frozen=True)
class ValidatedFamilyCapability:
    """Evidence-family scoped source declaration; still not observed evidence."""

    evidence_family: str
    record_types: tuple[str, ...]
    fields: tuple[str, ...]
    granularities: tuple[str, ...]
    source_metrics: tuple[dict[str, Any], ...]
    history: dict[str, Any]
    record_requirements: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_family": self.evidence_family,
            "record_types": list(self.record_types),
            "fields": list(self.fields),
            "granularities": list(self.granularities),
            "source_metrics": [dict(item) for item in self.source_metrics],
            "history": dict(self.history),
            "record_requirements": [
                {"record_type": item["record_type"], "required_fields": list(item["required_fields"])}
                for item in self.record_requirements
            ],
        }


@dataclass(frozen=True)
class ValidatedCapabilities:
    contract: str
    version: str
    system_id: str
    system_name: str
    schema_version: str
    evidence_families: tuple[str, ...]
    record_types: tuple[str, ...]
    fields: tuple[str, ...]
    source_metrics: tuple[dict[str, Any], ...]
    history: dict[str, Any]
    family_capabilities: tuple[ValidatedFamilyCapability, ...] = ()
    # Source-declared environment is informational metadata. The operator-configured
    # environment remains the effective eligibility classification until reviewed.
    source_environment: str | None = None
    source_environment_label: str | None = None
    # Optional source-declared exact identifiers that an operator may select for
    # a later least-privilege grant. These values are suggestions, not grants.
    scope_catalog: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result = {
            "contract": self.contract,
            "version": self.version,
            "system_id": self.system_id,
            "system_name": self.system_name,
            "schema_version": self.schema_version,
            "evidence_families": list(self.evidence_families),
            "record_types": list(self.record_types),
            "fields": list(self.fields),
            "source_metrics": [dict(item) for item in self.source_metrics],
            "history": dict(self.history),
        }
        if self.version == "1.1":
            result["family_capabilities"] = [item.to_dict() for item in self.family_capabilities]
        if self.source_environment is not None:
            result["source_environment"] = self.source_environment
            if self.source_environment_label is not None:
                result["source_environment_label"] = self.source_environment_label
        if self.scope_catalog:
            result["scope_catalog"] = {key: list(values) for key, values in self.scope_catalog.items()}
        return result


def _normalized_authority(hostname: str, port: int) -> str:
    host = hostname.lower().rstrip(".")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"


def _is_loopback_hostname(hostname: str) -> bool:
    value = str(hostname or "").strip().lower().rstrip(".")
    if value == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def allowed_http_endpoint_set(environ: Mapping[str, str] | None = None) -> set[str]:
    """Return exact host:port allowlist entries; wildcards and scheme entries are unsupported."""
    source = _test_fixture_env(environ)
    raw = str(source.get(_HTTP_ENDPOINTS_VARIABLE, "") or "")
    result: set[str] = set()
    for item in raw.split(","):
        candidate = item.strip()
        if not candidate or "://" in candidate or any(char in candidate for char in "/?#@"):
            continue
        try:
            parsed = urlsplit("//" + candidate)
            hostname = (parsed.hostname or "").lower().rstrip(".")
            port = parsed.port
        except ValueError:
            continue
        if hostname and port is not None and 1 <= port <= 65535:
            result.add(_normalized_authority(hostname, port))
    return result


def _http_loopback_scope_allowed(environ: Mapping[str, str] | None = None) -> bool:
    env = _test_fixture_env(environ)
    runtime = str(env.get("ENVIRONMENT", "") or "").strip().lower()
    # Request-scoped synthetic fixtures are handled by the exact URL check in
    # _validate_http_endpoint_policy. This branch is only the explicit isolated-test
    # path for other loopback HTTP URLs.
    return bool(
        runtime == "test"
        and str(env.get(_TEST_HTTP_ENABLE_VARIABLE, "")).strip().lower() == "true"
        and str(env.get("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "")).strip().lower() == "true"
    )


def _validate_http_endpoint_policy(parsed: Any, *, environ: Mapping[str, str] | None = None) -> None:
    env = _test_fixture_env(environ)
    # This is not a deployment-wide HTTP enablement: only a server-created
    # request ContextVar, exact 127.0.0.1 fixture port, and local runtime qualify.
    if _is_request_scoped_mcc_http_fixture(parsed, environ=env):
        return
    if str(env.get(_HTTP_ENABLE_VARIABLE, "")).strip().lower() != "true":
        raise InstitutionalApiContractError(
            f"Institutional API endpoints must use HTTPS unless HTTP is explicitly enabled with {_HTTP_ENABLE_VARIABLE}=true and the exact endpoint is allowed in {_HTTP_ENDPOINTS_VARIABLE}; HTTP API transport is disabled by default."
        )
    hostname = (parsed.hostname or "").lower().rstrip(".")
    try:
        port = parsed.port or 80
    except ValueError as exc:
        raise InstitutionalApiContractError("Endpoint URL contains an invalid port.") from exc
    if not hostname or not 1 <= port <= 65535:
        raise InstitutionalApiContractError("HTTP endpoint must contain a valid hostname and port.")
    authority = _normalized_authority(hostname, port)
    endpoints = allowed_http_endpoint_set(env)
    if authority not in endpoints:
        raise InstitutionalApiContractError(
            f"HTTP endpoint {authority} is not on the exact deployment allowlist {_HTTP_ENDPOINTS_VARIABLE}."
        )

    if _is_loopback_hostname(hostname):
        if not _http_loopback_scope_allowed(env):
            raise InstitutionalApiContractError(
                "Loopback HTTP APIs are available only to an explicitly enabled local TEST UI request or isolated test process."
            )
        return

    if hostname.endswith((".localhost", ".local", ".internal", ".lan")):
        raise InstitutionalApiContractError(
            "Private/local HTTP hostnames are not supported by this connector; use a separately secured institution-controlled edge route."
        )
    if "." not in hostname and not hostname.startswith("["):
        raise InstitutionalApiContractError("HTTP endpoint must use a fully qualified hostname.")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise InstitutionalApiContractError(
            "Private, reserved, loopback, link-local, multicast and unspecified HTTP IP endpoints are not allowed."
        )


def normalize_base_url(value: str, *, environ: Mapping[str, str] | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InstitutionalApiContractError("Institutional API endpoint is required.")
    raw = value.strip()
    if _is_test_fixture_loopback_url(raw, environ=environ):
        return _TEST_LOOPBACK_BASE_URL
    try:
        parsed = urlsplit(raw)
    except ValueError as exc:
        raise InstitutionalApiContractError("Endpoint URL is malformed.") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"https", "http"}:
        raise InstitutionalApiContractError("Institutional API endpoints must use HTTP or HTTPS.")
    if not parsed.hostname:
        raise InstitutionalApiContractError("Endpoint must contain a hostname.")
    hostname = parsed.hostname.lower().rstrip(".")
    if parsed.username is not None or parsed.password is not None:
        raise InstitutionalApiContractError("Endpoint URLs must not contain usernames or passwords.")
    if parsed.query or parsed.fragment:
        raise InstitutionalApiContractError("Endpoint URLs must not contain query strings or fragments.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise InstitutionalApiContractError("Endpoint URL contains an invalid port.") from exc

    if scheme == "http":
        _validate_http_endpoint_policy(parsed, environ=environ)
        effective_port = port or 80
        origin = f"http://{_normalized_authority(hostname, effective_port)}"
    else:
        if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal", ".lan")):
            raise InstitutionalApiContractError(
                "Local or private-network hostnames are not supported by this remote HTTPS connector; use an approved institution-controlled edge route."
            )
        if "." not in hostname and not hostname.startswith("["):
            raise InstitutionalApiContractError("Endpoint must use a fully qualified hostname.")
        if port not in (None, 443):
            raise InstitutionalApiContractError("This HTTPS connector supports port 443 only.")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise InstitutionalApiContractError("Private, reserved, loopback, link-local, multicast and unspecified IP endpoints are not allowed.")
        origin = f"https://{parsed.netloc}"

    path = unquote(parsed.path or "")
    if any(segment == ".." for segment in path.split("/")) or "\\" in path:
        raise InstitutionalApiContractError("Endpoint URL contains an unsafe path.")
    # Keep endpoint paths so customer APIs may live under /api/v1, but normalize
    # repeated trailing slashes to avoid ambiguous URL joins.
    clean_path = path.rstrip("/")
    return origin + clean_path


def validate_relative_path(value: str, *, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InstitutionalApiContractError(f"{field_name} is required.")
    path = value.strip()
    parsed = urlsplit(path)
    decoded = unquote(parsed.path or "")
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise InstitutionalApiContractError(f"{field_name} must be a path only, without host, query or fragment.")
    if not decoded.startswith("/") or decoded.startswith("//") or "\\" in decoded:
        raise InstitutionalApiContractError(f"{field_name} must begin with one slash and be a same-origin path.")
    if any(segment == ".." for segment in decoded.split("/")):
        raise InstitutionalApiContractError(f"{field_name} must not contain path traversal.")
    if len(decoded) > 512:
        raise InstitutionalApiContractError(f"{field_name} is too long.")
    return decoded


def allowed_host_set(environ: Mapping[str, str] | None = None) -> set[str]:
    """Return an optional operator-imposed HTTPS host restriction.

    An empty set means tenant-scoped connection onboarding is enabled; it does
    not mean endpoints are trusted. DNS/IP, TLS, URL and connection lifecycle
    checks still apply to every request.
    """
    source = _test_fixture_env(environ)
    raw = source.get(_ENV_HOSTS_VARIABLE, "")
    return {item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()}


def ensure_host_allowed(base_url: str, *, environ: Mapping[str, str] | None = None) -> None:
    if _is_test_fixture_loopback_url(base_url, environ=environ):
        return
    parsed = urlsplit(base_url)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise InstitutionalApiContractError("Endpoint hostname is missing.")
    scheme = parsed.scheme.lower()
    if scheme == "http":
        _validate_http_endpoint_policy(parsed, environ=environ)
        if _is_loopback_hostname(hostname):
            return
        port = parsed.port or 80
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise InstitutionalApiContractError("HTTP endpoint resolves to a prohibited private or reserved address.")
        if address is None:
            try:
                records = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
            except OSError as exc:
                raise InstitutionalApiContractError("Allowlisted HTTP API hostname did not resolve.") from exc
            resolved = {record[4][0] for record in records if record and record[4]}
            if not resolved:
                raise InstitutionalApiContractError("Allowlisted HTTP API hostname did not resolve to an address.")
            for resolved_host in resolved:
                try:
                    resolved_ip = ipaddress.ip_address(resolved_host)
                except ValueError as exc:
                    raise InstitutionalApiContractError("HTTP API DNS returned an invalid address.") from exc
                if not resolved_ip.is_global:
                    raise InstitutionalApiContractError("HTTP API hostname resolves to a private or reserved address; use an approved edge route for private systems.")
        return
    if scheme != "https":
        raise InstitutionalApiContractError("Only explicitly approved HTTP or HTTPS endpoints are supported.")

    hosts = allowed_host_set(environ)
    # A configured deployment allowlist remains an optional additional restriction.
    # By default, legitimate customer HTTPS hosts are admitted through their own
    # workspace-scoped persisted connection after URL, DNS/IP, TLS, health,
    # capability-discovery and source-grant checks. This removes per-customer
    # deployment edits without treating arbitrary endpoint strings as trusted.
    if hosts and hostname not in hosts:
        raise InstitutionalApiContractError("Endpoint hostname is outside the optional deployment host restriction.")

    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address is not None:
        if not address.is_global:
            raise InstitutionalApiContractError("Endpoint resolves to a prohibited private or reserved address.")
        return

    # Resolve every candidate now and reject mixed public/private DNS answers.
    # The guarded HTTP transport repeats this check and connects to a pinned IP
    # literal, preventing a DNS change between policy validation and TCP connect.
    try:
        records = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise InstitutionalApiContractError("Institutional API hostname did not resolve.") from exc
    resolved = {record[4][0] for record in records if record and record[4]}
    if not resolved:
        raise InstitutionalApiContractError("Institutional API hostname did not resolve to an address.")
    for resolved_host in resolved:
        try:
            resolved_ip = ipaddress.ip_address(str(resolved_host).split("%", 1)[0])
        except ValueError as exc:
            raise InstitutionalApiContractError("Institutional API DNS returned an invalid address.") from exc
        if not resolved_ip.is_global:
            raise InstitutionalApiContractError("Institutional API hostname resolves to a private or reserved address; use an approved edge route for private systems.")


def ensure_http_authentication_safe(
    base_url: str, *, auth_mode: str, credential_reference: str | None,
) -> None:
    """Never transmit reusable credentials over cleartext HTTP."""
    if urlsplit(str(base_url or "")).scheme.lower() != "http":
        return
    if str(auth_mode or "NONE").strip().upper() != "NONE" or str(credential_reference or "").strip():
        raise InstitutionalApiContractError(
            "Cleartext HTTP APIs must use auth mode NONE and must not have a credential reference; configure HTTPS for authenticated sources."
        )


def build_endpoint_url(base_url: str, path: str) -> str:
    # The normalized base may contain a controlled prefix such as /api/v1.
    return f"{base_url.rstrip('/')}/{validate_relative_path(path, field_name='endpoint path').lstrip('/')}"


def resolve_bearer_token(auth_mode: str, credential_reference: str | None) -> str | None:
    mode = str(auth_mode or "NONE").strip().upper()
    if mode == "NONE":
        if credential_reference:
            raise InstitutionalApiContractError("Do not provide a credential reference when auth mode is NONE.")
        return None
    if mode != "BEARER_ENV_REF":
        raise InstitutionalApiContractError("Unsupported authentication mode.")
    if not credential_reference:
        raise InstitutionalApiContractError("Bearer auth requires an env:// credential reference.")
    try:
        # Resolve credentials through the application's canonical secret-reference
        # service only when protected API access is actually requested. This keeps
        # pure UEC/response-contract imports independent from app startup ordering.
        from app.services.provider_connections.credential_references import (
            CredentialReferenceError,
            resolve_credential_reference,
            validate_credential_reference,
        )
    except ImportError as exc:
        raise InstitutionalApiContractError("TTL credential-reference service is unavailable.") from exc
    try:
        reference = validate_credential_reference(credential_reference)
        bundle = resolve_credential_reference(reference)
    except CredentialReferenceError as exc:
        raise InstitutionalApiContractError(str(exc)) from exc
    token = next((bundle.get(key) for key in _TOKEN_KEY_CANDIDATES if bundle.get(key)), None)
    if not isinstance(token, str) or not token.strip():
        raise InstitutionalApiContractError(
            "Credential reference JSON must contain a non-empty access_token, bearer_token or token string."
        )
    return token.strip()


def _safe_source_error_code_from_bytes(body: bytes | bytearray) -> str | None:
    """Extract only a bounded machine error code; never expose provider error text."""
    if not body or len(body) > 16 * 1024:
        return None
    try:
        document = json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    candidates = [document.get("code")]
    detail = document.get("detail")
    if isinstance(detail, dict):
        candidates.append(detail.get("code"))
    for candidate in candidates:
        if isinstance(candidate, str):
            normalized = candidate.strip()
            if normalized and re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", normalized):
                return normalized
    return None


def _read_bounded_error_code(response: httpx.Response, *, max_bytes: int = 16 * 1024) -> str | None:
    """Read a small error body only to retain a validated provider code for diagnostics."""
    body = bytearray()
    try:
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > max_bytes:
                return None
    except Exception:
        return None
    return _safe_source_error_code_from_bytes(body)


def _allowed_fixture_loopback_ports(environ: Mapping[str, str] | None = None) -> frozenset[int]:
    """Return the exact loopback ports authorized by the active server-side scope.

    Local development UI requests can use the two server-owned synthetic source
    fixtures after the route has validated their persisted identities. Isolated
    test processes have a separate explicit gate for the original Risk fixture
    only; they never gain the additional MCC 8878 exception.
    """
    env = _test_fixture_env(environ)
    runtime = str(env.get("ENVIRONMENT", "")).strip().lower()
    if _LOCAL_UI_HTTP_API_REQUEST.get() and runtime in {"local", "development"}:
        return frozenset({8877, 8878})
    if (
        runtime == "test"
        and str(env.get(_TEST_LOOPBACK_ENABLE_VARIABLE, "")).strip().lower() == "true"
        and str(env.get("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "")).strip().lower() == "true"
    ):
        return frozenset({8877})
    return frozenset()


class _PinnedPublicAddressBackend(httpcore.SyncBackend):
    """Resolve each connection, reject private answers, and connect to a pinned IP.

    TLS SNI and certificate hostname verification still use the original URL host
    in httpcore; only the TCP destination is pinned to the validated IP literal.
    """

    def __init__(self, *, allowed_fixture_ports: frozenset[int] = frozenset()) -> None:
        # Keep the transport's exceptional destination set narrower than the
        # general private-address policy, even if a caller supplies bad values.
        self._allowed_fixture_ports = frozenset(
            port for port in allowed_fixture_ports if port in {8877, 8878}
        )

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> Any:
        try:
            records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise httpcore.ConnectError("Institutional API hostname did not resolve.") from exc

        addresses: list[str] = []
        for record in records:
            if not record or len(record) < 5 or not record[4]:
                continue
            raw_ip = str(record[4][0]).split("%", 1)[0]
            try:
                address = ipaddress.ip_address(raw_ip)
            except ValueError as exc:
                raise httpcore.ConnectError("Institutional API DNS returned an invalid address.") from exc
            allowed_fixture_loopback = (
                address == ipaddress.ip_address("127.0.0.1")
                and host == "127.0.0.1"
                and port in self._allowed_fixture_ports
            )
            if not address.is_global and not allowed_fixture_loopback:
                raise httpcore.ConnectError(
                    "Institutional API hostname resolved to a prohibited private or reserved address."
                )
            if raw_ip not in addresses:
                addresses.append(raw_ip)

        if not addresses:
            raise httpcore.ConnectError("Institutional API hostname did not resolve to a connectable address.")

        last_error: Exception | None = None
        for pinned_ip in addresses:
            try:
                # Pass an IP literal to the default backend. It cannot perform a
                # second hostname lookup, so the validated destination is pinned.
                return super().connect_tcp(
                    pinned_ip, port, timeout=timeout,
                    local_address=local_address, socket_options=socket_options,
                )
            except Exception as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        raise httpcore.ConnectError("No validated institutional API address was connectable.")


class _SSRFGuardedHTTPTransport(httpx.HTTPTransport):
    """HTTPX transport with DNS validation at the actual TCP connection boundary."""

    def __init__(self, *, allowed_fixture_ports: frozenset[int] = frozenset()) -> None:
        ssl_context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl_context,
            max_connections=10,
            max_keepalive_connections=5,
            keepalive_expiry=5.0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=_PinnedPublicAddressBackend(
                allowed_fixture_ports=allowed_fixture_ports,
            ),
        )


def _new_institutional_http_client(*, timeout: httpx.Timeout) -> httpx.Client:
    return httpx.Client(
        transport=_SSRFGuardedHTTPTransport(
            allowed_fixture_ports=_allowed_fixture_loopback_ports(),
        ),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
    )


def _read_bounded_response(url: str, *, token: str | None, limit: int, expect_json: bool) -> tuple[int, dict[str, Any] | None]:
    headers = {"Accept": "application/json" if expect_json else "*/*", "User-Agent": "TTL-IEC-Institutional-Connector/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with _new_institutional_http_client(timeout=httpx.Timeout(8.0, connect=4.0)) as client:
            with client.stream("GET", url, headers=headers) as response:
                status = response.status_code
                if 300 <= status < 400:
                    raise InstitutionalApiContractError(
                        "Source endpoint returned a redirect; redirects are disabled for safety.",
                        http_status=status,
                    )
                if status < 200 or status >= 300:
                    source_error_code = _read_bounded_error_code(response)
                    raise InstitutionalApiContractError(
                        f"Source endpoint returned HTTP {status}.",
                        http_status=status,
                        source_error_code=source_error_code,
                    )
                content_type = response.headers.get("content-type", "").lower()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise InstitutionalApiContractError("Source response exceeds the allowed response-size limit.")
                if not expect_json:
                    return status, None
                if "json" not in content_type:
                    raise InstitutionalApiContractError("Capability endpoint must return a JSON content type.")
                try:
                    decoded = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise InstitutionalApiContractError("Capability endpoint returned invalid UTF-8 JSON.") from exc
                if not isinstance(decoded, dict):
                    raise InstitutionalApiContractError("Capability document root must be a JSON object.")
                return status, decoded
    except httpx.TimeoutException as exc:
        raise InstitutionalApiContractError("Source endpoint timed out.") from exc
    except httpx.RequestError as exc:
        # Do not echo exception text; it can include private connection details.
        raise InstitutionalApiContractError(f"Source endpoint request failed ({type(exc).__name__}).") from exc


def check_health(base_url: str, health_path: str, *, auth_mode: str, credential_reference: str | None, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    normalized = normalize_base_url(base_url, environ=environ)
    ensure_http_authentication_safe(normalized, auth_mode=auth_mode, credential_reference=credential_reference)
    ensure_host_allowed(normalized, environ=environ)
    path = validate_relative_path(health_path, field_name="health_path")
    token = resolve_bearer_token(auth_mode, credential_reference)
    status, _ = _read_bounded_response(
        build_endpoint_url(normalized, path), token=token,
        limit=MAX_HEALTH_RESPONSE_BYTES, expect_json=False,
    )
    return {"health_state": "HEALTHY", "http_status": status, "authentication_mode": str(auth_mode).upper()}


def _string_list(value: Any, name: str, *, uppercase: bool = False, max_items: int = MAX_STRING_ITEMS) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > max_items:
        raise InstitutionalApiContractError(f"{name} must be an array with at most {max_items} items.")
    output: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > 256:
            raise InstitutionalApiContractError(f"{name} must contain non-empty strings of at most 256 characters.")
        normalized = item.strip().upper() if uppercase else item.strip()
        if normalized not in output:
            output.append(normalized)
    return tuple(output)


_INSTITUTIONAL_CATALOG_SOURCE_ROLES = frozenset({
    "TRADING", "RISK", "PORTFOLIO", "FINANCIAL", "CUSTODY",
    "REPORTING", "CONTROL", "TECHNOLOGY", "DILIGENCE",
})
_INSTITUTIONAL_CATALOG_SYSTEM_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")


def validate_institutional_system_catalog_document(
    document: Any,
    *,
    expected_institution_name: str | None = None,
    parent_identity_values: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    """Validate a bounded parent API catalog; output only registration metadata.

    When an institution or parent identity is supplied, filter *before* validating
    child-specific role/schema/path fields. A multi-tenant catalog may legitimately
    include unrelated systems using other role vocabularies; those entries must not
    poison discovery for the selected institution, and must never leak into its UI.

    Catalog discovery is a metadata operation. This function preserves the
    source-declared child API identity and same-origin paths, but never accepts
    arbitrary URLs, credentials, mappings, or authorization declarations.
    """
    if not isinstance(document, dict):
        raise InstitutionalApiContractError("Institutional child API catalog must be a JSON object.")
    if document.get("contract") != "TTL_INSTITUTIONAL_SOURCE_CATALOG":
        raise InstitutionalApiContractError("Parent API does not declare TTL_INSTITUTIONAL_SOURCE_CATALOG.")
    if str(document.get("version") or "").strip() != "1.0":
        raise InstitutionalApiContractError("Parent API system catalog version must be 1.0.")
    raw_systems = document.get("systems")
    if not isinstance(raw_systems, list) or len(raw_systems) > MAX_INSTITUTIONAL_SYSTEM_CATALOG_ENTRIES:
        raise InstitutionalApiContractError(
            f"Parent API systems catalog must be an array of at most {MAX_INSTITUTIONAL_SYSTEM_CATALOG_ENTRIES} entries."
        )
    # Filter by ownership before validating child-specific schemas. The parent
    # fixture deliberately returns a mixed catalog: MCC-owned APIs coexist with
    # legacy Wave 17B entries whose roles must not be exposed under this profile.
    expected_owner = str(expected_institution_name or "").strip().casefold()
    root_owner = str(document.get("institution_name") or "").strip().casefold()
    identity_values = {str(value or "").strip().casefold() for value in parent_identity_values if str(value or "").strip()}
    root_parent_id = str(document.get("parent_system_id") or "").strip().casefold()
    filtered_systems: list[Any] = []
    for index, raw in enumerate(raw_systems):
        if not isinstance(raw, dict):
            raise InstitutionalApiContractError(f"systems[{index}] must be an object.")
        raw_owner = raw.get("institution_name")
        raw_parent = raw.get("parent_system_id")
        for label, value in (("institution_name", raw_owner), ("parent_system_id", raw_parent)):
            if value is not None and (not isinstance(value, str) or not value.strip() or len(value.strip()) > 256):
                raise InstitutionalApiContractError(f"systems[{index}].{label} must be a non-empty string of at most 256 characters.")
        owner = str(raw_owner or "").strip().casefold()
        parent = str(raw_parent or "").strip().casefold()
        if expected_owner or identity_values:
            owner_match = bool(expected_owner and owner == expected_owner)
            inherited_owner_match = bool(expected_owner and not owner and root_owner == expected_owner)
            parent_match = bool((parent and parent in identity_values) or (root_parent_id and root_parent_id in identity_values))
            if not (owner_match or inherited_owner_match or parent_match):
                continue
        filtered_systems.append(raw)
    systems: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for index, raw in enumerate(filtered_systems):
        location = f"systems[{index}]"
        if not isinstance(raw, dict):
            raise InstitutionalApiContractError(f"{location} must be an object.")
        key = raw.get("system_key")
        if not isinstance(key, str) or not _INSTITUTIONAL_CATALOG_SYSTEM_KEY.fullmatch(key.strip()):
            raise InstitutionalApiContractError(f"{location}.system_key is invalid.")
        key = key.strip()
        if key in seen_keys:
            raise InstitutionalApiContractError("Parent API catalog contains duplicate system_key values.")
        seen_keys.add(key)
        name = raw.get("system_name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 256:
            raise InstitutionalApiContractError(f"{location}.system_name is required and must be at most 256 characters.")
        role = str(raw.get("source_role") or "").strip().upper()
        if role not in _INSTITUTIONAL_CATALOG_SOURCE_ROLES:
            raise InstitutionalApiContractError(f"{location}.source_role is unsupported.")
        schema_version = raw.get("schema_version")
        if not isinstance(schema_version, str) or not schema_version.strip() or len(schema_version.strip()) > 256:
            raise InstitutionalApiContractError(f"{location}.schema_version is required and must be at most 256 characters.")
        capabilities_path = validate_relative_path(raw.get("capabilities_path"), field_name=f"{location}.capabilities_path")
        acquisition_path = validate_relative_path(raw.get("acquisition_path"), field_name=f"{location}.acquisition_path")
        family_values = raw.get("evidence_families", [])
        if not isinstance(family_values, list) or len(family_values) > 100:
            raise InstitutionalApiContractError(f"{location}.evidence_families must be an array with at most 100 items.")
        evidence_families: list[str] = []
        for family in family_values:
            if not isinstance(family, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}", family.strip()):
                raise InstitutionalApiContractError(f"{location}.evidence_families contains an invalid token.")
            normalized_family = family.strip()
            if normalized_family not in evidence_families:
                evidence_families.append(normalized_family)
        system: dict[str, Any] = {
            "system_key": key,
            "system_name": name.strip(),
            "source_role": role,
            "schema_version": schema_version.strip(),
            "capabilities_path": capabilities_path,
            "acquisition_path": acquisition_path,
            "evidence_families": evidence_families,
        }
        for optional in ("institution_name", "parent_system_id", "dataset_role"):
            candidate = raw.get(optional)
            if candidate is not None:
                if not isinstance(candidate, str) or not candidate.strip() or len(candidate.strip()) > 256:
                    raise InstitutionalApiContractError(f"{location}.{optional} must be a non-empty string of at most 256 characters.")
                system[optional] = candidate.strip()
        if isinstance(raw.get("record_type_count"), int) and not isinstance(raw.get("record_type_count"), bool):
            system["record_type_count"] = max(0, min(raw["record_type_count"], 10000))
        if isinstance(raw.get("source_metric_key_count"), int) and not isinstance(raw.get("source_metric_key_count"), bool):
            system["source_metric_key_count"] = max(0, min(raw["source_metric_key_count"], 10000))
        systems.append(system)
    result: dict[str, Any] = {"contract": "TTL_INSTITUTIONAL_SOURCE_CATALOG", "version": "1.0", "systems": systems}
    for optional in ("fixture_marker", "institution_name", "parent_system_id"):
        candidate = document.get(optional)
        if candidate is not None:
            if not isinstance(candidate, str) or not candidate.strip() or len(candidate.strip()) > 256:
                raise InstitutionalApiContractError(f"Catalog {optional} must be a non-empty string of at most 256 characters.")
            result[optional] = candidate.strip()
    return result


def discover_institutional_system_catalog(
    base_url: str,
    *,
    auth_mode: str,
    credential_reference: str | None,
    catalog_path: str = "/api/v1/systems",
    expected_institution_name: str | None = None,
    parent_identity_values: tuple[str, ...] | list[str] = (),
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Read a parent's same-origin child API catalog; never registers the listed APIs."""
    normalized = normalize_base_url(base_url, environ=environ)
    ensure_http_authentication_safe(normalized, auth_mode=auth_mode, credential_reference=credential_reference)
    ensure_host_allowed(normalized, environ=environ)
    path = validate_relative_path(catalog_path, field_name="catalog_path")
    token = resolve_bearer_token(auth_mode, credential_reference)
    _status, document = _read_bounded_response(
        build_endpoint_url(normalized, path), token=token,
        limit=MAX_INSTITUTIONAL_SYSTEM_CATALOG_BYTES, expect_json=True,
    )
    return validate_institutional_system_catalog_document(
        document,
        expected_institution_name=expected_institution_name,
        parent_identity_values=parent_identity_values,
    )


def _validate_source_metric_declarations(metric_values: Any, *, field_name: str) -> tuple[dict[str, Any], ...]:
    if not isinstance(metric_values, list) or len(metric_values) > MAX_METRIC_DECLARATIONS:
        raise InstitutionalApiContractError(
            f"{field_name} must be an array with at most {MAX_METRIC_DECLARATIONS} items."
        )
    metrics: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    allowed_metric_keys = {
        "metric_key", "metric_definition_id", "period_semantics", "quantity_dimension",
        "unit", "methodology_name", "methodology_version", "input_basis",
        "granularity", "description", "history_start", "history_end", "history_coverage_state",
        # Optional dependencies preserve explicit source metric input lineage;
        # absence is valid and never authorizes TTL to guess dependencies.
        "input_record_type", "input_record_types",
    }
    for index, item in enumerate(metric_values):
        path = f"{field_name}[{index}]"
        if not isinstance(item, dict):
            raise InstitutionalApiContractError(f"{path} must be an object.")
        if set(item) - allowed_metric_keys:
            raise InstitutionalApiContractError(f"{path} contains undeclared fields.")
        key = item.get("metric_key")
        if not isinstance(key, str) or not key.strip() or len(key.strip()) > 128:
            raise InstitutionalApiContractError(f"{path}.metric_key is required.")
        key = key.strip()
        if key in seen_keys:
            raise InstitutionalApiContractError(f"Source metric keys must be unique within {field_name}.")
        seen_keys.add(key)
        metric: dict[str, Any] = {"metric_key": key}
        single_input = item.get("input_record_type")
        multi_input = item.get("input_record_types")
        if single_input is not None and multi_input is not None:
            raise InstitutionalApiContractError(f"{path} must declare input_record_type or input_record_types, not both.")
        if single_input is not None:
            if not isinstance(single_input, str) or not single_input.strip() or len(single_input.strip()) > 128:
                raise InstitutionalApiContractError(f"{path}.input_record_type must be a non-empty source record type token.")
            metric["input_record_type"] = single_input.strip().upper()
        if multi_input is not None:
            if not isinstance(multi_input, list) or not multi_input or len(multi_input) > 32:
                raise InstitutionalApiContractError(f"{path}.input_record_types must be a non-empty array with at most 32 items.")
            cleaned_inputs: list[str] = []
            for input_index, input_type in enumerate(multi_input):
                if not isinstance(input_type, str) or not input_type.strip() or len(input_type.strip()) > 128:
                    raise InstitutionalApiContractError(f"{path}.input_record_types[{input_index}] must be a non-empty source record type token.")
                normalized_input = input_type.strip().upper()
                if normalized_input in cleaned_inputs:
                    raise InstitutionalApiContractError(f"{path}.input_record_types cannot contain duplicate record types.")
                cleaned_inputs.append(normalized_input)
            metric["input_record_types"] = cleaned_inputs
        for optional in allowed_metric_keys - {"metric_key", "input_record_type", "input_record_types"}:
            value = item.get(optional)
            if value is not None:
                if not isinstance(value, str) or len(value) > 512:
                    raise InstitutionalApiContractError(f"{path}.{optional} must be a string of at most 512 characters.")
                value = value.strip()
                if optional in {"history_start", "history_end"}:
                    parsed_history = _parse_source_timestamp(value, f"{path}.{optional}", required=True)
                    metric[optional] = parsed_history.isoformat().replace("+00:00", "Z")
                elif optional == "history_coverage_state":
                    value = value.upper()
                    if value not in {"UNKNOWN", "BOUNDED", "FULL_HISTORY", "CURRENT_ONLY"}:
                        raise InstitutionalApiContractError(f"{path}.{optional} is unsupported.")
                    metric[optional] = value
                else:
                    metric[optional] = value
        metrics.append(metric)
    return tuple(metrics)


def _validate_capability_history(value: Any, *, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InstitutionalApiContractError(f"{field_name} must be a JSON object.")
    history_allowed = {"coverage_state", "start", "end", "notes"}
    if set(value) - history_allowed:
        raise InstitutionalApiContractError(f"{field_name} contains undeclared fields.")
    result: dict[str, Any] = {}
    for name, item in value.items():
        if item is not None and not isinstance(item, str):
            raise InstitutionalApiContractError(f"{field_name}.{name} must be a string or null.")
        if isinstance(item, str) and len(item) > 512:
            raise InstitutionalApiContractError(f"{field_name}.{name} is too long.")
        result[name] = item.strip() if isinstance(item, str) else None
    return result


def _validate_scope_catalog(value: Any) -> dict[str, tuple[str, ...]]:
    """Validate optional exact source identifiers offered for grant-scope selection.

    A catalog is a source declaration only. It does not create an authorization
    grant, and unsupported dimensions, wildcards, duplicates and unbounded lists
    are rejected before the document is persisted.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise InstitutionalApiContractError("scope_catalog must be an object keyed by supported plural scope dimensions.")
    unknown = sorted(str(key) for key in value if key not in PLURAL_SCOPE_KEYS)
    if unknown:
        raise InstitutionalApiContractError(
            "scope_catalog contains dimensions outside the versioned IEC scope vocabulary: " + ", ".join(unknown)
        )
    if len(value) > len(PLURAL_SCOPE_KEYS):
        raise InstitutionalApiContractError("scope_catalog contains too many scope dimensions.")
    try:
        assert_no_secret_material(value, field_name="scope_catalog")
    except ContractValidationError as exc:
        raise InstitutionalApiContractError(str(exc)) from exc
    result: dict[str, tuple[str, ...]] = {}
    for dimension, raw_identifiers in value.items():
        if not isinstance(raw_identifiers, list) or not raw_identifiers or len(raw_identifiers) > MAX_STRING_ITEMS:
            raise InstitutionalApiContractError(
                f"scope_catalog.{dimension} must be a non-empty list with at most {MAX_STRING_ITEMS} identifiers."
            )
        identifiers: list[str] = []
        seen: set[str] = set()
        for index, raw_identifier in enumerate(raw_identifiers):
            if not isinstance(raw_identifier, str) or not raw_identifier.strip() or len(raw_identifier.strip()) > 512:
                raise InstitutionalApiContractError(
                    f"scope_catalog.{dimension}[{index}] must be an exact non-empty identifier of at most 512 characters."
                )
            identifier = raw_identifier.strip()
            if "*" in identifier:
                raise InstitutionalApiContractError(
                    f"scope_catalog.{dimension}[{index}] must not contain wildcard identifiers."
                )
            if identifier in seen:
                raise InstitutionalApiContractError(f"scope_catalog.{dimension} contains duplicate identifiers.")
            seen.add(identifier)
            identifiers.append(identifier)
        result[dimension] = tuple(identifiers)
    return result


def validate_capability_document(document: Mapping[str, Any], *, expected_system_id: str | None, expected_schema_version: str | None = None) -> ValidatedCapabilities:
    """Validate the source declaration without inventing family/field associations.

    Contract 1.0 carries aggregate flat declarations and is discovery-only for
    routing purposes. Contract 1.1 adds explicit family-scoped record types,
    fields, source metrics and history. Consumers must never cross-join 1.0
    aggregate declarations across each listed evidence family.
    """
    allowed_document_keys = {
        "contract", "version", "system_id", "system_name", "schema_version",
        "evidence_families", "record_types", "fields", "source_metrics", "history",
        "family_capabilities", "source_environment", "source_environment_label", "scope_catalog",
    }
    if set(document) - allowed_document_keys:
        raise InstitutionalApiContractError("Capability document contains undeclared top-level fields.")
    if document.get("contract") != "TTL_INSTITUTIONAL_SOURCE_API":
        raise InstitutionalApiContractError("Unsupported capability document contract.")
    version = document.get("version")
    if version not in {"1.0", "1.1"}:
        raise InstitutionalApiContractError("Only capability contract versions 1.0 and 1.1 are supported.")
    if version == "1.0" and "family_capabilities" in document:
        raise InstitutionalApiContractError("family_capabilities requires capability contract version 1.1.")
    if version == "1.1" and "family_capabilities" not in document:
        raise InstitutionalApiContractError("Capability contract version 1.1 requires family_capabilities.")

    system_id = document.get("system_id")
    system_name = document.get("system_name")
    schema_version = document.get("schema_version")
    for name, value in (("system_id", system_id), ("system_name", system_name), ("schema_version", schema_version)):
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > 256:
            raise InstitutionalApiContractError(f"Capability document requires a valid {name}.")
    # system_key identifies the local IEC connection; a remote API may use a different
    # native system_id. When no remote identity has been pinned yet, accept the valid
    # source-declared ID and let the route persist it as the first-discovery pin. All
    # subsequent discoveries pass that pinned ID here and fail closed if it changes.
    if expected_system_id is not None and system_id.strip() != expected_system_id.strip():
        raise InstitutionalApiContractError("Capability document system_id differs from the API identity pinned at first successful discovery.")
    if expected_schema_version and schema_version.strip() != expected_schema_version:
        raise InstitutionalApiContractError("Source schema version differs from the configured expected schema version; review before accepting changes.")

    declared_source_environment: str | None = None
    declared_source_environment_label: str | None = None
    raw_source_environment_label = document.get("source_environment_label")
    if "source_environment_label" in document:
        if "source_environment" not in document:
            raise InstitutionalApiContractError(
                "source_environment_label is only valid when source_environment is declared."
            )
        if raw_source_environment_label is not None:
            if (
                not isinstance(raw_source_environment_label, str)
                or not raw_source_environment_label.strip()
                or len(raw_source_environment_label.strip()) > 128
            ):
                raise InstitutionalApiContractError(
                    "source_environment_label must be a non-empty string of at most 128 characters or null."
                )
            try:
                assert_no_secret_material(
                    raw_source_environment_label,
                    field_name="source_environment_label",
                )
            except ContractValidationError as exc:
                raise InstitutionalApiContractError(str(exc)) from exc

    if "source_environment" in document:
        raw_source_environment = document.get("source_environment")
        if (
            not isinstance(raw_source_environment, str)
            or not raw_source_environment.strip()
            or len(raw_source_environment.strip()) > 128
        ):
            raise InstitutionalApiContractError(
                "source_environment must be a non-empty source-declared string of at most 128 characters."
            )
        declared_source_environment, declared_source_environment_label = normalize_source_environment(
            raw_source_environment,
            label=raw_source_environment_label,
        )

    scope_catalog = _validate_scope_catalog(document.get("scope_catalog", {}))
    families = _string_list(document.get("evidence_families"), "evidence_families", uppercase=True)
    if not families:
        raise InstitutionalApiContractError("evidence_families must contain at least one family.")
    record_types = _string_list(document.get("record_types", []), "record_types", uppercase=True)
    fields = _string_list(document.get("fields", []), "fields")
    metrics = _validate_source_metric_declarations(document.get("source_metrics", []), field_name="source_metrics")
    history = _validate_capability_history(document.get("history", {}), field_name="history")

    grouped: list[ValidatedFamilyCapability] = []
    if version == "1.1":
        # Version 1.1 must be precise. Aggregate values would reintroduce the
        # very ambiguity the grouped declaration is designed to remove.
        if record_types or fields or metrics:
            raise InstitutionalApiContractError(
                "Capability contract version 1.1 must use family_capabilities and leave aggregate record_types, fields and source_metrics empty."
            )
        family_values = document.get("family_capabilities")
        if not isinstance(family_values, list) or not family_values or len(family_values) > MAX_STRING_ITEMS:
            raise InstitutionalApiContractError(
                f"family_capabilities must be a non-empty array with at most {MAX_STRING_ITEMS} items."
            )
        seen_families: set[str] = set()
        for index, item in enumerate(family_values):
            path = f"family_capabilities[{index}]"
            if not isinstance(item, dict):
                raise InstitutionalApiContractError(f"{path} must be an object.")
            allowed_family_keys = {"evidence_family", "record_types", "fields", "granularities", "source_metrics", "history", "record_requirements"}
            if set(item) - allowed_family_keys:
                raise InstitutionalApiContractError(f"{path} contains undeclared fields.")
            family_values_name = item.get("evidence_family")
            if not isinstance(family_values_name, str) or not family_values_name.strip():
                raise InstitutionalApiContractError(f"{path}.evidence_family is required.")
            family = family_values_name.strip().upper()
            if family not in families:
                raise InstitutionalApiContractError(f"{path}.evidence_family is not listed in evidence_families.")
            if family in seen_families:
                raise InstitutionalApiContractError("Each evidence family must have exactly one family_capabilities entry.")
            seen_families.add(family)
            family_record_types = _string_list(item.get("record_types", []), f"{path}.record_types", uppercase=True)
            family_fields = _string_list(item.get("fields", []), f"{path}.fields")
            # Granularity is family-scoped because a source may expose transaction,
            # snapshot and daily records through different evidence families. An
            # absent/empty declaration is preserved as unknown and must not be
            # treated as support for a claim requirement that needs granularity.
            family_granularities = _string_list(item.get("granularities", []), f"{path}.granularities")
            family_metrics = _validate_source_metric_declarations(item.get("source_metrics", []), field_name=f"{path}.source_metrics")
            # If a source provides field-level requirements, preserve and validate
            # them so grant selection cannot authorize a record projection that
            # the source will deterministically reject.
            required_value = item.get("record_requirements", [])
            if not isinstance(required_value, list) or len(required_value) > MAX_STRING_ITEMS:
                raise InstitutionalApiContractError(
                    f"{path}.record_requirements must be an array with at most {MAX_STRING_ITEMS} items."
                )
            family_record_requirements: list[dict[str, Any]] = []
            seen_requirement_types: set[str] = set()
            family_record_type_set = set(family_record_types)
            family_field_set = set(family_fields)
            for requirement_index, requirement_item in enumerate(required_value):
                req_path = f"{path}.record_requirements[{requirement_index}]"
                if not isinstance(requirement_item, dict) or set(requirement_item) != {"record_type", "required_fields"}:
                    raise InstitutionalApiContractError(
                        f"{req_path} must contain only record_type and required_fields."
                    )
                required_record_type = requirement_item.get("record_type")
                if not isinstance(required_record_type, str) or not required_record_type.strip():
                    raise InstitutionalApiContractError(f"{req_path}.record_type is required.")
                required_record_type = required_record_type.strip().upper()
                if required_record_type not in family_record_type_set:
                    raise InstitutionalApiContractError(
                        f"{req_path}.record_type must be declared in the same evidence family."
                    )
                if required_record_type in seen_requirement_types:
                    raise InstitutionalApiContractError(
                        f"{path}.record_requirements must contain each record type at most once."
                    )
                seen_requirement_types.add(required_record_type)
                required_fields = _string_list(
                    requirement_item.get("required_fields"),
                    f"{req_path}.required_fields",
                )
                if not required_fields:
                    raise InstitutionalApiContractError(f"{req_path}.required_fields must not be empty.")
                if len(required_fields) != len(set(required_fields)):
                    raise InstitutionalApiContractError(f"{req_path}.required_fields contains duplicate fields.")
                unavailable_required_fields = set(required_fields) - family_field_set
                if unavailable_required_fields:
                    raise InstitutionalApiContractError(
                        f"{req_path}.required_fields contains fields absent from the family declaration."
                    )
                family_record_requirements.append({
                    "record_type": required_record_type,
                    "required_fields": list(required_fields),
                })
            family_history = _validate_capability_history(item.get("history", {}), field_name=f"{path}.history")
            grouped.append(ValidatedFamilyCapability(
                evidence_family=family,
                record_types=family_record_types,
                fields=family_fields,
                granularities=family_granularities,
                source_metrics=family_metrics,
                history=family_history,
                record_requirements=tuple(family_record_requirements),
            ))
        if seen_families != set(families):
            missing = sorted(set(families) - seen_families)
            raise InstitutionalApiContractError(
                "Each declared evidence family must have an explicit family_capabilities entry; missing: " + ", ".join(missing)
            )
    return ValidatedCapabilities(
        contract="TTL_INSTITUTIONAL_SOURCE_API",
        version=version,
        system_id=system_id.strip(),
        system_name=system_name.strip(),
        schema_version=schema_version.strip(),
        evidence_families=families,
        record_types=record_types,
        fields=fields,
        source_metrics=metrics,
        history=history,
        family_capabilities=tuple(grouped),
        source_environment=declared_source_environment,
        source_environment_label=declared_source_environment_label,
        scope_catalog=scope_catalog,
    )




def inspect_capability_snapshot(
    document: Mapping[str, Any],
    *,
    expected_system_id: str | None,
    expected_schema_version: str | None = None,
) -> dict[str, Any]:
    """Validate a persisted capability declaration for operator inspection.

    This is a metadata-only read. It never contacts the source, acquires evidence,
    implies current availability, grants authorization, or enables acquisition.
    Contract 1.0 is visible but cannot be selected by evidence family because its
    aggregate declarations do not preserve family-to-record/field/metric binding.
    """
    validated = validate_capability_document(
        document,
        expected_system_id=expected_system_id,
        expected_schema_version=expected_schema_version,
    )
    normalized = validated.to_dict()
    family_capabilities = [
        item.to_dict() for item in validated.family_capabilities
    ]
    return {
        "contract": "TTL_IEC_CAPABILITY_INSPECTION",
        "contract_version": "1.0",
        "inspection_status": "VALIDATED_SOURCE_DECLARATIONS",
        "source_identity": {
            "system_id": validated.system_id,
            "system_name": validated.system_name,
            "schema_version": validated.schema_version,
            "capability_contract_version": validated.version,
        },
        "snapshot": normalized,
        "family_scoped": validated.version == "1.1",
        "family_selection_allowed": validated.version == "1.1",
        "counts": {
            "evidence_family_count": len(validated.evidence_families),
            "family_capability_count": len(family_capabilities),
            "record_type_declaration_count": (
                sum(len(item["record_types"]) for item in family_capabilities)
                if family_capabilities else len(validated.record_types)
            ),
            "field_declaration_count": (
                sum(len(item["fields"]) for item in family_capabilities)
                if family_capabilities else len(validated.fields)
            ),
            "source_metric_declaration_count": (
                sum(len(item["source_metrics"]) for item in family_capabilities)
                if family_capabilities else len(validated.source_metrics)
            ),
        },
        "limitations": (
            [
                "SOURCE_DECLARATIONS_ARE_NOT_OBSERVED_EVIDENCE",
                "SOURCE_DECLARATIONS_DO_NOT_PROVE_CURRENT_AVAILABILITY",
                "FAMILY_SELECTION_DOES_NOT_GRANT_AUTHORIZATION",
                "A_SEPARATE_ACTIVE_SCOPED_READ_ONLY_GRANT_IS_REQUIRED",
                "ACQUISITION_REMAINS_GOVERNED_BY_THE_GENERAL_ACQUISITION_POLICY",
            ]
            if validated.version == "1.1"
            else [
                "LEGACY_AGGREGATE_DECLARATIONS_ARE_NOT_FAMILY_SCOPED",
                "UPGRADE_TO_CAPABILITY_CONTRACT_1_1_BEFORE_FAMILY_SELECTION",
                "SOURCE_DECLARATIONS_ARE_NOT_OBSERVED_EVIDENCE",
                "FAMILY_SELECTION_DOES_NOT_GRANT_AUTHORIZATION",
                "A_SEPARATE_ACTIVE_SCOPED_READ_ONLY_GRANT_IS_REQUIRED",
            ]
        ),
        "source_metric_values_included": False,
        "evidence_acquired": False,
        "authorization_granted": False,
        "acquisition_enabled": False,
    }


def build_workspace_capability_selection(
    document: Mapping[str, Any],
    selected_evidence_families: list[str],
    *,
    expected_system_id: str,
    expected_schema_version: str | None = None,
) -> dict[str, Any]:
    """Resolve operator-selected families strictly from a validated v1.1 source snapshot.

    The result is a workspace routing declaration, not a grant. Empty selection
    is valid and clears previously selected families. The caller must still enforce
    an active, separately scoped authorization grant at acquisition time.
    """
    validated = validate_capability_document(
        document,
        expected_system_id=expected_system_id,
        expected_schema_version=expected_schema_version,
    )
    if validated.version != "1.1" or not validated.family_capabilities:
        raise InstitutionalApiContractError(
            "Family selection requires capability contract version 1.1; aggregate 1.0 declarations cannot be routed safely.",
            http_status=409,
        )
    if not isinstance(selected_evidence_families, list) or len(selected_evidence_families) > MAX_STRING_ITEMS:
        raise InstitutionalApiContractError(
            f"selected_evidence_families must be an array with at most {MAX_STRING_ITEMS} items.",
            http_status=422,
        )
    selected: list[str] = []
    for item in selected_evidence_families:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > 256:
            raise InstitutionalApiContractError(
                "selected_evidence_families must contain non-empty family identifiers of at most 256 characters.",
                http_status=422,
            )
        normalized = item.strip().upper()
        if normalized in selected:
            raise InstitutionalApiContractError(
                "selected_evidence_families must not contain duplicate family identifiers.",
                http_status=422,
            )
        selected.append(normalized)

    family_by_key = {
        family.evidence_family: family
        for family in validated.family_capabilities
    }
    unknown = sorted(set(selected) - set(family_by_key))
    if unknown:
        raise InstitutionalApiContractError(
            "Selected evidence family is not present in the latest validated source declaration: "
            + ", ".join(unknown),
            http_status=422,
        )

    selected_docs = [
        family_by_key[family].to_dict()
        for family in selected
    ]
    record_types = sorted({
        record_type
        for family in selected_docs
        for record_type in family["record_types"]
    })
    fields = sorted({
        field_name
        for family in selected_docs
        for field_name in family["fields"]
    })
    metric_keys = sorted({
        metric["metric_key"]
        for family in selected_docs
        for metric in family["source_metrics"]
    })
    return {
        "source_system_id": validated.system_id,
        "source_schema_version": validated.schema_version,
        "capability_contract_version": validated.version,
        "selected_evidence_families": selected,
        "record_types": record_types,
        "fields": fields,
        "source_metric_keys": metric_keys,
        "selected_family_capabilities": selected_docs,
        "selection_semantics": "WORKSPACE_SELECTED_SOURCE_DECLARATIONS_NOT_AUTHORIZATION",
        "authorization_granted": False,
        "evidence_acquired": False,
        "acquisition_enabled": False,
    }


def discover_capabilities(base_url: str, capabilities_path: str, *, system_id: str | None, expected_schema_version: str | None, auth_mode: str, credential_reference: str | None, environ: Mapping[str, str] | None = None) -> ValidatedCapabilities:
    normalized = normalize_base_url(base_url, environ=environ)
    ensure_http_authentication_safe(normalized, auth_mode=auth_mode, credential_reference=credential_reference)
    ensure_host_allowed(normalized, environ=environ)
    path = validate_relative_path(capabilities_path, field_name="capabilities_path")
    token = resolve_bearer_token(auth_mode, credential_reference)
    _status, document = _read_bounded_response(
        build_endpoint_url(normalized, path), token=token,
        limit=MAX_CAPABILITY_DOCUMENT_BYTES, expect_json=True,
    )
    assert document is not None
    return validate_capability_document(
        document, expected_system_id=system_id,
        expected_schema_version=expected_schema_version,
    )


@dataclass(frozen=True)
class ValidatedInstitutionalAcquisition:
    """Validated source response. It is not a Registry receipt."""

    system_id: str
    schema_version: str
    request_id: str
    records: tuple[dict[str, Any], ...]
    source_metrics: tuple[dict[str, Any], ...]
    coverage: dict[str, Any]
    next_cursor: str | None = field(default=None, repr=False)
    source_snapshot_id: str | None = None
    response_bytes: int = 0


def _parse_source_timestamp(value: Any, field_name: str, *, required: bool = False) -> datetime | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise InstitutionalApiContractError(f"{field_name} must be an ISO-8601 timestamp.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise InstitutionalApiContractError(f"{field_name} must be an ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InstitutionalApiContractError(f"{field_name} must include a timezone offset.")
    return parsed.astimezone(timezone.utc)


def validate_acquisition_document(
    document: Mapping[str, Any],
    *,
    expected_system_id: str,
    expected_schema_version: str | None,
    expected_request_id: str,
    requested_record_types: tuple[str, ...],
    requested_fields: tuple[str, ...],
    requested_metric_keys: tuple[str, ...],
    required_fields: tuple[str, ...] = (),
    expected_time_scope: Mapping[str, Any] | None = None,
    continuation_request: bool = False,
) -> ValidatedInstitutionalAcquisition:
    """Validate acquisition data against the exact bounded UEC request.

    The endpoint is allowed to return only records/fields/metrics requested by
    the authorized route. The full source-native payload must be retained, but
    it must not smuggle unrequested fields into TTL.
    """
    allowed_root_keys = {
        "contract", "version", "system_id", "schema_version", "request_id",
        "records", "source_metrics", "coverage", "next_cursor",
    }
    if set(document) - allowed_root_keys:
        raise InstitutionalApiContractError("Acquisition response contains undeclared top-level fields.")
    if document.get("contract") != "TTL_INSTITUTIONAL_ACQUISITION_RESULT" or document.get("version") != "1.0":
        raise InstitutionalApiContractError("Unsupported institutional acquisition response contract.")
    system_id = document.get("system_id")
    schema_version = document.get("schema_version")
    request_id = document.get("request_id")
    for name, value in (("system_id", system_id), ("schema_version", schema_version), ("request_id", request_id)):
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > 256:
            raise InstitutionalApiContractError(f"Acquisition response requires a valid {name}.")
    if system_id.strip() != expected_system_id:
        raise InstitutionalApiContractError("Acquisition response system_id does not match the selected source.")
    if expected_schema_version and schema_version.strip() != expected_schema_version:
        raise InstitutionalApiContractError("Acquisition response schema_version changed; review the source contract before accepting data.")
    if request_id.strip() != expected_request_id:
        raise InstitutionalApiContractError("Acquisition response request_id does not match the submitted request.")

    records_value = document.get("records", [])
    if not isinstance(records_value, list) or len(records_value) > MAX_ACQUISITION_RECORDS:
        raise InstitutionalApiContractError(f"records must be an array with at most {MAX_ACQUISITION_RECORDS} items.")
    allowed_record_types = {item.strip().upper() for item in requested_record_types}
    allowed_fields = {item.strip() for item in requested_fields}
    required_field_set = {item.strip() for item in required_fields}
    if not required_field_set.issubset(allowed_fields):
        raise InstitutionalApiContractError("required_fields must be a subset of the authorized requested_fields.")
    records: list[dict[str, Any]] = []
    records_with_required_field_gaps = 0
    seen_native_ids: set[tuple[str, str]] = set()
    for index, item in enumerate(records_value):
        if not isinstance(item, dict):
            raise InstitutionalApiContractError(f"records[{index}] must be an object.")
        allowed_keys = {"record_type", "source_record_id", "observed_at", "effective_at", "scope", "fields", "raw_payload"}
        if set(item) - allowed_keys:
            raise InstitutionalApiContractError(f"records[{index}] contains undeclared fields.")
        record_type = item.get("record_type")
        native_id = item.get("source_record_id")
        if not isinstance(record_type, str) or not record_type.strip():
            raise InstitutionalApiContractError(f"records[{index}].record_type is required.")
        if record_type.strip().upper() not in allowed_record_types:
            raise InstitutionalApiContractError("Source returned a record type outside the selected route.")
        if not isinstance(native_id, str) or not native_id.strip() or len(native_id.strip()) > 512:
            raise InstitutionalApiContractError(f"records[{index}].source_record_id is required.")
        duplicate_key = (record_type.strip().upper(), native_id.strip())
        if duplicate_key in seen_native_ids:
            raise InstitutionalApiContractError("Source returned duplicate native record identifiers in one response page.")
        seen_native_ids.add(duplicate_key)
        observed_at = _parse_source_timestamp(item.get("observed_at"), f"records[{index}].observed_at", required=True)
        effective_at = _parse_source_timestamp(item.get("effective_at"), f"records[{index}].effective_at")
        scope = item.get("scope", {})
        fields = item.get("fields", {})
        raw_payload = item.get("raw_payload")
        if not isinstance(scope, dict) or not isinstance(fields, dict) or not isinstance(raw_payload, dict):
            raise InstitutionalApiContractError(f"records[{index}] scope, fields and raw_payload must be JSON objects.")
        try:
            scope = validate_source_scope(scope, field_name=f"records[{index}].scope")
        except ContractValidationError as exc:
            # Do not return rejected source values to callers or logs.
            raise InstitutionalApiContractError(
                f"records[{index}].scope violates the versioned {SCOPE_DIMENSIONS_VERSION} vocabulary."
            ) from exc
        if set(fields) - allowed_fields or set(raw_payload) - allowed_fields:
            raise InstitutionalApiContractError("Source returned fields outside the authorized request projection.")
        try:
            # Reject credential-bearing or non-JSON source objects instead of
            # logging or persisting them as evidence.
            assert_no_secret_material(scope, field_name="institutional_record.scope")
            assert_no_secret_material(fields, field_name="institutional_record.fields")
            assert_no_secret_material(raw_payload, field_name="institutional_record.raw_payload")
            json.dumps({"scope": scope, "fields": fields, "raw_payload": raw_payload}, allow_nan=False)
        except ContractValidationError as exc:
            raise InstitutionalApiContractError("Source record contains prohibited credential-bearing fields.") from exc
        except (TypeError, ValueError) as exc:
            raise InstitutionalApiContractError("Source record contains a non-JSON or non-finite value.") from exc
        missing_required_fields = tuple(sorted(required_field_set - set(fields)))
        if missing_required_fields:
            records_with_required_field_gaps += 1
        records.append({
            "record_type": record_type.strip().upper(),
            "source_record_id": native_id.strip(),
            "observed_at": observed_at,
            "effective_at": effective_at,
            "scope": dict(scope),
            "fields": dict(fields),
            "raw_payload": dict(raw_payload),
            "missing_required_fields": missing_required_fields,
        })

    metric_values = document.get("source_metrics", [])
    if not isinstance(metric_values, list) or len(metric_values) > MAX_METRIC_DECLARATIONS:
        raise InstitutionalApiContractError(f"source_metrics must be an array with at most {MAX_METRIC_DECLARATIONS} items.")
    allowed_metric_keys = {item.strip() for item in requested_metric_keys}
    metrics: list[dict[str, Any]] = []
    seen_metrics: set[tuple[str, str]] = set()
    metric_keys = {
        "metric_key", "source_metric_id", "metric_definition_id", "period_semantics", "quantity_dimension",
        "value", "unit", "currency", "period_start", "period_end",
        "granularity", "producer", "producer_version", "methodology_name", "methodology_version",
        "methodology_reference", "input_basis", "input_evidence_refs", "source_input_refs",
        "reported_at", "scope", "precision", "limitations",
    }
    for index, item in enumerate(metric_values):
        if not isinstance(item, dict) or set(item) - metric_keys:
            raise InstitutionalApiContractError(f"source_metrics[{index}] must be a declared metric object.")
        metric_key = item.get("metric_key")
        if not isinstance(metric_key, str) or not metric_key.strip():
            raise InstitutionalApiContractError(f"source_metrics[{index}].metric_key is required.")
        metric_key = metric_key.strip()
        if metric_key not in allowed_metric_keys:
            raise InstitutionalApiContractError("Source returned a metric key outside the authorized request.")
        if "value" not in item:
            raise InstitutionalApiContractError(
                f"source_metrics[{index}].value must be present; use explicit null only when the source explicitly reports a null value."
            )
        source_metric_id = item.get("source_metric_id")
        if source_metric_id is not None and (not isinstance(source_metric_id, str) or not source_metric_id.strip() or len(source_metric_id) > 512):
            raise InstitutionalApiContractError(f"source_metrics[{index}].source_metric_id must be a non-empty string when supplied.")
        # A metric key can legitimately repeat across a time series. Prefer a
        # source-native metric ID when present; otherwise hash the full declared
        # metric object so different periods/scopes are not mistaken for duplicates.
        if source_metric_id:
            identity = (metric_key, source_metric_id.strip())
        else:
            try:
                identity = (metric_key, hashlib.sha256(json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest())
            except (TypeError, ValueError) as exc:
                raise InstitutionalApiContractError(f"source_metrics[{index}] is not finite JSON data.") from exc
        if identity in seen_metrics:
            raise InstitutionalApiContractError("Source returned duplicate source metric identities in one response page.")
        seen_metrics.add(identity)
        normalized = dict(item)
        # Preserve the source JSON exactly as received (within the validated
        # declared contract) before parsing timestamp strings to Python values.
        normalized["source_native_payload"] = dict(item)
        normalized["metric_key"] = metric_key
        normalized["period_start"] = _parse_source_timestamp(item.get("period_start"), f"source_metrics[{index}].period_start")
        normalized["period_end"] = _parse_source_timestamp(item.get("period_end"), f"source_metrics[{index}].period_end")
        normalized["reported_at"] = _parse_source_timestamp(item.get("reported_at"), f"source_metrics[{index}].reported_at")
        if normalized["period_start"] and normalized["period_end"] and normalized["period_start"] > normalized["period_end"]:
            raise InstitutionalApiContractError(f"source_metrics[{index}] period_start cannot exceed period_end.")
        metric_scope = item.get("scope", {})
        if not isinstance(metric_scope, dict):
            raise InstitutionalApiContractError(f"source_metrics[{index}].scope must be an object.")
        try:
            metric_scope = validate_source_scope(metric_scope, field_name=f"source_metrics[{index}].scope")
        except ContractValidationError as exc:
            raise InstitutionalApiContractError(
                f"source_metrics[{index}].scope violates the versioned {SCOPE_DIMENSIONS_VERSION} vocabulary."
            ) from exc
        legacy_source_input_refs = item.get("input_evidence_refs", [])
        if not isinstance(legacy_source_input_refs, list) or len(legacy_source_input_refs) > MAX_STRING_ITEMS or any(
            not isinstance(value, str) or not value.strip() or len(value.strip()) > 512
            for value in legacy_source_input_refs
        ):
            raise InstitutionalApiContractError(f"source_metrics[{index}].input_evidence_refs must be a bounded array of non-empty legacy source-native reference strings.")
        typed_source_input_refs_value = item.get("source_input_refs", [])
        if not isinstance(typed_source_input_refs_value, list) or len(typed_source_input_refs_value) > MAX_STRING_ITEMS:
            raise InstitutionalApiContractError(f"source_metrics[{index}].source_input_refs must be a bounded array of typed source references.")
        typed_source_input_refs: list[SourceInputReference] = []
        typed_reference_keys = {"source_system_id", "record_type", "schema_version", "source_record_id", "scope"}
        required_ref_fields = {"source_system_id", "record_type", "schema_version", "source_record_id"}
        for ref_index, ref_value in enumerate(typed_source_input_refs_value):
            if not isinstance(ref_value, dict) or set(ref_value) - typed_reference_keys:
                raise InstitutionalApiContractError(
                    f"source_metrics[{index}].source_input_refs[{ref_index}] must be a typed reference object with declared fields."
                )
            if required_ref_fields - set(ref_value):
                raise InstitutionalApiContractError(
                    f"source_metrics[{index}].source_input_refs[{ref_index}] is missing a required identity field."
                )
            try:
                typed_source_input_refs.append(SourceInputReference(
                    source_system_id=ref_value["source_system_id"],
                    record_type=ref_value["record_type"],
                    schema_version=ref_value["schema_version"],
                    source_record_id=ref_value["source_record_id"],
                    scope=ref_value.get("scope", {}),
                ))
            except ContractValidationError as exc:
                raise InstitutionalApiContractError(
                    f"source_metrics[{index}].source_input_refs[{ref_index}] violates the typed source-reference contract."
                ) from exc
        metric_limitations = item.get("limitations", [])
        if not isinstance(metric_limitations, list) or any(
            not isinstance(value, str) or not value.strip() or len(value) > 512
            for value in metric_limitations
        ):
            raise InstitutionalApiContractError(f"source_metrics[{index}].limitations must be an array of non-empty strings.")
        for string_field in (
            "unit", "currency", "granularity", "producer", "producer_version",
            "methodology_name", "methodology_version", "methodology_reference", "input_basis", "precision",
            "metric_definition_id", "period_semantics", "quantity_dimension",
        ):
            field_value = item.get(string_field)
            if field_value is not None and (not isinstance(field_value, str) or len(field_value) > 512):
                raise InstitutionalApiContractError(f"source_metrics[{index}].{string_field} must be a string of at most 512 characters or null.")
        try:
            assert_no_secret_material(item, field_name=f"institutional_source_metric[{index}]")
            json.dumps(item, allow_nan=False)
        except ContractValidationError as exc:
            raise InstitutionalApiContractError("Source metric contains prohibited credential-bearing fields.") from exc
        except (TypeError, ValueError) as exc:
            raise InstitutionalApiContractError("Source metric contains a non-JSON or non-finite value.") from exc
        normalized["source_input_refs"] = tuple(
            [value.strip() for value in legacy_source_input_refs]
            + typed_source_input_refs
        )
        normalized["scope"] = metric_scope
        metrics.append(normalized)

    coverage_value = document.get("coverage", {})
    if not isinstance(coverage_value, dict):
        raise InstitutionalApiContractError("coverage must be a JSON object.")
    # Normalize a copy. Validation must not mutate the caller's producer payload;
    # otherwise retrying/auditing the same response sees datetimes where the wire
    # contract requires ISO-8601 strings.
    coverage = dict(coverage_value)
    coverage_allowed = {"complete", "pagination_complete", "requested_period_start", "requested_period_end", "returned_period_start", "returned_period_end", "expected_record_count", "returned_record_count", "limitations", "reason_codes", "source_snapshot_id"}
    if set(coverage) - coverage_allowed:
        raise InstitutionalApiContractError("coverage contains undeclared fields.")
    for bool_key in ("complete", "pagination_complete"):
        if bool_key in coverage and not isinstance(coverage[bool_key], bool):
            raise InstitutionalApiContractError(f"coverage.{bool_key} must be boolean.")
    for count_key in ("expected_record_count", "returned_record_count"):
        if count_key in coverage and (not isinstance(coverage[count_key], int) or coverage[count_key] < 0):
            raise InstitutionalApiContractError(f"coverage.{count_key} must be a non-negative integer.")
    for list_key in ("limitations", "reason_codes"):
        if list_key in coverage and (not isinstance(coverage[list_key], list) or any(not isinstance(value, str) for value in coverage[list_key])):
            raise InstitutionalApiContractError(f"coverage.{list_key} must be an array of strings.")
    # The source contract echoes the requested time window and separately reports
    # the observed window. The echoed request bounds are validated against the
    # exact outgoing request and kept as ISO strings for JSON-safe provenance;
    # returned-period bounds are normalized to UTC datetimes for internal checks.
    expected_time_scope = expected_time_scope or {}
    for response_key, request_key in (
        ("requested_period_start", "start"),
        ("requested_period_end", "end"),
    ):
        echoed = coverage.get(response_key)
        if echoed is not None:
            parsed_echo = _parse_source_timestamp(echoed, f"coverage.{response_key}")
            expected_raw = expected_time_scope.get(request_key)
            if expected_raw is not None:
                expected_parsed = _parse_source_timestamp(expected_raw, f"request.time_scope.{request_key}")
                if parsed_echo != expected_parsed:
                    raise InstitutionalApiContractError(
                        f"coverage.{response_key} does not match the submitted request time bound."
                    )
    for time_key in ("returned_period_start", "returned_period_end"):
        if coverage.get(time_key) is not None:
            coverage[time_key] = _parse_source_timestamp(coverage[time_key], f"coverage.{time_key}")
    next_cursor = document.get("next_cursor")
    if next_cursor is not None and (
        not isinstance(next_cursor, str) or not next_cursor.strip() or len(next_cursor) > 2048
    ):
        raise InstitutionalApiContractError("next_cursor must be a non-empty string of at most 2048 characters or null.")
    if next_cursor and coverage.get("pagination_complete") is True:
        raise InstitutionalApiContractError("a response with next_cursor cannot claim pagination_complete=true.")
    source_snapshot_id = coverage.get("source_snapshot_id")
    if source_snapshot_id is not None and (
        not isinstance(source_snapshot_id, str) or not source_snapshot_id.strip() or len(source_snapshot_id.strip()) > 256
    ):
        raise InstitutionalApiContractError("coverage.source_snapshot_id must be a non-empty string of at most 256 characters when supplied.")
    if next_cursor and source_snapshot_id is None:
        raise InstitutionalApiContractError("paginated acquisition responses must include coverage.source_snapshot_id to bind pages to one source snapshot.")
    if source_snapshot_id is not None:
        source_snapshot_id = source_snapshot_id.strip()
        coverage["source_snapshot_id"] = source_snapshot_id
    coverage = dict(coverage)
    coverage.setdefault("returned_record_count", len(records))
    if coverage["returned_record_count"] != len(records):
        raise InstitutionalApiContractError("coverage.returned_record_count does not match the returned records array.")
    # Downgrade self-contradictory completeness assertions without discarding valid
    # partial records. The result remains usable as partial evidence, with the gap
    # made explicit for the caller and coverage read model.
    limitations = list(coverage.get("limitations") or ())
    reason_codes = list(coverage.get("reason_codes") or ())
    if records_with_required_field_gaps:
        coverage["complete"] = False
        limitations.append("SOURCE_RECORDS_MISSING_REQUIRED_FIELDS")
        reason_codes.append("REQUIRED_FIELDS_MISSING_FROM_RETURNED_RECORDS")
    # On the first page, an unpaginated complete response must account for all
    # records in that response. On a continuation page, expected_record_count is
    # the source's total count for the same bounded result set, while len(records)
    # is only this page's count. The cumulative count is checked by the durable
    # IEC checkpoint orchestrator before the terminal page is registered.
    if (
        not continuation_request
        and coverage.get("complete") is True
        and coverage.get("expected_record_count") is not None
        and coverage["expected_record_count"] != len(records)
    ):
        coverage["complete"] = False
        limitations.append("SOURCE_COMPLETENESS_COUNT_MISMATCH")
        reason_codes.append("EXPECTED_VS_RETURNED_RECORD_COUNT_MISMATCH")
    if next_cursor:
        coverage["complete"] = False
        limitations.append("SOURCE_CURSOR_REMAINS_FOR_SUBSEQUENT_BOUNDED_PAGE")
        reason_codes.append("PAGINATION_NOT_COMPLETE")
    coverage["limitations"] = list(dict.fromkeys(limitations))
    coverage["reason_codes"] = list(dict.fromkeys(reason_codes))
    return ValidatedInstitutionalAcquisition(
        system_id=system_id.strip(),
        schema_version=schema_version.strip(),
        request_id=request_id.strip(),
        records=tuple(records),
        source_metrics=tuple(metrics),
        coverage=coverage,
        next_cursor=next_cursor,
        source_snapshot_id=source_snapshot_id,
    )


def acquisition_request_sha256(request_payload: Mapping[str, Any]) -> str:
    """Return the exact SHA-256 of the validated JSON bytes sent by acquisition."""
    try:
        if not isinstance(request_payload, Mapping):
            raise InstitutionalApiContractError("Institutional acquisition request is not a JSON object.")
        assert_no_secret_material(dict(request_payload), field_name="institutional_acquisition_request")
        request_bytes = json.dumps(
            dict(request_payload), separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except ContractValidationError as exc:
        raise InstitutionalApiContractError(
            "Institutional acquisition request contains prohibited credential-bearing fields."
        ) from exc
    except (TypeError, ValueError) as exc:
        raise InstitutionalApiContractError("Institutional acquisition request is not valid JSON.") from exc
    if len(request_bytes) > MAX_ACQUISITION_REQUEST_BYTES:
        raise InstitutionalApiContractError("Institutional acquisition request exceeds the allowed request-size limit.")
    return hashlib.sha256(request_bytes).hexdigest()


def acquire_institutional_evidence(
    base_url: str,
    acquisition_path: str,
    *,
    system_id: str,
    expected_schema_version: str | None,
    auth_mode: str,
    credential_reference: str | None,
    request_payload: Mapping[str, Any],
    requested_record_types: tuple[str, ...],
    requested_fields: tuple[str, ...],
    requested_metric_keys: tuple[str, ...],
    idempotency_key: str,
    required_fields: tuple[str, ...] = (),
    environ: Mapping[str, str] | None = None,
    on_dispatch_started: Callable[[], None] | None = None,
    on_response_received: Callable[[int], None] | None = None,
) -> ValidatedInstitutionalAcquisition:
    """POST one bounded authorized request to an institution-owned JSON API.

    Connection testing and capability discovery remain separate operations.
    This method only transports and validates the request/result envelope; it
    does not create canonical evidence or claim-verification conclusions.
    """
    normalized = normalize_base_url(base_url, environ=environ)
    ensure_http_authentication_safe(normalized, auth_mode=auth_mode, credential_reference=credential_reference)
    ensure_host_allowed(normalized, environ=environ)
    path = validate_relative_path(acquisition_path, field_name="acquisition_path")
    token = resolve_bearer_token(auth_mode, credential_reference)
    if not idempotency_key or len(idempotency_key) > 256:
        raise InstitutionalApiContractError("A bounded idempotency key is required for institutional acquisition.")
    try:
        from ..contracts.common import ContractValidationError, assert_no_secret_material
        assert_no_secret_material(dict(request_payload), field_name="institutional_acquisition_request")
        request_bytes = json.dumps(dict(request_payload), separators=(",", ":"), allow_nan=False).encode("utf-8")
    except ContractValidationError as exc:
        raise InstitutionalApiContractError("Institutional acquisition request contains prohibited credential-bearing fields.") from exc
    except (TypeError, ValueError) as exc:
        raise InstitutionalApiContractError("Institutional acquisition request is not valid JSON.") from exc
    if len(request_bytes) > MAX_ACQUISITION_REQUEST_BYTES:
        raise InstitutionalApiContractError("Institutional acquisition request exceeds the allowed request-size limit.")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "TTL-IEC-Institutional-Connector/1.0",
        "Idempotency-Key": idempotency_key,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    url = build_endpoint_url(normalized, path)
    try:
        with _new_institutional_http_client(timeout=httpx.Timeout(20.0, connect=5.0)) as client:
            # The durable attempt is committed immediately before entering the one
            # actual acquisition POST. Health and capability GETs never reach here.
            if on_dispatch_started is not None:
                on_dispatch_started()
            with client.stream("POST", url, headers=headers, content=request_bytes) as response:
                status = response.status_code
                # Any HTTP response proves that this distinct request was sent,
                # including non-2xx and redirect responses. Settle before parsing.
                if on_response_received is not None:
                    on_response_received(int(status))
                if 300 <= status < 400:
                    raise InstitutionalApiContractError("Institutional acquisition endpoint returned a redirect; redirects are disabled.", http_status=status)
                if status < 200 or status >= 300:
                    source_error_code = _read_bounded_error_code(response)
                    raise InstitutionalApiContractError(
                        f"Institutional acquisition endpoint returned HTTP {status}.",
                        http_status=status,
                        source_error_code=source_error_code,
                    )
                if "json" not in response.headers.get("content-type", "").lower():
                    raise InstitutionalApiContractError("Institutional acquisition endpoint must return a JSON content type.")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_ACQUISITION_RESPONSE_BYTES:
                        raise InstitutionalApiContractError("Institutional acquisition response exceeds the allowed response-size limit.")
                try:
                    decoded = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise InstitutionalApiContractError("Institutional acquisition endpoint returned invalid UTF-8 JSON.") from exc
                if not isinstance(decoded, dict):
                    raise InstitutionalApiContractError("Institutional acquisition response root must be a JSON object.")
    except httpx.TimeoutException as exc:
        raise InstitutionalApiContractError("Institutional acquisition endpoint timed out.") from exc
    except httpx.RequestError as exc:
        raise InstitutionalApiContractError(f"Institutional acquisition request failed ({type(exc).__name__}).") from exc
    validated = validate_acquisition_document(
        decoded,
        expected_system_id=system_id,
        expected_schema_version=expected_schema_version,
        expected_request_id=str(request_payload.get("request_id") or ""),
        requested_record_types=requested_record_types,
        requested_fields=requested_fields,
        requested_metric_keys=requested_metric_keys,
        required_fields=required_fields,
        expected_time_scope=request_payload.get("time_scope"),
        continuation_request=bool(request_payload.get("cursor")),
    )
    return replace(validated, response_bytes=len(body))


__all__ = [
    "local_ui_fixture_request_scope", "local_ui_http_api_request_scope", "InstitutionalApiContractError",
    "ValidatedCapabilities", "normalize_base_url",
    "validate_relative_path", "allowed_host_set", "allowed_http_endpoint_set", "ensure_host_allowed",
    "ensure_http_authentication_safe",
    "resolve_bearer_token", "check_health", "validate_capability_document",
    "discover_capabilities", "ValidatedInstitutionalAcquisition",
    "validate_acquisition_document", "acquisition_request_sha256", "acquire_institutional_evidence",
]
