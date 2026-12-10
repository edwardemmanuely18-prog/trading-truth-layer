"""Canonical V2 public report verification URL builder.

V1 /report/{report_id} links and claim verification URLs are intentionally
outside this module and must not be rewritten by V2 report producers.
"""
from __future__ import annotations

import os
from urllib.parse import quote, urlsplit, urlunsplit

from .contracts import validate_public_report_id


class PublicReportVerificationURLError(ValueError):
    """The V2 public origin or report identity is not canonical."""



def configured_public_report_verification_origin() -> str:
    """Resolve the V2 public origin without changing existing environment files.

    An explicit V2 origin takes precedence. The established trusted frontend
    origin is the fallback because it is already validated by application
    configuration at startup.
    """
    configured = str(os.getenv("TTL_PUBLIC_REPORT_VERIFICATION_ORIGIN", "") or "").strip()
    if configured:
        return configured
    from app.core.config import settings

    return str(getattr(settings, "FRONTEND_BASE_URL", "") or "").strip()


def public_report_verification_path(report_id: str) -> str:
    normalized = validate_public_report_id(report_id)
    return f"/verify/report/{quote(normalized, safe='-')}"


def build_public_report_verification_url(public_origin: str, report_id: str) -> str:
    """Build an absolute V2 report-verification URL from an origin only.

    Production origins must use HTTPS. HTTP is permitted only for loopback
    development origins. A base path, credentials, query or fragment is rejected
    so callers cannot accidentally nest the route under a V1/custom path.
    """
    raw_origin = str(public_origin or "").strip()
    try:
        parsed = urlsplit(raw_origin)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise PublicReportVerificationURLError("public_origin is malformed") from exc

    if parsed.scheme not in {"https", "http"} or not parsed.netloc or not hostname:
        raise PublicReportVerificationURLError("public_origin must be an absolute HTTP(S) origin")
    if parsed.username is not None or parsed.password is not None:
        raise PublicReportVerificationURLError("public_origin must not contain credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise PublicReportVerificationURLError("public_origin must not contain a path, query or fragment")
    if parsed.scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise PublicReportVerificationURLError("HTTP is permitted only for loopback development origins")
    if port is not None and not (1 <= port <= 65535):
        raise PublicReportVerificationURLError("public_origin port is invalid")

    normalized = urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")
    return f"{normalized}{public_report_verification_path(report_id)}"


__all__ = [
    "PublicReportVerificationURLError",
    "configured_public_report_verification_origin",
    "build_public_report_verification_url",
    "public_report_verification_path",
]
