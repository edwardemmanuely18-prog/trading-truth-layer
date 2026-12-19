"""Server-authoritative registration Terms requirement.

The current owner-issued Terms revision is effective for new registrations.
The reference below records the owner's publication decision; it is not a
representation that external legal counsel has reviewed or certified the text.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

TERMS_DOCUMENT = {
    "document_key": "terms_of_service",
    "title": "Terms of Service",
    "version": "1.0.3",
    "content_sha256": "745213b529cd4970cd83c26f69d8def25ba93d5c5a7515713ce205a1c7943e74",
    "locale": "en",
    "jurisdiction_scope": "GLOBAL_PLATFORM_SCOPE",
    "route_path": "/terms",
    "lifecycle_status": "EFFECTIVE",
    "published_at": "2026-12-07T16:50:00Z",
    "effective_at": "2026-12-07T16:50:00Z",
    "approval_reference": "TTL-OWNER-PUBLICATION-DECISION-2026-12-07-PUBLIC-LEGAL-CONTENT-UPGRADE-01",
    "acceptance_type": "AGREEMENT",
    "acceptance_context": "registration",
    "acceptance_statement_key": "terms_of_service.registration.agreement.v1",
    "requires_reacceptance": False,
}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Public legal document timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)

def registration_requirements(*, now: datetime | None = None, document: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return public registration requirements without exposing user records."""
    source = dict(document or TERMS_DOCUMENT)
    if not _SHA256_RE.fullmatch(str(source.get("content_sha256", ""))):
        raise RuntimeError("The server Terms content SHA-256 registry value is invalid")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("Registration requirement evaluation requires timezone-aware UTC time")
    published_at = _parse_utc(source.get("published_at"))
    effective_at = _parse_utc(source.get("effective_at"))
    jurisdiction = str(source.get("jurisdiction_scope", "UNCONFIRMED")).strip()
    approval_reference = str(source.get("approval_reference") or "").strip()
    enabled = (
        str(source.get("lifecycle_status", "")).upper() == "EFFECTIVE"
        and jurisdiction.upper() not in ('', 'UNCONFIRMED', 'PENDING', 'UNKNOWN')
        and bool(approval_reference)
        and published_at is not None
        and effective_at is not None
        and published_at <= effective_at <= current
    )
    blocked_reason = None if enabled else "LEGAL_DOCUMENT_NOT_EFFECTIVE"
    return {
        "registration_enabled": enabled,
        "required_acceptances": [{
            "document_key": source["document_key"],
            "title": source["title"],
            "version": source["version"],
            "content_sha256": source["content_sha256"],
            "locale": source["locale"],
            "lifecycle_status": source["lifecycle_status"],
            "effective_at": source.get("effective_at"),
            "acceptance_type": source["acceptance_type"],
            "acceptance_context": source["acceptance_context"],
        }],
        "blocked_reason_code": blocked_reason,
        "message": (
            "Registration is unavailable until the current Terms of Service version is published and effective."
            if not enabled else None
        ),
    }

def validate_registration_terms_acceptance(
    payload: Any,
    *,
    now: datetime | None = None,
    document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate an affirmative, exact-version agreement against server metadata."""
    requirements = registration_requirements(now=now, document=document)
    if not requirements["registration_enabled"]:
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail="LEGAL_DOCUMENT_NOT_EFFECTIVE")
    if payload is None or getattr(payload, "accepted", None) is not True:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="LEGAL_ACCEPTANCE_REQUIRED")

    expected = requirements["required_acceptances"][0]
    if getattr(payload, "document_key", None) != expected["document_key"]:
        from fastapi import HTTPException
        raise HTTPException(status_code=409, detail="LEGAL_DOCUMENT_VERSION_STALE")
    if getattr(payload, "version", None) != expected["version"]:
        from fastapi import HTTPException
        raise HTTPException(status_code=409, detail="LEGAL_DOCUMENT_VERSION_STALE")
    if getattr(payload, "content_sha256", None) != expected["content_sha256"]:
        from fastapi import HTTPException
        raise HTTPException(status_code=409, detail="LEGAL_DOCUMENT_HASH_MISMATCH")
    return expected
